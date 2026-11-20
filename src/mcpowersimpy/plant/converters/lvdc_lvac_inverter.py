from __future__ import annotations

import math

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import ConstantEfficiency, build_efficiency_model
from mcpowersimpy.core.units import BusInjection, StepResult, Unit


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


class LvdcLvacInverter(Unit):
    """
    Averaged LVDC -> LVAC inverter.

    Current simulator alignment:
      - active power flows on buses
      - reactive power is internal bookkeeping for AC current and GFM droop metrics
      - positive power means LVDC -> LVAC
      - forward direction only in the default generic model
      - detailed AC dq-network dynamics are out of scope for now

    Main intent:
      - GFL: track p/q references with ramps and limits
      - GFM: expose voltage/frequency droop metrics while still using the same averaged plant
    """

    def initialize(self, ctx: SimulationContext) -> None:
        eff_cfg = self.params.get("efficiency", None)
        if isinstance(eff_cfg, dict):
            self._eff = build_efficiency_model(
                eff_cfg,
                base_dir=ctx.base_dir,
                provenance_list=ctx.provenance,
            )
        elif "eta" in self.params:
            self._eff = ConstantEfficiency(float(self.params.get("eta", 0.97)))
        else:
            self._eff = ConstantEfficiency(0.97)

        self.p_out_prev_pu = float(self.params.get("p_init_pu", 0.0))
        self.q_ac_prev_pu = float(self.params.get("q_init_pu", self.params.get("q_ref_pu", 0.0)))

    # ----------------------------
    # Helpers
    # ----------------------------

    def _p_limits_pu(self) -> tuple[float, float]:
        # Generic first version is forward-only unless extended later.
        return (
            max(0.0, float(self.params.get("p_min_pu", 0.0))),
            float(self.params.get("p_max_pu", 1.0)),
        )

    def _q_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("q_min_pu", -1.0e9)),
            float(self.params.get("q_max_pu", +1.0e9)),
        )

    def _v_windows_pu(self) -> tuple[float, float, float, float]:
        return (
            float(self.params.get("v_dc_min_pu", 0.90)),
            float(self.params.get("v_dc_max_pu", 1.10)),
            float(self.params.get("v_ac_min_pu", 0.90)),
            float(self.params.get("v_ac_max_pu", 1.10)),
        )

    def _port_voltage_pu(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        return max(1.0e-9, float(getattr(bus, "v_pu", 1.0)))

    def _port_voltage_v(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        v_base_v = float(getattr(bus.base, "v_base_v", getattr(bus, "nominal_v", 1.0)))
        return max(1.0e-9, self._port_voltage_pu(ctx, bus_name) * v_base_v)

    def _q_ref_pu(self) -> float:
        return float(self.params.get("q_ref_pu", 0.0))

    def eta_at(self, ctx: SimulationContext, p_out_pu: float) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base
        p_out_w = base_out.p_from_pu(abs(float(p_out_pu)))
        return float(self._eff.eta(abs(float(p_out_pu)), output_power_w=p_out_w))

    def _ac_current_a(self, p_ac_w: float, q_ac_var: float, v_ll_v: float) -> float:
        s_ac_va = math.sqrt(max(0.0, p_ac_w * p_ac_w + q_ac_var * q_ac_var))
        return s_ac_va / max(math.sqrt(3.0) * v_ll_v, 1.0e-9)

    def _dc_current_a(self, p_dc_w: float, v_dc_v: float) -> float:
        return p_dc_w / max(v_dc_v, 1.0e-9)

    def _power_caps_forward_w(self, ctx: SimulationContext, q_ac_pu: float | None = None) -> dict[str, float]:
        """
        Forward output caps for LVDC -> LVAC.
        Returns caps in W on the LVAC/output side.
        """
        in_bus = str(self.params["in_bus"])   # LVDC
        out_bus = str(self.params["out_bus"]) # LVAC
        base_out = ctx.buses[out_bus].base

        _, p_max_pu = self._p_limits_pu()
        p_static_cap_w = max(0.0, base_out.p_from_pu(p_max_pu))

        v_dc_v = self._port_voltage_v(ctx, in_bus)
        v_ac_v = self._port_voltage_v(ctx, out_bus)

        i_dc_max_a = float(self.params.get("i_dc_max_a", 1.0e12))
        i_ac_max_a = float(self.params.get("i_ac_max_a", 1.0e12))

        q_use_pu = self._q_ref_pu() if q_ac_pu is None else float(q_ac_pu)
        q_ac_var = base_out.p_from_pu(abs(q_use_pu))

        # AC-side apparent-power cap
        s_ac_max_va = math.sqrt(3.0) * v_ac_v * i_ac_max_a
        p_cap_ac_w = math.sqrt(max(0.0, s_ac_max_va * s_ac_max_va - q_ac_var * q_ac_var))

        # DC-side input cap mapped through eta: p_ac <= eta * v_dc * i_dc_max
        p_cap_dc_w = p_static_cap_w
        for _ in range(3):
            p_cap_dc_pu = base_out.p_to_pu(p_cap_dc_w)
            eta = self.eta_at(ctx, p_cap_dc_pu)
            p_cap_dc_w = eta * v_dc_v * i_dc_max_a

        p_cap_total_w = min(
            p_static_cap_w,
            p_cap_ac_w,
            p_cap_dc_w,
        )

        return {
            "p_static_cap_w": p_static_cap_w,
            "p_cap_ac_w": p_cap_ac_w,
            "p_cap_dc_w": p_cap_dc_w,
            "p_cap_total_w": p_cap_total_w,
        }

    def available_output_power_pu(self, ctx: SimulationContext, q_ac_pu: float | None = None) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base
        caps = self._power_caps_forward_w(ctx, q_ac_pu=q_ac_pu)
        return max(0.0, base_out.p_to_pu(caps["p_cap_total_w"]))

    # ----------------------------
    # Main step
    # ----------------------------

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])   # LVDC
        out_bus = str(self.params["out_bus"]) # LVAC
        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        mode = str(self.params.get("mode", "gfl")).lower()

        v_dc_pu = self._port_voltage_pu(ctx, in_bus)
        v_ac_pu = self._port_voltage_pu(ctx, out_bus)
        v_dc_v = self._port_voltage_v(ctx, in_bus)
        v_ac_v = self._port_voltage_v(ctx, out_bus)

        v_dc_min_pu, v_dc_max_pu, v_ac_min_pu, v_ac_max_pu = self._v_windows_pu()
        dc_window_ok = 1.0 if (v_dc_min_pu <= v_dc_pu <= v_dc_max_pu) else 0.0
        ac_window_ok = 1.0 if (v_ac_min_pu <= v_ac_pu <= v_ac_max_pu) else 0.0

        p_min_pu, p_max_pu = self._p_limits_pu()
        q_min_pu, q_max_pu = self._q_limits_pu()

        # ----------------------------
        # Requested p/q
        # ----------------------------
        if mode in ("standby", "idle", "off"):
            p_req_pu = 0.0
            q_req_pu = 0.0
        else:
            p_req_pu = float(ctx.setpoints_pu.get(self.name, self.params.get("p_ref_pu", 0.0)))
            p_req_pu = _clamp(p_req_pu, p_min_pu, p_max_pu)

            q_req_pu = self._q_ref_pu()
            q_req_pu = _clamp(q_req_pu, q_min_pu, q_max_pu)

        # ----------------------------
        # Ramps
        # ----------------------------
        rho_p = float(self.params.get("ramp_p_pu_per_s", 1.0e12))
        rho_q = float(self.params.get("ramp_q_pu_per_s", 1.0e12))
        dp_allow = max(0.0, rho_p) * dt_s
        dq_allow = max(0.0, rho_q) * dt_s

        p_cmd_pu = self.p_out_prev_pu + _clamp(
            p_req_pu - self.p_out_prev_pu,
            -dp_allow,
            +dp_allow,
        )
        q_cmd_pu = self.q_ac_prev_pu + _clamp(
            q_req_pu - self.q_ac_prev_pu,
            -dq_allow,
            +dq_allow,
        )
        q_cmd_pu = _clamp(q_cmd_pu, q_min_pu, q_max_pu)

        # ----------------------------
        # Current / power caps
        # ----------------------------
        caps = self._power_caps_forward_w(ctx, q_ac_pu=q_cmd_pu)
        p_cap_forward_pu = max(0.0, base_out.p_to_pu(caps["p_cap_total_w"]))
        p_out_pu = _clamp(p_cmd_pu, p_min_pu, min(p_max_pu, p_cap_forward_pu))

        self.p_out_prev_pu = p_out_pu
        self.q_ac_prev_pu = q_cmd_pu

        # ----------------------------
        # Terminal powers and currents
        # ----------------------------
        p_ac_out_w = base_out.p_from_pu(p_out_pu)
        eta = self.eta_at(ctx, p_out_pu) if p_out_pu > 0.0 else 1.0
        p_dc_in_w = p_ac_out_w / max(eta, 1.0e-9) if p_ac_out_w > 0.0 else 0.0
        p_loss_w = max(0.0, p_dc_in_w - p_ac_out_w)

        q_ac_var = base_out.p_from_pu(q_cmd_pu)
        s_ac_va = math.sqrt(max(0.0, p_ac_out_w * p_ac_out_w + q_ac_var * q_ac_var))

        i_ac_a = self._ac_current_a(p_ac_w=p_ac_out_w, q_ac_var=q_ac_var, v_ll_v=v_ac_v)
        i_dc_a = self._dc_current_a(p_dc_w=p_dc_in_w, v_dc_v=v_dc_v)

        injections = [
            BusInjection(bus=in_bus, p_w=-p_dc_in_w),
            BusInjection(bus=out_bus, p_w=+p_ac_out_w),
        ]

        # ----------------------------
        # Functional GFM metrics
        # ----------------------------
        omega0 = float(self.params.get("omega0_rad_per_s", 2.0 * math.pi * 50.0))
        f_ref_hz = float(self.params.get("f_ref_hz", omega0 / (2.0 * math.pi)))
        k_omega = float(self.params.get("k_omega", 0.0))
        k_v = float(self.params.get("k_v", 0.0))
        v_ac0_pu = float(self.params.get("v_ac0_pu", 1.0))
        v_ac_ref_pu_cfg = float(self.params.get("v_ac_ref_pu", v_ac0_pu))

        if mode == "gfm":
            omega_cmd_rad_per_s = omega0 - k_omega * p_out_pu
            v_ac_cmd_pu = _clamp(v_ac0_pu - k_v * q_cmd_pu, v_ac_min_pu, v_ac_max_pu)
        else:
            omega_cmd_rad_per_s = 2.0 * math.pi * f_ref_hz
            v_ac_cmd_pu = _clamp(v_ac_ref_pu_cfg, v_ac_min_pu, v_ac_max_pu)

        f_cmd_hz = omega_cmd_rad_per_s / (2.0 * math.pi)
        v_ac_cmd_v = v_ac_cmd_pu * float(base_out.v_base_v)

        # ----------------------------
        # Flags
        # ----------------------------
        i_tol_a = float(self.params.get("i_limit_hit_tol_a", 0.5))

        ac_current_limit_hit = (
            float(self.params.get("i_ac_max_a", 1.0e12)) < 1.0e11 and
            i_ac_a >= float(self.params.get("i_ac_max_a", 1.0e12)) - i_tol_a
        )
        dc_current_limit_hit = (
            float(self.params.get("i_dc_max_a", 1.0e12)) < 1.0e11 and
            i_dc_a >= float(self.params.get("i_dc_max_a", 1.0e12)) - i_tol_a
        )
        output_clipped = abs(p_out_pu - p_cmd_pu) > 1.0e-9

        metrics = {
            "mode_gfl": 1.0 if mode == "gfl" else 0.0,
            "mode_gfm": 1.0 if mode == "gfm" else 0.0,
            "mode_standby": 1.0 if mode in ("standby", "idle", "off") else 0.0,

            "v_dc_pu": v_dc_pu,
            "v_ac_pu": v_ac_pu,
            "v_dc_v": v_dc_v,
            "v_ac_v": v_ac_v,
            "dc_window_ok": dc_window_ok,
            "ac_window_ok": ac_window_ok,

            "p_req_pu": p_req_pu,
            "p_cmd_pu": p_cmd_pu,
            "p_out_pu": p_out_pu,

            "q_req_pu": q_req_pu,
            "q_ac_pu": q_cmd_pu,
            "q_ac_var": q_ac_var,

            "p_ac_out_w": p_ac_out_w,
            "p_dc_in_pu": base_in.p_to_pu(p_dc_in_w),
            "p_dc_in_w": p_dc_in_w,
            "p_loss_w": p_loss_w,
            "eta": eta,

            "s_ac_va": s_ac_va,
            "i_ac_a": i_ac_a,
            "i_dc_a": i_dc_a,
            "i_ac_max_a": float(self.params.get("i_ac_max_a", 1.0e12)),
            "i_dc_max_a": float(self.params.get("i_dc_max_a", 1.0e12)),

            "current_limit_hit": 1.0 if (ac_current_limit_hit or dc_current_limit_hit) else 0.0,
            "ac_current_limit_hit": 1.0 if ac_current_limit_hit else 0.0,
            "dc_current_limit_hit": 1.0 if dc_current_limit_hit else 0.0,
            "output_clipped": 1.0 if output_clipped else 0.0,

            "ramp_p_limit_hit": 1.0 if abs(p_req_pu - p_cmd_pu) > 1.0e-12 else 0.0,
            "ramp_q_limit_hit": 1.0 if abs(q_req_pu - q_cmd_pu) > 1.0e-12 else 0.0,

            "p_static_cap_w": caps["p_static_cap_w"],
            "p_cap_ac_w": caps["p_cap_ac_w"],
            "p_cap_dc_w": caps["p_cap_dc_w"],
            "p_cap_forward_pu": p_cap_forward_pu,

            "omega_cmd_rad_per_s": omega_cmd_rad_per_s,
            "f_cmd_hz": f_cmd_hz,
            "v_ac_cmd_pu": v_ac_cmd_pu,
            "v_ac_cmd_v": v_ac_cmd_v,

            "k_omega": k_omega,
            "k_v": k_v,
        }

        return StepResult(injections=injections, metrics=metrics)
from __future__ import annotations

import math

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import build_efficiency_model, ConstantEfficiency


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


class DABMvdcLvdcConverter(Unit):
    """
    Averaged MVDC <-> LVDC DAB converter.

    Current simulator alignment:
      - active-power two-port only (no switching ripple / no EMT)
      - positive setpoint = MVDC -> LVDC
      - negative setpoint = LVDC -> MVDC
      - LV-side terminal power is the commanded/output quantity
      - phase-shift delta is kept as an internal control/state variable for metrics
      - losses are applied through eta(p) or a fitted loss model
      - detailed magnetics/switching are out of scope for now.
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
            self._eff = ConstantEfficiency(float(self.params.get("eta", 0.98)))
        else:
            self._eff = ConstantEfficiency(0.98)

        # Power-command state on LV/out bus base
        self.p_out_prev_pu = float(self.params.get("p_init_pu", 0.0))

        # Internal DAB control state
        self.delta_prev_rad = float(self.params.get("delta_init_rad", 0.0))
        self.xi_v_lv = float(self.params.get("xi_v_lv_init", 0.0))

    # ----------------------------
    # Helpers
    # ----------------------------

    def _p_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("p_min_pu", -1.0)),
            float(self.params.get("p_max_pu", +1.0)),
        )

    def _v_windows_pu(self) -> tuple[float, float, float, float]:
        return (
            float(self.params.get("v_mv_min_pu", 0.90)),
            float(self.params.get("v_mv_max_pu", 1.10)),
            float(self.params.get("v_lv_min_pu", 0.90)),
            float(self.params.get("v_lv_max_pu", 1.10)),
        )

    def _delta_max_rad(self) -> float:
        return float(self.params.get("delta_max_rad", 0.45 * math.pi))

    def _k_l(self) -> float:
        """
        DAB power-law gain in p.u.
        Default 4/pi makes p_out_pu ~= 1.0 at v_mv=v_lv=1 and delta=pi/2.
        """
        return float(self.params.get("k_l", 4.0 / math.pi))

    def _port_voltage_pu(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        return max(1.0e-9, float(getattr(bus, "v_pu", 1.0)))

    def _port_voltage_v(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        v_base_v = float(getattr(bus.base, "v_base_v", getattr(bus, "nominal_v", 1.0)))
        return max(1.0e-9, self._port_voltage_pu(ctx, bus_name) * v_base_v)

    def _phi(self, delta_rad: float) -> float:
        """
        Standard square-wave phase-shift shape:
            phi(delta) = delta * (1 - |delta| / pi)
        """
        d = _clamp(delta_rad, -math.pi, math.pi)
        a = abs(d)
        return math.copysign(a * (1.0 - a / math.pi), d)

    def _phi_max(self) -> float:
        return 0.25 * math.pi

    def _phi_inv(self, y: float) -> float:
        """
        Inverse of phi(delta) on the principal branch |delta| <= pi/2.
        """
        y_clip = _clamp(y, -self._phi_max(), +self._phi_max())
        s = abs(y_clip)
        if s <= 1.0e-12:
            return 0.0

        disc = max(0.0, 1.0 - 4.0 * s / math.pi)
        d = 0.5 * math.pi * (1.0 - math.sqrt(disc))
        return math.copysign(d, y_clip)

    def eta_at(self, ctx: SimulationContext, p_out_pu: float) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base
        p_out_w = base_out.p_from_pu(abs(float(p_out_pu)))
        return float(self._eff.eta(abs(float(p_out_pu)), output_power_w=p_out_w))

    def _lv_side_power_from_delta_pu(
        self,
        v_mv_pu: float,
        v_lv_pu: float,
        delta_rad: float,
    ) -> float:
        """
        Approximate LV-side terminal power in p.u. on the out_bus base.
        Positive means MVDC -> LVDC.
        """
        return self._k_l() * v_mv_pu * v_lv_pu * self._phi(delta_rad)

    # ----------------------------
    # Dynamic power ceilings
    # ----------------------------

    def available_output_power_pu(self, ctx: SimulationContext) -> float:
        """
        Positive-output ceiling on the LV side (MVDC -> LVDC), in pu on out_bus base.
        Used by dispatch before assigning downstream power.
        """
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        _, p_max_pu = self._p_limits_pu()
        p_static_cap_w = max(0.0, base_out.p_from_pu(p_max_pu))

        v_mv_v = self._port_voltage_v(ctx, in_bus)
        v_lv_v = self._port_voltage_v(ctx, out_bus)

        i_mv_max_a = float(self.params.get("i_mv_max_a", 1.0e12))
        i_lv_max_a = float(self.params.get("i_lv_max_a", 1.0e12))

        # LV-side output cap from LV current
        p_cap_lv_w = v_lv_v * i_lv_max_a

        # MV-side input cap maps through eta: p_out <= eta * v_mv * i_mv_max
        p_cap_mv_w = p_static_cap_w
        for _ in range(3):
            p_cap_mv_pu = base_out.p_to_pu(p_cap_mv_w)
            eta = self.eta_at(ctx, p_cap_mv_pu)
            p_cap_mv_w = eta * v_mv_v * i_mv_max_a

        # Phase-shift ceiling
        v_mv_pu = self._port_voltage_pu(ctx, in_bus)
        v_lv_pu = self._port_voltage_pu(ctx, out_bus)
        p_cap_delta_pu = abs(
            self._lv_side_power_from_delta_pu(
                v_mv_pu=v_mv_pu,
                v_lv_pu=v_lv_pu,
                delta_rad=self._delta_max_rad(),
            )
        )
        p_cap_delta_w = base_out.p_from_pu(p_cap_delta_pu)

        p_cap_w = min(
            p_static_cap_w,
            p_cap_lv_w,
            p_cap_mv_w,
            p_cap_delta_w,
        )
        return max(0.0, base_out.p_to_pu(p_cap_w))

    def available_reverse_output_abs_pu(self, ctx: SimulationContext) -> float:
        """
        Negative-output magnitude ceiling on the LV side (LVDC -> MVDC),
        expressed as a positive magnitude in pu on out_bus base.
        """
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        p_min_pu, _ = self._p_limits_pu()
        p_static_cap_w = max(0.0, base_out.p_from_pu(abs(p_min_pu)))

        v_mv_v = self._port_voltage_v(ctx, in_bus)
        v_lv_v = self._port_voltage_v(ctx, out_bus)

        i_mv_max_a = float(self.params.get("i_mv_max_a", 1.0e12))
        i_lv_max_a = float(self.params.get("i_lv_max_a", 1.0e12))

        # Reverse mode: LV absorbs input power directly
        p_cap_lv_w = v_lv_v * i_lv_max_a

        # MV receives eta * p_lv_abs; so LV-abs cap from MV current is p_lv_abs <= v_mv*i_mv/eta
        p_cap_mv_w = p_static_cap_w
        for _ in range(3):
            p_cap_mv_pu = base_out.p_to_pu(p_cap_mv_w)
            eta = self.eta_at(ctx, p_cap_mv_pu)
            p_cap_mv_w = (v_mv_v * i_mv_max_a) / max(eta, 1.0e-9)

        # Phase-shift ceiling
        v_mv_pu = self._port_voltage_pu(ctx, in_bus)
        v_lv_pu = self._port_voltage_pu(ctx, out_bus)
        p_cap_delta_pu = abs(
            self._lv_side_power_from_delta_pu(
                v_mv_pu=v_mv_pu,
                v_lv_pu=v_lv_pu,
                delta_rad=self._delta_max_rad(),
            )
        )
        p_cap_delta_w = base_out.p_from_pu(p_cap_delta_pu)

        p_cap_w = min(
            p_static_cap_w,
            p_cap_lv_w,
            p_cap_mv_w,
            p_cap_delta_w,
        )
        return max(0.0, base_out.p_to_pu(p_cap_w))

    # ----------------------------
    # Main step
    # ----------------------------

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])   # MVDC
        out_bus = str(self.params["out_bus"]) # LVDC
        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        mode = str(self.params.get("mode", "power_control")).lower()

        v_mv_pu = self._port_voltage_pu(ctx, in_bus)
        v_lv_pu = self._port_voltage_pu(ctx, out_bus)
        v_mv_v = self._port_voltage_v(ctx, in_bus)
        v_lv_v = self._port_voltage_v(ctx, out_bus)

        v_mv_min_pu, v_mv_max_pu, v_lv_min_pu, v_lv_max_pu = self._v_windows_pu()
        mv_window_ok = 1.0 if (v_mv_min_pu <= v_mv_pu <= v_mv_max_pu) else 0.0
        lv_window_ok = 1.0 if (v_lv_min_pu <= v_lv_pu <= v_lv_max_pu) else 0.0

        p_min_pu, p_max_pu = self._p_limits_pu()

        # ---------------------------------
        # Outer control / requested power
        # ---------------------------------
        if mode in ("standby", "idle", "off"):
            p_req_pu = 0.0
            e_v_lv = 0.0

        elif mode in ("lv_voltage_control", "voltage_control", "lv_bus_voltage_control"):
            v_lv_ref_pu = float(self.params.get("v_lv_ref_pu", 1.0))
            kp_v_lv = float(self.params.get("kp_v_lv", 0.0))
            ki_v_lv = float(self.params.get("ki_v_lv", 0.0))
            p_ff_lv_pu = float(self.params.get("p_ff_lv_pu", 0.0))

            e_v_lv = v_lv_ref_pu - v_lv_pu
            self.xi_v_lv = float(self.xi_v_lv + dt_s * e_v_lv)
            xi_min = float(self.params.get("xi_v_lv_min", -1.0e9))
            xi_max = float(self.params.get("xi_v_lv_max", +1.0e9))
            self.xi_v_lv = _clamp(self.xi_v_lv, xi_min, xi_max)

            p_req_pu = kp_v_lv * e_v_lv + ki_v_lv * self.xi_v_lv + p_ff_lv_pu
            p_req_pu = _clamp(p_req_pu, p_min_pu, p_max_pu)

        else:
            e_v_lv = 0.0
            p_req_pu = float(ctx.setpoints_pu.get(self.name, self.params.get("p_ref_pu", 0.0)))
            p_req_pu = _clamp(p_req_pu, p_min_pu, p_max_pu)

        # Power ramp
        rho_p = float(self.params.get("ramp_p_pu_per_s", 1.0e12))
        dp_allow = max(0.0, rho_p) * dt_s
        p_cmd_pu = self.p_out_prev_pu + _clamp(
            p_req_pu - self.p_out_prev_pu,
            -dp_allow,
            +dp_allow,
        )

        # ---------------------------------
        # Power -> delta mapping
        # ---------------------------------
        denom = max(self._k_l() * v_mv_pu * v_lv_pu, 1.0e-9)
        delta_ref_rad = self._phi_inv(p_cmd_pu / denom)
        delta_max_rad = self._delta_max_rad()
        delta_ref_rad = _clamp(delta_ref_rad, -delta_max_rad, +delta_max_rad)

        # Delta ramp
        rho_delta = float(self.params.get("ramp_delta_rad_per_s", 1.0e12))
        ddelta_allow = max(0.0, rho_delta) * dt_s
        delta_cmd_rad = self.delta_prev_rad + _clamp(
            delta_ref_rad - self.delta_prev_rad,
            -ddelta_allow,
            +ddelta_allow,
        )

        # Raw LV-side power from delta
        p_raw_out_pu = self._lv_side_power_from_delta_pu(
            v_mv_pu=v_mv_pu,
            v_lv_pu=v_lv_pu,
            delta_rad=delta_cmd_rad,
        )

        # ---------------------------------
        # Apply static + current + delta ceilings
        # ---------------------------------
        p_out_pu = p_raw_out_pu

        if p_out_pu >= 0.0:
            p_cap_pos_pu = min(p_max_pu, self.available_output_power_pu(ctx))
            p_out_pu = min(p_out_pu, p_cap_pos_pu)
        else:
            p_cap_neg_abs_pu = min(abs(p_min_pu), self.available_reverse_output_abs_pu(ctx))
            p_out_pu = -min(abs(p_out_pu), p_cap_neg_abs_pu)

        # Recompute actual delta from clipped output so the state stays consistent
        delta_eff_rad = self._phi_inv(p_out_pu / denom)
        delta_eff_rad = _clamp(delta_eff_rad, -delta_max_rad, +delta_max_rad)

        self.delta_prev_rad = delta_eff_rad
        self.p_out_prev_pu = p_out_pu

        # ---------------------------------
        # Terminal powers, currents, losses
        # ---------------------------------
        eta = self.eta_at(ctx, abs(p_out_pu)) if abs(p_out_pu) > 0.0 else 1.0

        if p_out_pu >= 0.0:
            # Forward: MVDC -> LVDC
            p_lv_w = base_out.p_from_pu(p_out_pu)
            p_mv_w = p_lv_w / max(eta, 1.0e-9)
            p_loss_w = max(0.0, p_mv_w - p_lv_w)

            # Bus injections: positive into bus
            inj_mv_w = -p_mv_w
            inj_lv_w = +p_lv_w

            i_mv_a = p_mv_w / max(v_mv_v, 1.0e-9)
            i_lv_a = p_lv_w / max(v_lv_v, 1.0e-9)

            flow_mv_to_lv = 1.0
            flow_lv_to_mv = 0.0

        else:
            # Reverse: LVDC -> MVDC
            p_lv_abs_w = base_out.p_from_pu(abs(p_out_pu))
            p_mv_out_w = eta * p_lv_abs_w
            p_loss_w = max(0.0, p_lv_abs_w - p_mv_out_w)

            inj_mv_w = +p_mv_out_w
            inj_lv_w = -p_lv_abs_w

            i_mv_a = p_mv_out_w / max(v_mv_v, 1.0e-9)
            i_lv_a = p_lv_abs_w / max(v_lv_v, 1.0e-9)

            flow_mv_to_lv = 0.0
            flow_lv_to_mv = 1.0

        injections = [
            BusInjection(bus=in_bus, p_w=inj_mv_w),
            BusInjection(bus=out_bus, p_w=inj_lv_w),
        ]

        i_mv_max_a = float(self.params.get("i_mv_max_a", 1.0e12))
        i_lv_max_a = float(self.params.get("i_lv_max_a", 1.0e12))

        current_limit_hit = 1.0 if (
            i_mv_a >= i_mv_max_a - 1.0e-9 or
            i_lv_a >= i_lv_max_a - 1.0e-9 or
            abs(p_out_pu - p_raw_out_pu) > 1.0e-9
        ) else 0.0

        metrics = {
            "mode_power_control": 1.0 if mode == "power_control" else 0.0,
            "mode_lv_voltage_control": 1.0 if mode in ("lv_voltage_control", "voltage_control", "lv_bus_voltage_control") else 0.0,
            "mode_standby": 1.0 if mode in ("standby", "idle", "off") else 0.0,

            "v_mv_pu": v_mv_pu,
            "v_lv_pu": v_lv_pu,
            "v_mv_v": v_mv_v,
            "v_lv_v": v_lv_v,
            "mv_window_ok": mv_window_ok,
            "lv_window_ok": lv_window_ok,

            "p_req_pu": p_req_pu,
            "p_cmd_pu": p_cmd_pu,
            "p_out_pu": p_out_pu,
            "p_lv_w": inj_lv_w,
            "p_mv_w": inj_mv_w,

            "p_loss_w": p_loss_w,
            "eta": eta,

            "delta_ref_rad": delta_ref_rad,
            "delta_rad": delta_eff_rad,
            "delta_max_rad": delta_max_rad,

            "i_mv_a": i_mv_a,
            "i_lv_a": i_lv_a,
            "i_mv_max_a": i_mv_max_a,
            "i_lv_max_a": i_lv_max_a,

            "current_limit_hit": current_limit_hit,
            "ramp_p_limit_hit": 1.0 if abs(p_req_pu - p_cmd_pu) > 1.0e-12 else 0.0,
            "ramp_delta_limit_hit": 1.0 if abs(delta_ref_rad - delta_cmd_rad) > 1.0e-12 else 0.0,
            "delta_limit_hit": 1.0 if abs(delta_ref_rad) >= delta_max_rad - 1.0e-12 else 0.0,

            "p_cap_forward_pu": self.available_output_power_pu(ctx),
            "p_cap_reverse_abs_pu": self.available_reverse_output_abs_pu(ctx),

            "flow_mv_to_lv": flow_mv_to_lv,
            "flow_lv_to_mv": flow_lv_to_mv,

            "e_v_lv": e_v_lv,
            "xi_v_lv": self.xi_v_lv,
            "k_l": self._k_l(),
        }

        return StepResult(injections=injections, metrics=metrics)
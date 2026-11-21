from __future__ import annotations

import math

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.efficiency import ConstantEfficiency, build_efficiency_model
from mcpowersimpy.core.units import BusInjection, StepResult, Unit


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


class AFEMvacMvdcConverter(Unit):
    """
    Averaged MVAC -> MVDC active front-end (AFE) converter.

    Current simulator alignment:
      - uses the existing load-driven dispatch and active-power bus balance
      - MVAC side is represented as a power port (active power on the bus) with
        bookkeeping for reactive power and AC current
      - GFL/GFM are represented at a functional level through 'mode' and voltage
        target ownership metrics, not through a full dq-network solution yet

    Sign convention:
      - positive setpoint = rectifier mode, power flows MVAC -> MVDC
      - output setpoint is on the MVDC (out_bus) base in pu

    Key params:
      p_max_pu, p_min_pu
      q_ref_pu, q_min_pu, q_max_pu          # q on MVAC/in_bus base
      ramp_p_pu_per_s, ramp_q_pu_per_s
      i_ac_max_a
      ac_voltage_ll_v_nom                    # defaults to in_bus nominal_v
      vdc_ref_pu, vdc_min_pu, vdc_max_pu
      efficiency: constant | pwl_1d | pwl_csv_1d | power_csv_si | quadratic_loss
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

        self.p_out_prev_pu = float(self.params.get("p_init_pu", 0.0))
        self.q_in_prev_pu = float(self.params.get("q_init_pu", self.params.get("q_ref_pu", 0.0)))

    def _ac_voltage_ll_v(self, ctx: SimulationContext) -> float:
        in_bus = str(self.params["in_bus"])
        return float(self.params.get("ac_voltage_ll_v_nom", ctx.buses[in_bus].nominal_v))

    def _q_ref_pu(self) -> float:
        return float(self.params.get("q_ref_pu", 0.0))

    def _p_static_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("p_min_pu", 0.0)),
            float(self.params.get("p_max_pu", 1.0)),
        )

    def _q_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("q_min_pu", -1.0e9)),
            float(self.params.get("q_max_pu", +1.0e9)),
        )

    def eta_at(self, ctx: SimulationContext, p_out_pu: float) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base
        p_out_w = base_out.p_from_pu(abs(float(p_out_pu)))
        return float(self._eff.eta(abs(float(p_out_pu)), output_power_w=p_out_w))

    def _ac_current_a(self, p_in_w: float, q_in_var: float, v_ll_v: float) -> float:
        s_in_va = math.sqrt(max(0.0, p_in_w * p_in_w + q_in_var * q_in_var))
        return s_in_va / max(math.sqrt(3.0) * v_ll_v, 1e-9)

    def available_output_power_pu(self, ctx: SimulationContext, q_in_pu: float | None = None) -> float:
        """
        Dynamic AFE output ceiling on the MVDC side in pu, accounting for AC current limit.
        Used by dispatch before assigning converter output.
        """
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        _, p_max_pu = self._p_static_limits_pu()
        p_static_max_w = max(0.0, base_out.p_from_pu(p_max_pu))

        i_ac_max_a = float(self.params.get("i_ac_max_a", 1.0e12))
        v_ll_v = self._ac_voltage_ll_v(ctx)
        if i_ac_max_a <= 0.0 or v_ll_v <= 0.0:
            return 0.0

        q_use_pu = self._q_ref_pu() if q_in_pu is None else float(q_in_pu)
        q_in_var = base_in.p_from_pu(abs(q_use_pu))

        s_in_max_va = math.sqrt(3.0) * v_ll_v * i_ac_max_a
        p_in_cap_w = math.sqrt(max(0.0, s_in_max_va * s_in_max_va - q_in_var * q_in_var))

        # Fixed-point map because eta depends on output power.
        p_out_cap_w = min(p_static_max_w, p_in_cap_w)
        for _ in range(3):
            p_out_cap_pu = base_out.p_to_pu(p_out_cap_w)
            eta = self.eta_at(ctx, p_out_cap_pu)
            p_out_cap_w = min(p_static_max_w, eta * p_in_cap_w)

        return max(0.0, base_out.p_to_pu(p_out_cap_w))

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        mode = str(self.params.get("mode", "gfl")).lower()
        vdc_ref_pu = float(self.params.get("vdc_ref_pu", 1.0))
        vdc_min_pu = float(self.params.get("vdc_min_pu", 0.95))
        vdc_max_pu = float(self.params.get("vdc_max_pu", 1.05))

        p_min_pu, p_max_pu = self._p_static_limits_pu()
        q_min_pu, q_max_pu = self._q_limits_pu()

        p_req_pu = float(ctx.setpoints_pu.get(self.name, self.params.get("p_ref_pu", 0.0)))
        p_req_pu = _clamp(p_req_pu, p_min_pu, p_max_pu)

        q_req_pu = self._q_ref_pu()
        q_req_pu = _clamp(q_req_pu, q_min_pu, q_max_pu)

        # Ramp active and reactive commands.
        rho_p = float(self.params.get("ramp_p_pu_per_s", 1.0e12))
        rho_q = float(self.params.get("ramp_q_pu_per_s", 1.0e12))
        dp_allow = max(0.0, rho_p) * dt_s
        dq_allow = max(0.0, rho_q) * dt_s

        p_cmd_pu = self.p_out_prev_pu + _clamp(p_req_pu - self.p_out_prev_pu, -dp_allow, +dp_allow)
        q_cmd_pu = self.q_in_prev_pu + _clamp(q_req_pu - self.q_in_prev_pu, -dq_allow, +dq_allow)
        q_cmd_pu = _clamp(q_cmd_pu, q_min_pu, q_max_pu)

        p_cap_current_pu = self.available_output_power_pu(ctx, q_in_pu=q_cmd_pu)
        p_out_pu = _clamp(p_cmd_pu, p_min_pu, min(p_max_pu, p_cap_current_pu))

        self.p_out_prev_pu = p_out_pu
        self.q_in_prev_pu = q_cmd_pu

        p_out_w = base_out.p_from_pu(p_out_pu)
        eta = self.eta_at(ctx, p_out_pu) if p_out_pu > 0.0 else 1.0
        p_in_w = p_out_w / max(eta, 1e-9) if p_out_w > 0.0 else 0.0
        p_loss_w = max(0.0, p_in_w - p_out_w)

        q_in_var = base_in.p_from_pu(q_cmd_pu)
        v_ll_v = self._ac_voltage_ll_v(ctx)
        i_ac_a = self._ac_current_a(p_in_w=p_in_w, q_in_var=q_in_var, v_ll_v=v_ll_v)
        s_in_va = math.sqrt(max(0.0, p_in_w * p_in_w + q_in_var * q_in_var))

        injections = [
            BusInjection(bus=in_bus, p_w=-p_in_w),
            BusInjection(bus=out_bus, p_w=+p_out_w),
        ]
        
        i_ac_max_a = float(self.params.get("i_ac_max_a", 1.0e12))
        current_limit_active = (i_ac_max_a < 1.0e11 and p_cap_current_pu < p_max_pu - 1e-12 and p_out_pu >= p_cap_current_pu - 1e-9)

        metrics = {
            "p_cmd_pu": p_cmd_pu,
            "p_out_pu": p_out_pu,
            "p_out_w": p_out_w,
            "p_in_pu": base_in.p_to_pu(p_in_w),
            "p_in_w": p_in_w,
            "p_loss_w": p_loss_w,
            "eta": eta,
            "q_in_pu": q_cmd_pu,
            "q_in_var": q_in_var,
            "s_in_va": s_in_va,
            "i_ac_a": i_ac_a,
            "i_ac_max_a": i_ac_max_a,
            "current_limit_hit": 1.0 if current_limit_active else 0.0,
            "ramp_limit_hit": 1.0 if abs(p_req_pu - p_cmd_pu) > 1e-12 else 0.0,
            "q_limit_hit": 1.0 if abs(q_req_pu - q_cmd_pu) > 1e-12 else 0.0,
            "p_cap_current_pu": p_cap_current_pu,
            "p_cap_current_w": base_out.p_from_pu(p_cap_current_pu),
            "mode_gfm": 1.0 if mode == "gfm" else 0.0,
            "mode_gfl": 1.0 if mode == "gfl" else 0.0,
            "vdc_ref_pu": vdc_ref_pu,
            "vdc_window_ok": 1.0 if (vdc_min_pu <= ctx.buses[out_bus].v_pu <= vdc_max_pu) else 0.0,
            "ac_voltage_ll_v": v_ll_v,
        }
        return StepResult(injections=injections, metrics=metrics)
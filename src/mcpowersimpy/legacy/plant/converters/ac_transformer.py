from __future__ import annotations

import math

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import BusInjection, StepResult, Unit


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


class AcTransformer(Unit):
    """
    Averaged AC/AC transformer model.

    Current simulator alignment:
      - active power flows on buses
      - reactive power is bookkeeping for apparent power, current, and voltage-drop estimates
      - transformer is represented as a forward power-transfer unit from in_bus -> out_bus
      - voltage ratio, tap, vector group phase shift, leakage drop, core loss, and copper loss
        are logged as metrics
      - no detailed phasor network solution or fault-transient model is included

    Sign convention:
      - positive p_out means power is delivered to out_bus
      - input bus absorbs p_in = p_out + losses
    """

    def initialize(self, ctx: SimulationContext) -> None:
        self.p_out_prev_pu = float(self.params.get("p_init_pu", 0.0))
        self.q_out_prev_pu = float(self.params.get("q_init_pu", self.params.get("q_ref_pu", 0.0)))

    # ----------------------------
    # Helpers
    # ----------------------------

    def _p_limits_pu(self) -> tuple[float, float]:
        return (
            max(0.0, float(self.params.get("p_min_pu", 0.0))),
            float(self.params.get("p_max_pu", 1.0)),
        )

    def _q_limits_pu(self) -> tuple[float, float]:
        return (
            float(self.params.get("q_min_pu", -1.0e9)),
            float(self.params.get("q_max_pu", +1.0e9)),
        )

    def _port_voltage_pu(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        return max(1.0e-9, float(getattr(bus, "v_pu", 1.0)))

    def _port_voltage_v(self, ctx: SimulationContext, bus_name: str) -> float:
        bus = ctx.buses[bus_name]
        v_base_v = float(getattr(bus.base, "v_base_v", getattr(bus, "nominal_v", 1.0)))
        return max(1.0e-9, self._port_voltage_pu(ctx, bus_name) * v_base_v)

    def _s_rating_va(self, ctx: SimulationContext) -> float:
        out_bus = str(self.params["out_bus"])
        return float(self.params.get("s_rating_va", ctx.buses[out_bus].base.s_base_va))

    def _q_ref_pu(self) -> float:
        return float(self.params.get("q_ref_pu", 0.0))

    def _temperature_factor(self) -> float:
        """
        Copper resistance temperature correction relative to 75 C.
        k_cu(T) = R(T)/R(75C)
        R(T) = R20 * (1 + alpha_cu * (T - 20C))
        """
        alpha_cu = float(self.params.get("alpha_cu_per_c", 0.00393))
        winding_temp_c = float(self.params.get("winding_temp_c", 75.0))

        numerator = 1.0 + alpha_cu * (winding_temp_c - 20.0)
        denominator = 1.0 + alpha_cu * (75.0 - 20.0)
        return max(0.0, numerator / max(denominator, 1.0e-12))

    def _core_loss_w(self, ctx: SimulationContext) -> float:
        """
        Core loss is voltage-squared dependent.

        The reference is the input-side bus voltage because this model treats
        the magnetizing/core branch on the energized input side.
        """
        in_bus = str(self.params["in_bus"])
        v_in_pu = self._port_voltage_pu(ctx, in_bus)

        if "core_loss_w" in self.params:
            p_core_nom_w = float(self.params.get("core_loss_w", 0.0))
        elif "g_core_pu" in self.params:
            p_core_nom_w = float(self.params.get("g_core_pu", 0.0)) * self._s_rating_va(ctx)
        else:
            p_core_nom_w = 0.0

        include_idle = bool(self.params.get("include_core_loss_when_idle", True))
        if not include_idle and abs(self.p_out_prev_pu) <= 1.0e-12:
            return 0.0

        return max(0.0, p_core_nom_w * v_in_pu * v_in_pu)

    def _copper_loss_w(self, ctx: SimulationContext, p_out_w: float, q_out_var: float) -> float:
        """
        Copper loss using per-unit series resistance.

        p_cu = k_cu(T) * r_pu * |i|^2 * S_rating

        For a transformer with common VA base, i_pu is approximated from
        output apparent power divided by transformer rating.
        """
        s_rating_va = self._s_rating_va(ctx)
        r_pu = float(self.params.get("r_pu", self.params.get("r_series_pu", 0.0)))
        k_cu = self._temperature_factor()

        s_out_va = math.sqrt(max(0.0, p_out_w * p_out_w + q_out_var * q_out_var))
        i_pu = s_out_va / max(s_rating_va, 1.0e-9)

        return max(0.0, k_cu * r_pu * i_pu * i_pu * s_rating_va)

    def _losses_w(self, ctx: SimulationContext, p_out_w: float, q_out_var: float) -> tuple[float, float, float]:
        p_core_w = self._core_loss_w(ctx)
        p_cu_w = self._copper_loss_w(ctx, p_out_w=p_out_w, q_out_var=q_out_var)
        p_loss_w = p_core_w + p_cu_w
        return p_core_w, p_cu_w, p_loss_w

    def eta_at(self, ctx: SimulationContext, p_out_pu: float) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        p_abs_pu = abs(float(p_out_pu))
        p_out_w = base_out.p_from_pu(p_abs_pu)

        q_use_pu = self._q_ref_pu()
        q_out_var = base_out.p_from_pu(abs(q_use_pu))

        _, _, p_loss_w = self._losses_w(ctx, p_out_w=p_out_w, q_out_var=q_out_var)

        if p_out_w <= 1.0e-12:
            return 1.0

        return _clamp(p_out_w / max(p_out_w + p_loss_w, 1.0e-9), 1.0e-6, 1.0)

    def _current_a(self, p_w: float, q_var: float, v_ll_v: float) -> float:
        s_va = math.sqrt(max(0.0, p_w * p_w + q_var * q_var))
        return s_va / max(math.sqrt(3.0) * v_ll_v, 1.0e-9)

    def _tap_ratio(self, ctx: SimulationContext) -> tuple[float, float, float]:
        """
        Returns:
          nominal_ratio, actual_ratio, phase_shift_rad

        actual_ratio = V_out_base/V_in_base * (1 + tap_step_pu * tap_index)
        """
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])

        v_in_base_v = float(ctx.buses[in_bus].base.v_base_v)
        v_out_base_v = float(ctx.buses[out_bus].base.v_base_v)

        tap_index = float(self.params.get("tap_index", 0.0))
        tap_step_pu = float(self.params.get("tap_step_pu", 0.0))
        phase_shift_deg = float(self.params.get("phase_shift_deg", 0.0))

        nominal_ratio = v_out_base_v / max(v_in_base_v, 1.0e-9)
        actual_ratio = nominal_ratio * (1.0 + tap_step_pu * tap_index)
        phase_shift_rad = math.radians(phase_shift_deg)

        return nominal_ratio, actual_ratio, phase_shift_rad

    def _power_caps_forward_w(self, ctx: SimulationContext, q_out_pu: float | None = None) -> dict[str, float]:
        """
        Forward output caps in W on the out_bus side.
        """
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        _, p_max_pu = self._p_limits_pu()
        p_static_cap_w = max(0.0, base_out.p_from_pu(p_max_pu))

        q_use_pu = self._q_ref_pu() if q_out_pu is None else float(q_out_pu)
        q_out_var = base_out.p_from_pu(abs(q_use_pu))

        v_in_v = self._port_voltage_v(ctx, in_bus)
        v_out_v = self._port_voltage_v(ctx, out_bus)

        i_in_max_a = float(self.params.get("i_in_max_a", 1.0e12))
        i_out_max_a = float(self.params.get("i_out_max_a", 1.0e12))

        # Output-side current cap.
        s_out_max_va = math.sqrt(3.0) * v_out_v * i_out_max_a
        p_cap_out_current_w = math.sqrt(max(0.0, s_out_max_va * s_out_max_va - q_out_var * q_out_var))

        # Input-side current cap. Approximate, with iterative loss inclusion.
        s_in_max_va = math.sqrt(3.0) * v_in_v * i_in_max_a
        p_cap_in_current_w = p_static_cap_w

        for _ in range(4):
            p_core_w, p_cu_w, p_loss_w = self._losses_w(
                ctx,
                p_out_w=p_cap_in_current_w,
                q_out_var=q_out_var,
            )
            p_in_w = p_cap_in_current_w + p_loss_w

            if p_in_w <= s_in_max_va:
                break

            # Scale output power estimate down so input apparent power is inside the cap.
            scale = s_in_max_va / max(p_in_w, 1.0e-9)
            p_cap_in_current_w = max(0.0, p_cap_in_current_w * scale)

        p_cap_total_w = min(
            p_static_cap_w,
            p_cap_out_current_w,
            p_cap_in_current_w,
        )

        return {
            "p_static_cap_w": p_static_cap_w,
            "p_cap_out_current_w": p_cap_out_current_w,
            "p_cap_in_current_w": p_cap_in_current_w,
            "p_cap_total_w": p_cap_total_w,
        }

    def available_output_power_pu(self, ctx: SimulationContext, q_out_pu: float | None = None) -> float:
        out_bus = str(self.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        caps = self._power_caps_forward_w(ctx, q_out_pu=q_out_pu)
        return max(0.0, base_out.p_to_pu(caps["p_cap_total_w"]))

    # ----------------------------
    # Main step
    # ----------------------------

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        in_bus = str(self.params["in_bus"])
        out_bus = str(self.params["out_bus"])
        base_in = ctx.buses[in_bus].base
        base_out = ctx.buses[out_bus].base

        p_min_pu, p_max_pu = self._p_limits_pu()
        q_min_pu, q_max_pu = self._q_limits_pu()

        mode = str(self.params.get("mode", "run")).lower()

        if mode in ("standby", "idle", "off"):
            p_req_pu = 0.0
            q_req_pu = 0.0
        else:
            p_req_pu = float(ctx.setpoints_pu.get(self.name, self.params.get("p_ref_pu", 0.0)))
            p_req_pu = _clamp(p_req_pu, p_min_pu, p_max_pu)

            q_req_pu = self._q_ref_pu()
            q_req_pu = _clamp(q_req_pu, q_min_pu, q_max_pu)

        # Ramps.
        rho_p = float(self.params.get("ramp_p_pu_per_s", 1.0e12))
        rho_q = float(self.params.get("ramp_q_pu_per_s", 1.0e12))
        dp_allow = max(0.0, rho_p) * dt_s
        dq_allow = max(0.0, rho_q) * dt_s

        p_cmd_pu = self.p_out_prev_pu + _clamp(
            p_req_pu - self.p_out_prev_pu,
            -dp_allow,
            +dp_allow,
        )
        q_cmd_pu = self.q_out_prev_pu + _clamp(
            q_req_pu - self.q_out_prev_pu,
            -dq_allow,
            +dq_allow,
        )
        q_cmd_pu = _clamp(q_cmd_pu, q_min_pu, q_max_pu)

        caps = self._power_caps_forward_w(ctx, q_out_pu=q_cmd_pu)
        p_cap_forward_pu = max(0.0, base_out.p_to_pu(caps["p_cap_total_w"]))

        p_out_pu = _clamp(p_cmd_pu, p_min_pu, min(p_max_pu, p_cap_forward_pu))

        self.p_out_prev_pu = p_out_pu
        self.q_out_prev_pu = q_cmd_pu

        # Terminal powers.
        p_out_w = base_out.p_from_pu(p_out_pu)
        q_out_var = base_out.p_from_pu(q_cmd_pu)

        p_core_w, p_cu_w, p_loss_w = self._losses_w(ctx, p_out_w=p_out_w, q_out_var=q_out_var)
        p_in_w = p_out_w + p_loss_w

        eta = p_out_w / max(p_in_w, 1.0e-9) if p_out_w > 1.0e-12 else 1.0

        # Voltages, currents, and approximate drop metrics.
        v_in_v = self._port_voltage_v(ctx, in_bus)
        v_out_v = self._port_voltage_v(ctx, out_bus)
        v_in_pu = self._port_voltage_pu(ctx, in_bus)
        v_out_pu = self._port_voltage_pu(ctx, out_bus)

        i_out_a = self._current_a(p_w=p_out_w, q_var=q_out_var, v_ll_v=v_out_v)
        i_in_a = self._current_a(p_w=p_in_w, q_var=q_out_var, v_ll_v=v_in_v)

        s_out_va = math.sqrt(max(0.0, p_out_w * p_out_w + q_out_var * q_out_var))
        pf_out = p_out_w / max(s_out_va, 1.0e-9) if s_out_va > 1.0e-12 else 1.0

        nominal_ratio, actual_ratio, phase_shift_rad = self._tap_ratio(ctx)
        phase_shift_deg = math.degrees(phase_shift_rad)

        v_ideal_out_v = actual_ratio * v_in_v
        v_ideal_out_pu = v_ideal_out_v / max(float(base_out.v_base_v), 1.0e-9)

        # Approximate leakage voltage drop in p.u.
        # Δv ≈ r*p + x*q on transformer rating base.
        s_rating_va = self._s_rating_va(ctx)
        p_tr_pu = p_out_w / max(s_rating_va, 1.0e-9)
        q_tr_pu = q_out_var / max(s_rating_va, 1.0e-9)

        r_pu = float(self.params.get("r_pu", self.params.get("r_series_pu", 0.0)))
        x_pu = float(self.params.get("x_pu", self.params.get("x_series_pu", 0.0)))

        v_drop_est_pu = r_pu * p_tr_pu + x_pu * q_tr_pu
        v_out_est_pu = max(0.0, v_ideal_out_pu - v_drop_est_pu)
        v_out_est_v = v_out_est_pu * float(base_out.v_base_v)

        injections = [
            BusInjection(bus=in_bus, p_w=-p_in_w),
            BusInjection(bus=out_bus, p_w=+p_out_w),
        ]

        i_tol_a = float(self.params.get("i_limit_hit_tol_a", 0.5))

        i_in_max_a = float(self.params.get("i_in_max_a", 1.0e12))
        i_out_max_a = float(self.params.get("i_out_max_a", 1.0e12))

        in_current_limit_hit = (
            i_in_max_a < 1.0e11 and
            i_in_a >= i_in_max_a - i_tol_a
        )
        out_current_limit_hit = (
            i_out_max_a < 1.0e11 and
            i_out_a >= i_out_max_a - i_tol_a
        )
        output_clipped = abs(p_out_pu - p_cmd_pu) > 1.0e-9

        metrics = {
            "mode_run": 1.0 if mode not in ("standby", "idle", "off") else 0.0,
            "mode_standby": 1.0 if mode in ("standby", "idle", "off") else 0.0,

            "p_req_pu": p_req_pu,
            "p_cmd_pu": p_cmd_pu,
            "p_out_pu": p_out_pu,
            "p_out_w": p_out_w,
            "p_in_pu": base_in.p_to_pu(p_in_w),
            "p_in_w": p_in_w,

            "q_req_pu": q_req_pu,
            "q_out_pu": q_cmd_pu,
            "q_out_var": q_out_var,

            "p_loss_w": p_loss_w,
            "p_core_w": p_core_w,
            "p_cu_w": p_cu_w,
            "eta": eta,

            "s_out_va": s_out_va,
            "pf_out": pf_out,

            "v_in_pu": v_in_pu,
            "v_out_pu": v_out_pu,
            "v_in_v": v_in_v,
            "v_out_v": v_out_v,

            "nominal_ratio": nominal_ratio,
            "actual_ratio": actual_ratio,
            "tap_index": float(self.params.get("tap_index", 0.0)),
            "tap_step_pu": float(self.params.get("tap_step_pu", 0.0)),
            "phase_shift_deg": phase_shift_deg,

            "v_ideal_out_pu": v_ideal_out_pu,
            "v_ideal_out_v": v_ideal_out_v,
            "v_drop_est_pu": v_drop_est_pu,
            "v_out_est_pu": v_out_est_pu,
            "v_out_est_v": v_out_est_v,

            "r_pu": r_pu,
            "x_pu": x_pu,
            "temperature_factor_cu": self._temperature_factor(),

            "i_in_a": i_in_a,
            "i_out_a": i_out_a,
            "i_in_max_a": i_in_max_a,
            "i_out_max_a": i_out_max_a,

            "current_limit_hit": 1.0 if (in_current_limit_hit or out_current_limit_hit) else 0.0,
            "in_current_limit_hit": 1.0 if in_current_limit_hit else 0.0,
            "out_current_limit_hit": 1.0 if out_current_limit_hit else 0.0,
            "output_clipped": 1.0 if output_clipped else 0.0,

            "ramp_p_limit_hit": 1.0 if abs(p_req_pu - p_cmd_pu) > 1.0e-12 else 0.0,
            "ramp_q_limit_hit": 1.0 if abs(q_req_pu - q_cmd_pu) > 1.0e-12 else 0.0,

            "p_static_cap_w": caps["p_static_cap_w"],
            "p_cap_out_current_w": caps["p_cap_out_current_w"],
            "p_cap_in_current_w": caps["p_cap_in_current_w"],
            "p_cap_forward_pu": p_cap_forward_pu,

            "s_rating_va": s_rating_va,
        }

        return StepResult(injections=injections, metrics=metrics)
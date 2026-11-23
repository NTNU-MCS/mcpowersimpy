"""AC generator set (v1 contract; averaged power port, L1). Not specified in D4.2; used by the
SST vessel cases (DeWaTra type).

Port ``ac`` (AC). Delivered power D = -P_ac, reactive Q_out = -Q_ac. Equations unchanged from
v0.1 (``docs/modules/ac_generator_set.md``), on the rating S_r (default S_base of the bus):

    P_stator = r_s (D^2 + Q_out^2) / (S_r v^2)          (v = bus voltage in pu)
    P_fixed  = p_fixed_loss_w if D > 0 else 0
    P_int    = D + P_stator + P_fixed      (air-gap power; P_loss = P_stator + P_fixed)
    m_dot_fuel = SFOC(x / S_r, x / 1000) * x / 3.6e9 [kg/s],  x = D or P_int (fuel_power_basis)
    m_dot_CO2 = co2_kg_per_kg_fuel * m_dot_fuel

Window of D (pu of S_base) for one step: max(0, p_prev - rho_p dt) <= D <= min(p_max,
p_prev + rho_p dt, D_cap), D_cap = min(sqrt(S_r^2 - Q^2), sqrt((sqrt(3) V I_max)^2 - Q^2)) with
Q from q_cmd = q_prev + clip(q_ref - q_prev, +-rho_q dt) in [q_min, q_max]; the lower bound is
raised to p_min when enforce_p_min_when_running is set. Reactive power: q_cmd in mode ``P``,
the island balance in ``Vf`` and ``droop``. Droop metrics: f = f_nl - s_f/100 * D/P_r * f_ref,
v = v_ref - s_v/100 * Q/Q_r. Modes ``Vf`` (default), ``droop``, ``P``, ``standby``, ``off``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import PlantUnit, clamp, ramp_window
from mcpowersimpy.plant.producers.sfoc import SfocSpec, build_sfoc

SQ3 = math.sqrt(3.0)


class ACGeneratorSetParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_min_pu: float = Field(0.0, ge=0.0)
    p_max_pu: float = Field(1.0, ge=0.0)
    enforce_p_min_when_running: bool = False
    q_ref_pu: float = 0.0
    q_min_pu: float = -1.0e9
    q_max_pu: float = 1.0e9
    ramp_p_pu_per_s: float = Field(1.0e12, ge=0.0)
    ramp_q_pu_per_s: float = Field(1.0e12, ge=0.0)
    s_rating_va: float | None = Field(None, gt=0.0)
    i_ac_max_a: float = Field(1.0e12, gt=0.0)
    rs_pu: float = Field(0.0, ge=0.0)
    p_fixed_loss_w: float = Field(0.0, ge=0.0)
    sfoc: SfocSpec | None = None
    fuel_power_basis: Literal["p_out", "p_internal"] = "p_out"
    co2_kg_per_kg_fuel: float = Field(0.0, ge=0.0)
    f_ref_hz: float = Field(50.0, gt=0.0)
    f_no_load_hz: float | None = Field(None, gt=0.0)
    speed_droop_percent: float = Field(0.0, ge=0.0)
    p_rated_for_droop_w: float | None = Field(None, gt=0.0)
    voltage_droop_percent: float = Field(0.0, ge=0.0)
    q_rated_for_droop_var: float | None = Field(None, gt=0.0)
    p_init_pu: float = Field(0.0, ge=0.0)
    q_init_pu: float | None = None
    fuel_init_kg: float = Field(0.0, ge=0.0)
    co2_init_kg: float = Field(0.0, ge=0.0)
    energy_out_init_kwh: float = 0.0
    energy_internal_init_kwh: float = 0.0
    i_limit_hit_tol_a: float = Field(0.5, ge=0.0)
    s_limit_hit_tol_va: float = Field(10.0, ge=0.0)


@register_unit(ACGeneratorSetParams)
class ACGeneratorSet(PlantUnit):
    category = Category.PRODUCER
    ports = (PortSpec("ac", PortKind.AC),)
    modes = frozenset({Mode.VF, Mode.DROOP, Mode.P, Mode.STANDBY, Mode.OFF})
    default_mode = Mode.VF
    kpi_channels = ("fuel_flow_kg_s", "fuel_kg", "co2_flow_kg_s", "co2_kg")
    extra_channels = (
        "P_stator_W", "P_fixed_W", "S_VA", "I_ac_A", "pf", "load_pu_on_rating",
        "sfoc_g_per_kwh", "fuel_flow_kg_s", "fuel_kg", "co2_flow_kg_s", "co2_kg",
        "energy_out_kwh", "energy_internal_kwh", "f_cmd_hz", "v_cmd_pu", "p_cap_pu",
        "flag_current_limit", "flag_srating_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = ACGeneratorSetParams.model_validate(self.params)
        self._sfoc = build_sfoc(c.sfoc, self.provenance)
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu
        self.fuel_kg = c.fuel_init_kg
        self.co2_kg = c.co2_init_kg
        self.energy_out_kwh = c.energy_out_init_kwh
        self.energy_internal_kwh = c.energy_internal_init_kwh

    # -- helpers -------------------------------------------------------------------------------

    def s_base(self, ctx: StepContext) -> float:
        return self.bus_of(ctx, "ac").base.s_base_va

    def s_rating(self, ctx: StepContext) -> float:
        return self.cfg.s_rating_va if self.cfg.s_rating_va is not None else self.s_base(ctx)

    def q_cmd_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        return clamp(clamp(clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu), lo, hi),
                     c.q_min_pu, c.q_max_pu)

    def cap_w(self, ctx: StepContext, q_var: float) -> float:
        c = self.cfg
        p_static = max(0.0, c.p_max_pu * self.s_base(ctx))
        s_r = self.s_rating(ctx)
        p_srating = math.sqrt(max(0.0, s_r * s_r - q_var * q_var))
        s_i = SQ3 * self.bus_of(ctx, "ac").v_v * c.i_ac_max_a
        p_current = math.sqrt(max(0.0, s_i * s_i - q_var * q_var))
        return min(p_static, p_srating, p_current)

    def losses_w(self, ctx: StepContext, d_w: float, q_out: float) -> tuple[float, float]:
        s_r = self.s_rating(ctx)
        v = max(self.bus_of(ctx, "ac").v_pu, 1.0e-9)
        stator = max(0.0, self.cfg.rs_pu * (d_w * d_w + q_out * q_out) / (s_r * s_r) / (v * v)
                     * s_r)
        fixed = self.cfg.p_fixed_loss_w if d_w > 0.0 else 0.0
        return stator, fixed

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s = self.s_base(ctx)
        q = abs(self.q_cmd_pu(ctx)) * s
        lo_r, hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
        hi = min(c.p_max_pu, hi_r, self.cap_w(ctx, q) / s)
        lo = max(0.0, lo_r)
        if c.enforce_p_min_when_running:
            lo = max(lo, c.p_min_pu)
        lo = min(lo, hi)
        return {
            "ac": PortCapability(
                -hi * s, -lo * s, -c.q_max_pu * s, -c.q_min_pu * s,
                s_max_va=self.s_rating(ctx), i_max_a=c.i_ac_max_a,
            )
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(super().reference(ctx).p_w, -self.q_cmd_pu(ctx) * self.s_base(ctx))

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"ac": flow}

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        """Air-gap power D + P_stator + P_fixed (needs ctx: bus voltage and rating base)."""
        if ctx is None:
            raise ValueError(f"unit '{self.name}': internal power needs the step context")
        d, q_out = -flows["ac"].p_w, -flows["ac"].q_var
        stator, fixed = self.losses_w(ctx, d, q_out)
        return d + stator + fixed

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        s, s_r = self.s_base(ctx), self.s_rating(ctx)
        bus = self.bus_of(ctx, "ac")
        d, q_out = -flows["ac"].p_w, -flows["ac"].q_var
        stator, fixed = self.losses_w(ctx, d, q_out)
        p_int = d + stator + fixed
        x = p_int if c.fuel_power_basis == "p_internal" else d
        sfoc = self._sfoc.sfoc_g_per_kwh(x / max(s_r, 1.0e-9), x / 1000.0)
        fuel_flow = sfoc * (x / 1000.0) / 3.6e6
        co2_flow = fuel_flow * c.co2_kg_per_kg_fuel
        self.fuel_kg += fuel_flow * dt_s
        self.co2_kg += co2_flow * dt_s
        self.energy_out_kwh += d / 1000.0 * dt_s / 3600.0
        self.energy_internal_kwh += p_int / 1000.0 * dt_s / 3600.0
        s_va = math.hypot(d, q_out)
        i_a = bus.current_a(flows["ac"])
        f_nl = c.f_no_load_hz if c.f_no_load_hz is not None else c.f_ref_hz
        p_r = c.p_rated_for_droop_w if c.p_rated_for_droop_w is not None else s_r
        q_r = c.q_rated_for_droop_var if c.q_rated_for_droop_var is not None else s_r
        extra = {
            "P_stator_W": stator,
            "P_fixed_W": fixed,
            "S_VA": s_va,
            "I_ac_A": i_a,
            "pf": d / s_va if s_va > 1.0e-12 else 1.0,
            "load_pu_on_rating": d / s_r,
            "sfoc_g_per_kwh": sfoc,
            "fuel_flow_kg_s": fuel_flow,
            "fuel_kg": self.fuel_kg,
            "co2_flow_kg_s": co2_flow,
            "co2_kg": self.co2_kg,
            "energy_out_kwh": self.energy_out_kwh,
            "energy_internal_kwh": self.energy_internal_kwh,
            "f_cmd_hz": f_nl - c.speed_droop_percent / 100.0 * d / p_r * c.f_ref_hz,
            "v_cmd_pu": self.v_ref_pu - c.voltage_droop_percent / 100.0 * q_out / q_r,
            "p_cap_pu": self.cap_w(ctx, abs(q_out)) / s,
            "flag_current_limit": float(c.i_ac_max_a < 1.0e11
                                        and i_a >= c.i_ac_max_a - c.i_limit_hit_tol_a),
            "flag_srating_limit": float(s_va >= s_r - max(1.0, c.s_limit_hit_tol_va)),
        }
        self.p_prev_pu = d / s
        self.q_prev_pu = q_out / s
        return self.finish_metrics(ctx, flows, extra)

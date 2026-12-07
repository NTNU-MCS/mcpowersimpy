"""AC generator set (v1 contract; averaged power port, L1). Not specified in D4.2 Ch. 4;
equations from the PowerSysSim and HES background notes (diesel gensets, droop and isochronous
load sharing); used by the SST vessel cases (DeWaTra type). Model reference for the genset in a
marine power plant simulator: T. I. Bø et al., "Marine vessel and power plant system simulator",
IEEE Access 3 (2015) 2065-2079, doi:10.1109/ACCESS.2015.2496122.

Load sharing at L1 (mode ``droop``, several gensets on one AC bus). With delta = (f_ref - f)/f_ref
the per-unit frequency drop below the reference and P_n the rated power for droop
(``p_rated_for_droop_w``, else ``s_rating_va``):

    governor droop:        f = f_nl - (d / 100) (D / P_n) f_ref
                           =>  D = p0 + k delta,  k = P_n / (d / 100),  p0 = k (f_nl - f_ref) / f_ref
    governor isochronous:  f = f_ref,  equal per-unit sharing: p0 = 0, k = P_n

The law is derived from the parameters unless the scenario gives an explicit ``droop`` law.
In a set with droop and isochronous units, the droop units hold their power at f_ref and the
isochronous units share the residual (``core.solver.share_mixed``). ``f_hz`` is the static bus
frequency from the solved law: f_ref (1 - delta), delta = (D - p0) / k; f_ref for isochronous
units. Swing equation and governor dynamics (L2) are planned for v1.1.

Port ``ac`` (AC). Delivered power D = -P_ac, reactive Q_out = -Q_ac. Equations unchanged from
v0.1 (``docs/modules/ac_generator_set.md``), on the rating S_r (default S_base of the bus):

    P_stator = r_s (D^2 + Q_out^2) / (S_r v^2)          (v = bus voltage in pu)
    P_fixed  = p_fixed_loss_w if D > 0 else 0
    P_int    = D + P_stator + P_fixed      (internal power; P_loss = P_stator + P_fixed)

Alternative generator loss model ``generator_loss`` (``quadratic_loss_pu``; exclusive with a
non-zero ``rs_pu`` or ``p_fixed_loss_w``), output referred on the generator rating S_g
(``rating_w``, default S_r), drawn while the genset runs in an active mode (a0 at D = 0):

    P_gen = S_g (a0 + a1 |D| / S_g + a2 (D / S_g)^2) = a0 S_g + a1 |D| + a2 D^2 / S_g
    P_int = D + P_gen                      (P_loss = P_gen; reactive power not included)

for example the Ghimire et al. (2022) generator fit (``docs/modules/ac_generator_set.md``).
    m_dot_fuel = SFOC(x / P_base, x / 1000) * x / 3.6e9 [kg/s],  x = D or P_int (fuel_power_basis)
    m_dot_CO2 = co2_kg_per_kg_fuel * m_dot_fuel

Fuel power basis: ``electrical`` (alias ``p_out``, default) uses the electrical output D;
``mechanical`` uses the shaft power P_mech = P_int = D / eta_gen with
eta_gen = D / (D + P_stator + P_fixed), i.e. the conversion through the generator efficiency
when ``p_fixed_loss_w`` holds the generator core, friction and windage losses. SFOC curves given
against engine (shaft) power, such as engine data sheets, need the mechanical basis. The basis
power x is both the SFOC lookup argument and the fuel-flow multiplier. Curves on power in kW use
x directly; curves on load in pu use x / P_base with P_base = ``engine_rated_power_w`` (the
engine rating, required by validation with ``mechanical``; no fallback to the generator rating).
``p_internal`` is the v0.1 name of the shaft-power basis and keeps its v0.1 per-unit base, the
generator rating S_r.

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
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.core.contract import (
    Category,
    Droop,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
)
from mcpowersimpy.core.efficiency import quadratic_loss_pu_w
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import PlantUnit, clamp, ramp_window
from mcpowersimpy.plant.efficiency_config import QuadraticLossPuEff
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
    # Generator loss fit in pu of its rating (default rating: s_rating, else the bus S_base).
    generator_loss: QuadraticLossPuEff | None = None
    sfoc: SfocSpec | None = None
    fuel_power_basis: Literal["p_out", "p_internal", "electrical", "mechanical"] = "p_out"
    engine_rated_power_w: float | None = Field(None, gt=0.0)
    # CO2 per kg of fuel; None (not given): C_F of ``fuel`` (WP5, ``kpi.fuels``), else 0. A
    # given factor that differs from the fuel's C_F overrides it with a build warning (biofuel,
    # well-to-wake).
    co2_kg_per_kg_fuel: float | None = Field(None, ge=0.0)
    fuel: str | None = None
    lhv_mj_per_kg: float | None = Field(None, gt=0.0)
    emission_basis: Literal["tank_to_wake", "well_to_wake", "other"] = "tank_to_wake"
    # Specific NOx emission in g/kWh on the SFOC basis (same spec kinds as sfoc); optional.
    nox: SfocSpec | None = None
    f_ref_hz: float = Field(50.0, gt=0.0)
    f_no_load_hz: float | None = Field(None, gt=0.0)
    speed_droop_percent: float = Field(0.0, ge=0.0)
    governor: Literal["droop", "isochronous"] = "droop"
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

    @model_validator(mode="after")
    def _fuel_known(self) -> ACGeneratorSetParams:
        if self.fuel is not None:
            from mcpowersimpy.kpi.fuels import get_fuel

            get_fuel(self.fuel)
        return self

    @model_validator(mode="after")
    def _one_loss_model(self) -> ACGeneratorSetParams:
        if self.generator_loss is not None and (self.rs_pu > 0.0 or self.p_fixed_loss_w > 0.0):
            raise ValueError(
                "generator_loss replaces rs_pu and p_fixed_loss_w: give one loss model, not both"
            )
        return self

    @model_validator(mode="after")
    def _engine_rating(self) -> ACGeneratorSetParams:
        per_unit = getattr(self.sfoc, "type", None) in ("points", "load_pu_csv")
        if self.fuel_power_basis == "mechanical" and per_unit and self.engine_rated_power_w is None:
            raise ValueError(
                "fuel_power_basis 'mechanical' with an SFOC curve on load in pu needs "
                "engine_rated_power_w (the per-unit base is the engine rating)"
            )
        return self


@register_unit(ACGeneratorSetParams)
class ACGeneratorSet(PlantUnit):
    category = Category.PRODUCER
    rating_port = "ac"
    ports = (PortSpec("ac", PortKind.AC),)
    modes = frozenset({Mode.VF, Mode.DROOP, Mode.P, Mode.STANDBY, Mode.OFF})
    default_mode = Mode.VF
    kpi_channels = ("fuel_flow_kg_s", "fuel_kg", "co2_flow_kg_s", "co2_kg")
    derives_droop = True
    extra_channels = (
        "P_stator_W",
        "P_fixed_W",
        "S_VA",
        "I_ac_A",
        "pf",
        "load_pu_on_rating",
        "sfoc_g_per_kwh",
        "fuel_flow_kg_s",
        "fuel_kg",
        "co2_flow_kg_s",
        "co2_kg",
        "energy_out_kwh",
        "energy_internal_kwh",
        "f_cmd_hz",
        "f_hz",
        "v_cmd_pu",
        "p_cap_pu",
        "flag_current_limit",
        "flag_srating_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = ACGeneratorSetParams.model_validate(self.params)
        self.isochronous = c.governor == "isochronous"
        if self.droop is None:  # without a law the network check reports the droop unit
            self.droop = self.derived_droop()
        self._sfoc = build_sfoc(c.sfoc, self.provenance)
        self._nox = build_sfoc(c.nox, self.provenance) if c.nox is not None else None
        if self._nox is not None:  # per instance: NOx channels only with a NOx curve
            self.extra_channels = (*type(self).extra_channels, "nox_flow_kg_s", "nox_kg")
            self.kpi_channels = (*type(self).kpi_channels, "nox_flow_kg_s", "nox_kg")
        if c.generator_loss is not None:  # per instance: only with the generator loss model
            self.extra_channels = (*self.extra_channels, "P_gen_loss_W")
        self.fuel_info = self._fuel_info()
        self.co2_factor = float(self.fuel_info["co2_kg_per_kg_fuel"])
        self.nox_kg = 0.0
        self._buses = None
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu
        self.fuel_kg = c.fuel_init_kg
        self.co2_kg = c.co2_init_kg
        self.energy_out_kwh = c.energy_out_init_kwh
        self.energy_internal_kwh = c.energy_internal_init_kwh

    # -- helpers -------------------------------------------------------------------------------

    def _fuel_info(self) -> dict[str, Any]:
        """Fuel, LHV and the CO2 factor used, with its origin and basis (run record)."""
        c = self.cfg
        explicit = c.co2_kg_per_kg_fuel is not None
        info: dict[str, Any] = {
            "fuel": c.fuel,
            "lhv_mj_per_kg": c.lhv_mj_per_kg,
            "co2_kg_per_kg_fuel": c.co2_kg_per_kg_fuel if explicit else 0.0,
            "co2_origin": "parameter" if explicit else "default (none)",
            "emission_basis": c.emission_basis,
            "nox": c.nox is not None,
        }
        if c.fuel is not None:
            from mcpowersimpy.kpi.fuels import get_fuel

            f = get_fuel(c.fuel)
            if c.lhv_mj_per_kg is None:
                info["lhv_mj_per_kg"] = f.lhv_mj_per_kg
            info["cf_co2_table"] = f.cf_co2
            if explicit and c.co2_kg_per_kg_fuel != f.cf_co2:
                info["co2_origin"] = "override"
            else:
                info["co2_kg_per_kg_fuel"] = f.cf_co2
                info["co2_origin"] = "fuel table"
        return info

    def network_warnings(self, network: Any) -> list[str]:
        info = self.fuel_info
        if info["co2_origin"] == "override":
            return [
                f"genset '{self.name}': co2_kg_per_kg_fuel {info['co2_kg_per_kg_fuel']} overrides "
                f"C_F {info['cf_co2_table']} of fuel '{info['fuel']}' "
                f"(basis {info['emission_basis']})"
            ]
        return []

    def attach(self, buses: Any) -> None:
        super().attach(buses)
        self._buses = buses

    def fuel_rate_at(self, p_out_w: float, q_out_var: float = 0.0) -> float:
        """Fuel mass flow (kg/s) at the electrical output p_out_w, with the plant's own mapping:
        losses (stator, fixed), fuel power basis and SFOC curve as in ``commit`` (bus voltage of
        the present state). Used by the convex fuel models (``sfoc.fuel_rate_model``)."""
        if self._buses is None:
            raise ValueError(f"genset '{self.name}' is not attached to a network")
        c = self.cfg
        ctx = StepContext(0.0, 1.0, self._buses)
        s_r = self.s_rating(ctx)
        d = float(p_out_w)
        stator, fixed, gen = self.losses_w(ctx, d, q_out_var, on=True)
        p_int = d + stator + fixed + gen
        x = p_int if c.fuel_power_basis in ("p_internal", "mechanical") else d
        base = (
            c.engine_rated_power_w
            if c.fuel_power_basis == "mechanical" and c.engine_rated_power_w is not None
            else s_r
        )
        sfoc = self._sfoc.sfoc_g_per_kwh(x / max(base, 1.0e-9), x / 1000.0)
        return sfoc * (x / 1000.0) / 3.6e6

    def ratings(self, buses):  # type: ignore[override]
        """Base window and ramp (``PlantUnit.ratings``) plus the generator and engine ratings."""
        out = super().ratings(buses)
        c = self.cfg
        out["s_rating_va"] = (
            c.s_rating_va if c.s_rating_va is not None else float(out.get("s_base_va", 0.0))
        )
        if (p_n := self.rated_power_w()) is not None:
            out["p_rated_w"] = p_n
        if c.engine_rated_power_w is not None:
            out["engine_rated_power_w"] = c.engine_rated_power_w
        out["loss_model"] = self.loss_model
        out["fuel_power_basis"] = c.fuel_power_basis
        if c.generator_loss is not None:
            g = c.generator_loss
            out["generator_loss"] = {  # type: ignore[assignment]
                "a0_pu": g.a0_pu,
                "a1": g.a1,
                "a2_pu": g.a2_pu,
                "rating_w": g.rating_w if g.rating_w is not None else out["s_rating_va"],
            }
        out["fuel"] = dict(self.fuel_info)  # type: ignore[assignment]
        return out

    @property
    def loss_model(self) -> str:
        """Effective loss model (run record): ``generator_loss``, ``stator_fixed`` (non-zero
        ``rs_pu`` or ``p_fixed_loss_w``) or ``none`` (lossless generator, P_int = D)."""
        c = self.cfg
        if c.generator_loss is not None:
            return "generator_loss"
        return "stator_fixed" if c.rs_pu > 0.0 or c.p_fixed_loss_w > 0.0 else "none"

    def rated_power_w(self) -> float | None:
        """Rated active power P_n for load sharing and the genset PMS: ``p_rated_for_droop_w``,
        else ``s_rating_va`` (PowerSysSim: P_n = S_b cos phi_b); None if neither is given."""
        c = self.cfg
        return c.p_rated_for_droop_w if c.p_rated_for_droop_w is not None else c.s_rating_va

    def derived_droop(self) -> Droop | None:
        """Droop law from the governor parameters (None if the rating or droop is missing)."""
        c = self.cfg
        p_n = c.p_rated_for_droop_w if c.p_rated_for_droop_w is not None else c.s_rating_va
        if p_n is None:
            return None
        if self.isochronous:
            return Droop(k_w=p_n, p0_w=0.0)
        if c.speed_droop_percent <= 0.0:
            return None
        k = p_n / (c.speed_droop_percent / 100.0)
        f_nl = c.f_no_load_hz if c.f_no_load_hz is not None else c.f_ref_hz
        return Droop(k_w=k, p0_w=k * (f_nl - c.f_ref_hz) / c.f_ref_hz)

    def frequency_hz(self, d_w: float) -> float:
        """Static bus frequency from the solved droop law (f_ref outside mode droop)."""
        f_ref = self.cfg.f_ref_hz
        if self.mode is not Mode.DROOP or self.droop is None or self.isochronous:
            return f_ref
        return f_ref * (1.0 - (d_w - self.droop.p0_w) / self.droop.k_w)

    def s_base(self, ctx: StepContext) -> float:
        return self.bus_of(ctx, "ac").base.s_base_va

    def s_rating(self, ctx: StepContext) -> float:
        return self.cfg.s_rating_va if self.cfg.s_rating_va is not None else self.s_base(ctx)

    def q_cmd_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        return clamp(
            clamp(clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu), lo, hi), c.q_min_pu, c.q_max_pu
        )

    def cap_w(self, ctx: StepContext, q_var: float) -> float:
        c = self.cfg
        p_static = max(0.0, c.p_max_pu * self.s_base(ctx))
        s_r = self.s_rating(ctx)
        p_srating = math.sqrt(max(0.0, s_r * s_r - q_var * q_var))
        s_i = SQ3 * self.bus_of(ctx, "ac").v_v * c.i_ac_max_a
        p_current = math.sqrt(max(0.0, s_i * s_i - q_var * q_var))
        return min(p_static, p_srating, p_current)

    def losses_w(
        self, ctx: StepContext, d_w: float, q_out: float, on: bool | None = None
    ) -> tuple[float, float, float]:
        """(P_stator, P_fixed, P_gen) in W. ``on``: the genset runs in an active mode (default:
        its present state); only ``generator_loss`` uses it (a0 at D = 0)."""
        g = self.cfg.generator_loss
        if g is not None:
            if on is None:
                on = self.is_running and self.mode not in (Mode.OFF, Mode.STANDBY)
            if not on:
                return 0.0, 0.0, 0.0
            s_g = g.rating_w if g.rating_w is not None else self.s_rating(ctx)
            return 0.0, 0.0, quadratic_loss_pu_w(g.a0_pu, g.a1, g.a2_pu, s_g, d_w)
        s_r = self.s_rating(ctx)
        v = max(self.bus_of(ctx, "ac").v_pu, 1.0e-9)
        stator = max(
            0.0, self.cfg.rs_pu * (d_w * d_w + q_out * q_out) / (s_r * s_r) / (v * v) * s_r
        )
        fixed = self.cfg.p_fixed_loss_w if d_w > 0.0 else 0.0
        return stator, fixed, 0.0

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
                -hi * s,
                -lo * s,
                -c.q_max_pu * s,
                -c.q_min_pu * s,
                s_max_va=self.s_rating(ctx),
                i_max_a=c.i_ac_max_a,
            )
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(super().reference(ctx).p_w, -self.q_cmd_pu(ctx) * self.s_base(ctx))

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"ac": flow}

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        """Air-gap power D + P_stator + P_fixed + P_gen (needs ctx: bus voltage and rating)."""
        if ctx is None:
            raise ValueError(f"unit '{self.name}': internal power needs the step context")
        d, q_out = -flows["ac"].p_w, -flows["ac"].q_var
        stator, fixed, gen = self.losses_w(ctx, d, q_out)
        return d + stator + fixed + gen

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        s, s_r = self.s_base(ctx), self.s_rating(ctx)
        bus = self.bus_of(ctx, "ac")
        d, q_out = -flows["ac"].p_w, -flows["ac"].q_var
        stator, fixed, gen = self.losses_w(ctx, d, q_out)
        p_int = d + stator + fixed + gen
        mech = c.fuel_power_basis in ("p_internal", "mechanical")
        x = p_int if mech else d
        base = (
            c.engine_rated_power_w
            if c.fuel_power_basis == "mechanical" and c.engine_rated_power_w is not None
            else s_r
        )
        sfoc = self._sfoc.sfoc_g_per_kwh(x / max(base, 1.0e-9), x / 1000.0)
        fuel_flow = sfoc * (x / 1000.0) / 3.6e6
        co2_flow = fuel_flow * self.co2_factor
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
            "f_hz": self.frequency_hz(d),
            "v_cmd_pu": self.v_ref_pu - c.voltage_droop_percent / 100.0 * q_out / q_r,
            "p_cap_pu": self.cap_w(ctx, abs(q_out)) / s,
            "flag_current_limit": float(
                c.i_ac_max_a < 1.0e11 and i_a >= c.i_ac_max_a - c.i_limit_hit_tol_a
            ),
            "flag_srating_limit": float(s_va >= s_r - max(1.0, c.s_limit_hit_tol_va)),
        }
        if c.generator_loss is not None:
            extra["P_gen_loss_W"] = gen
        if self._nox is not None:
            nox_flow = self._nox.sfoc_g_per_kwh(x / max(base, 1.0e-9), x / 1000.0)
            nox_flow *= (x / 1000.0) / 3.6e6
            self.nox_kg += nox_flow * dt_s
            extra["nox_flow_kg_s"] = nox_flow
            extra["nox_kg"] = self.nox_kg
        self.p_prev_pu = d / s
        self.q_prev_pu = q_out / s
        return self.finish_metrics(ctx, flows, extra)

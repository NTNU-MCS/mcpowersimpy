"""Active front-end AC/DC converter (v1 contract; D4.2 Sec. 4.2.1, L1 power port).

Ports ``ac`` (AC) and ``dc`` (DC); forward (rectifier, Q1) ac -> dc, reverse (inverter, Q3)
dc -> ac when p_min_pu < 0. With D = -P_dc / S_dc (pu delivered to the DC bus):

    efficiency curve at the axis port (default dc, as the reference model):   P_ac = -P_dc / eta(|P_dc|)  (D >= 0)
    D4.2 loss fit referred to the AC side (axis ac, ``quadratic_loss``):
        p_loss = a0 + a1 |p_mvac| + a2 p_mvac^2,   p_mvdc = p_mvac - p_loss,
        eta_afe = 1 - p_loss / |p_mvac|
    Q_ac = q_cmd S_ac,   q_cmd = clip(q_prev + clip(q_ref - q_prev, +-rho_q dt), q_min, q_max)
    I_ac = sqrt(P_ac^2 + Q_ac^2) / (sqrt(3) V_ll),  V_ll = ac_voltage_ll_v_nom

Direction-dependent efficiency (Q1/Q3 curves) with a ``directional`` spec. Window of D:

    max(k p_min, p_prev - rho_p dt, -D_I,rev) <= D <= min(k p_max, p_prev + rho_p dt, D_I)

D_I: forward AC current limit, from P_in,max = sqrt((sqrt(3) V_ll k I_ac,max)^2 - Q_ac^2) and
D_I = eta(D_I) P_in,max (three fixed-point iterations, as in the reference model). D_I,rev: reverse limit, the DC
input that delivers P_in,max to the AC bus. k = overload ratio (``overload``: k = factor while
the overload time budget lasts, else 1; ``plant.common.OverloadBudget``), applied to p_max and
I_ac,max, and |p_min| in Q3. Optional interlock: with ``interlock_vdc_window`` the window collapses to zero while
v_dc is outside [vdc_min_pu, vdc_max_pu]. P-loop dynamics in mode ``P``: exact first-order lag
with ``tau_p_s`` on the reference (deviation No. 2; default 0). The averaged dq model and the
DC-link capacitor are planned for v1.1 (deviation No. 3).
Modes ``P`` (reference at dc), ``Vdc`` (regulates dc; grid-following), ``Vf`` and ``droop``
(grid-forming: regulate the AC bus, WP4), ``standby``.

Grid-forming at L1 (D4.2 Sec. 4.2.1 GFM, functional level; deviation No. 15). In ``Vf`` the AFE
forms its AC bus at (v_ref, f_ref) and delivers the island balance D_ac = -P_ac at port ac; in
``droop`` it shares the island with other droop units (gensets, other GFM units) by the law
D_ac = p0 + k delta. D4.2's P-omega droop omega* = omega_0 + k_omega (p* - p) gives, with
delta = (omega_0 - omega) / omega_0 and omega_0 = 1 pu, p0 = p* S_ac and k = S_ac / k_omega
(W per pu). The window of D at dc (static, ramp, current, overload and Q3 limits) is mapped
through the loss model to port ac (``EtaTwoPortBase.limited_capability``); delivering power
into the AC bus is reverse (Q3) flow and needs p_min_pu < 0. Reactive power at ac is the AFE's
share of the island's Q (bookkeeping at L1); the current limit uses the Q of the previous step.
Voltage synthesis, virtual impedance (r_v, x_v) and the dq loops are not modelled (L2, v1.1).
``docs/modules/afe_mvac_mvdc_converter.md``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
from mcpowersimpy.plant.common import (
    INF,
    EtaTwoPortBase,
    OverloadBudget,
    clamp,
    first_order_lag,
    ramp_window,
)
from mcpowersimpy.plant.converters.dcdc_converter import check_axis_quantity
from mcpowersimpy.plant.efficiency_config import EfficiencySpec

SQ3 = math.sqrt(3.0)


class OverloadSpec(BaseModel):
    """Time-limited overload: ``factor`` times rating for ``t_on_s`` within ``t_period_s``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    factor: float = Field(gt=1.0)
    t_on_s: float = Field(gt=0.0)
    t_period_s: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _period(self) -> OverloadSpec:
        if self.t_period_s <= self.t_on_s:
            raise ValueError("overload t_period_s must exceed t_on_s")
        return self

    def budget(self) -> OverloadBudget:
        return OverloadBudget(self.factor, self.t_on_s, self.t_period_s)


class AFEAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: Literal["ac", "dc"] = "dc"
    quantity: Literal["power", "current"] = "power"


class AFEParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: AFEAxis = Field(default_factory=AFEAxis)
    p_min_pu: float = 0.0
    p_max_pu: float = Field(1.0, ge=0.0)
    q_ref_pu: float = 0.0
    q_min_pu: float = -1.0e9
    q_max_pu: float = 1.0e9
    ramp_p_pu_per_s: float = Field(1.0e12, ge=0.0)
    ramp_q_pu_per_s: float = Field(1.0e12, ge=0.0)
    i_ac_max_a: float = Field(1.0e12, gt=0.0)
    ac_voltage_ll_v_nom: float | None = Field(None, gt=0.0)
    vdc_min_pu: float = 0.95
    vdc_max_pu: float = 1.05
    interlock_vdc_window: bool = False
    overload: OverloadSpec | None = None
    tau_p_s: float = Field(0.0, ge=0.0)
    p_init_pu: float = 0.0
    q_init_pu: float | None = None

    @model_validator(mode="after")
    def _checks(self) -> AFEParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        if self.p_min_pu > self.p_max_pu:
            raise ValueError("p_min_pu exceeds p_max_pu")
        return self


@register_unit(AFEParams)
class AFEMvacMvdcConverter(EtaTwoPortBase):
    category = Category.CONVERTER
    rating_port = "dc"
    ports = (PortSpec("ac", PortKind.AC), PortSpec("dc", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.VF, Mode.DROOP, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc"
    mode_ports = {Mode.VF: "ac", Mode.DROOP: "ac"}  # grid-forming: regulates the AC bus
    reference_port = "dc"
    in_port = "ac"
    out_port = "dc"
    extra_channels = (
        "eta",
        "I_ac_A",
        "S_ac_VA",
        "q_cmd_pu",
        "p_cap_current_pu",
        "p_cap_reverse_pu",
        "flag_current_limit",
        "flag_vdc_window_ok",
        "flag_v_window_limit",
        "flag_overload_limit",
        "overload_budget_s",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = AFEParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu
        self.overload = c.overload.budget() if c.overload is not None else None

    # -- helpers -------------------------------------------------------------------------------

    def overload_ratio(self) -> float:
        return self.overload.ratio() if self.overload is not None else 1.0

    def v_ll_v(self, ctx: StepContext) -> float:
        nom = self.cfg.ac_voltage_ll_v_nom
        return nom if nom is not None else self.bus_of(ctx, "ac").base.v_base_v

    @property
    def forming(self) -> bool:
        """Grid-forming (``Vf`` or ``droop``): the AFE balances its AC bus."""
        return self.mode in (Mode.VF, Mode.DROOP)

    def q_cmd_pu(self, ctx: StepContext) -> float:
        """Reactive power drawn from the AC bus (pu): the ramped reference when following;
        when forming, the island share of the previous step (estimate for the current limit)."""
        if self.forming:
            return self.q_prev_pu
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        q_req = clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu)
        return clamp(clamp(q_req, lo, hi), c.q_min_pu, c.q_max_pu)

    def q_ac_var(self, ctx: StepContext) -> float:
        return self.q_cmd_pu(ctx) * self.bus_of(ctx, "ac").base.s_base_va

    def _p_ac_cap_w(self, ctx: StepContext) -> float:
        """Active power at the AC port allowed by the AC current limit and Q."""
        q = abs(self.q_ac_var(ctx))
        s_max = SQ3 * self.v_ll_v(ctx) * self.cfg.i_ac_max_a * self.overload_ratio()
        return math.sqrt(max(0.0, s_max * s_max - q * q))

    def current_cap_pu(self, ctx: StepContext) -> float:
        """D_I: output limit from the AC current limit (reference-model ``available_output_power_pu``)."""
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        p_static_w = max(0.0, self.cfg.p_max_pu * self.overload_ratio() * s_dc)
        p_in_cap = self._p_ac_cap_w(ctx)
        p_out = min(p_static_w, p_in_cap)
        for _ in range(3):
            p_out = min(p_static_w, self.eta_dir(ctx, p_out, True) * p_in_cap)
        return max(0.0, p_out / s_dc)

    def reverse_cap_pu(self, ctx: StepContext) -> float:
        """D_I,rev: DC input (pu, magnitude) that delivers the AC current limit (0 if p_min >= 0)."""
        if self.cfg.p_min_pu >= 0.0:
            return 0.0
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        p_dc_in = self.p_other(ctx, "ac", -self._p_ac_cap_w(ctx))
        return max(0.0, p_dc_in / s_dc)

    def window_blocked(self, ctx: StepContext) -> bool:
        c = self.cfg
        v = self.bus_of(ctx, "dc").v_pu
        return c.interlock_vdc_window and not (c.vdc_min_pu <= v <= c.vdc_max_pu)

    def q_at(self, ctx: StepContext, port: str, given: str, flow: PortFlow) -> float:
        return self.q_ac_var(ctx) if port == "ac" else 0.0

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        if self.window_blocked(ctx):
            lo = hi = 0.0
        else:
            lo_r, hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
            hi = min(c.p_max_pu * self.overload_ratio(), hi_r, self.current_cap_pu(ctx))
            lo = max(c.p_min_pu * self.overload_ratio(), lo_r)
            if c.p_min_pu < 0.0:
                lo = max(lo, -self.reverse_cap_pu(ctx))
            lo = min(lo, hi)
        return {
            "ac": PortCapability(-INF, INF, -INF, INF),
            "dc": PortCapability(-hi * s_dc, -lo * s_dc),
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        ref = super().reference(ctx)
        if self.cfg.tau_p_s <= 0.0:
            return ref
        p_prev_w = -self.p_prev_pu * self.bus_of(ctx, "dc").base.s_base_va
        return PortFlow(first_order_lag(p_prev_w, ref.p_w, self.cfg.tau_p_s, ctx.ramp_dt_s))

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        out = super().transfer(ctx, port, flow)
        # Q at the AC port is set by the converter when it follows the grid; when it forms the
        # AC bus, Q is its share of the island balance given by the caller.
        if port == "ac" and not self.forming:
            out["ac"] = PortFlow(flow.p_w, self.q_ac_var(ctx))
        return out

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        p_dc, p_ac, q_ac = flows["dc"].p_w, flows["ac"].p_w, flows["ac"].q_var
        cap = self.current_cap_pu(ctx)
        d_pu = -p_dc / s_dc
        s_ac = math.hypot(p_ac, q_ac)
        i_ac = s_ac / max(SQ3 * self.v_ll_v(ctx), 1.0e-9)
        v_dc = self.bus_of(ctx, "dc").v_pu
        if p_ac > 0.0:
            eta = max(0.0, -p_dc / p_ac)
        elif p_dc > 0.0:
            eta = max(0.0, -p_ac / p_dc)
        else:
            eta = 1.0
        ratio = max(abs(d_pu) / c.p_max_pu if c.p_max_pu > 0.0 else 0.0, i_ac / c.i_ac_max_a)
        extra = {
            "eta": eta,
            "I_ac_A": i_ac,
            "S_ac_VA": s_ac,
            "q_cmd_pu": self.q_cmd_pu(ctx),
            "p_cap_current_pu": cap,
            "p_cap_reverse_pu": self.reverse_cap_pu(ctx),
            "flag_current_limit": float(
                c.i_ac_max_a < 1.0e11 and cap < c.p_max_pu - 1e-12 and d_pu >= cap - 1e-9
            ),
            "flag_vdc_window_ok": float(c.vdc_min_pu <= v_dc <= c.vdc_max_pu),
            "flag_v_window_limit": float(self.window_blocked(ctx)),
            "flag_overload_limit": float(
                self.overload is not None and self.overload.ratio() <= 1.0 and ratio >= 1.0 - 1e-9
            ),
            "overload_budget_s": self.overload.budget_s if self.overload is not None else 0.0,
        }
        if self.overload is not None:
            self.overload.update(ratio, dt_s)
        self.p_prev_pu = d_pu
        if self.forming:
            self.q_prev_pu = q_ac / self.bus_of(ctx, "ac").base.s_base_va
        else:
            self.q_prev_pu = extra["q_cmd_pu"]
        return self.finish_metrics(ctx, flows, extra)

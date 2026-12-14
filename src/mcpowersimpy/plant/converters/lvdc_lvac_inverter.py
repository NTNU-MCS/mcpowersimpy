"""DC/AC inverter (v1 contract; D4.2 Sec. 4.2.3, L1 power port).

Ports ``dc`` (DC) and ``ac`` (AC); forward (inverter) dc -> ac, reverse (active rectifier) ac ->
dc when p_min_pu < 0. With D = -P_ac / S_ac (pu delivered to the AC bus):

    efficiency curve at the axis port (default ac, as the reference model):  P_dc = -P_ac / eta(|P_ac|), eta 0.97
    D4.2 p_lvdc = -p_lvac - p_loss,inv with p_loss,inv = f_inv(p_lvac, V_lvdc) >= 0: any
        efficiency or loss model at the axis port; f_inv(p, V_dc) as a 2-D table ``table_2d``
        with voltage_port ``dc``. Under the adopted sign convention (deviation No. 1) this is
        P_dc + P_ac = p_loss,inv.
    max(k p_min, p_prev - rho_p dt, -D_rev) <= D <= min(k p_max, p_prev + rho_p dt, D_ac, D_dc)
    D_ac = sqrt((sqrt(3) V_ac k I_ac,max)^2 - Q^2) / S_ac,   D_dc = eta V_dc I_dc,max / S_ac

(D_dc with three fixed-point iterations, Q = q_cmd S_ac, as in the reference model). D_rev: reverse limit, the
smaller of the AC current limit and the AC input that delivers V_dc I_dc,max to the DC bus.
k: overload ratio (``overload``, as in the AFE), applied to p_max and I_ac,max. Reactive power
delivered to the AC bus: in mode ``P`` it follows q_cmd = q_prev + clip(q_ref - q_prev,
+-rho_q dt) within [q_min, q_max]; in mode ``Vf`` (forms the AC bus) it is the island's reactive
balance. Grid-forming droop metrics in ``Vf`` (static at L1): omega = omega0 - k_omega D,
v = v_ac0 - k_v q. GFL P tracking in mode ``P``: exact first-order lag with ``tau_p_s``.
Optional interlock (``interlock_voltage_windows``): zero window while v_dc or v_ac is outside
its window. ``docs/modules/lvdc_lvac_inverter.md``.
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
from mcpowersimpy.plant.common import INF, EtaTwoPortBase, clamp, first_order_lag, ramp_window
from mcpowersimpy.plant.converters.afe_mvac_mvdc_converter import OverloadSpec
from mcpowersimpy.plant.converters.dcdc_converter import check_axis_quantity
from mcpowersimpy.plant.efficiency_config import EfficiencySpec

SQ3 = math.sqrt(3.0)


class InverterAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: Literal["dc", "ac"] = "ac"
    quantity: Literal["power", "current"] = "power"


class InverterParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: InverterAxis = Field(default_factory=InverterAxis)
    p_min_pu: float = 0.0
    p_max_pu: float = Field(1.0, ge=0.0)
    q_ref_pu: float = 0.0
    q_min_pu: float = -1.0e9
    q_max_pu: float = 1.0e9
    ramp_p_pu_per_s: float = Field(1.0e12, ge=0.0)
    ramp_q_pu_per_s: float = Field(1.0e12, ge=0.0)
    v_dc_min_pu: float = 0.90
    v_dc_max_pu: float = 1.10
    v_ac_min_pu: float = 0.90
    v_ac_max_pu: float = 1.10
    interlock_voltage_windows: bool = False
    i_ac_max_a: float = Field(1.0e12, gt=0.0)
    i_dc_max_a: float = Field(1.0e12, gt=0.0)
    overload: OverloadSpec | None = None
    tau_p_s: float = Field(0.0, ge=0.0)
    p_init_pu: float = 0.0
    q_init_pu: float | None = None
    omega0_rad_per_s: float = Field(2.0 * math.pi * 50.0, gt=0.0)
    k_omega: float = 0.0
    k_v: float = 0.0
    v_ac0_pu: float = Field(1.0, gt=0.0)

    @model_validator(mode="after")
    def _checks(self) -> InverterParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        if self.p_min_pu > self.p_max_pu:
            raise ValueError("p_min_pu exceeds p_max_pu")
        return self


@register_unit(InverterParams)
class LvdcLvacInverter(EtaTwoPortBase):
    category = Category.CONVERTER
    rating_port = "ac"
    ports = (PortSpec("dc", PortKind.DC), PortSpec("ac", PortKind.AC))
    modes = frozenset({Mode.P, Mode.VF, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "ac"
    reference_port = "ac"
    in_port = "dc"
    out_port = "ac"
    default_eta = 0.97
    extra_channels = (
        "eta",
        "I_ac_A",
        "I_dc_A",
        "S_ac_VA",
        "p_cap_forward_pu",
        "p_cap_reverse_pu",
        "f_cmd_hz",
        "v_ac_cmd_pu",
        "flag_dc_window_ok",
        "flag_ac_window_ok",
        "flag_v_window_limit",
        "flag_overload_limit",
        "overload_budget_s",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = InverterParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu
        self.overload = c.overload.budget() if c.overload is not None else None

    def overload_ratio(self) -> float:
        return self.overload.ratio() if self.overload is not None else 1.0

    def q_cmd_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        return clamp(
            clamp(clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu), lo, hi), c.q_min_pu, c.q_max_pu
        )

    def _p_ac_cap_w(self, ctx: StepContext) -> float:
        ac = self.bus_of(ctx, "ac")
        q = abs(self.q_cmd_pu(ctx)) * ac.base.s_base_va
        s_ac_max = SQ3 * ac.v_v * self.cfg.i_ac_max_a * self.overload_ratio()
        return math.sqrt(max(0.0, s_ac_max * s_ac_max - q * q))

    def forward_cap_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        dc, ac = self.bus_of(ctx, "dc"), self.bus_of(ctx, "ac")
        s = ac.base.s_base_va
        p_static = max(0.0, c.p_max_pu * self.overload_ratio() * s)
        p_ac = self._p_ac_cap_w(ctx)
        p_dc = p_static
        for _ in range(3):
            p_dc = self.eta_dir(ctx, p_dc, True) * dc.v_v * c.i_dc_max_a
        return max(0.0, min(p_static, p_ac, p_dc) / s)

    def reverse_cap_pu(self, ctx: StepContext) -> float:
        """Rectifier limit (pu of S_ac, magnitude of the AC input); 0 if p_min >= 0."""
        c = self.cfg
        if c.p_min_pu >= 0.0:
            return 0.0
        dc, ac = self.bus_of(ctx, "dc"), self.bus_of(ctx, "ac")
        s = ac.base.s_base_va
        p_dc_out = dc.v_v * c.i_dc_max_a
        p_ac_in = self.p_other(ctx, "dc", -p_dc_out) if p_dc_out < 1.0e15 else INF
        p_static = abs(c.p_min_pu) * self.overload_ratio() * s
        return max(0.0, min(p_static, self._p_ac_cap_w(ctx), p_ac_in) / s)

    def window_blocked(self, ctx: StepContext) -> bool:
        c = self.cfg
        dc, ac = self.bus_of(ctx, "dc").v_pu, self.bus_of(ctx, "ac").v_pu
        inside = c.v_dc_min_pu <= dc <= c.v_dc_max_pu and c.v_ac_min_pu <= ac <= c.v_ac_max_pu
        return c.interlock_voltage_windows and not inside

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s = self.bus_of(ctx, "ac").base.s_base_va
        if self.window_blocked(ctx):
            lo = hi = 0.0
        else:
            lo_r, hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
            hi = min(c.p_max_pu * self.overload_ratio(), hi_r, self.forward_cap_pu(ctx))
            lo = max(c.p_min_pu * self.overload_ratio(), lo_r)
            if c.p_min_pu < 0.0:
                lo = max(lo, -self.reverse_cap_pu(ctx))
            lo = min(lo, hi)
        return {
            "dc": PortCapability(-INF, INF),
            "ac": PortCapability(
                -hi * s,
                -lo * s,
                -c.q_max_pu * s,
                -c.q_min_pu * s,
                i_max_a=c.i_ac_max_a * self.overload_ratio(),
            ),
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        s = self.bus_of(ctx, "ac").base.s_base_va
        p = super().reference(ctx).p_w
        if self.cfg.tau_p_s > 0.0:
            p = first_order_lag(-self.p_prev_pu * s, p, self.cfg.tau_p_s, ctx.ramp_dt_s)
        return PortFlow(p, -self.q_cmd_pu(ctx) * s)

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        dc, ac = self.bus_of(ctx, "dc"), self.bus_of(ctx, "ac")
        s = ac.base.s_base_va
        d_pu, q_pu = -flows["ac"].p_w / s, -flows["ac"].q_var / s
        p_dc, p_ac = flows["dc"].p_w, flows["ac"].p_w
        if self.mode is Mode.VF:
            omega = c.omega0_rad_per_s - c.k_omega * d_pu
            v_cmd = clamp(c.v_ac0_pu - c.k_v * q_pu, c.v_ac_min_pu, c.v_ac_max_pu)
        else:
            omega = 2.0 * math.pi * (ac.f_hz or c.omega0_rad_per_s / (2.0 * math.pi))
            v_cmd = clamp(self.v_ref_pu, c.v_ac_min_pu, c.v_ac_max_pu)
        if p_dc > 0.0:
            eta = max(0.0, -p_ac / p_dc)
        elif p_ac > 0.0:
            eta = max(0.0, -p_dc / p_ac)
        else:
            eta = 1.0
        i_ac = ac.current_a(flows["ac"])
        ratio = max(abs(d_pu) / c.p_max_pu if c.p_max_pu > 0.0 else 0.0, i_ac / c.i_ac_max_a)
        extra = {
            "eta": eta,
            "I_ac_A": i_ac,
            "I_dc_A": dc.current_a(flows["dc"]),
            "S_ac_VA": flows["ac"].s_va,
            "p_cap_forward_pu": self.forward_cap_pu(ctx),
            "p_cap_reverse_pu": self.reverse_cap_pu(ctx),
            "f_cmd_hz": omega / (2.0 * math.pi),
            "v_ac_cmd_pu": v_cmd,
            "flag_dc_window_ok": float(c.v_dc_min_pu <= dc.v_pu <= c.v_dc_max_pu),
            "flag_ac_window_ok": float(c.v_ac_min_pu <= ac.v_pu <= c.v_ac_max_pu),
            "flag_v_window_limit": float(self.window_blocked(ctx)),
            "flag_overload_limit": float(
                self.overload is not None and self.overload.ratio() <= 1.0 and ratio >= 1.0 - 1e-9
            ),
            "overload_budget_s": self.overload.budget_s if self.overload is not None else 0.0,
        }
        if self.overload is not None:
            self.overload.update(ratio, dt_s)
        self.p_prev_pu = d_pu
        self.q_prev_pu = q_pu
        return self.finish_metrics(ctx, flows, extra)

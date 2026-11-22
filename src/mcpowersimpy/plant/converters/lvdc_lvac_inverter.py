"""DC -> AC inverter (v1 contract; D4.2 Sec. 4.2.3, L1 power port). Forward only.

Ports ``dc`` (DC) and ``ac`` (AC); with D = -P_ac / S_ac (pu delivered to the AC bus):

    P_dc = -P_ac / eta(|P_ac|),   eta default 0.97
    max(p_min, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_ac, D_dc)
    D_ac = sqrt((sqrt(3) V_ac I_ac,max)^2 - Q^2) / S_ac,   D_dc = eta V_dc I_dc,max / S_ac

(D_dc with three fixed-point iterations, Q = q_cmd S_ac, as in v0.1). Reactive power delivered
to the AC bus: in mode ``P`` it follows q_cmd = q_prev + clip(q_ref - q_prev, +-rho_q dt) within
[q_min, q_max]; in mode ``Vf`` (forms the AC bus) it is the island's reactive balance.
Grid-forming droop metrics in ``Vf``: omega = omega0 - k_omega D, v = v_ac0 - k_v q.
``docs/modules/lvdc_lvac_inverter.md``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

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
from mcpowersimpy.plant.common import INF, EtaTwoPortBase, clamp, ramp_window
from mcpowersimpy.plant.efficiency_config import EfficiencySpec

SQ3 = math.sqrt(3.0)


class InverterParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    p_min_pu: float = Field(0.0, ge=0.0)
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
    i_ac_max_a: float = Field(1.0e12, gt=0.0)
    i_dc_max_a: float = Field(1.0e12, gt=0.0)
    p_init_pu: float = 0.0
    q_init_pu: float | None = None
    omega0_rad_per_s: float = Field(2.0 * math.pi * 50.0, gt=0.0)
    k_omega: float = 0.0
    k_v: float = 0.0
    v_ac0_pu: float = Field(1.0, gt=0.0)


@register_unit(InverterParams)
class LvdcLvacInverter(EtaTwoPortBase):
    category = Category.CONVERTER
    ports = (PortSpec("dc", PortKind.DC), PortSpec("ac", PortKind.AC))
    modes = frozenset({Mode.P, Mode.VF, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "ac"
    reference_port = "ac"
    in_port = "dc"
    out_port = "ac"
    default_eta = 0.97
    extra_channels = (
        "eta", "I_ac_A", "I_dc_A", "S_ac_VA", "p_cap_forward_pu", "f_cmd_hz", "v_ac_cmd_pu",
        "flag_dc_window_ok", "flag_ac_window_ok",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = InverterParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency)
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu

    def q_cmd_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        return clamp(clamp(clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu), lo, hi),
                     c.q_min_pu, c.q_max_pu)

    def forward_cap_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        dc, ac = self.bus_of(ctx, "dc"), self.bus_of(ctx, "ac")
        s = ac.base.s_base_va
        p_static = max(0.0, c.p_max_pu * s)
        q = abs(self.q_cmd_pu(ctx)) * s
        s_ac_max = SQ3 * ac.v_v * c.i_ac_max_a
        p_ac = math.sqrt(max(0.0, s_ac_max * s_ac_max - q * q))
        p_dc = p_static
        for _ in range(3):
            p_dc = self.eta_axis(ctx, p_dc) * dc.v_v * c.i_dc_max_a
        return max(0.0, min(p_static, p_ac, p_dc) / s)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s = self.bus_of(ctx, "ac").base.s_base_va
        lo_r, hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
        hi = min(c.p_max_pu, hi_r, self.forward_cap_pu(ctx))
        lo = min(max(c.p_min_pu, lo_r), hi)
        return {
            "dc": PortCapability(-INF, INF),
            "ac": PortCapability(-hi * s, -lo * s, -c.q_max_pu * s, -c.q_min_pu * s,
                                 i_max_a=c.i_ac_max_a),
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        s = self.bus_of(ctx, "ac").base.s_base_va
        return PortFlow(super().reference(ctx).p_w, -self.q_cmd_pu(ctx) * s)

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        dc, ac = self.bus_of(ctx, "dc"), self.bus_of(ctx, "ac")
        s = ac.base.s_base_va
        d_pu, q_pu = -flows["ac"].p_w / s, -flows["ac"].q_var / s
        p_dc = flows["dc"].p_w
        if self.mode is Mode.VF:
            omega = c.omega0_rad_per_s - c.k_omega * d_pu
            v_cmd = clamp(c.v_ac0_pu - c.k_v * q_pu, c.v_ac_min_pu, c.v_ac_max_pu)
        else:
            omega = 2.0 * math.pi * (ac.f_hz or c.omega0_rad_per_s / (2.0 * math.pi))
            v_cmd = clamp(self.v_ref_pu, c.v_ac_min_pu, c.v_ac_max_pu)
        extra = {
            "eta": (-flows["ac"].p_w / p_dc) if p_dc > 0.0 else 1.0,
            "I_ac_A": ac.current_a(flows["ac"]),
            "I_dc_A": dc.current_a(flows["dc"]),
            "S_ac_VA": flows["ac"].s_va,
            "p_cap_forward_pu": self.forward_cap_pu(ctx),
            "f_cmd_hz": omega / (2.0 * math.pi),
            "v_ac_cmd_pu": v_cmd,
            "flag_dc_window_ok": float(c.v_dc_min_pu <= dc.v_pu <= c.v_dc_max_pu),
            "flag_ac_window_ok": float(c.v_ac_min_pu <= ac.v_pu <= c.v_ac_max_pu),
        }
        self.p_prev_pu = d_pu
        self.q_prev_pu = q_pu
        return self.finish_metrics(ctx, flows, extra)

"""Active front-end AC -> DC converter (v1 contract; D4.2 Sec. 4.2.1, L1 power port).

Ports ``ac`` (AC) and ``dc`` (DC); rectifier direction ac -> dc. Equations unchanged from v0.1
(``docs/modules/afe_mvac_mvdc_converter.md``):

    P_ac = -P_dc / eta(|P_dc|)            (P_dc <= 0: power delivered to the DC bus)
    Q_ac = q_cmd * S_ac                   (reactive power drawn from the AC bus, bookkeeping)
    q_cmd = clip(q_prev + clip(q_ref - q_prev, +-rho_q dt), q_min, q_max)   [pu of S_ac]
    I_ac = sqrt(P_ac^2 + Q_ac^2) / (sqrt(3) V_ll),  V_ll = ac_voltage_ll_v_nom

Output limit (pu of S_dc, D = -P_dc / S_dc):

    max(p_min, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_I)

D_I: AC current limit, from P_in,max = sqrt((sqrt(3) V_ll I_ac,max)^2 - Q_ac^2) and
D_I = eta(D_I) * P_in,max (three fixed-point iterations, as in v0.1).
Modes ``P`` (reference at dc), ``Vdc`` (regulates dc), ``standby``.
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


class AFEParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    p_min_pu: float = Field(0.0, ge=0.0)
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
    p_init_pu: float = 0.0
    q_init_pu: float | None = None


@register_unit(AFEParams)
class AFEMvacMvdcConverter(EtaTwoPortBase):
    category = Category.CONVERTER
    ports = (PortSpec("ac", PortKind.AC), PortSpec("dc", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc"
    reference_port = "dc"
    in_port = "ac"
    out_port = "dc"
    extra_channels = (
        "eta", "I_ac_A", "S_ac_VA", "q_cmd_pu", "p_cap_current_pu",
        "flag_current_limit", "flag_vdc_window_ok",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = AFEParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency)
        self.p_prev_pu = c.p_init_pu
        self.q_prev_pu = c.q_ref_pu if c.q_init_pu is None else c.q_init_pu

    # -- helpers -------------------------------------------------------------------------------

    def v_ll_v(self, ctx: StepContext) -> float:
        nom = self.cfg.ac_voltage_ll_v_nom
        return nom if nom is not None else self.bus_of(ctx, "ac").base.v_base_v

    def q_cmd_pu(self, ctx: StepContext) -> float:
        c = self.cfg
        lo, hi = ramp_window(self.q_prev_pu, c.ramp_q_pu_per_s, ctx.ramp_dt_s)
        q_req = clamp(c.q_ref_pu, c.q_min_pu, c.q_max_pu)
        return clamp(clamp(q_req, lo, hi), c.q_min_pu, c.q_max_pu)

    def q_ac_var(self, ctx: StepContext) -> float:
        return self.q_cmd_pu(ctx) * self.bus_of(ctx, "ac").base.s_base_va

    def current_cap_pu(self, ctx: StepContext) -> float:
        """D_I: output limit from the AC current limit (v0.1 available_output_power_pu)."""
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        p_static_w = max(0.0, self.cfg.p_max_pu * s_dc)
        q = abs(self.q_ac_var(ctx))
        s_max = SQ3 * self.v_ll_v(ctx) * self.cfg.i_ac_max_a
        p_in_cap = math.sqrt(max(0.0, s_max * s_max - q * q))
        p_out = min(p_static_w, p_in_cap)
        for _ in range(3):
            p_out = min(p_static_w, self.eta_axis(ctx, p_out) * p_in_cap)
        return max(0.0, p_out / s_dc)

    def q_at(self, ctx: StepContext, port: str, given: str, flow: PortFlow) -> float:
        return self.q_ac_var(ctx) if port == "ac" else 0.0

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s_dc = self.bus_of(ctx, "dc").base.s_base_va
        lo_r, hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
        hi = min(c.p_max_pu, hi_r, self.current_cap_pu(ctx))
        lo = min(max(c.p_min_pu, lo_r), hi)
        return {
            "ac": PortCapability(-INF, INF, -INF, INF),
            "dc": PortCapability(-hi * s_dc, -lo * s_dc),
        }

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        out = super().transfer(ctx, port, flow)
        if port == "ac":  # Q at the AC port is set by the converter, not by the caller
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
        v_dc = self.bus_of(ctx, "dc").v_pu
        extra = {
            "eta": (-p_dc / p_ac) if p_ac > 0.0 else 1.0,
            "I_ac_A": s_ac / max(SQ3 * self.v_ll_v(ctx), 1.0e-9),
            "S_ac_VA": s_ac,
            "q_cmd_pu": self.q_cmd_pu(ctx),
            "p_cap_current_pu": cap,
            "flag_current_limit": float(
                c.i_ac_max_a < 1.0e11 and cap < c.p_max_pu - 1e-12 and d_pu >= cap - 1e-9
            ),
            "flag_vdc_window_ok": float(c.vdc_min_pu <= v_dc <= c.vdc_max_pu),
        }
        self.p_prev_pu = d_pu
        self.q_prev_pu = extra["q_cmd_pu"]
        return self.finish_metrics(ctx, flows, extra)

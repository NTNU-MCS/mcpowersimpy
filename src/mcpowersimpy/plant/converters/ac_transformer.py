"""Two-winding AC transformer (v1 contract; D4.2 Sec. 4.6, averaged power model). Passive.

Ports ``primary`` and ``secondary`` (AC). Losses (unchanged from v0.1,
``docs/modules/ac_transformer.md``), with S_s = sqrt(P_s^2 + Q_s^2) at the secondary:

    P_core = P_core,nom * v_primary^2      (P_core,nom = core_loss_w, or g_core_pu * S_rating;
                                            0 at zero flow if include_core_loss_when_idle = false)
    P_cu   = k_cu(T) * r_pu * (S_s / S_rating)^2 * S_rating
    k_cu(T) = (1 + alpha_cu (T - 20)) / (1 + alpha_cu (75 - 20))
    P_primary + P_secondary = P_core + P_cu,   Q_primary = -Q_secondary (bookkeeping)

Given P_primary, P_secondary solves a P_s^2 - P_s + (P_core + a Q_s^2 - P_primary) = 0 with
a = k_cu r_pu / S_rating (root near -P_primary). Passive: the network sets the flows; the
forward limit of v0.1 (static p_max, secondary and primary current limits) and p_min are
reported as capability violations, not enforced. Ratio, tap, phase shift and the estimated
voltage drop dv = r p + x q are metrics. Mode ``passive`` or ``off`` (open).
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
from mcpowersimpy.plant.common import INF, PlantUnit

SQ3 = math.sqrt(3.0)


class AcTransformerParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_min_pu: float = Field(0.0, ge=0.0)
    p_max_pu: float = Field(1.0, ge=0.0)
    q_min_pu: float = -1.0e9
    q_max_pu: float = 1.0e9
    s_rating_va: float | None = Field(None, gt=0.0)
    core_loss_w: float | None = Field(None, ge=0.0)
    g_core_pu: float | None = Field(None, ge=0.0)
    include_core_loss_when_idle: bool = True
    r_pu: float = Field(0.0, ge=0.0)
    x_pu: float = Field(0.0, ge=0.0)
    alpha_cu_per_c: float = Field(0.00393, ge=0.0)
    winding_temp_c: float = 75.0
    i_primary_max_a: float = Field(1.0e12, gt=0.0)
    i_secondary_max_a: float = Field(1.0e12, gt=0.0)
    tap_index: float = 0.0
    tap_step_pu: float = 0.0
    phase_shift_deg: float = 0.0


@register_unit(AcTransformerParams)
class AcTransformer(PlantUnit):
    category = Category.CONVERTER
    ports = (PortSpec("primary", PortKind.AC), PortSpec("secondary", PortKind.AC))
    modes = frozenset({Mode.PASSIVE, Mode.OFF})
    default_mode = Mode.PASSIVE
    extra_channels = (
        "eta", "P_core_W", "P_cu_W", "I_primary_A", "I_secondary_A", "actual_ratio",
        "v_ideal_secondary_pu", "v_drop_est_pu", "p_cap_forward_pu",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cfg = AcTransformerParams.model_validate(self.params)
        self.p_out_prev_pu = 0.0

    # -- loss model ----------------------------------------------------------------------------

    def s_rating_va(self, ctx: StepContext) -> float:
        r = self.cfg.s_rating_va
        return r if r is not None else self.bus_of(ctx, "secondary").base.s_base_va

    def k_cu(self) -> float:
        a, t = self.cfg.alpha_cu_per_c, self.cfg.winding_temp_c
        return max(0.0, (1.0 + a * (t - 20.0)) / max(1.0 + a * 55.0, 1.0e-12))

    def core_loss_w(self, ctx: StepContext) -> float:
        c = self.cfg
        if c.core_loss_w is not None:
            nom = c.core_loss_w
        elif c.g_core_pu is not None:
            nom = c.g_core_pu * self.s_rating_va(ctx)
        else:
            nom = 0.0
        if not c.include_core_loss_when_idle and abs(self.p_out_prev_pu) <= 1.0e-12:
            return 0.0
        v = self.bus_of(ctx, "primary").v_pu
        return max(0.0, nom * v * v)

    def _a(self, ctx: StepContext) -> float:
        return self.k_cu() * self.cfg.r_pu / self.s_rating_va(ctx)

    def copper_loss_w(self, ctx: StepContext, p_s: float, q_s: float) -> float:
        return self._a(ctx) * (p_s * p_s + q_s * q_s)

    def forward_cap_w(self, ctx: StepContext) -> float:
        """v0.1 _power_caps_forward_w with q_out = 0."""
        c = self.cfg
        prim, sec = self.bus_of(ctx, "primary"), self.bus_of(ctx, "secondary")
        p_static = max(0.0, c.p_max_pu * sec.base.s_base_va)
        p_out_i = SQ3 * sec.v_v * c.i_secondary_max_a
        s_in_max = SQ3 * prim.v_v * c.i_primary_max_a
        p_in_i = p_static
        for _ in range(4):
            p_in = p_in_i + self.core_loss_w(ctx) + self.copper_loss_w(ctx, p_in_i, 0.0)
            if p_in <= s_in_max:
                break
            p_in_i = max(0.0, p_in_i * s_in_max / max(p_in, 1.0e-9))
        return min(p_static, p_out_i, p_in_i)

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s = self.bus_of(ctx, "secondary").base.s_base_va
        cap = self.forward_cap_w(ctx)
        return {
            "primary": PortCapability(-INF, INF, -INF, INF, i_max_a=c.i_primary_max_a),
            "secondary": PortCapability(
                -cap, -min(c.p_min_pu * s, cap), -c.q_max_pu * s, -c.q_min_pu * s,
                i_max_a=c.i_secondary_max_a,
            ),
        }

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        core = self.core_loss_w(ctx)
        if port == "secondary":
            p_s, q_s = flow.p_w, flow.q_var
            p_p = -p_s + core + self.copper_loss_w(ctx, p_s, q_s)
            return {"primary": PortFlow(p_p, -q_s), "secondary": flow}
        if port != "primary":
            raise KeyError(port)
        p_p, q_s = flow.p_w, -flow.q_var
        a = self._a(ctx)
        c0 = core + a * q_s * q_s - p_p
        if a == 0.0:
            p_s = c0
        else:
            disc = max(0.0, 1.0 - 4.0 * a * c0)
            p_s = 2.0 * c0 / (1.0 + math.sqrt(disc))
        return {"primary": flow, "secondary": PortFlow(p_s, q_s)}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        prim, sec = self.bus_of(ctx, "primary"), self.bus_of(ctx, "secondary")
        p_s, q_s = flows["secondary"].p_w, flows["secondary"].q_var
        p_p = flows["primary"].p_w
        s_rat = self.s_rating_va(ctx)
        p_out, q_out = -p_s, -q_s
        ratio = sec.base.v_base_v / max(prim.base.v_base_v, 1.0e-9)
        actual = ratio * (1.0 + c.tap_step_pu * c.tap_index)
        v_ideal = actual * prim.v_v / max(sec.base.v_base_v, 1.0e-9)
        extra = {
            "eta": p_out / p_p if p_out > 1.0e-12 and p_p > 0.0 else 1.0,
            "P_core_W": self.core_loss_w(ctx),
            "P_cu_W": self.copper_loss_w(ctx, p_s, q_s),
            "I_primary_A": prim.current_a(flows["primary"]),
            "I_secondary_A": sec.current_a(flows["secondary"]),
            "actual_ratio": actual,
            "v_ideal_secondary_pu": v_ideal,
            "v_drop_est_pu": c.r_pu * p_out / s_rat + c.x_pu * q_out / s_rat,
            "p_cap_forward_pu": self.forward_cap_w(ctx) / sec.base.s_base_va,
        }
        self.p_out_prev_pu = p_out / sec.base.s_base_va
        return self.finish_metrics(ctx, flows, extra)

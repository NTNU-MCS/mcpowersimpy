"""Dual active bridge DC/DC converter (v1 contract; D4.2 Sec. 4.2.2, averaged power model).

Ports ``mv`` and ``lv``; forward flow mv -> lv. Equations unchanged from v0.1
(``docs/modules/dab_mvdc_lvdc_converter.md``), with p = -P_lv / S_lv (pu, positive forward):

    p = k_l * v_mv * v_lv * phi(delta),   phi(delta) = delta (1 - |delta| / pi)
    P_mv = -P_lv / eta(|P_lv|)  (forward),   P_mv = -eta(|P_lv|) * P_lv  (reverse)

Window of p for one step: intersection of the static limits [p_min, p_max], the power ramp
p_prev +- rho_p dt, the phase-shift window phi over delta_prev +- rho_delta dt (within
+-delta_max), and the current limits of v0.1 (forward: v_lv I_lv,max and eta v_mv I_mv,max;
reverse: v_lv I_lv,max and v_mv I_mv,max / eta; three fixed-point iterations each).
After the step delta = phi^-1(p / (k_l v_mv v_lv)).
Modes ``P`` (reference at lv), ``Vdc`` (regulates lv), ``standby``. The v0.1 LV voltage PI mode
is replaced by ``Vdc``: at L1 the bus is held at the setpoint, so the PI error is zero.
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

PHI_MAX = 0.25 * math.pi


def phi(delta: float) -> float:
    d = clamp(delta, -math.pi, math.pi)
    a = abs(d)
    return math.copysign(a * (1.0 - a / math.pi), d)


def phi_inv(y: float) -> float:
    """Inverse of phi on the principal branch |delta| <= pi/2."""
    y = clamp(y, -PHI_MAX, PHI_MAX)
    s = abs(y)
    if s <= 1.0e-12:
        return 0.0
    return math.copysign(0.5 * math.pi * (1.0 - math.sqrt(max(0.0, 1.0 - 4.0 * s / math.pi))), y)


class DABParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    p_min_pu: float = Field(-1.0, le=0.0)
    p_max_pu: float = Field(1.0, ge=0.0)
    k_l: float = Field(4.0 / math.pi, gt=0.0)
    delta_max_rad: float = Field(0.45 * math.pi, gt=0.0, le=0.5 * math.pi)
    ramp_delta_rad_per_s: float = Field(1.0e12, ge=0.0)
    ramp_p_pu_per_s: float = Field(1.0e12, ge=0.0)
    v_mv_min_pu: float = 0.90
    v_mv_max_pu: float = 1.10
    v_lv_min_pu: float = 0.90
    v_lv_max_pu: float = 1.10
    i_mv_max_a: float = Field(1.0e12, gt=0.0)
    i_lv_max_a: float = Field(1.0e12, gt=0.0)
    p_init_pu: float = 0.0
    delta_init_rad: float = 0.0


@register_unit(DABParams)
class DABMvdcLvdcConverter(EtaTwoPortBase):
    category = Category.CONVERTER
    ports = (PortSpec("mv", PortKind.DC), PortSpec("lv", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "lv"
    reference_port = "lv"
    in_port = "mv"
    out_port = "lv"
    extra_channels = (
        "eta", "I_in_A", "I_out_A", "V_in_V", "V_out_V", "delta_rad", "p_cap_forward_pu",
        "p_cap_reverse_pu", "flag_mv_window_ok", "flag_lv_window_ok",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = DABParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency)
        self.p_prev_pu = c.p_init_pu
        self.delta_prev_rad = c.delta_init_rad

    def _gain(self, ctx: StepContext) -> float:
        return self.cfg.k_l * self.bus_of(ctx, "mv").v_pu * self.bus_of(ctx, "lv").v_pu

    def _eta_pu(self, ctx: StepContext, p_pu: float) -> float:
        return self.eta_axis(ctx, p_pu * self.bus_of(ctx, "lv").base.s_base_va)

    def forward_cap_pu(self, ctx: StepContext) -> float:
        """v0.1 available_output_power_pu."""
        c = self.cfg
        mv, lv = self.bus_of(ctx, "mv"), self.bus_of(ctx, "lv")
        s = lv.base.s_base_va
        p_static = max(0.0, c.p_max_pu * s)
        p_lv = lv.v_v * c.i_lv_max_a
        p_mv = p_static
        for _ in range(3):
            p_mv = self._eta_pu(ctx, p_mv / s) * mv.v_v * c.i_mv_max_a
        p_delta = abs(self._gain(ctx) * phi(c.delta_max_rad)) * s
        return max(0.0, min(p_static, p_lv, p_mv, p_delta) / s)

    def reverse_cap_pu(self, ctx: StepContext) -> float:
        """v0.1 available_reverse_output_abs_pu."""
        c = self.cfg
        mv, lv = self.bus_of(ctx, "mv"), self.bus_of(ctx, "lv")
        s = lv.base.s_base_va
        p_static = max(0.0, abs(c.p_min_pu) * s)
        p_lv = lv.v_v * c.i_lv_max_a
        p_mv = p_static
        for _ in range(3):
            p_mv = mv.v_v * c.i_mv_max_a / max(self._eta_pu(ctx, p_mv / s), 1.0e-9)
        p_delta = abs(self._gain(ctx) * phi(c.delta_max_rad)) * s
        return max(0.0, min(p_static, p_lv, p_mv, p_delta) / s)

    def window_pu(self, ctx: StepContext) -> tuple[float, float]:
        c = self.cfg
        g = self._gain(ctx)
        d_lo, d_hi = ramp_window(self.delta_prev_rad, c.ramp_delta_rad_per_s, ctx.ramp_dt_s)
        d_lo, d_hi = max(d_lo, -c.delta_max_rad), min(d_hi, c.delta_max_rad)
        p_lo_r, p_hi_r = ramp_window(self.p_prev_pu, c.ramp_p_pu_per_s, ctx.ramp_dt_s)
        hi = min(c.p_max_pu, self.forward_cap_pu(ctx), p_hi_r, g * phi(d_hi))
        lo = max(c.p_min_pu, -self.reverse_cap_pu(ctx), p_lo_r, g * phi(d_lo))
        return min(lo, hi), hi

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        s = self.bus_of(ctx, "lv").base.s_base_va
        lo, hi = self.window_pu(ctx)
        return {"mv": PortCapability(-INF, INF), "lv": PortCapability(-hi * s, -lo * s)}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        s = self.bus_of(ctx, "lv").base.s_base_va
        p_pu = -flows["lv"].p_w / s
        delta = clamp(phi_inv(p_pu / max(self._gain(ctx), 1.0e-9)), -c.delta_max_rad,
                      c.delta_max_rad)
        a, b = flows["mv"].p_w, flows["lv"].p_w
        big, small = max(abs(a), abs(b)), min(abs(a), abs(b))
        mv, lv = self.bus_of(ctx, "mv"), self.bus_of(ctx, "lv")
        extra = {
            "eta": small / big if big > 0.0 else 1.0,
            "I_in_A": mv.current_a(flows["mv"]),
            "I_out_A": lv.current_a(flows["lv"]),
            "V_in_V": mv.v_v,
            "V_out_V": lv.v_v,
            "delta_rad": delta,
            "p_cap_forward_pu": self.forward_cap_pu(ctx),
            "p_cap_reverse_pu": self.reverse_cap_pu(ctx),
            "flag_mv_window_ok": float(c.v_mv_min_pu <= mv.v_pu <= c.v_mv_max_pu),
            "flag_lv_window_ok": float(c.v_lv_min_pu <= lv.v_pu <= c.v_lv_max_pu),
        }
        self.p_prev_pu = p_pu
        self.delta_prev_rad = delta
        return self.finish_metrics(ctx, flows, extra)

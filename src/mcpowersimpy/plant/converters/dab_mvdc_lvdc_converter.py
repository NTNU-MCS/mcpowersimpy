"""Dual active bridge DC/DC converter (v1 contract; D4.2 Sec. 4.2.2, averaged power model).

Ports ``mv`` and ``lv``; forward flow mv -> lv. With p = -P_lv / S_lv (pu, positive forward)
(``docs/modules/dab_mvdc_lvdc_converter.md``):

    p = k_l * v_mv * v_lv * phi(delta),   phi(delta) = delta (1 - |delta| / pi)

Losses at the axis port (default lv, power):

    efficiency curve (reference model):  P_mv = -P_lv / eta(|P_lv|)  (forward),  -eta(|P_lv|) P_lv (reverse)
    D4.2 loss fit (``quadratic_loss``):  p_loss = b0 + b1 |p_dab| + b2 p_dab^2 with p_dab = p
        (ideal transferred power at the LV port), P_mv = -P_lv + p_loss; the MV current is
        i_mv = (p_dab + p_loss) / v_mv and the LV current i_lv = p_dab / v_lv (D4.2 writes
        eta p_dab / v_lv, which counts the loss twice; see docs/d42_deviations.md). Signs
        invert with delta < 0, so the loss is taken at the LV-side power in both directions.

Window of p for one step: intersection of the static limits [p_min, p_max], the power ramp
p_prev +- rho_p dt, the phase-shift window phi over delta_prev +- rho_delta dt (within
+-delta_max), and the current limits (forward: v_lv I_lv,max and eta v_mv I_mv,max; reverse:
v_lv I_lv,max and v_mv I_mv,max / eta; three fixed-point iterations each, as in the reference model). ISOP
stack of ``n_modules`` modules (series on MV, parallel on LV): I_mv,max = min(i_mv_max_a,
i_mv_module_max_a), I_lv,max = min(i_lv_max_a, n_modules i_lv_module_max_a). Optional
interlock: with ``interlock_voltage_windows`` the window collapses to zero while v_mv or v_lv is
outside its window. Phase-shift dynamics in mode ``P`` (D4.2 first-order lag on delta, exact
discretisation, ``tau_delta_s``; default 0):

    delta* = clip(phi^-1(p* / (k_l v_mv v_lv)), +-delta_max)
    delta  = delta* + (delta_prev - delta*) exp(-dt / tau_delta)

After the step delta = phi^-1(p / (k_l v_mv v_lv)).
Modes ``P`` (reference at lv), ``Vdc`` (regulates lv by default; also used when the DAB holds
the LVDC bus while the hub converter is in standby), ``standby``. With ``regulated_port: mv``
(scenario unit field or the ``port`` of a mode event, WP4) the DAB in ``Vdc`` holds the MVDC bus
from the LVDC side, as in D4.2 Table 2 (GFM start, step 4); its window at lv is mapped through
the loss model to mv (``EtaTwoPortBase.limited_capability``). The reference-model LV voltage PI mode is
replaced by ``Vdc``: at L1 the bus is held at the setpoint, so the PI error is zero. The LV
capacitor is planned for v1.1.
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
from mcpowersimpy.plant.converters.dcdc_converter import check_axis_quantity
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


class DABAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: Literal["mv", "lv"] = "lv"
    quantity: Literal["power", "current"] = "power"


class DABParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: DABAxis = Field(default_factory=DABAxis)
    n_modules: int = Field(1, ge=1)
    i_mv_module_max_a: float = Field(1.0e12, gt=0.0)
    i_lv_module_max_a: float = Field(1.0e12, gt=0.0)
    tau_delta_s: float = Field(0.0, ge=0.0)
    interlock_voltage_windows: bool = False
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

    @model_validator(mode="after")
    def _axis(self) -> DABParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        return self


@register_unit(DABParams)
class DABMvdcLvdcConverter(EtaTwoPortBase):
    category = Category.CONVERTER
    rating_port = "lv"
    ports = (PortSpec("mv", PortKind.DC), PortSpec("lv", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "lv"
    balancing_ports = ("lv", "mv")  # Vdc on mv holds MVDC (D4.2 Table 2, GFM)
    reference_port = "lv"
    in_port = "mv"
    out_port = "lv"
    extra_channels = (
        "eta",
        "I_in_A",
        "I_out_A",
        "V_in_V",
        "V_out_V",
        "delta_rad",
        "p_cap_forward_pu",
        "p_cap_reverse_pu",
        "flag_mv_window_ok",
        "flag_lv_window_ok",
        "flag_v_window_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = DABParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.p_prev_pu = c.p_init_pu
        self.delta_prev_rad = c.delta_init_rad

    def _gain(self, ctx: StepContext) -> float:
        return self.cfg.k_l * self.bus_of(ctx, "mv").v_pu * self.bus_of(ctx, "lv").v_pu

    def _eta_pu(self, ctx: StepContext, p_pu: float, forward: bool = True) -> float:
        return self.eta_dir(ctx, p_pu * self.bus_of(ctx, "lv").base.s_base_va, forward)

    @property
    def i_mv_max_a(self) -> float:
        """MV current limit of the ISOP stack (series modules carry the same current)."""
        return min(self.cfg.i_mv_max_a, self.cfg.i_mv_module_max_a)

    @property
    def i_lv_max_a(self) -> float:
        """LV current limit of the ISOP stack (parallel modules share the current)."""
        return min(self.cfg.i_lv_max_a, self.cfg.n_modules * self.cfg.i_lv_module_max_a)

    def forward_cap_pu(self, ctx: StepContext) -> float:
        """Reference-model ``available_output_power_pu``."""
        c = self.cfg
        mv, lv = self.bus_of(ctx, "mv"), self.bus_of(ctx, "lv")
        s = lv.base.s_base_va
        p_static = max(0.0, c.p_max_pu * s)
        p_lv = lv.v_v * self.i_lv_max_a
        p_mv = p_static
        for _ in range(3):
            p_mv = self._eta_pu(ctx, p_mv / s) * mv.v_v * self.i_mv_max_a
        p_delta = abs(self._gain(ctx) * phi(c.delta_max_rad)) * s
        return max(0.0, min(p_static, p_lv, p_mv, p_delta) / s)

    def reverse_cap_pu(self, ctx: StepContext) -> float:
        """Reference-model ``available_reverse_output_abs_pu``."""
        c = self.cfg
        mv, lv = self.bus_of(ctx, "mv"), self.bus_of(ctx, "lv")
        s = lv.base.s_base_va
        p_static = max(0.0, abs(c.p_min_pu) * s)
        p_lv = lv.v_v * self.i_lv_max_a
        p_mv = p_static
        for _ in range(3):
            p_mv = mv.v_v * self.i_mv_max_a / max(self._eta_pu(ctx, p_mv / s, False), 1.0e-9)
        p_delta = abs(self._gain(ctx) * phi(c.delta_max_rad)) * s
        return max(0.0, min(p_static, p_lv, p_mv, p_delta) / s)

    def window_blocked(self, ctx: StepContext) -> bool:
        c = self.cfg
        mv, lv = self.bus_of(ctx, "mv").v_pu, self.bus_of(ctx, "lv").v_pu
        inside = c.v_mv_min_pu <= mv <= c.v_mv_max_pu and c.v_lv_min_pu <= lv <= c.v_lv_max_pu
        return c.interlock_voltage_windows and not inside

    def reference(self, ctx: StepContext) -> PortFlow:
        ref = super().reference(ctx)
        c = self.cfg
        if c.tau_delta_s <= 0.0:
            return ref
        s = self.bus_of(ctx, "lv").base.s_base_va
        g = max(self._gain(ctx), 1.0e-9)
        d_star = clamp(phi_inv(-ref.p_w / s / g), -c.delta_max_rad, c.delta_max_rad)
        delta = first_order_lag(self.delta_prev_rad, d_star, c.tau_delta_s, ctx.ramp_dt_s)
        return PortFlow(-g * phi(delta) * s)

    def window_pu(self, ctx: StepContext) -> tuple[float, float]:
        c = self.cfg
        if self.window_blocked(ctx):
            return 0.0, 0.0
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
        delta = clamp(
            phi_inv(p_pu / max(self._gain(ctx), 1.0e-9)), -c.delta_max_rad, c.delta_max_rad
        )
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
            "flag_v_window_limit": float(self.window_blocked(ctx)),
        }
        self.p_prev_pu = p_pu
        self.delta_prev_rad = delta
        return self.finish_metrics(ctx, flows, extra)

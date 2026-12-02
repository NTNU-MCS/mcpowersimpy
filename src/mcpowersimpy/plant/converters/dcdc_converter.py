"""Non-isolated DC/DC converter and DC hub section (v1 contract; D4.2 Sec. 4.3.1).

Ports ``dc_in`` and ``dc_out``; forward flow is dc_in -> dc_out (for a DC hub: battery side at
dc_in, LVDC at dc_out; D4.2 discharge i_b >= 0 is forward). Losses follow the efficiency or loss
model at the axis port A (``efficiency_axis``, default power at dc_out; ``plant.common``):

    curve:  P_B = -eta(x) P_A  (P_A >= 0),   P_B = -P_A / eta(x)  (P_A < 0)
    loss:   P_B = -P_A + P_loss(x),   e.g. D4.2 P_loss = c0 + c1 |i_b| + c2 i_b^2 at the battery
            side (``quadratic_loss_current`` with axis dc_in, current)

so that the D4.2 discharge (p_out = p_in - p_loss) and charge (p_in = p_out + p_loss) relations
hold with eta_hub = p_out / (p_out + p_loss). Limits:

    -p_max_pu S_out <= P_dc_out <= p_reverse_max_pu S_out          (static, at dc_out)
    I = P_c / V_c at the control port c (``control_port``):
        max(-i_max, I_prev - rho_i dt) <= I <= min(i_max, I_prev + rho_i dt)

The window at one port is mapped to the other through the loss model, so balancing (at dc_out)
and following (at the control port) see the same limits. Optional voltage-window interlock at
the control port: outside [v_min_pu, v_max_pu] the window collapses to zero.

Modes: ``P`` (CP: power reference at the control port; D4.2 i_b* = p_b* / v_b), ``I`` (CC:
current reference at the control port, positive from the bus into the unit, so a discharge at
the battery side is positive as in D4.2; initial value ``i_set_a``, then the timeline event
``current_reference`` or the supervisor command ``set_current``), ``Vdc`` (CV: regulates dc_out),
``standby``.
Current-loop dynamics (D4.2 di_b/dt = alpha (u - i_b)) as an exact first-order lag with
tau_i_s = 1 / alpha on the current reference in P and I mode (deviation No. 2; default 0).
``docs/modules/dcdc_converter.md``.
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
from mcpowersimpy.plant.common import INF, EtaTwoPortBase, clamp, first_order_lag, ramp_span
from mcpowersimpy.plant.efficiency_config import EfficiencySpec, curve_quantity


class EfficiencyAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: Literal["dc_in", "dc_out"] = "dc_out"
    quantity: Literal["power", "current"] = "power"


class DcDcConverterParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: EfficiencyAxis = Field(default_factory=EfficiencyAxis)
    p_max_pu: float = Field(1.0, ge=0.0)
    p_reverse_max_pu: float | None = Field(None, ge=0.0)
    control_port: Literal["dc_in", "dc_out"] = "dc_out"
    i_set_a: float = 0.0
    i_max_a: float = Field(1.0e12, gt=0.0)
    di_max_a_per_s: float = Field(1.0e12, ge=0.0)
    tau_i_s: float = Field(0.0, ge=0.0)
    v_min_pu: float = Field(0.0, ge=0.0)
    v_max_pu: float = Field(1.0e9, gt=0.0)
    interlock_voltage_window: bool = False
    i_init_a: float = 0.0

    @model_validator(mode="after")
    def _axis_matches_curve(self) -> DcDcConverterParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        if self.v_min_pu > self.v_max_pu:
            raise ValueError("v_min_pu exceeds v_max_pu")
        return self


def check_axis_quantity(eff: object, quantity: str) -> None:
    needed = curve_quantity(eff)
    if needed is not None and needed != quantity:
        raise ValueError(
            f"efficiency curve '{getattr(eff, 'type', None)}' has a {needed} axis but "
            f"efficiency_axis.quantity is '{quantity}'"
        )


def two_port_metrics(
    unit: EtaTwoPortBase, ctx: StepContext, flows: Mapping[str, PortFlow]
) -> dict[str, float]:
    """eta, port currents and voltages of a DC two-port (in_port, out_port)."""
    a, b = flows[unit.in_port].p_w, flows[unit.out_port].p_w
    big, small = max(abs(a), abs(b)), min(abs(a), abs(b))
    out = {"eta": small / big if big > 0.0 else 1.0}
    for tag, port in (("in", unit.in_port), ("out", unit.out_port)):
        bus = unit.bus_of(ctx, port)
        out[f"I_{tag}_A"] = bus.current_a(flows[port])
        out[f"V_{tag}_V"] = bus.v_v
    return out


@register_unit(DcDcConverterParams)
class DcDcConverter(EtaTwoPortBase):
    category = Category.CONVERTER
    rating_port = "dc_out"
    ports = (PortSpec("dc_in", PortKind.DC), PortSpec("dc_out", PortKind.DC))
    modes = frozenset({Mode.P, Mode.I, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc_out"
    reference_port = "dc_out"
    in_port = "dc_in"
    out_port = "dc_out"
    extra_channels = (
        "eta",
        "I_in_A",
        "I_out_A",
        "V_in_V",
        "V_out_V",
        "I_ctrl_A",
        "flag_i_limit",
        "flag_v_window_limit",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = DcDcConverterParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.set_current_reference(c.i_set_a)
        self.i_prev_a = c.i_init_a

    # -- helpers -------------------------------------------------------------------------------

    def ref_port(self) -> str:
        return self.cfg.control_port

    def _v_ctrl(self, ctx: StepContext) -> float:
        return max(self.bus_of(ctx, self.cfg.control_port).v_v, 1.0e-9)

    def window_blocked(self, ctx: StepContext) -> bool:
        c = self.cfg
        v = self.bus_of(ctx, c.control_port).v_pu
        return c.interlock_voltage_window and not (c.v_min_pu <= v <= c.v_max_pu)

    def _current_window_a(self, ctx: StepContext) -> tuple[float, float]:
        c = self.cfg
        d = ramp_span(c.di_max_a_per_s, ctx.ramp_dt_s)
        lo, hi = max(-c.i_max_a, self.i_prev_a - d), min(c.i_max_a, self.i_prev_a + d)
        return (lo, hi) if lo <= hi else (clamp(self.i_prev_a, -c.i_max_a, c.i_max_a),) * 2

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        c = self.cfg
        s_out = self.bus_of(ctx, "dc_out").base.s_base_va
        rev = c.p_max_pu if c.p_reverse_max_pu is None else c.p_reverse_max_pu
        out_lo, out_hi = -c.p_max_pu * s_out, rev * s_out
        limited = c.i_max_a < 1.0e11 or c.di_max_a_per_s < 1.0e11 or c.interlock_voltage_window
        if not limited:
            return {"dc_in": PortCapability(-INF, INF), "dc_out": PortCapability(out_lo, out_hi)}
        port = c.control_port
        other = self.other_port(port)
        if self.window_blocked(ctx):
            lo = hi = 0.0
        else:
            i_lo, i_hi = self._current_window_a(ctx)
            v = self._v_ctrl(ctx)
            if port == "dc_out":
                s_lo, s_hi = out_lo, out_hi
            else:
                s_lo, s_hi = self.map_window(ctx, "dc_out", out_lo, out_hi)
            lo, hi = max(i_lo * v, s_lo), min(i_hi * v, s_hi)
            if lo > hi:  # no overlap: hold the static bound nearest to the current window
                lo = hi = s_hi if i_lo * v > s_hi else s_lo
        o_lo, o_hi = self.map_window(ctx, port, lo, hi)
        o_lo, o_hi = min(o_lo, o_hi), max(o_lo, o_hi)
        return {port: PortCapability(lo, hi), other: PortCapability(o_lo, o_hi)}

    def reference(self, ctx: StepContext) -> PortFlow:
        c = self.cfg
        if self.mode is Mode.I:
            i_target = self.current_setpoint
        elif c.tau_i_s > 0.0:
            i_target = super().reference(ctx).p_w / self._v_ctrl(ctx)
        else:
            return super().reference(ctx)
        i = first_order_lag(self.i_prev_a, i_target, c.tau_i_s, ctx.ramp_dt_s)
        return PortFlow(i * self._v_ctrl(ctx))

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c = self.cfg
        i_ctrl = flows[c.control_port].p_w / self._v_ctrl(ctx)
        extra = two_port_metrics(self, ctx, flows)
        extra.update(
            {
                "I_ctrl_A": i_ctrl,
                "flag_i_limit": float(c.i_max_a < 1.0e11 and abs(i_ctrl) >= c.i_max_a * (1 - 1e-9)),
                "flag_v_window_limit": float(self.window_blocked(ctx)),
            }
        )
        self.i_prev_a = i_ctrl if math.isfinite(i_ctrl) else 0.0
        return self.finish_metrics(ctx, flows, extra)

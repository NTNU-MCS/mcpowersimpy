"""Non-isolated DC/DC converter (v1 contract; merges v0.1 DCLinkConverter and
BidirDCLinkConverter).

Ports ``dc_in`` and ``dc_out``; forward flow is dc_in -> dc_out. The efficiency curve eta(x) is
evaluated at the axis port A (``efficiency_axis.port``, default ``dc_out``) with x the power
(default) or the current at A:

    P_B = -eta(x) * P_A   if P_A >= 0,      P_B = -P_A / eta(x)   if P_A < 0
    P_loss = P_dc_in + P_dc_out >= 0

With the default axis this is the v0.1 model: P_in = P_out / eta(P_out) forward,
P_in = eta(P_out) * P_out in reverse. Limits at dc_out (S_base of the dc_out bus):

    -p_max_pu * S_out <= P_dc_out <= p_reverse_max_pu * S_out

(p_reverse_max_pu defaults to p_max_pu; 0 gives the forward-only v0.1 DCLinkConverter).
Modes ``P`` (reference at dc_out), ``Vdc`` (regulates dc_out), ``standby``.
``docs/modules/dcdc_converter.md``.
"""

from __future__ import annotations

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
from mcpowersimpy.plant.common import INF, EtaTwoPortBase
from mcpowersimpy.plant.efficiency_config import CURVE_QUANTITY, EfficiencySpec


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

    @model_validator(mode="after")
    def _axis_matches_curve(self) -> DcDcConverterParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        return self


def check_axis_quantity(eff: object, quantity: str) -> None:
    curve = getattr(eff, "type", None)
    needed = CURVE_QUANTITY.get(curve) if curve else None
    if needed is not None and needed != quantity:
        raise ValueError(
            f"efficiency curve '{curve}' has a {needed} axis but efficiency_axis.quantity "
            f"is '{quantity}'"
        )


def two_port_metrics(unit: EtaTwoPortBase, ctx: StepContext, flows: Mapping[str, PortFlow]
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
    ports = (PortSpec("dc_in", PortKind.DC), PortSpec("dc_out", PortKind.DC))
    modes = frozenset({Mode.P, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc_out"
    reference_port = "dc_out"
    in_port = "dc_in"
    out_port = "dc_out"
    extra_channels = ("eta", "I_in_A", "I_out_A", "V_in_V", "V_out_V")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = DcDcConverterParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        s_out = self.bus_of(ctx, "dc_out").base.s_base_va
        rev = self.cfg.p_max_pu if self.cfg.p_reverse_max_pu is None else self.cfg.p_reverse_max_pu
        return {
            "dc_in": PortCapability(-INF, INF),
            "dc_out": PortCapability(-self.cfg.p_max_pu * s_out, rev * s_out),
        }

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return self.finish_metrics(ctx, flows, two_port_metrics(self, ctx, flows))

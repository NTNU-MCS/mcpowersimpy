"""Isolated DC/DC converter of the fuel-cell interface (v1 contract; D4.2 Sec. 4.3.2, L1).

Ports ``dc_in`` (fuel-cell bus) and ``dc_out`` (LVDC). Two-port and efficiency axis as
``DcDcConverter`` (default axis: power at dc_out, the v0.1 model). Limits at dc_out:

    -p_max_pu * S_out <= P_dc_out <= -p_min_pu * S_out

Modes (v0.1 names in brackets): ``P`` (CP; reference at dc_out), ``I`` (CC; current
reference i_set_a with ramp i_ramp_a_per_s and limit i_max_a, P_dc_out = -V_out i),
``Vdc`` (CV; regulates dc_out at v_ref clipped to [v_min_pu, v_max_pu]), ``standby``.
The full CC/CV/CP behaviour of D4.2 is planned for WP3. ``docs/modules/fc_lvdc_conv.md``.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    VoltageSetpoint,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import INF, EtaTwoPortBase, clamp, ramp_span
from mcpowersimpy.plant.converters.dcdc_converter import (
    EfficiencyAxis,
    check_axis_quantity,
    two_port_metrics,
)
from mcpowersimpy.plant.efficiency_config import EfficiencySpec


class FcLvdcConvParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    efficiency: EfficiencySpec | None = None
    efficiency_axis: EfficiencyAxis = Field(default_factory=EfficiencyAxis)
    p_min_pu: float = -1.0
    p_max_pu: float = 1.0
    v_min_pu: float = Field(0.9, gt=0.0)
    v_max_pu: float = Field(1.1, gt=0.0)
    i_max_a: float = Field(1.0e12, gt=0.0)
    i_ramp_a_per_s: float = Field(1.0e12, ge=0.0)
    i_set_a: float = 0.0

    @model_validator(mode="after")
    def _checks(self) -> FcLvdcConvParams:
        check_axis_quantity(self.efficiency, self.efficiency_axis.quantity)
        if self.p_min_pu > self.p_max_pu:
            raise ValueError("p_min_pu exceeds p_max_pu")
        return self


@register_unit(FcLvdcConvParams)
class FcLvdcConv(EtaTwoPortBase):
    category = Category.CONVERTER
    ports = (PortSpec("dc_in", PortKind.DC), PortSpec("dc_out", PortKind.DC))
    modes = frozenset({Mode.P, Mode.I, Mode.VDC, Mode.STANDBY})
    default_mode = Mode.P
    balancing_port = "dc_out"
    reference_port = "dc_out"
    in_port = "dc_in"
    out_port = "dc_out"
    extra_channels = ("eta", "I_in_A", "I_out_A", "V_in_V", "V_out_V")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = FcLvdcConvParams.model_validate(self.params)
        self.setup_efficiency(c.efficiency, c.efficiency_axis.port, c.efficiency_axis.quantity)
        self.i_prev_a = 0.0

    def i_cmd_a(self, ctx: StepContext) -> float:
        c = self.cfg
        d = ramp_span(c.i_ramp_a_per_s, ctx.ramp_dt_s)
        return clamp(clamp(c.i_set_a, self.i_prev_a - d, self.i_prev_a + d), -c.i_max_a, c.i_max_a)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        s = self.bus_of(ctx, "dc_out").base.s_base_va
        return {
            "dc_in": PortCapability(-INF, INF),
            "dc_out": PortCapability(-self.cfg.p_max_pu * s, -self.cfg.p_min_pu * s),
        }

    def reference(self, ctx: StepContext) -> PortFlow:
        if self.mode is Mode.I:
            return PortFlow(-self.bus_of(ctx, "dc_out").v_v * self.i_cmd_a(ctx))
        return super().reference(ctx)

    def voltage_setpoint(self) -> VoltageSetpoint:
        return VoltageSetpoint(clamp(self.v_ref_pu, self.cfg.v_min_pu, self.cfg.v_max_pu))

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        self.i_prev_a = -flows["dc_out"].p_w / max(self.bus_of(ctx, "dc_out").v_v, 1.0e-9)
        return self.finish_metrics(ctx, flows, two_port_metrics(self, ctx, flows))

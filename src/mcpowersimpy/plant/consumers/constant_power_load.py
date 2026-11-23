"""Constant active-power load (v1 contract).

Port ``terminal`` (kind follows the bus). Follower (mode ``P``):

    P_terminal = p_w >= 0          (reference; shedding scales it down)
    P_useful = P_terminal,  P_int = -P_useful,  P_loss = P_terminal + P_int = 0

Equations: ``docs/modules/constant_power_load.md``.
"""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortSpec,
    StepContext,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import INF, IdealConsumer


class ConstantPowerLoadParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_w: float = Field(1000.0, ge=0.0)


@register_unit(ConstantPowerLoadParams)
class ConstantPowerLoad(IdealConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cfg = ConstantPowerLoadParams.model_validate(self.params)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"terminal": PortCapability(0.0, self.cfg.p_w, -INF, INF)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(self.cfg.p_w)

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return self.finish_metrics(ctx, flows, {})

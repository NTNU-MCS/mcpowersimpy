"""Constant active-power load (v1 contract).

Port ``terminal`` (kind follows the bus). Follower (mode ``P``):

    P_terminal = p_w >= 0                 (reference; shedding scales it down)
    P_useful = eta_drv P_terminal,  P_int = -P_useful,  P_loss = (1 - eta_drv) P_terminal
    P_unserved = max(0, p_w - P_terminal)

eta_drv = 1 without ``drive_efficiency`` or ``drive_chain`` (ideal load, loss 0); with a chain,
P_useful = P_shaft(P_terminal) (``plant.drive_chain``); see ``plant.common.DriveConsumer``.
Equations: ``docs/modules/constant_power_load.md``.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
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
from mcpowersimpy.plant.common import INF, DriveConsumer
from mcpowersimpy.plant.efficiency_config import DriveEfficiencySpec, DriveStageSpec


class ConstantPowerLoadParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_w: float = Field(1000.0, ge=0.0)
    drive_efficiency: DriveEfficiencySpec | None = None
    drive_rating_w: float | None = Field(None, gt=0.0)
    drive_chain: list[DriveStageSpec] | None = Field(None, min_length=1)


@register_unit(ConstantPowerLoadParams)
class ConstantPowerLoad(DriveConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = ConstantPowerLoadParams.model_validate(self.params)
        self.setup_drive(c.drive_efficiency, c.drive_rating_w, c.drive_chain)
        self.extra_channels = self.drive_channels()  # type: ignore[misc]

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"terminal": PortCapability(0.0, self.cfg.p_w, -INF, INF)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(self.cfg.p_w)

    def forecast_p_w(self, t_s):  # type: ignore[override]
        return np.full(len(t_s), float(self.cfg.p_w))

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return self.finish_metrics(ctx, flows, self.drive_metrics(ctx, flows, self.cfg.p_w))

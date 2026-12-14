"""Ideal lossless power source (v1 contract; reference-model ``DispatchablePowerSource``).

Port ``terminal`` (kind follows the bus). Delivered power D = -P_terminal with

    0 <= D <= p_max_pu * S_base          (S_base of the terminal bus)
    P_int = D,  P_loss = P_terminal + P_int = 0

Modes: ``P`` (follows its reference), ``Vdc`` on a DC bus or ``Vf`` on an AC bus (balances its
bus within the limit), ``off``. Reactive power on an AC bus is bookkeeping and not limited.
Use: upstream grid equivalent and test bench. ``docs/modules/power_source.md``.
"""

from __future__ import annotations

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
    unit_loss_w,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import INF, PlantUnit


class PowerSourceParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_max_pu: float = Field(1.0, ge=0.0)
    # CO2 per kWh delivered (shore or grid supply; KPI book emissions, WP5); default none.
    co2_g_per_kwh: float = Field(0.0, ge=0.0)


@register_unit(PowerSourceParams)
class PowerSource(PlantUnit):
    category = Category.PRODUCER
    rating_port = "terminal"
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.VDC, Mode.VF, Mode.OFF})
    default_mode = Mode.P

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.cfg = PowerSourceParams.model_validate(self.params)

    def ratings(self, buses):  # type: ignore[override]
        out = super().ratings(buses)
        out["co2_g_per_kwh"] = self.cfg.co2_g_per_kwh
        return out

    def set_mode(self, mode: Mode | str, port: str | None = None) -> None:
        m = Mode(mode)
        kind = self.port_spec("terminal").kind
        wrong_bus = (m is Mode.VDC and kind is not PortKind.DC) or (
            m is Mode.VF and kind is not PortKind.AC
        )
        if wrong_bus:
            raise ValueError(
                f"unit '{self.name}': mode {m.value} needs a {'DC' if m is Mode.VDC else 'AC'} bus"
            )
        super().set_mode(m, port)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        p_max = self.cfg.p_max_pu * self.bus_of(ctx, "terminal").base.s_base_va
        return {"terminal": PortCapability(-p_max, 0.0, -INF, INF)}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        return -unit_loss_w(flows)

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return self.finish_metrics(ctx, flows, {})

from __future__ import annotations

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import BusInjection, StepResult, Unit


class ConstantPowerLoad(Unit):
    """Draws constant power from the bus (negative injection)."""

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        p_w = float(self.params.get("p_w", 1000.0))
        p_w = abs(p_w)
        return StepResult(injections=[BusInjection(bus=self.bus, p_w=-p_w)])

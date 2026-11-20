from __future__ import annotations

from mcpowersimpy.core.units import BusInjection, StepResult, Unit


class ConstantPowerSource(Unit):
    """Supplies constant power to the bus (positive injection)."""

    def step(self, t_s: float, dt_s: float) -> StepResult:
        p_w = float(self.params.get("p_w", 1000.0))
        p_w = abs(p_w)
        return StepResult(injections=[BusInjection(bus=self.bus, p_w=+p_w)])

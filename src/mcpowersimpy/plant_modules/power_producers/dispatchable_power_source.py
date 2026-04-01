from __future__ import annotations

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext


class DispatchablePowerSource(Unit):
    """
    Generator-like source that follows a per-unit setpoint from the dispatcher.
    params:
      p_max_pu: max output in pu
    """

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        base = ctx.buses[self.bus].base

        p_set_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_max_pu = float(self.params.get("p_max_pu", 1.0))

        p_set_pu = max(0.0, min(p_set_pu, p_max_pu))
        p_w = base.p_from_pu(p_set_pu)

        return StepResult(injections=[BusInjection(bus=self.bus, p_w=+p_w)])

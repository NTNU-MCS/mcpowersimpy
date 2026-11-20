from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from mcpowersimpy.core.context import SimulationContext


@dataclass(frozen=True)
class BusInjection:
    """Power injected into a bus (SI).
    Sign convention (DC):
      +p_w -> unit delivers power to bus
      -p_w -> unit draws power from bus
    """
    bus: str
    p_w: float


@dataclass
class StepResult:
    injections: list[BusInjection]
    metrics: Dict[str, float] = field(default_factory=dict)


class Unit:
    """Base class for all simulator components (averaged models later)."""

    def __init__(
        self,
        name: str,
        bus: str,
        category: str = "",
        params: Dict[str, Any] | None = None,
    ):
        self.name = name
        self.bus = bus
        self.category = category
        self.params: Dict[str, Any] = params or {}

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        return StepResult(injections=[])
    
    def initialize(self, ctx: SimulationContext) -> None:
        """Called once before simulation (load curves, init state)."""
        return


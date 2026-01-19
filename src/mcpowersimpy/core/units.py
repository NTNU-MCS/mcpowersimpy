from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, Any


@dataclass(frozen=True)
class BusInjection:
    """Power injected into a bus.
    Sign convention (DC):
      +p_w  -> unit delivers power to bus (generator/source)
      -p_w  -> unit draws power from bus (consumer/load)
    """
    bus: str
    p_w: float


@dataclass
class StepResult:
    injections: list[BusInjection]


class Unit:
    """Base class for all simulator components (averaged models later)."""

    def __init__(self, name: str, bus: str, params: Dict[str, Any] | None = None):
        self.name = name
        self.bus = bus
        self.params: Dict[str, Any] = params or {}

    def step(self, t_s: float, dt_s: float) -> StepResult:
        """Advance the model by one time step and return bus injections."""
        return StepResult(injections=[])

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Dict

from mcpowersimpy.core.buses import DCBus


@dataclass
class SimulationContext:
    """Shared step context."""
    buses: Dict[str, DCBus]
    # generator setpoints in per-unit (keyed by unit name)
    setpoints_pu: Dict[str, float] = field(default_factory=dict)

    # optional: step time (filled by runtime)
    t_s: float = 0.0
    dt_s: float = 0.0

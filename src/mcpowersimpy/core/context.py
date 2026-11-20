from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

from mcpowersimpy.core.buses import DCBus


@dataclass
class SimulationContext:
    """Shared step context."""
    buses: Dict[str, DCBus]
    # generator setpoints in per-unit (keyed by unit name)
    setpoints_pu: Dict[str, float] = field(default_factory=dict)

    base_dir: Path = field(default_factory=lambda: Path("."))
    provenance: List[Dict[str, Any]] = field(default_factory=list)

    control_metrics: dict[str, float] = field(default_factory=dict)
    supervisor_metrics: dict[str, float] = field(default_factory=dict)
    
    # optional: step time (filled by runtime)
    t_s: float = 0.0
    dt_s: float = 0.0

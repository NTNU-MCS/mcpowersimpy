from __future__ import annotations
from typing import Dict, List

from mcpowersimpy.core.units import Unit


def dispatch_load_driven(
    generators: List[Unit],
    demand_pu_by_bus: Dict[str, float],
) -> Dict[str, float]:
    """
    Simple dispatch:
      For each bus, split demand among generators connected to that bus.
      Allocation is proportional to each generator's p_max_pu.
    Returns: setpoints_pu keyed by generator unit name.
    """
    setpoints: Dict[str, float] = {}

    # group generators by bus
    gens_by_bus: Dict[str, List[Unit]] = {}
    for g in generators:
        gens_by_bus.setdefault(g.bus, []).append(g)

    for bus, demand_pu in demand_pu_by_bus.items():
        gens = gens_by_bus.get(bus, [])
        if not gens:
            # no upstream supply available -> runtime residual will show shortage
            continue

        caps = []
        for g in gens:
            pmax = float(g.params.get("p_max_pu", 1.0))
            pmax = max(pmax, 0.0)
            caps.append(pmax)

        cap_sum = sum(caps)
        if cap_sum <= 0:
            continue

        remaining = max(demand_pu, 0.0)

        # proportional split, then clamp
        for g, pmax in zip(gens, caps):
            share = remaining * (pmax / cap_sum)
            setpoints[g.name] = min(share, pmax)

    return setpoints

from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Dict, Any, List

import numpy as np

from mcpowersimpy.core.buses import DCBus
from mcpowersimpy.core.units import Unit
from mcpowersimpy.registry import UNIT_REGISTRY


@dataclass
class RunOutputs:
    summary: Dict[str, Any]
    timeseries: List[Dict[str, Any]]  # list of row dicts


def _seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)


def run_scenario(scenario) -> RunOutputs:
    """
    Core runner:
      - seeds RNG
      - builds buses
      - builds units from registry
      - fixed-step loop
      - logs per-step metrics
    """
    _seed_everything(int(scenario.runtime.seed))

    # 1) Build buses (DC only for Step 2)
    buses: Dict[str, DCBus] = {}
    for b in scenario.buses:
        if b.kind != "DC":
            raise ValueError(f"Unsupported bus kind in Step 2: {b.kind}")
        buses[b.name] = DCBus(name=b.name, nominal_v=b.nominal_v)

    # 2) Build units
    units: list[Unit] = []
    for m in scenario.modules:
        cls = UNIT_REGISTRY.get(m.type)
        if cls is None:
            raise ValueError(f"Unknown module type '{m.type}'. Registered: {list(UNIT_REGISTRY)}")
        if m.bus not in buses:
            raise ValueError(f"Module '{m.name}' refers to unknown bus '{m.bus}'")
        units.append(cls(name=m.name, bus=m.bus, params=m.params))

    # 3) Run loop
    dt = float(scenario.runtime.dt)
    steps = int(scenario.runtime.steps)

    ts_rows: List[Dict[str, Any]] = []

    for k in range(steps):
        t = k * dt

        # reset bus accumulators
        for bus in buses.values():
            bus.reset_accumulators()

        # step units and collect injections
        unit_p: Dict[str, float] = {}
        for u in units:
            res = u.step(t_s=t, dt_s=dt)
            p_sum = 0.0
            for inj in res.injections:
                buses[inj.bus].add_injection(inj.p_w)
                p_sum += inj.p_w
            unit_p[u.name] = p_sum

        # finalize buses (compute residual)
        for bus in buses.values():
            bus.finalize()

        # log row
        row: Dict[str, Any] = {"t_s": t}
        for bname, bus in buses.items():
            row[f"bus.{bname}.p_residual_w"] = bus.p_residual_w
            row[f"bus.{bname}.v_v"] = bus.nominal_v
        for uname, p in unit_p.items():
            row[f"unit.{uname}.p_w"] = p

        ts_rows.append(row)

    summary = {
        "scenario": scenario.meta.name,
        "dt": dt,
        "steps": steps,
        "seed": int(scenario.runtime.seed),
        "buses": list(buses.keys()),
        "units": [u.name for u in units],
        "note": "Step 2 core runner: DC buses + unit injections + residual logging.",
    }
    return RunOutputs(summary=summary, timeseries=ts_rows)

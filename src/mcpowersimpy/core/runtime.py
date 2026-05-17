from __future__ import annotations
import random
from dataclasses import dataclass
from typing import Dict, Any, List

import numpy as np

from mcpowersimpy.core.buses import DCBus
from mcpowersimpy.core.units import Unit
from mcpowersimpy.registry import UNIT_REGISTRY
from mcpowersimpy.core.per_unit import PUBase

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.dispatch import dispatch_load_driven_network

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
        if b.kind not in ("DC", "AC"):
            raise ValueError(f"Unsupported bus kind: {b.kind}")
        buses[b.name] = DCBus(
            name=b.name,
            nominal_v=b.nominal_v,
            base=PUBase(s_base_va=b.s_base_va, v_base_v=b.v_base_v),
        )

    # 2) Build units
    units: list[Unit] = []
    for m in scenario.modules:
        cls = UNIT_REGISTRY.get(m.type)
        if cls is None:
            raise ValueError(f"Unknown module type '{m.type}'")

        # Decide bus wiring
        if m.category == "power_converters":
            if not m.in_bus or not m.out_bus:
                raise ValueError(f"Converter '{m.name}' must define in_bus and out_bus")
            if m.in_bus not in buses or m.out_bus not in buses:
                raise ValueError(f"Converter '{m.name}' uses unknown bus")
            # store wiring in params so converter can use it
            params = dict(m.params)
            params["in_bus"] = m.in_bus
            params["out_bus"] = m.out_bus
            # set Unit.bus to out_bus (helpful default)
            units.append(cls(name=m.name, bus=m.out_bus, category=m.category, params=params))
        else:
            if m.bus not in buses:
                raise ValueError(f"Module '{m.name}' refers to unknown bus '{m.bus}'")
            units.append(cls(name=m.name, bus=m.bus, category=m.category, params=m.params))

     
            
    #write provenance into summary.json
    provenance: List[Dict[str, Any]] = []
    init_ctx = SimulationContext(buses=buses, base_dir=scenario.base_dir, provenance=provenance)

    for u in units:
        u.initialize(init_ctx)


    # 3) Run loop
    dt = float(scenario.runtime.dt)
    steps = int(scenario.runtime.steps)

    ts_rows: List[Dict[str, Any]] = []

    for k in range(steps):
        #t = k * dt
        t = round(k * dt, 9)  # avoid floating point issues in logging
        row: Dict[str, Any] = {"k": k, "t_s": t}

        # reset bus accumulators (do this once)
        for bus in buses.values():
            bus.reset_accumulators()

        ctx = SimulationContext(buses=buses, setpoints_pu={}, base_dir=scenario.base_dir, provenance=provenance, t_s=t, dt_s=dt)

        unit_p: Dict[str, float] = {}

        # ---- (1) Evaluate loads (power_consumers) ----
        for u in units:
            if u.category != "power_consumers":
                continue

            res = u.step(t_s=t, dt_s=dt, ctx=ctx)

            p_sum = 0.0
            for inj in res.injections:
                buses[inj.bus].add_injection(inj.p_w)
                p_sum += inj.p_w
            unit_p[u.name] = p_sum

            # log metrics (safe now)
            for k_metric, v_metric in res.metrics.items():
                row[f"unit.{u.name}.{k_metric}"] = v_metric

        # ---- (C) base demand in W (positive) ----
        base_demand_w_by_bus: Dict[str, float] = {}
        for bname, bus in buses.items():
            base_demand_w_by_bus[bname] = max(0.0, -bus._p_sum_w)

        # ---- (2) Dispatch ----
        ctx.setpoints_pu = dispatch_load_driven_network(
            ctx=ctx,
            units=units,
            base_demand_w_by_bus=base_demand_w_by_bus,
            max_iter=int(getattr(scenario.runtime, "dispatch_max_iter", 8)),
        )

        # log setpoints
        for uname, sp in ctx.setpoints_pu.items():
            row[f"setpoint.{uname}.p_pu"] = sp

        # ---- (3) Evaluate producers + converters ----
        for u in units:
            if u.category not in ("power_producers", "power_converters", "power_cs_producers"):
                continue

            res = u.step(t_s=t, dt_s=dt, ctx=ctx)

            p_sum = 0.0
            for inj in res.injections:
                buses[inj.bus].add_injection(inj.p_w)
                p_sum += inj.p_w
            unit_p[u.name] = p_sum

            # IMPORTANT: log converter/generator metrics (losses etc.)
            for k_metric, v_metric in res.metrics.items():
                row[f"unit.{u.name}.{k_metric}"] = v_metric

        # ---- finalize buses ----
        for bus in buses.values():
            bus.finalize()

        # ---- log buses ----
        for bname, bus in buses.items():
            row[f"bus.{bname}.p_residual_w"] = bus.p_residual_w
            row[f"bus.{bname}.p_residual_pu"] = bus.p_residual_pu
            row[f"bus.{bname}.v_v"] = bus.nominal_v
            row[f"bus.{bname}.v_pu"] = bus.v_pu

        # ---- log unit net injections ----
        for u in units:
            p_w = unit_p.get(u.name, 0.0)  # safer than unit_p[u.name]
            row[f"unit.{u.name}.p_w"] = p_w
            row[f"unit.{u.name}.p_pu"] = buses[u.bus].base.p_to_pu(p_w)

        ts_rows.append(row)

    summary = {
        "scenario": scenario.meta.name,
        "dt": dt,
        "steps": steps,
        "seed": int(scenario.runtime.seed),
        "buses": list(buses.keys()),
        "units": [u.name for u in units],
        "note": "Step 14 AC generation",
        "provenance": provenance,
    }
    return RunOutputs(summary=summary, timeseries=ts_rows)

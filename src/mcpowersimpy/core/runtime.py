from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any, Dict, List

import numpy as np

from mcpowersimpy.core.buses import DCBus
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.dispatch import dispatch_load_driven_network
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.units import Unit
from mcpowersimpy.core.voltage_ownership import apply_voltage_ownership
from mcpowersimpy.legacy.control.supervisor_factory import apply_supervisor
from mcpowersimpy.registry import UNIT_REGISTRY


@dataclass
class RunOutputs:
    summary: Dict[str, Any]
    timeseries: List[Dict[str, Any]]  # list of row dicts


def _seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)

def _residual_diagnostics(p_residual_w: float, residual_tol_w: float) -> tuple[float, float, float]:
    """
    Convert signed bus residual into diagnostic unserved/surplus powers.

    Convention:
      p_residual_w < 0  -> unserved demand
      p_residual_w > 0  -> surplus power

    Tiny residuals inside +/- residual_tol_w are treated as zero.
    """
    p = float(p_residual_w)
    tol = max(0.0, float(residual_tol_w))

    if p < -tol:
        return -p, 0.0, 1.0

    if p > tol:
        return 0.0, p, 1.0

    return 0.0, 0.0, 0.0


def _compute_kpis(
    ts_rows: list[dict[str, Any]],
    bus_names: list[str],
    dt_s: float,
) -> dict[str, Any]:
    """
    Compute run-level KPI diagnostics from the logged time-series rows.
    """
    kpis: dict[str, Any] = {}

    total_unserved_energy_kwh = 0.0
    total_surplus_energy_kwh = 0.0
    max_unserved_power_w = 0.0
    max_surplus_power_w = 0.0
    max_abs_bus_residual_w = 0.0

    unserved_steps = 0
    surplus_steps = 0
    residual_violation_steps = 0
    constraint_flag_steps = 0

    bus_kpis: dict[str, dict[str, float]] = {}

    for bname in bus_names:
        bus_kpis[bname] = {
            "unserved_energy_kwh": 0.0,
            "surplus_energy_kwh": 0.0,
            "max_unserved_power_w": 0.0,
            "max_surplus_power_w": 0.0,
            "max_abs_residual_w": 0.0,
            "unserved_duration_s": 0.0,
            "surplus_duration_s": 0.0,
            "residual_violation_duration_s": 0.0,
        }

    for row in ts_rows:
        system_unserved_w = float(row.get("system.unserved_power_w", 0.0))
        system_surplus_w = float(row.get("system.surplus_power_w", 0.0))
        system_max_abs_residual_w = float(row.get("system.max_abs_bus_residual_w", 0.0))

        total_unserved_energy_kwh += system_unserved_w * dt_s / 3_600_000.0
        total_surplus_energy_kwh += system_surplus_w * dt_s / 3_600_000.0

        max_unserved_power_w = max(max_unserved_power_w, system_unserved_w)
        max_surplus_power_w = max(max_surplus_power_w, system_surplus_w)
        max_abs_bus_residual_w = max(max_abs_bus_residual_w, system_max_abs_residual_w)

        if system_unserved_w > 0.0:
            unserved_steps += 1

        if system_surplus_w > 0.0:
            surplus_steps += 1

        if float(row.get("system.residual_violation", 0.0)) > 0.5:
            residual_violation_steps += 1

        # Unit-level hard constraint flags.
        # This intentionally excludes ramp flags, because ramping may be normal behavior.
        hard_constraint_keys = (
            "current_limit_hit",
            "ac_current_limit_hit",
            "dc_current_limit_hit",
            "in_current_limit_hit",
            "out_current_limit_hit",
            "srating_limit_hit",
            "delta_limit_hit",
            "output_clipped",
        )

        any_constraint_flag = False
        for key, value in row.items():
            if not key.startswith("unit."):
                continue
            if any(key.endswith(suffix) for suffix in hard_constraint_keys):
                try:
                    if float(value) > 0.5:
                        any_constraint_flag = True
                        break
                except (TypeError, ValueError):
                    pass

        if any_constraint_flag:
            constraint_flag_steps += 1

        for bname in bus_names:
            unserved_w = float(row.get(f"bus.{bname}.unserved_power_w", 0.0))
            surplus_w = float(row.get(f"bus.{bname}.surplus_power_w", 0.0))
            residual_w = float(row.get(f"bus.{bname}.p_residual_w", 0.0))
            violation = float(row.get(f"bus.{bname}.residual_violation", 0.0))

            bk = bus_kpis[bname]

            bk["unserved_energy_kwh"] += unserved_w * dt_s / 3_600_000.0
            bk["surplus_energy_kwh"] += surplus_w * dt_s / 3_600_000.0
            bk["max_unserved_power_w"] = max(bk["max_unserved_power_w"], unserved_w)
            bk["max_surplus_power_w"] = max(bk["max_surplus_power_w"], surplus_w)
            bk["max_abs_residual_w"] = max(bk["max_abs_residual_w"], abs(residual_w))

            if unserved_w > 0.0:
                bk["unserved_duration_s"] += dt_s

            if surplus_w > 0.0:
                bk["surplus_duration_s"] += dt_s

            if violation > 0.5:
                bk["residual_violation_duration_s"] += dt_s

    kpis["total_unserved_energy_kwh"] = total_unserved_energy_kwh
    kpis["total_surplus_energy_kwh"] = total_surplus_energy_kwh
    kpis["max_unserved_power_w"] = max_unserved_power_w
    kpis["max_surplus_power_w"] = max_surplus_power_w
    kpis["max_abs_bus_residual_w"] = max_abs_bus_residual_w

    kpis["unserved_duration_s"] = unserved_steps * dt_s
    kpis["surplus_duration_s"] = surplus_steps * dt_s
    kpis["residual_violation_duration_s"] = residual_violation_steps * dt_s
    kpis["constraint_flag_duration_s"] = constraint_flag_steps * dt_s

    kpis["bus"] = bus_kpis

    return kpis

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

        # reset bus accumulators
        for bus in buses.values():
            bus.reset_accumulators()
        
        # create context for this step
        ctx = SimulationContext(buses=buses, setpoints_pu={}, base_dir=scenario.base_dir, provenance=provenance, t_s=t, dt_s=dt)

        # Apply voltage ownership 
        ctx.control_metrics = apply_voltage_ownership(ctx=ctx,units=units,control=getattr(scenario, "control", None))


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

        # ---- PMS/EEMS supervisory layer ----
        # Snapshot params so supervisor changes are step-local.
        unit_param_snapshot = {u.name: dict(u.params) for u in units}

        ctx.supervisor_metrics = apply_supervisor(
            ctx=ctx,
            units=units,
            base_demand_w_by_bus=base_demand_w_by_bus,
            supervisor=getattr(scenario, "supervisor", None),
        )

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

        # ---- log buses + residual diagnostics ----
        residual_tol_w = float(getattr(scenario.runtime, "residual_tol_w", 10.0))

        system_unserved_power_w = 0.0
        system_surplus_power_w = 0.0
        system_max_abs_bus_residual_w = 0.0
        system_residual_violation = 0.0

        for bname, bus in buses.items():
            unserved_w, surplus_w, residual_violation = _residual_diagnostics(
                bus.p_residual_w,
                residual_tol_w,
            )

            system_unserved_power_w += unserved_w
            system_surplus_power_w += surplus_w
            system_max_abs_bus_residual_w = max(
                system_max_abs_bus_residual_w,
                abs(float(bus.p_residual_w)),
            )
            system_residual_violation = max(system_residual_violation, residual_violation)

            row[f"bus.{bname}.p_residual_w"] = bus.p_residual_w
            row[f"bus.{bname}.p_residual_pu"] = bus.p_residual_pu
            row[f"bus.{bname}.unserved_power_w"] = unserved_w
            row[f"bus.{bname}.surplus_power_w"] = surplus_w
            row[f"bus.{bname}.residual_violation"] = residual_violation

            row[f"bus.{bname}.v_v"] = float(bus.base.v_base_v) * float(bus.v_pu)
            row[f"bus.{bname}.v_pu"] = bus.v_pu

        row["system.unserved_power_w"] = system_unserved_power_w
        row["system.surplus_power_w"] = system_surplus_power_w
        row["system.max_abs_bus_residual_w"] = system_max_abs_bus_residual_w
        row["system.residual_violation"] = system_residual_violation

        # ---- log unit net injections ----
        for u in units:
            p_net_w = unit_p.get(u.name, 0.0)
            p_net_pu = buses[u.bus].base.p_to_pu(p_net_w)

            # Always log signed net injection separately.
            row[f"unit.{u.name}.p_net_w"] = p_net_w
            row[f"unit.{u.name}.p_net_pu"] = p_net_pu

            # Keep p_w / p_pu only if the unit did not already define them as metrics.
            # This avoids overwriting load demand p_w with negative net injection.
            row.setdefault(f"unit.{u.name}.p_w", p_net_w)
            row.setdefault(f"unit.{u.name}.p_pu", p_net_pu)

        for key, value in getattr(ctx, "control_metrics", {}).items():
            row[f"control.{key}"] = value

        for key, value in getattr(ctx, "supervisor_metrics", {}).items():
            row[f"supervisor.{key}"] = value

        # Restore step-local supervisor parameter modifications.
        for u in units:
            if u.name in unit_param_snapshot:
                u.params = unit_param_snapshot[u.name]

        ts_rows.append(row)

    kpis = _compute_kpis(ts_rows=ts_rows, bus_names=list(buses.keys()), dt_s=dt)
    
    summary = {
        "scenario": scenario.meta.name,
        "dt": dt,
        "steps": steps,
        "seed": int(scenario.runtime.seed),
        "buses": list(buses.keys()),
        "units": [u.name for u in units],
        "note": "mcpowersimpy V1 runtime with voltage ownership, time-series loads, and KPI diagnostics",
        "provenance": provenance,
        "kpis": kpis,
    }
    return RunOutputs(summary=summary, timeseries=ts_rows)

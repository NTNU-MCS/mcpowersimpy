"""v1 simulation engine (WP1 plan Section 3.4; D4.2 Sec. 6.3 step pattern).

Per plant step k at t_k (``core.timebase``):

1. Restore the configured state: modes and references changed by supervisor commands are
   reset and commanded limits cleared (commands never change unit parameters).
2. Timeline events due at t_k: mode, reference, lifecycle command, tie state. They change the
   configured state.
3. Supervisor (every ``supervisor.every_n_steps`` steps): reads the plant through a
   ``SupervisorView`` and issues commands; the commands of its last run are applied on top of
   the configured state until its next run.
4. Topology check (one balancing set per energised island, no passive mesh); a problem stops
   the run with ``TopologyError``.
5. Network balance at L1 (``core.solver.BalanceSolver``): bus voltages from the balancing
   setpoints, port flows, unserved and curtailed power. With ``runtime.initialization:
   steady_state``, step 0 is solved and committed without ramp limits, so units start at the
   operating point of the first step (default ``none``: from the configured initial states).
6. Commit: every unit advances its states with the solved flows and returns its metrics; then
   the lifecycle timers advance by dt.

Log row per step (SI with per-unit mirrors; WP1 step 6 replaces the row list by columnar
buffers): ``unit.<u>.<channel>`` (``Unit.channels``), ``bus.<b>.{v_pu, p_residual_w,
p_residual_pu, unserved_w, curtailed_w}`` (and ``f_pu`` on AC buses; unserved and curtailed
power at the island root bus), ``tie.<t>.p_w``, ``supervisor.<metric>``, ``system.{...}`` and
``solver.{iterations, converged}``.

Run checks recorded in the summary: steps without solver convergence, unit flow problems
(``check_port_flows``: loss < 0, non-finite values), maximum bus residual, unserved and curtailed
energy.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

import numpy as np

from mcpowersimpy.config.build import build_network, solver_settings
from mcpowersimpy.config.schema import (
    LifecycleEvent,
    ModeEvent,
    ReferenceEvent,
    Scenario,
    TieEvent,
)
from mcpowersimpy.control.interface import Commands, SupervisorView, merged_config
from mcpowersimpy.control.supervisor_factory import get_supervisor
from mcpowersimpy.core.contract import Mode, PortFlow, PortKind, StepContext
from mcpowersimpy.core.network import TopologyError
from mcpowersimpy.core.registry import UnitRegistry
from mcpowersimpy.core.solver import BalanceSolver, Solution
from mcpowersimpy.core.timebase import EventQueue, Timebase

ENGINE_NOTE = "mcpowersimpy v1 engine (unit contract, L1 network balance)"
J_PER_KWH = 3.6e6


@dataclass
class EngineOutputs:
    summary: dict[str, Any]
    timeseries: list[dict[str, Any]]


class Engine:
    """Runs one validated schema v1 scenario."""

    def __init__(self, scenario: Scenario, registry: UnitRegistry | None = None) -> None:
        self.scenario = scenario
        self.net = build_network(scenario, registry)
        self.solver = BalanceSolver(self.net, solver_settings(scenario))
        rt = scenario.runtime
        self.timebase = Timebase(rt.dt_s, rt.steps)
        self.timeline: EventQueue = EventQueue(list(scenario.timeline), rt.dt_s)
        sup = scenario.supervisor
        self.supervisor = get_supervisor(sup.type) if sup is not None else None
        self.sup_cfg = merged_config(sup) if sup is not None else {}
        self.sup_every = sup.every_n_steps if sup is not None else 1
        self.steady_state_init = rt.initialization == "steady_state"
        self._commands = Commands()
        self._saved: dict[str, tuple[Mode, PortFlow]] = {}
        self.event_log: list[dict[str, Any]] = []

    # -- configured state and commands -------------------------------------------------------

    def _restore(self) -> None:
        for name, (mode, ref) in self._saved.items():
            u = self.net.units[name]
            u.set_mode(mode)
            u.set_reference(ref.p_w, ref.q_var)
        self._saved.clear()
        for u in self.net.units.values():
            u.clear_limits()

    def _apply_commands(self, cmds: Commands) -> None:
        for name, flow in cmds.references.items():
            u = self.net.units[name]
            self._saved[name] = (u.mode, u.reference_setpoint)
            u.set_mode(Mode.P)
            u.set_reference(flow.p_w, flow.q_var)
        for name, items in cmds.limits.items():
            u = self.net.units[name]
            for port, lo, hi in items:
                u.set_limit(port, lo, hi)

    def _apply_event(self, ev: Any, t_s: float) -> None:
        entry: dict[str, Any] = {"t_s": t_s, "action": ev.action}
        if isinstance(ev, TieEvent):
            self.net.set_tie(ev.tie, ev.closed)
            entry.update(tie=ev.tie, closed=ev.closed)
        else:
            u = self.net.units[ev.unit]
            entry["unit"] = ev.unit
            if isinstance(ev, ModeEvent):
                u.set_mode(ev.mode)
                entry["mode"] = ev.mode
            elif isinstance(ev, ReferenceEvent):
                u.set_reference(ev.p_w, ev.q_var)
                entry.update(p_w=ev.p_w, q_var=ev.q_var)
            elif isinstance(ev, LifecycleEvent):
                entry["accepted"] = u.lifecycle.command(ev.command, t_s, ev.code)
                entry["command"] = ev.command.value
        self.event_log.append(entry)

    # -- run ---------------------------------------------------------------------------------

    def run(self) -> EngineOutputs:
        seed = int(self.scenario.runtime.seed)
        random.seed(seed)
        np.random.seed(seed)
        net = self.net
        dt = self.timebase.dt_s
        rows: list[dict[str, Any]] = []
        acc = _Accumulator(list(net.buses))
        for k, t in self.timebase:
            self._restore()
            for ev in self.timeline.pop_due(t):
                self._apply_event(ev, t)
            sup_metrics: dict[str, float] = {}
            if self.supervisor is not None and Timebase.due(k, self.sup_every):
                net.apply_bus_voltages(net.topology())
                cmds = Commands()
                view = SupervisorView(
                    net,
                    StepContext(t, dt, net.buses),
                    self.scenario.supervisor.units,  # type: ignore[union-attr]
                    self.scenario.supervisor.bus_roles,  # type: ignore[union-attr]
                    cmds,
                )
                sup_metrics = self.supervisor(view, self.sup_cfg)
                self._commands = cmds
            self._apply_commands(self._commands)
            topo = net.topology()
            if topo.problems:
                raise TopologyError(f"t = {t} s: " + "; ".join(topo.problems))
            ramp_free = k == 0 and self.steady_state_init
            sol = self.solver.solve(t, dt, ramp_free)
            rows.append(self._commit(k, t, dt, sol, sup_metrics, ramp_free))
            acc.add(sol, dt)
            for u in net.units.values():
                u.lifecycle.advance(dt, round(t + dt, 9))
        return EngineOutputs(summary=self._summary(acc), timeseries=rows)

    def _commit(
        self,
        k: int,
        t: float,
        dt: float,
        sol: Solution,
        sup_metrics: dict[str, float],
        ramp_free: bool = False,
    ) -> dict[str, Any]:
        net = self.net
        ctx = StepContext(t, dt, net.buses, ramp_free)
        row: dict[str, Any] = {"k": k, "t_s": t}
        for u in net.units.values():
            metrics = u.commit(ctx, sol.flows[u.name], dt)
            for key, value in metrics.items():
                row[f"unit.{u.name}.{key}"] = float(value)
            row[f"unit.{u.name}.flag_limiting"] = float(sol.limiting.get(u.name, False))
            if u.shed_priority > 0:
                row[f"unit.{u.name}.P_shed_W"] = sol.shed_w.get(u.name, 0.0)
            if u.curtail_priority > 0:
                row[f"unit.{u.name}.P_curtailed_W"] = sol.curtailed_unit_w.get(u.name, 0.0)
        unserved_at = {b: 0.0 for b in net.buses}
        curtailed_at = {b: 0.0 for b in net.buses}
        for isl in sol.islands.values():
            unserved_at[isl.name] = isl.unserved_w
            curtailed_at[isl.name] = isl.curtailed_w
        for name, bus in net.buses.items():
            row[f"bus.{name}.v_pu"] = bus.v_pu
            if bus.kind is PortKind.AC:
                row[f"bus.{name}.f_pu"] = bus.f_pu
            row[f"bus.{name}.p_residual_w"] = sol.bus_residual_w[name]
            row[f"bus.{name}.p_residual_pu"] = sol.bus_residual_pu[name]
            row[f"bus.{name}.unserved_w"] = unserved_at[name]
            row[f"bus.{name}.curtailed_w"] = curtailed_at[name]
        for name, p in sol.tie_flows_w.items():
            row[f"tie.{name}.p_w"] = p
        for key, value in sup_metrics.items():
            row[f"supervisor.{key}"] = float(value)
        row["system.unserved_power_w"] = sol.unserved_w
        row["system.curtailed_power_w"] = sol.curtailed_w
        row["system.max_abs_bus_residual_pu"] = sol.max_residual_pu
        row["solver.iterations"] = float(sol.iterations)
        row["solver.converged"] = float(sol.converged)
        return row

    def _summary(self, acc: _Accumulator) -> dict[str, Any]:
        sc = self.scenario
        provenance: list[dict[str, Any]] = []
        for u in self.net.units.values():
            provenance += [{"unit": u.name, **p} for p in u.provenance]
        return {
            "scenario": sc.meta.name,
            "schema_version": sc.schema_version,
            "engine": "v1",
            "dt": self.timebase.dt_s,
            "steps": self.timebase.steps,
            "seed": int(sc.runtime.seed),
            "buses": list(self.net.buses),
            "units": list(self.net.units),
            "note": ENGINE_NOTE,
            "provenance": provenance,
            "events": self.event_log,
            "lifecycle_events": [
                {"unit": u.name, "t_s": e.t_s, "from": e.from_state.value,
                 "to": e.to_state.value, "cause": e.cause}
                for u in self.net.units.values()
                for e in u.lifecycle.events
            ],
            "kpis": acc.kpis(),
        }


class _Accumulator:
    """Run-level diagnostics (energies in kWh)."""

    def __init__(self, buses: list[str]) -> None:
        self.buses = buses
        self.unserved_j = 0.0
        self.curtailed_j = 0.0
        self.max_unserved_w = 0.0
        self.max_curtailed_w = 0.0
        self.max_res_pu = 0.0
        self.max_res_w = 0.0
        self.unserved_s = 0.0
        self.nonconverged = 0
        self.loss_problem_steps = 0
        self.first_loss_problems: list[str] = []
        self.max_iterations = 0
        self.bus_unserved_j = {b: 0.0 for b in buses}
        self.bus_max_res_pu = {b: 0.0 for b in buses}

    def add(self, sol: Solution, dt: float) -> None:
        u, c = sol.unserved_w, sol.curtailed_w
        self.unserved_j += u * dt
        self.curtailed_j += c * dt
        self.max_unserved_w = max(self.max_unserved_w, u)
        self.max_curtailed_w = max(self.max_curtailed_w, c)
        if u > 0.0:
            self.unserved_s += dt
        self.max_res_pu = max(self.max_res_pu, sol.max_residual_pu)
        self.max_res_w = max(
            self.max_res_w, max((abs(v) for v in sol.bus_residual_w.values()), default=0.0)
        )
        for b, v in sol.bus_residual_pu.items():
            self.bus_max_res_pu[b] = max(self.bus_max_res_pu[b], abs(v))
        for isl in sol.islands.values():
            self.bus_unserved_j[isl.name] += isl.unserved_w * dt
        if not sol.converged:
            self.nonconverged += 1
        if sol.loss_problems:
            self.loss_problem_steps += 1
            if len(self.first_loss_problems) < 10:
                self.first_loss_problems += [f"t = {sol.t_s} s: {p}" for p in sol.loss_problems]
        self.max_iterations = max(self.max_iterations, sol.iterations)

    def kpis(self) -> dict[str, Any]:
        return {
            "total_unserved_energy_kwh": self.unserved_j / J_PER_KWH,
            "total_curtailed_energy_kwh": self.curtailed_j / J_PER_KWH,
            "max_unserved_power_w": self.max_unserved_w,
            "max_curtailed_power_w": self.max_curtailed_w,
            "unserved_duration_s": self.unserved_s,
            "max_abs_bus_residual_pu": self.max_res_pu,
            "max_abs_bus_residual_w": self.max_res_w,
            "nonconverged_steps": self.nonconverged,
            "max_solver_iterations": self.max_iterations,
            "loss_problem_steps": self.loss_problem_steps,
            "loss_problems": self.first_loss_problems[:10],
            "bus": {
                b: {
                    "unserved_energy_kwh": self.bus_unserved_j[b] / J_PER_KWH,
                    "max_abs_residual_pu": self.bus_max_res_pu[b],
                }
                for b in self.buses
            },
        }


def run_scenario_v1(scenario: Scenario, registry: UnitRegistry | None = None) -> EngineOutputs:
    """Build and run a validated schema v1 scenario."""
    return Engine(scenario, registry).run()

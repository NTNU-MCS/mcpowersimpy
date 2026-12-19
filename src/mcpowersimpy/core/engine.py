"""v1 simulation engine (D4.2 Sec. 6.3 step pattern; ``docs/modules/engine.md``).

Per plant step k at t_k (``core.timebase``):

1. Restore the configured state: modes, power and current references, voltage setpoints and
   taps changed by EEMS commands are reset and commanded limits cleared (commands never change
   unit parameters).
2. Timeline events due at t_k: mode (and regulated port), power reference, current reference,
   lifecycle command, tie state, tap, derating, PMS command, EEMS objectives. They change the
   configured state through the PMS plant operations (``control.pms.plant_ops``: start
   permissives, tie close check).
3. PMS (every ``pms.every_n_steps`` steps): EEMS requests queued at the previous EEMS run, the
   state machine (``control.pms.sequencer``) and the genset PMS (``control.pms.genset_pms``).
4. Interlocks (``control.pms.interlocks``): rule interlocks and the bus-loss interlock; guards
   read the present states and the last committed step.
5. EEMS (every ``supervisor.every_n_steps`` steps; ``control.eems``): plan (when due), then the
   strategy's step; the commands of its last run are applied on top of the configured state
   until its next run (role-locked references are rejected).
6. Topology check (one balancing set per energised island, no passive mesh); a problem stops
   the run with ``TopologyError``.
7. Network balance at L1 (``core.solver.BalanceSolver``): bus voltages from the balancing
   setpoints, port flows, unserved and curtailed power. With ``runtime.initialization:
   steady_state``, step 0 is solved and committed without ramp limits, so units start at the
   operating point of the first step (default ``none``: from the configured initial states).
8. Commit: every unit advances its states with the solved flows and returns its metrics; then
   the lifecycle timers advance by dt.

Channels (SI with per-unit mirrors), declared before the run: ``unit.<u>.<channel>``
(``Unit.channels``; a unit must return exactly these metrics), ``unit.<u>.flag_limiting``,
``unit.<u>.P_shed_W`` / ``P_curtailed_W`` (units with a priority), ``unit.<u>.P_clipped_W``
(units with two or more ports and a mode P or I; transfer clip of ``core.solver``),
``bus.<b>.{v_pu, p_residual_w, p_residual_pu, unserved_w, curtailed_w}`` (and ``f_pu`` on AC
buses; unserved and curtailed power at the island root bus), ``tie.<t>.p_w``,
``system.{...}``, ``solver.{iterations, converged}``, and ``supervisor.<metric>`` as returned
by the supervisor. The log profile, extra channel patterns and decimation of ``logging`` select
what is recorded (``io.timeseries``); the run KPIs integrate every step.

Run checks recorded in the summary: steps without solver convergence, unit flow problems
(``check_port_flows``: loss < 0, non-finite values), maximum bus residual, unserved and curtailed
energy.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

import numpy as np

from mcpowersimpy.config.build import build_network, solver_settings
from mcpowersimpy.config.schema import ObjectivesEvent, PmsEvent, Scenario
from mcpowersimpy.control.eems.runner import EemsRunner
from mcpowersimpy.control.interface import Commands
from mcpowersimpy.control.pms.genset_pms import GensetGroup
from mcpowersimpy.control.pms.guards import PlantView, signal_channels
from mcpowersimpy.control.pms.interlocks import Interlocks
from mcpowersimpy.control.pms.plant_ops import PlantOps
from mcpowersimpy.control.pms.sequencer import STATE_CODE, Sequencer, check_sequences
from mcpowersimpy.core.contract import Category, Mode, PortFlow, PortKind, StepContext, Unit
from mcpowersimpy.core.lifecycle import LifecycleState
from mcpowersimpy.core.network import TopologyError
from mcpowersimpy.core.registry import UnitRegistry
from mcpowersimpy.core.solver import BalanceSolver, Solution
from mcpowersimpy.core.timebase import EventQueue, Timebase
from mcpowersimpy.io.timeseries import TimeSeries, select_channels
from mcpowersimpy.kpi.book import KpiBook, KpiConfig

# Lifecycle state codes of the channel unit.<u>.lc_state (WP5).
LC_CODE = {
    LifecycleState.OFF: 0.0,
    LifecycleState.PRECHARGE: 1.0,
    LifecycleState.READY: 2.0,
    LifecycleState.RUN: 3.0,
    LifecycleState.STOPPING: 4.0,
    LifecycleState.FAULT: 5.0,
}
_RESERVE_CATEGORIES = (Category.PRODUCER, Category.STORAGE)
ENGINE_NOTE = "mcpowersimpy v1 engine (unit contract, L1 network balance)"
J_PER_KWH = 3.6e6


@dataclass
class EngineOutputs:
    summary: dict[str, Any]
    timeseries: TimeSeries


class Engine:
    """Runs one validated schema v1 scenario."""

    def __init__(self, scenario: Scenario, registry: UnitRegistry | None = None) -> None:
        self.scenario = scenario
        self.net = build_network(scenario, registry)
        self.solver = BalanceSolver(self.net, solver_settings(scenario))
        rt = scenario.runtime
        self.timebase = Timebase(rt.dt_s, rt.steps)
        for u in self.net.units.values():
            u.bind_run(rt.dt_s, rt.steps, self.net.buses)
        self.timeline: EventQueue = EventQueue(list(scenario.timeline), rt.dt_s)
        sup = scenario.supervisor
        self.sup_every = sup.every_n_steps if sup is not None else 1
        self.steady_state_init = rt.initialization == "steady_state"
        self.decimation = scenario.logging.decimation
        self._dead_buses: set[str] = set()
        self.unit_info = [  # configured; outputs in the scenario's declared order
            self._unit_info(u, self.net.buses) for u in self._declared_units()
        ]
        self.bus_info = {
            name: {
                "kind": b.kind.value,
                "v_base_v": b.base.v_base_v,
                "s_base_va": b.base.s_base_va,
                "f_base_hz": b.f_base_hz,
            }
            for name, b in self.net.buses.items()
        }
        self._has_fsm = scenario.pms is not None and bool(scenario.pms.sequences)
        self.all_channels = self.declared_channels()
        self._commands = Commands()
        # Configured (mode, power reference, current reference) of units with a command.
        self._saved: dict[str, tuple[Mode, PortFlow, float]] = {}
        self._saved_taps: dict[str, float] = {}
        self._saved_v: dict[str, tuple[float, float]] = {}
        self.event_log: list[dict[str, Any]] = []
        # PMS layer (WP4): plant operations with permissives, interlocks, bus-loss reaction.
        pms = scenario.pms
        self.ops = PlantOps(
            self.net,
            pms.permissives if pms is not None else None,
            {t.name: (t.sync_dv_pu, t.sync_df_pu) for t in scenario.ties},
        )
        self.interlocks = Interlocks(
            self.net,
            self.ops,
            pms.interlocks if pms is not None else None,
            pms.bus_loss.action if pms is not None else "stop",
            pms.bus_loss.include_consumers if pms is not None else False,
        )
        self.view: PlantView = self.ops.view  # shared by the timeline, the PMS and the guards
        if pms is not None:
            guards = [g for gs in pms.permissives.values() for g in gs]
            guards += [g for r in pms.interlocks for g in r.when]
            for seq in pms.sequences.values():
                for step in [*seq.start, *seq.stop]:
                    guards += [w for w in step.wait if w.dwell_s is None]
            unknown = sorted(signal_channels(guards) - set(self.all_channels))
            if unknown:
                raise ValueError(f"pms: unknown signal channels {unknown}")
        # State machine with start/stop sequences (WP4); statically checked on the topology.
        self.sequencer: Sequencer | None = None
        self.pms_every = pms.every_n_steps if pms is not None else 1
        if self._has_fsm:
            assert pms is not None
            problems = check_sequences(self.net, pms)
            if problems:
                raise ValueError("pms sequences: " + "; ".join(problems))
            self.sequencer = Sequencer(self.net, self.ops, pms, self.view)
            self.ops.role_lock = self.sequencer.locked_family
        # Genset PMS groups (WP4): active without sequences or while the state machine runs.
        self.gensets = [GensetGroup(self.net, self.ops, g) for g in (pms.gensets if pms else [])]
        # EEMS (WP5): strategy, measurement layer, forecaster, results and PMS requests.
        self.eems = EemsRunner(self) if sup is not None else None
        if self.eems is not None:
            self.all_channels += [f"meas.{n}" for n in self.eems.meas.channels()]
        unit_kpi = {u.name: frozenset(u.kpi_channels) for u in self.net.units.values()}
        log = scenario.logging
        self.log_channels = select_channels(self.all_channels, log.profile, log.channels, unit_kpi)
        selected_late = set(select_channels(["supervisor.x"], log.profile, log.channels))

        def late_ok(name: str) -> bool:
            return bool(selected_late) or bool(select_channels([name], "kpi", log.channels))

        self._late_ok = late_ok
        # KPI book (WP5, D4.2 Ch. 8): every committed row, independent of the log selection.
        self.book = KpiBook(
            self.unit_info,
            self.bus_info,
            KpiConfig.from_scenario(scenario),
            rt.dt_s,
            rt.steps,
            self.all_channels,
        )

    def _declared_units(self) -> list[Unit]:
        """Units in the scenario's declared order (outputs); computation uses the canonical
        name order of ``net.units`` (WP8)."""
        return [self.net.units[n] for n in self.net.declared_order]

    def declared_channels(self) -> list[str]:
        """All channels of a row except the supervisor metrics, in log order."""
        out = ["k", "t_s"]
        for u in self._declared_units():
            out += [f"unit.{u.name}.{c}" for c in u.channels()]
            out.append(f"unit.{u.name}.lc_state")
            out.append(f"unit.{u.name}.flag_limiting")
            if u.shed_priority > 0:
                out.append(f"unit.{u.name}.P_shed_W")
            if u.curtail_priority > 0:
                out.append(f"unit.{u.name}.P_curtailed_W")
            if _transfer_capable(u):
                out.append(f"unit.{u.name}.P_clipped_W")
        for name, bus in self.net.buses.items():
            out.append(f"bus.{name}.v_pu")
            if bus.kind is PortKind.AC:
                out.append(f"bus.{name}.f_pu")
            out += [
                f"bus.{name}.{c}"
                for c in ("p_residual_w", "p_residual_pu", "unserved_w", "curtailed_w", "dead")
            ]
        out += [f"tie.{t}.p_w" for t in self.net.ties]
        if self._has_fsm:
            out += ["pms.state", "pms.sequence", "pms.step", "pms.alarm"]
        out += [
            "system.unserved_power_w",
            "system.curtailed_power_w",
            "system.clipped_power_w",
            "system.reserve_w",
            "system.max_abs_bus_residual_pu",
            "solver.iterations",
            "solver.converged",
        ]
        return out

    # -- configured state and commands -------------------------------------------------------

    def _restore(self) -> None:
        for name, (mode, ref, i_ref) in self._saved.items():
            u = self.net.units[name]
            u.set_mode(mode)
            u.set_reference(ref.p_w, ref.q_var)
            if Mode.I in u.modes:
                u.set_current_reference(i_ref)
        self._saved.clear()
        for name, tap in self._saved_taps.items():
            self.net.units[name].set_tap(tap)  # type: ignore[attr-defined]
        self._saved_taps.clear()
        for name, (v, f) in self._saved_v.items():
            u = self.net.units[name]
            u.v_ref_pu, u.f_ref_pu = v, f
        self._saved_v.clear()
        for u in self.net.units.values():
            u.clear_limits()

    def _topology_problems(self, topo: Any) -> list[str]:
        """Topology problems that stop the run. An energised island without a balancing unit is
        accepted (a dead island whose loads keep their demand, booked as unserved power) if one
        of its buses was energised earlier in the run and the bus-loss interlock is active."""
        if self.interlocks.bus_loss == "off":
            return list(topo.problems)
        dead = {
            isl.name
            for isl in topo.islands
            if isl.energised and not isl.balancing and self.interlocks.lived_buses & set(isl.buses)
        }
        return [
            p
            for p in topo.problems
            if not (
                p.endswith("no balancing unit")
                and any(p.startswith(f"island '{n}' ") for n in dead)
            )
        ]

    def _role_locked(self, name: str, t_s: float, kind: str = "p") -> bool:
        """A supervisor reference command would move a unit out of its locked balancing role
        (counted, logged and returned to the strategy as a rejected result)."""
        lock = self.ops.role_lock(name) if self.ops.role_lock is not None else None
        if lock == "balancing":
            self.ops.n_rejected += 1
            if self.sequencer is not None:
                self.sequencer.n_role_rejections += 1
            if self.eems is not None:
                self.eems.reject_engine(name, t_s, kind)
            return True
        return False

    def _apply_commands(self, cmds: Commands, t_s: float = math.nan) -> None:
        cmds.references = {
            n: f for n, f in cmds.references.items() if not self._role_locked(n, t_s)
        }
        cmds.current_references = {
            n: i for n, i in cmds.current_references.items() if not self._role_locked(n, t_s, "i")
        }
        for name, flow in cmds.references.items():
            u = self.net.units[name]
            self._saved[name] = (u.mode, u.reference_setpoint, u.current_setpoint)
            u.set_mode(Mode.P)
            u.set_reference(flow.p_w, flow.q_var)
        for name, i_a in cmds.current_references.items():
            u = self.net.units[name]
            self._saved[name] = (u.mode, u.reference_setpoint, u.current_setpoint)
            u.set_mode(Mode.I)
            u.set_current_reference(i_a)
        for name, items in cmds.limits.items():
            u = self.net.units[name]
            for port, lo, hi in items:
                u.set_limit(port, lo, hi)
        for name, tap in cmds.taps.items():
            u = self.net.units[name]
            self._saved_taps[name] = float(u.tap)  # type: ignore[attr-defined]
            u.set_tap(tap)  # type: ignore[attr-defined]
        for name, (v, f) in cmds.voltages.items():
            u = self.net.units[name]
            self._saved_v[name] = (u.v_ref_pu, u.f_ref_pu)
            u.v_ref_pu = v
            if f is not None:
                u.f_ref_pu = f

    def _apply_event(self, ev: Any, t_s: float) -> None:
        """Timeline event through the plant operations (permissives, tie checks; WP4) or, for a
        ``pms`` event, to the state machine."""
        if isinstance(ev, PmsEvent):
            if self.sequencer is None:
                raise ValueError("pms event without sequences")
            self.event_log += self.sequencer.command(ev.command, ev.sequence, t_s)
            return
        if isinstance(ev, ObjectivesEvent):
            assert self.eems is not None  # checked by the schema
            self.event_log.append(self.eems.set_objectives(ev.set, t_s))
            return
        self.event_log.append(self.ops.apply(ev, t_s, "timeline"))

    # -- run ---------------------------------------------------------------------------------

    def run(self) -> EngineOutputs:
        seed = int(self.scenario.runtime.seed)
        random.seed(seed)
        np.random.seed(seed)
        net = self.net
        for u in net.units.values():  # units with stochastic parts draw from the scenario seed
            seed_rng = getattr(u, "seed_rng", None)
            if callable(seed_rng):
                seed_rng(seed)
        dt = self.timebase.dt_s
        dec = self.decimation
        ts = TimeSeries(self.log_channels, math.ceil(self.timebase.steps / dec), late=self._late_ok)
        acc = _Accumulator(list(net.buses))
        self._last_row: dict[str, float] = {}
        for k, t in self.timebase:
            self._restore()
            self.view.row = self._last_row  # guards read the last committed step
            for ev in self.timeline.pop_due(t):
                self._apply_event(ev, t)
            pms_due = Timebase.due(k, self.pms_every)
            eems = self.eems
            if eems is not None and pms_due and eems.queue_pms:
                for g in self.gensets:  # offload ramp of a requested stop starts from this row
                    g.last_row = self._last_row
                self.event_log += eems.run_pms_requests(t)
            if self.sequencer is not None:
                self.sequencer.advance_ramps(dt)
                if pms_due:
                    self.event_log += self.sequencer.tick(t)
            if pms_due and (self.sequencer is None or self.sequencer.state == "RUN"):
                for g in self.gensets:
                    self.event_log += g.tick(t, self._last_row)
            self.event_log += self.interlocks.step(t, self.view)
            sup_metrics: dict[str, float] = {}
            if eems is not None:
                eems.sample(t)
                if Timebase.due(k, self.sup_every):
                    sup_metrics = eems.tick(k, t, self._last_row)
                    self._commands = eems.commands
            self._apply_commands(self._commands, t)
            if eems is not None and eems.events:
                self.event_log += eems.drain_events()
            topo = net.topology()
            problems = self._topology_problems(topo)
            if problems:
                raise TopologyError(f"t = {t} s: " + "; ".join(problems))
            # Dead buses (WP8, logged as bus.<b>.dead): islands with running units but no
            # balancing unit, accepted above as a dead island (bus-loss interlock).
            self._dead_buses = {
                b for isl in topo.islands if isl.energised and not isl.balancing for b in isl.buses
            }
            ramp_free = k == 0 and self.steady_state_init
            sol = self.solver.solve(t, dt, ramp_free)
            row = self._commit(k, t, dt, sol, ramp_free)
            if eems is not None:
                row.update(eems.after_commit(row, dt))
            self.book.add(row)
            self._last_row = row
            self.interlocks.record(topo)
            if k % dec == 0:
                ts.append(row, {f"supervisor.{m}": float(v) for m, v in sup_metrics.items()})
            acc.add(sol, dt)
            for u in net.units.values():
                u.lifecycle.advance(dt, round(t + dt, 9))
        summary = self._summary(acc)
        summary["logging"] = {
            "profile": self.scenario.logging.profile,
            "decimation": dec,
            "channels": len(ts.names),
            "rows": len(ts),
        }
        return EngineOutputs(summary=summary, timeseries=ts)

    def _commit(
        self,
        k: int,
        t: float,
        dt: float,
        sol: Solution,
        ramp_free: bool = False,
    ) -> dict[str, float]:
        net = self.net
        ctx = StepContext(t, dt, net.buses, ramp_free)
        row: dict[str, float] = {"k": float(k), "t_s": t}
        reserve = 0.0
        for u in net.units.values():
            reserve_port = (
                u.output_port() if u.category in _RESERVE_CATEGORIES and u.is_running else None
            )
            cap = u.capability(ctx)[reserve_port] if reserve_port is not None else None
            metrics = u.commit(ctx, sol.flows[u.name], dt)
            if cap is not None:  # headroom of a running source within the step's window
                reserve += max(0.0, -cap.p_min_w + metrics[f"{reserve_port}.P_W"])
            row[f"unit.{u.name}.lc_state"] = LC_CODE[u.lifecycle.state]
            declared = u.channels()
            if len(metrics) != len(declared) or any(c not in metrics for c in declared):
                raise ValueError(
                    f"unit '{u.name}': metrics {sorted(metrics)} differ from its declared "
                    f"channels {sorted(declared)}"
                )
            for key in declared:
                row[f"unit.{u.name}.{key}"] = float(metrics[key])
            row[f"unit.{u.name}.flag_limiting"] = float(sol.limiting.get(u.name, False))
            if u.shed_priority > 0:
                row[f"unit.{u.name}.P_shed_W"] = sol.shed_w.get(u.name, 0.0)
            if u.curtail_priority > 0:
                row[f"unit.{u.name}.P_curtailed_W"] = sol.curtailed_unit_w.get(u.name, 0.0)
            if _transfer_capable(u):
                row[f"unit.{u.name}.P_clipped_W"] = sol.clipped_unit_w.get(u.name, 0.0)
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
            row[f"bus.{name}.dead"] = 1.0 if name in self._dead_buses else 0.0
        for name, p in sol.tie_flows_w.items():
            row[f"tie.{name}.p_w"] = p
        if self.sequencer is not None:
            sq = self.sequencer
            row["pms.state"] = float(STATE_CODE[sq.state])
            row["pms.sequence"] = float(sq.codes.get(sq.seq, 0) if sq.seq is not None else 0)
            row["pms.step"] = float(sq.step + 1 if sq.state in ("STARTING", "STOPPING") else 0)
            row["pms.alarm"] = float(bool(sq.alarm))
        row["system.unserved_power_w"] = sol.unserved_w
        row["system.curtailed_power_w"] = sol.curtailed_w
        row["system.reserve_w"] = reserve
        row["system.clipped_power_w"] = sol.clipped_w
        row["system.max_abs_bus_residual_pu"] = sol.max_residual_pu
        row["solver.iterations"] = float(sol.iterations)
        row["solver.converged"] = float(sol.converged)
        return row

    @staticmethod
    def _unit_info(u: Any, buses: Any) -> dict[str, Any]:
        """Type, category, ports, output port and ratings of a unit (for post-processing)."""
        try:
            out_port = u.output_port()
        except ValueError:
            out_port = u.ports[-1].name
        return {
            "name": u.name,
            "type": type(u).__name__,
            "category": u.category.value,
            "mode": u.mode.value,
            "ports": dict(u.port_buses),
            "output_port": out_port,
            "ratings": u.ratings(buses),
        }

    def _summary(self, acc: _Accumulator) -> dict[str, Any]:
        sc = self.scenario
        provenance: list[dict[str, Any]] = []
        for u in self._declared_units():
            provenance += [{"unit": u.name, **p} for p in u.provenance]
        return {
            "scenario": sc.meta.name,
            "schema_version": sc.schema_version,
            "engine": "v1",
            "dt": self.timebase.dt_s,
            "steps": self.timebase.steps,
            "seed": int(sc.runtime.seed),
            "buses": list(self.net.buses),
            "bus_info": self.bus_info,
            "units": list(self.net.declared_order),
            "unit_info": self.unit_info,
            "note": ENGINE_NOTE,
            "provenance": provenance,
            "events": self.event_log,
            "pms_events": self.sequencer.events if self.sequencer is not None else [],
            "lifecycle_events": [
                self._lifecycle_entry(u, e)
                for u in self._declared_units()
                for e in u.lifecycle.events
            ],
            "kpis": self._kpis(acc),
        }

    def _kpis(self, acc: _Accumulator) -> dict[str, Any]:
        """Run KPIs; units with run-level KPIs add ``units.<name>`` (``Unit.summary_kpis``)."""
        out = acc.kpis()
        out["pms"] = {
            "rejected_commands": self.ops.n_rejected,
            "interlocks_fired": self.interlocks.n_fired,
            "bus_loss_commands": self.interlocks.n_bus_loss,
        }
        if self.gensets:
            out["pms"]["gensets"] = {g.spec.name: g.kpis() for g in self.gensets}
        if self.sequencer is not None:
            sq = self.sequencer
            out["pms"].update(
                {
                    "final_state": sq.state,
                    "alarm": sq.alarm,
                    "alarms": sq.n_alarms,
                    "timeouts": sq.n_timeouts,
                    "role_rejections": sq.n_role_rejections,
                    "sequence_codes": dict(sq.codes),
                }
            )
        units = {u.name: k for u in self._declared_units() if (k := u.summary_kpis())}
        if units:
            out["units"] = units
        if self.eems is not None:
            out["eems"] = self.eems.kpis()
        out["book"] = self.book.result(units, out["pms"], self.event_log)
        return out

    @staticmethod
    def _lifecycle_entry(u: Any, e: Any) -> dict[str, Any]:
        entry = {
            "unit": u.name,
            "t_s": e.t_s,
            "from": e.from_state.value,
            "to": e.to_state.value,
            "cause": e.cause,
        }
        if u.state_labels:  # type-specific state names, for example the D4.2 FC states
            entry["from_label"] = u.state_label(e.from_state)
            entry["to_label"] = u.state_label(e.to_state)
        return entry


class _Accumulator:
    """Run-level diagnostics (energies in kWh)."""

    def __init__(self, buses: list[str]) -> None:
        self.buses = buses
        self.unserved_j = 0.0
        self.curtailed_j = 0.0
        self.clipped_j = 0.0
        self.max_unserved_w = 0.0
        self.max_curtailed_w = 0.0
        self.max_clipped_w = 0.0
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
        clip = sol.clipped_w
        self.clipped_j += clip * dt
        self.max_clipped_w = max(self.max_clipped_w, clip)
        # A step counts as unserved only above the slack tolerance (``IslandResult.saturated``),
        # not for a numerical residue.
        if any(isl.saturated and isl.unserved_w > 0.0 for isl in sol.islands.values()):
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
            "total_clipped_energy_kwh": self.clipped_j / J_PER_KWH,
            "max_clipped_power_w": self.max_clipped_w,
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


def _transfer_capable(u: Any) -> bool:
    """Units that can be transfer followers (two or more ports and a mode P or I); they log
    ``P_clipped_W`` (``core.solver``, transfer clip)."""
    return len(u.ports) >= 2 and bool({Mode.P, Mode.I} & set(u.modes))


def run_scenario_v1(scenario: Scenario, registry: UnitRegistry | None = None) -> EngineOutputs:
    """Build and run a validated schema v1 scenario."""
    return Engine(scenario, registry).run()

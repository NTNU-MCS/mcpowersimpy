"""Engine glue of the EEMS (WP5): strategy, measurement layer, forecaster, commands, results and
PMS requests. The engine calls, per plant step:

1. ``run_pms_requests(t)`` on PMS ticks, before the state machine and the genset PMS (requests
   queued at the previous EEMS run);
2. ``sample(t)`` before the EEMS stage (synthetic measurement signals);
3. ``tick(k, t)`` on EEMS ticks: plan (if due), then ``step``; returns the metrics;
4. ``reject_engine(name, t)`` for a legacy-view reference dropped by the role lock;
5. ``after_commit(row, dt)``: measurement samples, ``achieved`` of the run's results, recent KPIs.

The legacy view is built exactly as before WP5 (bus voltages applied, one ``Commands`` per run),
so the baseline strategies give bit-identical results without measurement rules.
"""

from __future__ import annotations

import math
from collections import Counter, deque
from typing import TYPE_CHECKING, Any

from mcpowersimpy.config.schema import LifecycleAction, ObjectivesSpec
from mcpowersimpy.control.eems.api import CommandResult, Observation, RateContract
from mcpowersimpy.control.eems.forecast import Forecaster
from mcpowersimpy.control.eems.io import EemsIO, Roles, build_observation, unit_rating_w
from mcpowersimpy.control.eems.measurement import Measurement
from mcpowersimpy.control.eems.plugins import resolve_strategy, validate_config
from mcpowersimpy.control.eems.strategies.baselines import FunctionStrategy
from mcpowersimpy.control.interface import Commands, SupervisorView, bus_demand_w
from mcpowersimpy.core.contract import Category, StepContext, Unit

if TYPE_CHECKING:
    from mcpowersimpy.core.engine import Engine

# Command kinds counted in kpis.eems (p_out is a power reference like p).
_KIND = {"p_out": "p"}
_KPI_KEYS = ("fuel_kg", "h2_kg", "co2_kg", "prime_energy_kwh", "unserved_kwh", "clipped_kwh")


class EemsRunner:
    def __init__(self, engine: Engine) -> None:
        sc = engine.scenario
        spec = sc.supervisor
        assert spec is not None
        self.engine = engine
        self.net = engine.net
        self.spec = spec
        dt = sc.runtime.dt_s
        self.dt = dt
        self.every = spec.every_n_steps
        plan = spec.plan
        self.rates = RateContract(
            dt_s=dt,
            pms_period_s=engine.pms_every * dt,
            eems_period_s=self.every * dt,
            plan_every_s=plan.every_s if plan else None,
            horizon_s=plan.horizon_s if plan else None,
            step_s=plan.step_s if plan else None,
        )
        self.plan_every = int(round(plan.every_s / dt)) if plan else None
        self.roles = Roles(dict(spec.units), dict(spec.bus_roles), frozenset(self.net.units))
        self.unit_ratings = {n: unit_rating_w(u, self.net.buses) for n, u in self.net.units.items()}
        self.objectives: ObjectivesSpec = spec.objectives
        seed = int(sc.runtime.seed)
        signals = [*engine.all_channels, *(f"bus.{b}.demand_w" for b in self.net.buses)]
        self.meas = Measurement(spec.observation, signals, dt, seed, self._s_base_of)
        self.demand_signals = [
            b for b in self.net.buses if f"bus.{b}.demand_w" in self.meas.signals
        ]
        co2 = {
            u.name: float(u.co2_factor) for u in self.net.units.values() if hasattr(u, "co2_factor")
        }
        self.forecaster = Forecaster(
            spec.forecast,
            self.net,
            sc.timeline,
            seed,
            lambda: self.objectives.fuel_price_per_kg,
            co2,
        )
        self.flag_channels = {
            u.name: [c for c in engine.all_channels if c.startswith(f"unit.{u.name}.flag_")]
            for u in self.net.units.values()
        }
        # Run state.
        self.t = 0.0
        self.k = 0
        self.ctx = StepContext(0.0, dt, self.net.buses)
        self.last_row: dict[str, float] = {}
        self.commands = Commands()
        self.active_plan: Any = None
        self._plan_pms_done: set[int] = set()
        self._demand: dict[str, float] | None = None
        self._issued: list[tuple[CommandResult, Unit, str | None]] = []
        self.inbox: list[CommandResult] = []
        self.delivered: list[CommandResult] = []
        self.queue_pms: list[tuple[CommandResult, tuple[str, str, str | None]]] = []
        self.events: list[dict[str, Any]] = []
        self.n_commands = 0
        self.n_accepted = 0
        self.n_rejected = 0
        self.n_pms_requests = 0
        self.by_reason: Counter[str] = Counter()
        self.by_kind: Counter[str] = Counter()
        self.n_view = 0
        self._sink: Counter[str] = Counter()  # commands the sink issued in this run, by kind
        # Recent KPIs (only for strategies other than the supervisor functions).
        cls = resolve_strategy(spec.type)
        self.track = not issubclass(cls, FunctionStrategy)
        self._cum = dict.fromkeys(_KPI_KEYS, 0.0)
        n_win = int(math.ceil(spec.observation.kpi_window_s / dt - 1e-9))
        # Cumulative values at the end of each step; the start (zeros) is the first entry, so the
        # window holds the last n_win steps (all steps while the run is shorter).
        self._hist: deque[tuple[float, dict[str, float]]] = deque(maxlen=n_win + 1)
        self._hist.append((-dt, dict(self._cum)))
        self._sum_channels = self._kpi_channels()
        self.io = EemsIO(self)
        self.strategy = cls(validate_config(cls, spec.config), self.io)
        self.strategy.set_objectives(self.objectives)

    # -- helpers ----------------------------------------------------------------------------------

    def _s_base_of(self, name: str) -> float | None:
        parts = name.split(".")
        if not name.endswith(("_W", "_w")):
            return None
        if parts[0] == "bus" and parts[1] in self.net.buses:
            return self.net.buses[parts[1]].base.s_base_va
        if parts[0] == "unit" and parts[1] in self.net.units:
            u = self.net.units[parts[1]]
            port = parts[2] if len(parts) > 3 and parts[2] in u.port_buses else None
            if port is None:
                try:
                    port = u.output_port()
                except ValueError:
                    port = u.ports[0].name
            return self.net.buses[u.port_buses[port]].base.s_base_va
        return None

    def _kpi_channels(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {"fuel_kg": [], "h2_kg": [], "co2_kg": [], "prime": []}
        names = set(self.engine.all_channels)
        for u in self.net.units.values():
            for key, ch in (("fuel_kg", "fuel_kg"), ("h2_kg", "m_h2_kg"), ("co2_kg", "co2_kg")):
                if f"unit.{u.name}.{ch}" in names:
                    out[key].append(f"unit.{u.name}.{ch}")
            if u.category is Category.PRODUCER:
                out["prime"] += [f"unit.{u.name}.{p}.P_W" for p in u.port_buses]
        return out

    def lock(self, name: str) -> str | None:
        ops = self.engine.ops
        return ops.role_lock(name) if ops.role_lock is not None else None

    def count_role_rejection(self) -> None:
        self.engine.ops.n_rejected += 1
        if self.engine.sequencer is not None:
            self.engine.sequencer.n_role_rejections += 1

    def measured(self, name: str, raw: float) -> float:
        return self.meas.measured(name, raw) if self.meas.active else raw

    def observed_demand(self) -> dict[str, float]:
        raw = self._demand if self._demand is not None else bus_demand_w(self.net, self.ctx)
        return {b: self.measured(f"bus.{b}.demand_w", v) for b, v in raw.items()}

    def online_gensets(self) -> tuple[str, ...]:
        return tuple(n for g in self.engine.gensets for n in g.online())

    def observation(self) -> Observation:
        return build_observation(self)

    # -- command results --------------------------------------------------------------------------

    def reject(self, res: CommandResult, code: str, reason: str) -> CommandResult:
        res.accepted = False
        res.code = code
        res.reason = reason
        self.n_commands += 1
        self.n_rejected += 1
        self.by_kind[_KIND.get(res.kind, res.kind)] += 1
        self.by_reason[code] += 1
        self.inbox.append(res)
        self.events.append(res.as_event())
        return res

    def accept(self, res: CommandResult, unit: Unit, port: str | None) -> CommandResult:
        kind = _KIND.get(res.kind, res.kind)
        self.n_commands += 1
        self.n_accepted += 1
        self.by_kind[kind] += 1
        self._sink[kind] += 1
        self._issued.append((res, unit, port))
        return res

    def queue(self, res: CommandResult, request: tuple[str, str, str | None]) -> CommandResult:
        self.n_pms_requests += 1
        self.queue_pms.append((res, request))
        return res

    def reject_engine(self, name: str, t_s: float, kind: str = "p") -> None:
        """A legacy-view reference dropped by the role lock (counted by the engine). The command
        was counted as issued and accepted at the end of its EEMS run; it becomes rejected."""
        res = CommandResult(t_s, kind, name, None, True, source="eems:view")
        self.n_accepted -= 1
        res.accepted = False
        res.code = "role_lock"
        res.reason = "role locked (balancing) by the active PMS sequence"
        self.n_rejected += 1
        self.by_reason["role_lock"] += 1
        self.inbox.append(res)
        self.events.append(res.as_event())

    # -- PMS requests -----------------------------------------------------------------------------

    def run_pms_requests(self, t_s: float) -> list[dict[str, Any]]:
        log: list[dict[str, Any]] = []
        queued, self.queue_pms = self.queue_pms, []
        for res, (target, cmd, name) in queued:
            log += self._execute(res, target, cmd, name, t_s)
            if res.accepted:
                self.inbox.append(res)
        return log

    def _final_reject(self, res: CommandResult, code: str, reason: str) -> list[dict[str, Any]]:
        res.accepted = False
        res.code = code
        res.reason = reason
        self.n_rejected += 1
        self.by_reason[code] += 1
        self.inbox.append(res)
        return [res.as_event()]

    def _execute(
        self, res: CommandResult, target: str, cmd: str, name: str | None, t_s: float
    ) -> list[dict[str, Any]]:
        e = self.engine
        if target == "sequence":
            if e.sequencer is None:
                return self._final_reject(res, "no_sequences", "no pms sequences defined")
            entries = e.sequencer.command(cmd, name, t_s, source="eems")
            head = entries[0]
            if not head["accepted"]:
                res.accepted = False
                res.code = "rejected"
                res.reason = head.get("reason", "")
                self.n_rejected += 1
                self.by_reason["rejected"] += 1
                self.inbox.append(res)
            else:
                res.accepted = True
            return entries
        assert name is not None
        if self.lock(name) is not None:
            msg = f"unit '{name}' is owned by the active PMS sequence"
            return self._final_reject(res, "sequence_owned", msg)
        group = next((g for g in e.gensets if name in g.units), None)
        if group is not None:
            if group.spec.method != "eems":
                msg = f"managed by {group.spec.method} (genset group '{group.spec.name}')"
                return self._final_reject(res, "pms_managed", msg)
            entries, reason = group.request(name, cmd, t_s)
        else:
            entry = e.ops.apply(
                LifecycleAction(action="lifecycle", unit=name, command=cmd.upper()), t_s, "eems"
            )
            entries, reason = [entry], entry.get("reason", "")
        if reason:
            res.accepted = False
            res.code = "rejected"
            res.reason = reason
            self.n_rejected += 1
            self.by_reason["rejected"] += 1
            self.inbox.append(res)
            if not entries:
                entries = [res.as_event()]
        else:
            res.accepted = True
        return entries

    # -- per step ---------------------------------------------------------------------------------

    def sample(self, t_s: float) -> None:
        """Synthetic signals of the measurement layer (every plant step, EEMS stage)."""
        self.ctx = StepContext(t_s, self.dt, self.net.buses)
        if self.demand_signals:
            self._demand = bus_demand_w(self.net, self.ctx)
            for b in self.demand_signals:
                self.meas.update(f"bus.{b}.demand_w", self._demand[b])
        else:
            self._demand = None

    def tick(self, k: int, t_s: float, last_row: dict[str, float]) -> dict[str, float]:
        net = self.net
        net.apply_bus_voltages(net.topology())
        self.t = t_s
        self.k = k
        self.last_row = last_row
        self.ctx = StepContext(t_s, self.dt, net.buses)
        self.commands = Commands()
        self.delivered, self.inbox = self.inbox, []
        if self.meas.active:
            self.meas.draw()
        measure = self.meas.measured if self.meas.active else None
        self.io.view = SupervisorView(
            net,
            self.ctx,
            self.spec.units,
            self.spec.bus_roles,
            self.commands,
            measure,
            self._demand,
        )
        if self.plan_every is not None and k % self.plan_every == 0:
            assert self.rates.horizon_s is not None
            plan = self.strategy.plan(t_s, self.rates.horizon_s)
            if plan is not None:
                self.active_plan = plan
                self._plan_pms_done = set()
        if self.active_plan is not None:
            for i, (t_req, target, cmd, name) in enumerate(self.active_plan.pms):
                if i in self._plan_pms_done or t_req > t_s + 1e-9:
                    continue
                self._plan_pms_done.add(i)
                if target == "sequence":
                    self.io.pms.sequence(cmd, name)
                else:
                    self.io.pms.unit(name or "", cmd)
        self._sink = Counter()
        metrics = {k_: float(v) for k_, v in self.strategy.step(t_s).items()}
        # Commands issued through the legacy view (baselines): those not issued by the sink.
        for kind, n in self.commands.issued.items():
            legacy = n - self._sink.get(kind, 0)
            if legacy > 0:
                self.n_commands += legacy
                self.n_accepted += legacy
                self.n_view += legacy
                self.by_kind[kind] += legacy
        return metrics

    def set_objectives(self, changes: dict[str, Any], t_s: float) -> dict[str, Any]:
        self.objectives = ObjectivesSpec.model_validate({**self.objectives.model_dump(), **changes})
        self.strategy.set_objectives(self.objectives)
        return {
            "t_s": t_s,
            "action": "objectives",
            "source": "timeline",
            "accepted": True,
            "set": dict(changes),
        }

    def after_commit(self, row: dict[str, float], dt: float) -> dict[str, float]:
        """Measurement samples, ``achieved`` of the run's accepted commands, recent KPIs;
        returns the ``meas.*`` row values."""
        if self._issued:
            for res, u, port in self._issued:
                res.achieved = self._achieved(res, u, port, row)
                self.inbox.append(res)
            self._issued = []
        if self.track:
            self._track(row, dt)
        if not self.meas.active:
            return {}
        self.meas.update_row(row)
        return self.meas.logged()

    def _achieved(
        self, res: CommandResult, u: Unit, port: str | None, row: dict[str, float]
    ) -> float | None:
        name = u.name
        if res.kind == "p" and port is not None:
            return row.get(f"unit.{name}.{port}.P_W")
        if res.kind in ("p_out", "limit") and port is not None:
            p = row.get(f"unit.{name}.{port}.P_W")
            if p is None:
                return None
            if res.kind == "limit":
                return -p
            return -p / self.net.buses[u.port_buses[port]].base.s_base_va
        if res.kind == "v" and port is not None:
            return row.get(f"bus.{u.port_buses[port]}.v_pu")
        if res.kind == "tap":
            return float(getattr(u, "tap", math.nan))
        return None

    def _track(self, row: dict[str, float], dt: float) -> None:
        ch = self._sum_channels
        c = self._cum
        c["fuel_kg"] = math.fsum(row.get(n, 0.0) for n in ch["fuel_kg"])
        c["h2_kg"] = math.fsum(row.get(n, 0.0) for n in ch["h2_kg"])
        c["co2_kg"] = math.fsum(row.get(n, 0.0) for n in ch["co2_kg"])
        prime = math.fsum(max(0.0, -row.get(n, 0.0)) for n in ch["prime"])
        c["prime_energy_kwh"] += prime * dt / 3.6e6
        c["unserved_kwh"] += row.get("system.unserved_power_w", 0.0) * dt / 3.6e6
        c["clipped_kwh"] += row.get("system.clipped_power_w", 0.0) * dt / 3.6e6
        self._hist.append((float(row.get("t_s", 0.0)), dict(c)))

    def kpi_cumulative(self) -> dict[str, float]:
        return dict(self._cum)

    def kpi_window(self) -> dict[str, float]:
        if not self._hist:
            return dict.fromkeys(_KPI_KEYS, 0.0)
        old = self._hist[0][1]
        return {k: self._cum[k] - old[k] for k in _KPI_KEYS}

    def kpis(self) -> dict[str, Any]:
        return {
            "commands": self.n_commands,
            "accepted": self.n_accepted,
            "rejected": self.n_rejected,
            "via_view": self.n_view,
            "pms_requests": self.n_pms_requests,
            "by_kind": dict(sorted(self.by_kind.items())),
            "by_reason": dict(sorted(self.by_reason.items())),
        }

    def drain_events(self) -> list[dict[str, Any]]:
        out, self.events = self.events, []
        return out

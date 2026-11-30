"""Interlocks of the PMS, checked every plant step (WP4; D4.2 Sec. 5.2.1).

Rule interlocks (``pms.interlocks``). Each rule has guards ``when`` (all must hold), a delay
``delay_s`` and actions ``do``. The delay starts at t_0, the time at which the condition first
holds: for a rule with a signal guard, the time stamp of the committed row in which it first
holds (signal guards read the last committed step, so a condition of the step at t is observed
one step later, at t + dt); for a rule with only state, tie and bus guards, the step at which it
is observed. The actions are applied once at the first step t with t - t_0 >= delay_s; the rule
re-arms when a guard no longer holds. Example (dt = 1 s): a signal condition from 2 s with a
3 s delay fires at 5 s; with delay 0 it fires at 3 s (one-step detection lag). Examples: a trip cascade (state guard ``FAULT`` of unit X, action ``STOP`` or
``TRIP`` of unit Y, delay 0) and protection functions on signals (PowerSysSim Sec. 2.2.6: for
example reverse power, a genset port power above a threshold into the genset for t s, then
``TRIP``). Signal guards read the last committed step.

Bus-loss interlock (``pms.bus_loss``, default ``stop``, also without a ``pms`` block). If an
energised island lost its last balancing unit since the previous step (for example the stack
bus after a fuel-cell trip), its running sources, converters and storage units are stopped
(``stop``) or tripped (``trip``, code ``bus_loss:<bus>``), repeated until no such island is left.
At L1 this stands for the undervoltage protection of the units on a collapsing bus. Consumers
are not stopped by default: a load that loses its supply keeps its demand, which the balance
books as unserved power (blackout KPI, D4.2); ``include_consumers: true`` stops them too (for
load-shedding breakers). A bus that was energised earlier in the run may stay energised by
consumers alone (``lived_buses``; the engine accepts such a dead island); islands that never had
a balancing unit (a configuration error at step 0) are left to the topology check.
"""

from __future__ import annotations

from typing import Any

from mcpowersimpy.config.schema import InterlockSpec
from mcpowersimpy.control.pms.guards import PlantView, first_failing
from mcpowersimpy.control.pms.plant_ops import PlantOps
from mcpowersimpy.core.contract import Category
from mcpowersimpy.core.lifecycle import LifecycleCommand
from mcpowersimpy.core.network import Network, Topology

_TIME_RTOL = 1.0e-9
_MAX_ROUNDS = 20


class Interlocks:
    """Rule interlocks and the bus-loss interlock of one run."""

    def __init__(
        self,
        net: Network,
        ops: PlantOps,
        rules: list[InterlockSpec] | None = None,
        bus_loss: str = "stop",
        include_consumers: bool = False,
    ) -> None:
        self.net = net
        self.ops = ops
        self.rules = list(rules or [])
        self.bus_loss = bus_loss
        self.include_consumers = include_consumers
        # Buses that had a balancing unit at some step of the run.
        self.lived_buses: set[str] = set()
        self._since: dict[str, float | None] = {r.name: None for r in self.rules}
        self._fired: dict[str, bool] = {r.name: False for r in self.rules}
        self._balanced_buses: set[str] = set()
        self.n_fired = 0
        self.n_bus_loss = 0

    def step(self, t_s: float, view: PlantView) -> list[dict[str, Any]]:
        """Apply the interlocks for the step at ``t_s``; returns event-log entries."""
        log: list[dict[str, Any]] = []
        for rule in self.rules:
            ok = first_failing(rule.when, view) is None
            if not ok:
                self._since[rule.name] = None
                self._fired[rule.name] = False
                continue
            if self._since[rule.name] is None:
                # Delay from the time stamp of the observation: the committed row for signal
                # guards (one step earlier), the present step otherwise.
                row_t = view.row.get("t_s")
                uses_row = any(g.signal is not None for g in rule.when)
                self._since[rule.name] = float(row_t) if uses_row and row_t is not None else t_s
            t0 = self._since[rule.name]
            assert t0 is not None
            due = t_s - t0 >= rule.delay_s * (1.0 - _TIME_RTOL) - 1.0e-12
            if due and not self._fired[rule.name]:
                self._fired[rule.name] = True
                self.n_fired += 1
                for a in rule.do:
                    entry = self.ops.apply(a, t_s, source=f"interlock:{rule.name}")
                    log.append(entry)
        if self.bus_loss != "off":
            log += self._bus_loss(t_s)
        return log

    def record(self, topo: Topology) -> None:
        """Remember the buses of islands with a balancing unit (after the step's solution)."""
        self._balanced_buses = {b for isl in topo.islands if isl.balancing for b in isl.buses}
        self.lived_buses |= self._balanced_buses

    def _bus_loss(self, t_s: float) -> list[dict[str, Any]]:
        log: list[dict[str, Any]] = []
        cmd = LifecycleCommand.TRIP if self.bus_loss == "trip" else LifecycleCommand.STOP
        tried: set[str] = set()
        for _ in range(_MAX_ROUNDS):
            topo = self.net.topology()
            lost = [
                isl
                for isl in topo.islands
                if isl.energised
                and not isl.balancing
                and self._balanced_buses & set(isl.buses)
                and any(
                    u.is_running
                    and u.name not in tried
                    and (self.include_consumers or u.category is not Category.CONSUMER)
                    and any(b in set(isl.buses) for b in u.port_buses.values())
                    for u in self.net.units.values()
                )
            ]
            if not lost:
                break
            for isl in lost:
                buses = set(isl.buses)
                for u in self.net.units.values():
                    if u.name in tried or not u.is_running:
                        continue
                    if u.category is Category.CONSUMER and not self.include_consumers:
                        continue
                    if not any(b in buses for b in u.port_buses.values()):
                        continue
                    tried.add(u.name)
                    code = f"bus_loss:{isl.name}"
                    reason = self.ops.lifecycle(u.name, cmd, t_s, code)
                    self.n_bus_loss += 1
                    entry = {
                        "t_s": t_s,
                        "action": "lifecycle",
                        "source": "interlock:bus_loss",
                        "unit": u.name,
                        "command": cmd.value,
                        "bus": isl.name,
                        "accepted": not reason,
                    }
                    if reason:
                        entry["reason"] = reason
                    log.append(entry)
        return log

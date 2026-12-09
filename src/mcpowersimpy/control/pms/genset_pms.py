"""Genset PMS: load-dependent start/stop of a genset group (WP4).

Two methods, both with start and stop delays (hysteresis) and dwell times:

``start_stop_table`` (default; Thorat and Skjetne 2017, IFAC-PapersOnLine 50(1): 9321-9328).
With n online gensets (breaker closed, lifecycle RUN) and the average load

    p_avg = (1 / n) sum_i p_i,   p_i = P_i / P_n,i

with P_i the electrical output at the genset terminals (port power; it includes the losses of
the network downstream, such as transformers and cables, but not the generator's own stator and
fixed losses, which are inside its air-gap power P_int) and P_n,i the rating.

the next genset in the standby order I_stdby is started when p_avg >= p_H,n has held for
tau_H,n (High) or p_avg >= p_HH,n for tau_HH,n (High-High), and the last connected genset is
stopped when p_avg <= p_L,n has held for tau_L,n. The timers reset when their condition clears
and after every start or stop. With n = 1 no genset is stopped (D_L,1 empty in the paper; here
also n <= ``n_min``) and with all gensets online none is started. For equal ratings p_avg is
the paper's p^T c / c^T c.

``online_set`` (Thorat, Skjetne and Osen 2021, J. Offshore Mech. Arct. Eng. 143(6): 061401).
With P_load the power delivered by the online gensets at their terminals and P_b their ratings,
a connected set c is feasible when gamma P_b^T c >= P_load (eq. 4, within 1 ppm) and, with ``n_minus_1``, when this still holds
after losing any one connected genset (eqs. 10 to 13), and 1^T c >= n_min. The chosen set
minimises the online capacity P_b^T c (eq. 8 with rho = 1), found exactly by enumerating the
2^M subsets (M <= 12). A genset is started when the present set has been infeasible for
``start_delay_s`` (the first genset of the chosen set that is not online, in standby order),
and one is stopped when a smaller subset of the online set is feasible with the load raised by
``stop_margin`` for ``stop_delay_s`` (the last connected genset outside that subset).

Start and stop of a genset (PowerSysSim Sec. 2.2.6): START (engine start, the unit's
``precharge_s``), StartSynch in READY, InSynch after ``sync_s`` (synchronisation as a timer, an
L1 simplification), Close-breaker = RUN in the unit's configured sharing mode (droop or
isochronous). Stop: offload before stop (PowerSysSim Sec. 2.2.6) as a ramp of the derating
factor over ``offload_s`` (WP8): with P_0 the power the genset delivered at the stop decision and
P_w its delivery window without ramp limits (the base of the derating), the factor is

    q(t) = (P_0 / P_w) (1 - (t - t_0) / offload_s),   t_0 <= t < t_0 + offload_s,

so the other gensets take the load through the load sharing of the network balance in equal
steps of P_0 T_pms / offload_s per PMS period T_pms (the last one at the breaker opening); the
offload start and the breaker opening are logged, the ramp steps are not. Then Open-breaker =
STOP (derating restored to 1) and engine stop with the unit's ``stopping_s``. At build, a warning
is given when the largest rating of the group divided by ``offload_s`` exceeds the smallest ramp
rate of a genset that could remain online (the load step per second of the offload would exceed
what one remaining genset can follow). One genset starts or stops at a time; ``min_run_s`` and ``min_off_s`` are
dwell times. Loads are read from the last committed step, and the delays count from the time
stamp of the step in which the condition first holds.
"""

from __future__ import annotations

import itertools
import math
import warnings
from collections.abc import Mapping
from typing import Any

from mcpowersimpy.config.schema import DerateAction, GensetGroupSpec, LifecycleAction
from mcpowersimpy.control.pms.plant_ops import PlantOps
from mcpowersimpy.core.contract import StepContext
from mcpowersimpy.core.lifecycle import LifecycleState
from mcpowersimpy.core.network import Network

LS = LifecycleState
_EPS = 1.0e-9
# Relative tolerance of the online-set bound (1 ppm): a load equal to the capacity within the
# solver tolerance (1e-9 pu) is covered.
_BOUND_RTOL = 1.0e-6


class GensetGroup:
    """One genset group of ``pms.gensets``."""

    def __init__(self, net: Network, ops: PlantOps, spec: GensetGroupSpec) -> None:
        self.net = net
        self.ops = ops
        self.spec = spec
        self.units = list(spec.units)
        self.rating = {n: self._rating(n) for n in self.units}
        self.rows = {r.n: r for r in spec.table}
        self.t_ready: dict[str, float] = {}
        self.t_online: dict[str, float] = {}
        self.t_off: dict[str, float] = {}
        self.offloading: dict[str, float] = {}
        self.offload_q0: dict[str, float] = {}
        self.last_row: Mapping[str, float] = {}
        self.since: dict[str, float | None] = {"H": None, "HH": None, "L": None}
        self.n_starts = 0
        self.n_stops = 0
        for n in self.units:  # gensets configured running are online from the start
            if net.units[n].lifecycle.state is LS.RUN:
                self.t_online[n] = 0.0
        self._check_offload_ramp()

    def _window_w(self, name: str) -> float:
        p = self.net.units[name].ratings(self.net.buses).get("p_max_w")
        return float(p) if isinstance(p, (int, float)) and p > 0.0 else self.rating[name]

    def _static_window_w(self, name: str, t_s: float) -> float:
        """Delivery window of the output port without ramp limits (the base of the derating
        factor, ``Unit.limited_capability``)."""
        u = self.net.units[name]
        ctx = StepContext(t_s, 1.0, self.net.buses, ramp_free=True)
        w = -u.capability(ctx)[u.output_port()].p_min_w
        return w if math.isfinite(w) and w > 0.0 else self._window_w(name)

    def _check_offload_ramp(self) -> None:
        """Warn when the offload ramp can exceed the ramp of one remaining genset."""
        off = self.spec.offload_s
        if off <= 0.0 or len(self.units) < 2:
            return
        ramps = []
        for n in self.units:
            r = self.net.units[n].ratings(self.net.buses).get("ramp_w_per_s")
            ramps.append(float(r) if isinstance(r, (int, float)) else math.inf)
        step = max(self._window_w(n) for n in self.units) / off
        if step > min(ramps) * (1.0 + _BOUND_RTOL):
            warnings.warn(
                f"genset group '{self.spec.name}': offload ramp up to {step:.6g} W/s "
                f"(largest window / offload_s {off} s) exceeds the smallest genset ramp "
                f"{min(ramps):.6g} W/s; a single remaining genset may not follow the offload",
                stacklevel=2,
            )

    # -- helpers ----------------------------------------------------------------------------------

    def _rating(self, name: str) -> float:
        u = self.net.units[name]
        fn = getattr(u, "rated_power_w", None)
        p = fn() if callable(fn) else None
        if p is None:
            p = self.net.buses[u.port_buses[u.output_port()]].base.s_base_va
        return float(p)

    def _state(self, name: str) -> LifecycleState:
        return self.net.units[name].lifecycle.state

    def online(self) -> list[str]:
        """Connected gensets (RUN), not offloading, in order of connection."""
        names = [n for n in self.units if self._state(n) is LS.RUN and n not in self.offloading]
        return sorted(names, key=lambda n: (self.t_online.get(n, 0.0), self.units.index(n)))

    def _busy(self) -> bool:
        """A start or stop is under way (one at a time)."""
        starting = any(self._state(n) in (LS.PRECHARGE, LS.READY) for n in self.units)
        stopping = any(self._state(n) is LS.STOPPING for n in self.units)
        return starting or stopping or bool(self.offloading)

    def delivered_w(self, name: str, row: Mapping[str, float]) -> float:
        u = self.net.units[name]
        return -math.fsum(row.get(f"unit.{name}.{p.name}.P_W", 0.0) for p in u.ports)

    def _can_start(self, name: str, t_s: float) -> bool:
        if self._state(name) is not LS.OFF:
            return False
        return t_s - self.t_off.get(name, -math.inf) >= self.spec.min_off_s - _EPS

    def _can_stop(self, name: str, t_s: float) -> bool:
        return t_s - self.t_online.get(name, -math.inf) >= self.spec.min_run_s - _EPS

    def _cmd(self, name: str, cmd: str, t_s: float, note: str) -> dict[str, Any]:
        entry = self.ops.apply(
            LifecycleAction(action="lifecycle", unit=name, command=cmd),
            t_s,
            f"pms:gensets:{self.spec.name}",
        )
        entry["note"] = note
        return entry

    def _timer(self, key: str, holds: bool, t_row: float) -> float:
        """Time the condition ``key`` has held up to the row at ``t_row`` (-1: not holding)."""
        if not holds:
            self.since[key] = None
            return -1.0
        if self.since[key] is None:
            self.since[key] = t_row
        return t_row - self.since[key]  # type: ignore[operator]

    def _reset_timers(self) -> None:
        self.since = {"H": None, "HH": None, "L": None}

    # -- per PMS tick -----------------------------------------------------------------------------

    def tick(self, t_s: float, row: Mapping[str, float]) -> list[dict[str, Any]]:
        self.last_row = row
        log = self._progress(t_s)
        if self.spec.method == "eems" or not row or self._busy():
            return log  # method eems: start/stop decisions come from the EEMS (``request``)
        t_row = float(row.get("t_s", t_s))
        if self.spec.method == "start_stop_table":
            log += self._table(t_s, t_row, row)
        else:
            log += self._online_set(t_s, t_row, row)
        return log

    def _progress(self, t_s: float) -> list[dict[str, Any]]:
        """Synchronisation, breaker close, offload and breaker open of gensets under way."""
        log: list[dict[str, Any]] = []
        for n in self.units:
            st = self._state(n)
            if st is LS.READY:
                t0 = self.t_ready.setdefault(n, t_s)
                if t_s - t0 >= self.spec.sync_s - _EPS:
                    log.append(self._cmd(n, "RUN", t_s, "InSynch: close breaker"))
                    self.t_ready.pop(n, None)
                    if self._state(n) is LS.RUN:
                        self.t_online[n] = t_s
            elif st is LS.OFF and n in self.t_online:
                self.t_online.pop(n, None)
                self.t_off[n] = t_s
            if n in self.offloading and t_s - self.offloading[n] < self.spec.offload_s - _EPS:
                frac = 1.0 - (t_s - self.offloading[n]) / self.spec.offload_s
                self.net.units[n].set_derate(min(1.0, max(0.0, self.offload_q0[n] * frac)))
            elif n in self.offloading:
                del self.offloading[n]
                self.offload_q0.pop(n, None)
                log.append(self._cmd(n, "STOP", t_s, "open breaker, engine stop"))
                log.append(
                    self.ops.apply(
                        DerateAction(action="derate", unit=n, factor=1.0),
                        t_s,
                        f"pms:gensets:{self.spec.name}",
                    )
                )
                self.t_off[n] = t_s
        return log

    def _start(self, name: str, t_s: float, why: str) -> list[dict[str, Any]]:
        self.n_starts += 1
        self._reset_timers()
        entry = self._cmd(name, "START", t_s, f"engine start ({why}); StartSynch")
        if self._state(name) is LS.READY:  # zero engine-start time
            self.t_ready[name] = t_s
        return [entry, *self._progress(t_s)] if self.spec.sync_s <= 0.0 else [entry]

    def _stop(self, name: str, t_s: float, why: str) -> list[dict[str, Any]]:
        self.n_stops += 1
        self._reset_timers()
        if self.spec.offload_s > 0.0:
            self.offloading[name] = t_s
            p0 = self.delivered_w(name, self.last_row) if self.last_row else 0.0
            q0 = min(1.0, max(0.0, p0 / self._static_window_w(name, t_s)))
            self.offload_q0[name] = q0
            return [
                self.ops.apply(
                    DerateAction(action="derate", unit=name, factor=q0),
                    t_s,
                    f"pms:gensets:{self.spec.name}",
                )
                | {"note": f"offload ramp over {self.spec.offload_s} s ({why})"}
            ]
        self.t_off[name] = t_s
        return [self._cmd(name, "STOP", t_s, f"open breaker, engine stop ({why})")]

    def _next_to_start(self, t_s: float) -> str | None:
        return next((n for n in self.units if self._can_start(n, t_s)), None)

    def _table(self, t_s: float, t_row: float, row: Mapping[str, float]) -> list[dict[str, Any]]:
        online = self.online()
        n = len(online)
        if n == 0:
            return []
        p_avg = math.fsum(self.delivered_w(g, row) / self.rating[g] for g in online) / n
        r = self.rows.get(n)
        if r is None:
            return []
        if n < len(self.units):
            th = self._timer("H", r.p_high is not None and p_avg >= r.p_high - _EPS, t_row)
            thh = self._timer(
                "HH", r.p_high_high is not None and p_avg >= r.p_high_high - _EPS, t_row
            )
            high = r.tau_high is not None and th >= r.tau_high - _EPS
            high_high = r.tau_high_high is not None and thh >= r.tau_high_high - _EPS
            if high or high_high:
                nxt = self._next_to_start(t_s)
                if nxt is not None:
                    why = f"p_avg {p_avg:.3f} pu, {'High-High' if high_high else 'High'}, n = {n}"
                    return self._start(nxt, t_s, why)
        if n > self.spec.n_min:
            tl = self._timer("L", r.p_low is not None and p_avg <= r.p_low + _EPS, t_row)
            if r.tau_low is not None and tl >= r.tau_low - _EPS:
                last = online[-1]
                if self._can_stop(last, t_s):
                    return self._stop(last, t_s, f"p_avg {p_avg:.3f} pu, Low, n = {n}")
        return []

    # -- online-set method ------------------------------------------------------------------------

    def feasible(self, names: tuple[str, ...] | list[str], load_w: float, margin: float) -> bool:
        """Constraints of Thorat, Skjetne and Osen (2021) for the connected set ``names``."""
        o = self.spec.online_set
        if len(names) < self.spec.n_min:
            return False
        need = load_w * (1.0 + margin)
        tol = _BOUND_RTOL * max(need, 1.0)  # a load on the bound counts as covered
        cap = math.fsum(self.rating[n] for n in names)
        if o.gamma * cap < need - tol:
            return False
        if o.redundancy == "n_minus_1":
            return all(o.gamma * (cap - self.rating[n]) >= need - tol for n in names)
        return True

    def best_set(self, load_w: float, margin: float, within: list[str] | None = None) -> tuple:
        """Feasible set of least online capacity (ties: most gensets kept online, then the
        standby order); ``within`` restricts the candidates. Empty tuple if none is feasible."""
        pool = [
            n
            for n in (within if within is not None else self.units)
            if self._state(n) is not LS.FAULT
        ]
        online = set(self.online())
        best: tuple | None = None
        best_key: tuple | None = None
        for k in range(1, len(pool) + 1):
            for combo in itertools.combinations(pool, k):
                if not self.feasible(combo, load_w, margin):
                    continue
                key = (
                    math.fsum(self.rating[n] for n in combo),
                    -len(online & set(combo)),
                    [self.units.index(n) for n in combo],
                )
                if best_key is None or key < best_key:
                    best, best_key = combo, key
        return best or ()

    def _online_set(
        self, t_s: float, t_row: float, row: Mapping[str, float]
    ) -> list[dict[str, Any]]:
        o = self.spec.online_set
        online = self.online()
        if not online:
            return []
        load = math.fsum(self.delivered_w(g, row) for g in online)
        short = not self.feasible(online, load, 0.0)
        ts = self._timer("H", short, t_row)
        if short:
            self._timer("L", False, t_row)
            if ts >= o.start_delay_s - _EPS:
                target = self.best_set(load, 0.0)
                cands = [n for n in self.units if n in target and n not in online]
                cands = [n for n in cands if self._can_start(n, t_s)]
                nxt = cands[0] if cands else self._next_to_start(t_s)
                if nxt is not None:
                    return self._start(nxt, t_s, f"P_load {load:.6g} W above the online set")
            return []
        subset = self.best_set(load, o.stop_margin, within=online)
        removable = [n for n in online if subset and n not in subset]
        tl = self._timer("L", bool(removable), t_row)
        if removable and tl >= o.stop_delay_s - _EPS:
            last = removable[-1]
            if self._can_stop(last, t_s):
                return self._stop(last, t_s, f"P_load {load:.6g} W met by {list(subset)}")
        return []

    def request(self, name: str, cmd: str, t_s: float) -> tuple[list[dict[str, Any]], str]:
        """EEMS request (``method: eems``): start or stop ``name`` through the same procedure as
        the automatic methods (engine start, synchronisation, breaker; offload, breaker, engine
        stop), with ``n_min``, ``min_run_s``, ``min_off_s`` and one start or stop at a time;
        ``reset`` a faulted genset. Returns the log entries and the rejection reason ('')."""
        state = self._state(name)
        if cmd == "reset":
            entry = self._cmd(name, "RESET", t_s, "EEMS reset")
            return [entry], entry.get("reason", "")
        if self._busy():
            return [], "a genset start or stop is under way"
        if cmd == "start":
            if state is not LS.OFF:
                return [], f"start not allowed in {state.value}"
            if not self._can_start(name, t_s):
                return [], f"min_off_s ({self.spec.min_off_s} s) not elapsed"
            entries = self._start(name, t_s, "EEMS request")
            return entries, "" if entries[0]["accepted"] else entries[0].get("reason", "")
        online = self.online()
        if name not in online:
            return [], f"genset '{name}' is not online"
        if len(online) <= self.spec.n_min:
            return [], f"n_min = {self.spec.n_min} gensets must stay online"
        if not self._can_stop(name, t_s):
            return [], f"min_run_s ({self.spec.min_run_s} s) not elapsed"
        entries = self._stop(name, t_s, "EEMS request")
        return entries, "" if entries[0]["accepted"] else entries[0].get("reason", "")

    def kpis(self) -> dict[str, Any]:
        return {"starts": self.n_starts, "stops": self.n_stops}

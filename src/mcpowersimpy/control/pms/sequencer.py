"""PMS state machine with start/stop sequences as scenario data (WP4; D4.2 Sec. 5.2, 5.2.1).

States (generic; D4.2 step names are data of the sequences, deviation No. 16):

    IDLE (0), STARTING (1), RUN (2), STOPPING (3), FAULT (4)

The active sequence is the operating mode (for example GFM or GFL). STARTING and STOPPING run
the steps of the sequence's ``start`` and ``stop`` lists in order. A step applies its actions
``do`` once on entry, then waits until all its ``wait`` conditions hold and every unit started
with ``run_when_ready`` runs; then the next step is entered (one transition per PMS tick).

Transitions (t = time of the PMS tick, t_s = entry time of the present step):

    IDLE         --start <seq>---------------------------> STARTING(0)
    STARTING(i)  --waits hold--------------------------->  STARTING(i+1); after the last: RUN
    STARTING(i)  --t - t_s >= timeout_s----------------->  alarm TIMEOUT:<step>; on_timeout
                                                           stop: STOPPING(0), then FAULT;
                                                           trip: emergency stop, FAULT
    STARTING     --trip of a sequence unit-------------->  alarm TRIP:<unit>; STOPPING(0), then
                                                           FAULT
    RUN          --stop---------------------------------->  STOPPING(0), then IDLE
    RUN          --trip of a sequence unit-------------->  fault rule: degrade (stay in RUN, do;
                                                           escalate after escalate_after_s),
                                                           stop (STOPPING(0), then FAULT), trip
                                                           (emergency stop, FAULT)
    STARTING     --stop---------------------------------->  STOPPING(0), then IDLE
    STOPPING(j)  --waits hold--------------------------->  STOPPING(j+1); after the last: IDLE or
                                                           FAULT
    STOPPING(j)  --timeout------------------------------->  alarm; emergency stop, FAULT
    FAULT        --reset--------------------------------->  RESET of the faulted sequence units,
                                                           IDLE

Emergency stop: STOP to every sequence unit that is starting, ready or running, in one tick;
consumers only with ``emergency_stop.include_consumers`` (a load keeps its demand, booked as
unserved power when its bus is dead).
Actions of a stop sequence on units that are already off count as done, so the stop sequence
is the safe state from any start step.

Roles: while the machine is not IDLE, the units in the active sequence's ``roles`` keep the role
family of their configured mode (balancing: Vdc, Vf, droop; following: P, I). Timeline mode
events and supervisor commands that change it are rejected and counted; a sequence action may
change the role of a running unit only with ``handover: true``.

Static check (at build, ``check_sequences``): each sequence is dry-run on the topology,
assuming each step completes (START with ``run_when_ready`` gives RUN, START alone READY, STOP
gives OFF). Every intermediate configuration must give a valid topology (one valid balancing set
per energised island; several grid-forming units on one AC island only as a droop set; no
passive mesh). A misordered sequence is rejected with the step name.
"""

from __future__ import annotations

import math
from typing import Any

from mcpowersimpy.config.schema import (
    FaultRuleSpec,
    LifecycleAction,
    ModeAction,
    PmsSpec,
    ReferenceAction,
    SeqLifecycleAction,
    SeqModeAction,
    SeqReferenceAction,
    SequenceSpec,
    StepSpec,
    TieAction,
)
from mcpowersimpy.control.pms.guards import PlantView, holds
from mcpowersimpy.control.pms.plant_ops import PlantOps, role_family
from mcpowersimpy.core.contract import Category
from mcpowersimpy.core.lifecycle import LifecycleCommand, LifecycleState
from mcpowersimpy.core.network import Network

STATES = ("IDLE", "STARTING", "RUN", "STOPPING", "FAULT")
STATE_CODE = {s: i for i, s in enumerate(STATES)}
LS = LifecycleState
_ACTIVE = (LS.PRECHARGE, LS.READY, LS.RUN)
_TIME_RTOL = 1.0e-9


def sequence_units(seq: SequenceSpec) -> list[str]:
    """Units named in the roles, the step actions and the fault rules of a sequence."""
    names: list[str] = list(seq.roles)
    for step in [*seq.start, *seq.stop]:
        for a in step.do:
            if not isinstance(a, TieAction) and a.unit not in names:
                names.append(a.unit)
    for fr in seq.faults:
        names += [n for n in fr.units if n not in names]
    return names


class Sequencer:
    """The PMS state machine of one run."""

    def __init__(self, net: Network, ops: PlantOps, spec: PmsSpec, view: PlantView) -> None:
        self.net = net
        self.ops = ops
        self.view = view
        self.seqs: dict[str, SequenceSpec] = dict(spec.sequences)
        self.codes = {name: i + 1 for i, name in enumerate(sorted(self.seqs))}
        self.units = {name: sequence_units(s) for name, s in self.seqs.items()}
        self.state = "IDLE"
        self.seq: str | None = None
        self.part = ""  # "start" or "stop"
        self.step = -1
        self.t_step = 0.0
        self.after = "idle"
        self.alarm = ""
        self.pending_run: set[str] = set()
        self.pending_start: set[str] = set()
        self.ramps: dict[str, tuple[float, float, float]] = {}  # unit -> (target, q, rate)
        self.known_faults: set[str] = set()
        self.degraded: dict[str, tuple[float, FaultRuleSpec]] = {}
        self.events: list[dict[str, Any]] = []
        self.n_timeouts = 0
        self.n_alarms = 0
        self.n_role_rejections = 0
        init = spec.initial
        if init.case == "live_bus":
            self.seq = init.sequence
            self.state = "RUN"
        elif init.sequence is not None:
            self.seq = init.sequence
        self.known_faults = self._faulted()

    # -- role lock --------------------------------------------------------------------------------

    def locked_family(self, unit: str) -> str | None:
        """Role family a unit must keep (None: not locked)."""
        if self.state == "IDLE" or self.seq is None:
            return None
        mode = self.seqs[self.seq].roles.get(unit)
        return None if mode is None else role_family(mode)

    # -- commands ---------------------------------------------------------------------------------

    def command(
        self, cmd: str, sequence: str | None, t_s: float, source: str = "timeline"
    ) -> list[dict[str, Any]]:
        """``start`` a sequence, ``stop`` or ``reset`` (from the timeline or the EEMS)."""
        entry: dict[str, Any] = {"t_s": t_s, "action": "pms", "source": source, "command": cmd}
        if sequence is not None:
            entry["sequence"] = sequence
        reason = ""
        log: list[dict[str, Any]] = []
        if cmd == "start":
            if self.state != "IDLE":
                reason = f"start not allowed in {self.state}"
            else:
                self.seq = sequence
                self.alarm = ""
                self.known_faults = self._faulted()
                self._transition("STARTING", t_s, f"start {sequence}")
                log += self._enter("start", 0, t_s)
        elif cmd == "stop":
            if self.state not in ("STARTING", "RUN"):
                reason = f"stop not allowed in {self.state}"
            else:
                log += self._begin_stop(t_s, "stop command", after="idle")
        else:  # reset
            if self.state != "FAULT":
                reason = f"reset not allowed in {self.state}"
            else:
                for name in self._seq_units():
                    if self.net.units[name].lifecycle.state is LS.FAULT:
                        log.append(self._lifecycle(name, LifecycleCommand.RESET, t_s, "reset"))
                self.alarm = ""
                self.degraded.clear()
                self._transition("IDLE", t_s, "reset")
                self.seq = None
                self.known_faults = self._faulted()
        entry["accepted"] = not reason
        if reason:
            entry["reason"] = reason
            self.ops.n_rejected += 1
        return [entry, *log]

    # -- per plant step and per PMS tick ----------------------------------------------------------

    def advance_ramps(self, dt_s: float) -> None:
        """Move ramped references towards their targets (every plant step)."""
        for name, (target, q, rate) in list(self.ramps.items()):
            u = self.net.units[name]
            cur = u.reference_setpoint.p_w
            d = rate * dt_s
            new = target if abs(target - cur) <= d else cur + math.copysign(d, target - cur)
            u.set_reference(new, q)
            if new == target:
                del self.ramps[name]

    def tick(self, t_s: float) -> list[dict[str, Any]]:
        """One PMS tick at ``t_s``: fault handling, then the active sequence step."""
        log: list[dict[str, Any]] = []
        if self.state in ("STARTING", "RUN", "STOPPING"):
            log += self._faults(t_s)
        if self.state == "RUN":
            log += self._escalations(t_s)
        if self.state in ("STARTING", "STOPPING"):
            log += self._progress(t_s)
        return log

    # -- internals --------------------------------------------------------------------------------

    def _seq_units(self) -> list[str]:
        return self.units.get(self.seq, []) if self.seq is not None else []

    def _faulted(self) -> set[str]:
        return {n for n, u in self.net.units.items() if u.lifecycle.state is LS.FAULT}

    def _transition(self, to: str, t_s: float, cause: str) -> None:
        self.events.append(
            {
                "t_s": t_s,
                "from": self.state,
                "to": to,
                "sequence": self.seq,
                "part": self.part,
                "step": self._step_name(),
                "cause": cause,
            }
        )
        self.state = to

    def _step_name(self) -> str:
        if self.seq is None or self.step < 0 or not self.part:
            return ""
        steps = getattr(self.seqs[self.seq], self.part)
        return steps[self.step].name if self.step < len(steps) else ""

    def _steps(self) -> list[StepSpec]:
        assert self.seq is not None
        return getattr(self.seqs[self.seq], self.part)

    def _enter(self, part: str, i: int, t_s: float) -> list[dict[str, Any]]:
        self.part = part
        self.step = i
        self.t_step = t_s
        self.pending_run = set()
        self.pending_start = set()
        step = self._steps()[i]
        self.events.append(
            {
                "t_s": t_s,
                "from": self.state,
                "to": self.state,
                "sequence": self.seq,
                "part": part,
                "step": step.name,
                "cause": "enter",
            }
        )
        log = [self._do(a, t_s) for a in step.do]
        log += self._run_ready(t_s)
        return [e for e in log if e]

    def _src(self) -> str:
        return f"pms:{self.seq}:{self.part}:{self._step_name()}"

    def _lifecycle(self, unit: str, cmd: LifecycleCommand, t_s: float, why: str) -> dict:
        reason = self.ops.lifecycle(unit, cmd, t_s, "" if cmd is not LifecycleCommand.TRIP else why)
        entry = {
            "t_s": t_s,
            "action": "lifecycle",
            "source": f"pms:{why}",
            "unit": unit,
            "command": cmd.value,
            "accepted": not reason,
        }
        if reason:
            entry["reason"] = reason
        return entry

    def _do(self, a: Any, t_s: float) -> dict[str, Any]:
        src = self._src()
        if isinstance(a, LifecycleAction):
            u = self.net.units[a.unit]
            st = u.lifecycle.state
            done = (a.command is LifecycleCommand.START and st in _ACTIVE) or (
                a.command is LifecycleCommand.STOP and st in (LS.OFF, LS.STOPPING, LS.FAULT)
            )
            done = done or (a.command is LifecycleCommand.RUN and st is LS.RUN)
            if isinstance(a, SeqLifecycleAction) and a.run_when_ready:
                self.pending_run.add(a.unit)
                if not done and not self.ops.permissive_ok(a.unit):
                    # Deferred until the permissives hold (started by _run_ready).
                    self.pending_start.add(a.unit)
                    return {
                        "t_s": t_s,
                        "action": "lifecycle",
                        "source": src,
                        "unit": a.unit,
                        "command": a.command.value,
                        "accepted": True,
                        "note": "deferred until the permissives hold",
                    }
            if done:
                return {
                    "t_s": t_s,
                    "action": "lifecycle",
                    "source": src,
                    "unit": a.unit,
                    "command": a.command.value,
                    "accepted": True,
                    "note": f"already {st.value}",
                }
            return self.ops.apply(a, t_s, src)
        if isinstance(a, ModeAction):
            lock = self.locked_family(a.unit)
            u = self.net.units[a.unit]
            handover = isinstance(a, SeqModeAction) and a.handover
            change = role_family(a.mode) != role_family(u.mode)
            if lock is not None and u.is_running and change and not handover:
                self.n_role_rejections += 1
                self.ops.n_rejected += 1
                return {
                    "t_s": t_s,
                    "action": "mode",
                    "source": src,
                    "unit": a.unit,
                    "mode": a.mode,
                    "accepted": False,
                    "reason": "role change of a running unit without handover",
                }
            return self.ops.apply(a, t_s, src)
        if isinstance(a, SeqReferenceAction) and a.ramp_w_per_s is not None:
            self.ramps[a.unit] = (a.p_w, a.q_var, a.ramp_w_per_s)
            return {
                "t_s": t_s,
                "action": "reference",
                "source": src,
                "unit": a.unit,
                "p_w": a.p_w,
                "ramp_w_per_s": a.ramp_w_per_s,
                "accepted": True,
            }
        if isinstance(a, ReferenceAction):
            self.ramps.pop(a.unit, None)
        return self.ops.apply(a, t_s, src)

    def _run_ready(self, t_s: float) -> list[dict[str, Any]]:
        log = []
        for name in sorted(self.pending_start):
            if self.ops.permissive_ok(name):
                self.pending_start.discard(name)
                log.append(
                    self.ops.apply(
                        LifecycleAction(action="lifecycle", unit=name, command="START"),
                        t_s,
                        self._src(),
                    )
                )
        for name in sorted(self.pending_run):
            u = self.net.units[name]
            if u.lifecycle.state is LS.READY and self.ops.permissive_ok(name):
                log.append(
                    self.ops.apply(
                        LifecycleAction(action="lifecycle", unit=name, command="RUN"),
                        t_s,
                        self._src(),
                    )
                )
        return log

    def _step_done(self, step: StepSpec, t_s: float) -> bool:
        if self.pending_start:
            return False
        for name in self.pending_run:
            if self.net.units[name].lifecycle.state is not LS.RUN:
                return False
        for w in step.wait:
            if w.dwell_s is not None:
                if t_s - self.t_step < w.dwell_s * (1.0 - _TIME_RTOL) - 1.0e-12:
                    return False
            elif not holds(w, self.view):
                return False
        return True

    def _progress(self, t_s: float) -> list[dict[str, Any]]:
        log = self._run_ready(t_s)
        steps = self._steps()
        step = steps[self.step]
        if self._step_done(step, t_s):
            if self.step + 1 < len(steps):
                log += self._enter(self.part, self.step + 1, t_s)
            elif self.part == "start":
                self._transition("RUN", t_s, "start complete")
                self.step = -1
                self.part = ""
            else:
                to = "FAULT" if self.after == "fault" else "IDLE"
                self._transition(to, t_s, "stop complete")
                self.step = -1
                self.ramps.clear()
                if to == "IDLE":
                    self.seq = None
            return log
        if step.timeout_s is not None and t_s - self.t_step >= step.timeout_s * (1.0 - _TIME_RTOL):
            self.n_timeouts += 1
            self._raise_alarm(f"TIMEOUT:{step.name}")
            assert self.seq is not None
            if self.part == "start" and self.seqs[self.seq].on_timeout == "stop":
                log += self._begin_stop(t_s, f"timeout {step.name}", after="fault")
            else:
                log += self._emergency(t_s, f"timeout {step.name}")
        return log

    def _raise_alarm(self, code: str) -> None:
        self.n_alarms += 1
        if not self.alarm:
            self.alarm = code

    def _begin_stop(self, t_s: float, cause: str, after: str) -> list[dict[str, Any]]:
        self.after = after
        self.ramps.clear()
        self._transition("STOPPING", t_s, cause)
        return self._enter("stop", 0, t_s)

    def _emergency(self, t_s: float, cause: str) -> list[dict[str, Any]]:
        log = []
        assert self.seq is not None
        with_loads = self.seqs[self.seq].emergency_stop.include_consumers
        for name in self._seq_units():
            u = self.net.units[name]
            if u.category is Category.CONSUMER and not with_loads:
                continue
            if u.lifecycle.state in _ACTIVE:
                log.append(self._lifecycle(name, LifecycleCommand.STOP, t_s, "emergency"))
        self.ramps.clear()
        self.pending_run = set()
        self.pending_start = set()
        self._transition("FAULT", t_s, f"emergency stop ({cause})")
        self.step = -1
        return log

    def _faults(self, t_s: float) -> list[dict[str, Any]]:
        now = self._faulted()
        new = sorted((now - self.known_faults) & set(self._seq_units()))
        self.known_faults = now
        log: list[dict[str, Any]] = []
        for name in new:
            self._raise_alarm(f"TRIP:{name}")
            assert self.seq is not None
            seq = self.seqs[self.seq]
            rule = next((fr for fr in seq.faults if name in fr.units), None)
            reaction = rule.reaction if rule is not None else seq.default_fault
            if self.state == "STARTING":
                log += self._begin_stop(t_s, f"trip {name}", after="fault")
                return log
            if self.state == "STOPPING":
                self.after = "fault"
                continue
            if reaction == "degrade":
                if rule is not None:
                    log += [self._do(a, t_s) for a in rule.do]
                    if rule.escalate_after_s is not None:
                        self.degraded[name] = (t_s, rule)
                self.events.append(
                    {
                        "t_s": t_s,
                        "from": "RUN",
                        "to": "RUN",
                        "sequence": self.seq,
                        "part": "",
                        "step": "",
                        "cause": f"degraded: trip {name}",
                    }
                )
            elif reaction == "stop":
                log += self._begin_stop(t_s, f"trip {name}", after="fault")
                return log
            else:
                log += self._emergency(t_s, f"trip {name}")
                return log
        return log

    def _escalations(self, t_s: float) -> list[dict[str, Any]]:
        for name, (t0, rule) in list(self.degraded.items()):
            if self.net.units[name].lifecycle.state is LS.RUN:
                del self.degraded[name]
                continue
            assert rule.escalate_after_s is not None
            if t_s - t0 >= rule.escalate_after_s * (1.0 - _TIME_RTOL):
                del self.degraded[name]
                self._raise_alarm(f"ESCALATE:{name}")
                if rule.escalate == "stop":
                    return self._begin_stop(t_s, f"escalation {name}", after="fault")
                return self._emergency(t_s, f"escalation {name}")
        return []


# -- static check -----------------------------------------------------------------------------------


def check_sequences(net: Network, spec: PmsSpec) -> list[str]:
    """Dry-run every sequence on the topology; return the problems (empty: valid).

    The network state (modes, port choices, lifecycle states, ties) is restored afterwards.
    """
    problems: list[str] = []
    snap_units = {n: (u.mode, u.port_override, u.lifecycle.state) for n, u in net.units.items()}
    snap_ties = {n: t.closed for n, t in net.ties.items()}

    def restore() -> None:
        for n, (mode, port, state) in snap_units.items():
            u = net.units[n]
            u.mode = mode
            u.port_override = port
            u.lifecycle.state = state
        for n, closed in snap_ties.items():
            net.set_tie(n, closed)

    after = {
        LifecycleCommand.STOP: LS.OFF,
        LifecycleCommand.TRIP: LS.FAULT,
        LifecycleCommand.RESET: LS.OFF,
        LifecycleCommand.RUN: LS.RUN,
    }
    try:
        for sname, seq in spec.sequences.items():
            restore()
            for part in ("start", "stop"):
                for step in getattr(seq, part):
                    for a in step.do:
                        if isinstance(a, TieAction):
                            net.set_tie(a.tie, a.closed)
                            continue
                        u = net.units[a.unit]
                        if isinstance(a, LifecycleAction):
                            if a.command is LifecycleCommand.START:
                                if u.lifecycle.state not in _ACTIVE:
                                    run = isinstance(a, SeqLifecycleAction) and a.run_when_ready
                                    u.lifecycle.state = LS.RUN if run else LS.READY
                            else:
                                u.lifecycle.state = after[a.command]
                        elif isinstance(a, ModeAction):
                            u.set_mode(a.mode, a.port)
                    found = net.topology().problems
                    if found:
                        problems.append(
                            f"sequence '{sname}' {part} step '{step.name}': " + "; ".join(found)
                        )
                        break
    finally:
        restore()
    return problems

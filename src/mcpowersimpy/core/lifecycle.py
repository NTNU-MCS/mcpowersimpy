"""Unit lifecycle state machine (D4.2 module lifecycle; ``docs/modules/unit_contract.md``).

States: OFF, PRECHARGE, READY, RUN, STOPPING, FAULT. D4.2 names the stopped state STOPPED;
here it is OFF (deviation No. 6 in ``docs/d42_deviations.md``).

Transitions (command or timer):

    OFF       --START-->  PRECHARGE
    PRECHARGE --timer-->  READY        (after precharge_s; immediately if precharge_s = 0)
    PRECHARGE --STOP--->  OFF
    READY     --RUN---->  RUN
    READY     --STOP--->  OFF
    RUN       --STOP--->  STOPPING
    STOPPING  --timer-->  OFF          (after stopping_s; immediately if stopping_s = 0)
    any       --TRIP--->  FAULT        (latched; the first fault code is kept)
    FAULT     --RESET-->  OFF

Only RUN delivers power. A command that is not allowed in the present state is rejected:
``command`` returns False and the rejection is counted, so a run never stops on it.
Interlocks at transitions (D4.2: EBL closed, DC-link above alpha * v*, SoC windows) are start
permissives and interlock rules of the PMS (``control.pms``, WP4).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class LifecycleState(str, Enum):
    OFF = "OFF"
    PRECHARGE = "PRECHARGE"
    READY = "READY"
    RUN = "RUN"
    STOPPING = "STOPPING"
    FAULT = "FAULT"


class LifecycleCommand(str, Enum):
    START = "START"
    RUN = "RUN"
    STOP = "STOP"
    TRIP = "TRIP"
    RESET = "RESET"


S = LifecycleState
C = LifecycleCommand

# Command-driven transitions (TRIP is accepted in every state and handled separately).
TRANSITIONS: dict[tuple[LifecycleState, LifecycleCommand], LifecycleState] = {
    (S.OFF, C.START): S.PRECHARGE,
    (S.PRECHARGE, C.STOP): S.OFF,
    (S.READY, C.RUN): S.RUN,
    (S.READY, C.STOP): S.OFF,
    (S.RUN, C.STOP): S.STOPPING,
    (S.FAULT, C.RESET): S.OFF,
}

# Timer-driven transitions: state -> (next state, name of the timer field).
TIMED: dict[LifecycleState, tuple[LifecycleState, str]] = {
    S.PRECHARGE: (S.READY, "precharge_s"),
    S.STOPPING: (S.OFF, "stopping_s"),
}

# Relative tolerance on timer expiry (absorbs round-off of summed time steps).
_TIMER_RTOL = 1.0e-9


@dataclass(frozen=True)
class LifecycleTimers:
    """Durations of the timed states in s (>= 0)."""

    precharge_s: float = 0.0
    stopping_s: float = 0.0

    def __post_init__(self) -> None:
        for name in ("precharge_s", "stopping_s"):
            v = getattr(self, name)
            if not (v >= 0.0 and v < float("inf")):
                raise ValueError(f"{name} must be finite and >= 0, got {v}")


@dataclass(frozen=True)
class LifecycleEvent:
    """One state change for the event log."""

    t_s: float
    from_state: LifecycleState
    to_state: LifecycleState
    cause: str


class Lifecycle:
    """Lifecycle of one unit. Units start in ``initial`` (default RUN, WP1 decision D7)."""

    def __init__(
        self,
        initial: LifecycleState | str = LifecycleState.RUN,
        timers: LifecycleTimers | None = None,
    ) -> None:
        self.state = LifecycleState(initial)
        if self.state in TIMED:
            raise ValueError(f"initial state must not be a timed state ({self.state.value})")
        self.timers = timers if timers is not None else LifecycleTimers()
        self.t_in_state_s = 0.0
        self.fault_code: str | None = None
        self.n_rejected = 0
        self.events: list[LifecycleEvent] = []

    @property
    def delivers_power(self) -> bool:
        return self.state is LifecycleState.RUN

    def command(self, cmd: LifecycleCommand | str, t_s: float, code: str = "") -> bool:
        """Apply a command at time ``t_s``. Returns False if rejected in the present state.

        ``code`` is the fault code of a TRIP.
        """
        c = LifecycleCommand(cmd)
        if c is C.TRIP:
            if self.state is not S.FAULT:
                self.fault_code = code or "TRIP"
                self._enter(S.FAULT, t_s, f"TRIP {self.fault_code}")
            return True
        nxt = TRANSITIONS.get((self.state, c))
        if nxt is None:
            self.n_rejected += 1
            return False
        if self.state is S.FAULT:
            self.fault_code = None
        self._enter(nxt, t_s, c.value)
        self._expire_zero_timer(t_s)
        return True

    def advance(self, dt_s: float, t_s: float) -> None:
        """Advance timers by ``dt_s``; ``t_s`` is the time at the end of the step."""
        if not (dt_s >= 0.0):
            raise ValueError(f"dt_s must be >= 0, got {dt_s}")
        self.t_in_state_s += dt_s
        timed = TIMED.get(self.state)
        if timed is None:
            return
        nxt, field_name = timed
        duration = float(getattr(self.timers, field_name))
        if self.t_in_state_s >= duration * (1.0 - _TIMER_RTOL):
            self._enter(nxt, t_s, f"timer {field_name}")

    def _expire_zero_timer(self, t_s: float) -> None:
        timed = TIMED.get(self.state)
        if timed is not None and float(getattr(self.timers, timed[1])) == 0.0:
            self._enter(timed[0], t_s, f"timer {timed[1]}")

    def _enter(self, nxt: LifecycleState, t_s: float, cause: str) -> None:
        self.events.append(LifecycleEvent(t_s, self.state, nxt, cause))
        self.state = nxt
        self.t_in_state_s = 0.0

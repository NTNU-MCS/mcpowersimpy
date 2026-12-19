"""Fixed-step timebase with multi-rate tasks and a time-ordered event queue (WP1 step 5).

Step k runs at t_k = round(k * dt, 9) for k = 0 .. steps - 1. A task with period n steps runs at
the steps with k mod n = 0. A timeline event with time t_e is due at the first step with
t_k >= t_e - eps (eps = 1e-9 * max(1, dt)); events due at the same step are applied in their
configured order. An L2 fast electrical rate is planned for v1.1 together with the L2 dynamics.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

E = TypeVar("E")


@dataclass(frozen=True)
class Timebase:
    dt_s: float
    steps: int

    def __post_init__(self) -> None:
        if not self.dt_s > 0.0:
            raise ValueError("dt_s must be positive")
        if self.steps < 1:
            raise ValueError("steps must be at least 1")

    def t(self, k: int) -> float:
        return round(k * self.dt_s, 9)

    def __iter__(self) -> Iterator[tuple[int, float]]:
        for k in range(self.steps):
            yield k, self.t(k)

    @staticmethod
    def due(k: int, every_n_steps: int) -> bool:
        """True if a task with period ``every_n_steps`` runs at step ``k``."""
        return k % every_n_steps == 0


class EventQueue(Generic[E]):
    """Events with a time attribute ``at_s``, released in time order (stable)."""

    def __init__(self, events: Sequence[E], dt_s: float) -> None:
        times = [float(e.at_s) for e in events]  # type: ignore[attr-defined]
        order = sorted(range(len(events)), key=lambda i: (times[i], i))
        self._events = [events[i] for i in order]
        self._next = 0
        self._eps = 1.0e-9 * max(1.0, dt_s)

    def pop_due(self, t_s: float) -> list[E]:
        out: list[E] = []
        while self._next < len(self._events):
            ev = self._events[self._next]
            if float(ev.at_s) > t_s + self._eps:  # type: ignore[attr-defined]
                break
            out.append(ev)
            self._next += 1
        return out

    @property
    def pending(self) -> int:
        return len(self._events) - self._next

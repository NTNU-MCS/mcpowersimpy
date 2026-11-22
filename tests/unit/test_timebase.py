"""Timebase and event queue (core.timebase)."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from mcpowersimpy.core.timebase import EventQueue, Timebase


@dataclass
class Ev:
    at_s: float
    tag: str


def test_step_times_and_multi_rate() -> None:
    tb = Timebase(0.1, 4)
    assert [t for _, t in tb] == [0.0, 0.1, 0.2, 0.3]  # rounded, no 0.30000000000000004
    assert [k for k in range(6) if Timebase.due(k, 3)] == [0, 3]
    with pytest.raises(ValueError):
        Timebase(0.0, 1)
    with pytest.raises(ValueError):
        Timebase(1.0, 0)


def test_events_released_in_time_order_and_stable() -> None:
    q = EventQueue([Ev(0.2, "b"), Ev(0.0, "a"), Ev(0.2, "c"), Ev(0.25, "d")], dt_s=0.1)
    assert [e.tag for e in q.pop_due(0.0)] == ["a"]
    assert q.pop_due(0.1) == []
    assert [e.tag for e in q.pop_due(0.2)] == ["b", "c"]  # configured order kept
    assert q.pending == 1
    assert [e.tag for e in q.pop_due(0.3)] == ["d"]  # first step with t_k >= t_e
    assert q.pending == 0


def test_event_time_tolerance() -> None:
    q = EventQueue([Ev(0.30000000000000004, "x")], dt_s=0.1)
    assert [e.tag for e in q.pop_due(0.3)] == ["x"]

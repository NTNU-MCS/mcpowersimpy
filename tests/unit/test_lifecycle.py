"""Unit lifecycle state machine: transitions, timers, FAULT latch, event log."""

from __future__ import annotations

import pytest

from mcpowersimpy.core.lifecycle import (
    TIMED,
    TRANSITIONS,
    Lifecycle,
    LifecycleCommand,
    LifecycleState,
    LifecycleTimers,
)

S = LifecycleState


def test_default_initial_state_is_run() -> None:
    lc = Lifecycle()
    assert lc.state is S.RUN and lc.delivers_power and lc.events == []


def test_timed_initial_state_is_rejected() -> None:
    with pytest.raises(ValueError):
        Lifecycle(initial=S.PRECHARGE)


def test_full_start_stop_sequence_with_timers() -> None:
    lc = Lifecycle(initial=S.OFF, timers=LifecycleTimers(precharge_s=0.3, stopping_s=0.2))
    assert lc.command("START", t_s=0.0)
    assert lc.state is S.PRECHARGE and not lc.delivers_power
    t = 0.0
    for _ in range(2):  # 0.2 s elapsed: still precharging
        t += 0.1
        lc.advance(0.1, t)
    assert lc.state is S.PRECHARGE
    t += 0.1
    lc.advance(0.1, t)  # 0.1 + 0.1 + 0.1 = 0.30000000000000004 >= 0.3
    assert lc.state is S.READY
    assert lc.command("STOP", t) and lc.state is S.OFF  # READY -STOP-> OFF
    lc.command("START", t)
    lc.advance(0.3, t + 0.3)
    assert lc.command("RUN", t + 0.3) and lc.state is S.RUN and lc.delivers_power
    assert lc.command("STOP", t + 1.0) and lc.state is S.STOPPING
    lc.advance(0.1, t + 1.1)
    assert lc.state is S.STOPPING
    lc.advance(0.1, t + 1.2)
    assert lc.state is S.OFF
    assert [e.to_state for e in lc.events] == [
        S.PRECHARGE,
        S.READY,
        S.OFF,
        S.PRECHARGE,
        S.READY,
        S.RUN,
        S.STOPPING,
        S.OFF,
    ]
    assert lc.events[1].cause == "timer precharge_s"
    assert lc.events[-1].t_s == pytest.approx(t + 1.2)


def test_timer_expiry_tolerates_round_off_of_summed_steps() -> None:
    lc = Lifecycle(initial=S.OFF, timers=LifecycleTimers(precharge_s=1.0))
    lc.command("START", 0.0)
    for k in range(10):
        lc.advance(0.1, 0.1 * (k + 1))  # sum of ten 0.1 is 0.9999999999999999
    assert lc.state is S.READY


def test_zero_timers_transition_immediately() -> None:
    lc = Lifecycle(initial=S.OFF)
    lc.command("START", 5.0)
    assert lc.state is S.READY
    lc.command("RUN", 5.0)
    lc.command("STOP", 6.0)
    assert lc.state is S.OFF
    assert all(e.t_s in (5.0, 6.0) for e in lc.events)


def test_trip_latches_fault_until_reset() -> None:
    lc = Lifecycle()
    assert lc.command("TRIP", 2.0, code="OVERVOLTAGE")
    assert lc.state is S.FAULT and lc.fault_code == "OVERVOLTAGE" and not lc.delivers_power
    for cmd in ("START", "RUN", "STOP"):
        assert not lc.command(cmd, 3.0)
    lc.advance(100.0, 103.0)
    assert lc.state is S.FAULT
    assert lc.command("TRIP", 4.0, code="SECOND")  # first-out code kept
    assert lc.fault_code == "OVERVOLTAGE"
    assert lc.n_rejected == 3
    assert lc.command("RESET", 5.0) and lc.state is S.OFF and lc.fault_code is None


@pytest.mark.parametrize("state", [S.OFF, S.READY, S.RUN])
def test_reset_outside_fault_is_rejected(state: LifecycleState) -> None:
    lc = Lifecycle(initial=state)
    assert not lc.command(LifecycleCommand.RESET, 0.0)
    assert lc.state is state and lc.n_rejected == 1


def test_trip_from_every_state() -> None:
    timers = LifecycleTimers(precharge_s=1.0, stopping_s=1.0)
    for start, cmds in [
        (S.OFF, []),
        (S.OFF, ["START"]),
        (S.RUN, []),
        (S.RUN, ["STOP"]),
    ]:
        lc = Lifecycle(initial=start, timers=timers)
        for c in cmds:
            lc.command(c, 0.0)
        lc.command("TRIP", 0.5)
        assert lc.state is S.FAULT


def test_transition_tables_are_consistent() -> None:
    assert (S.FAULT, LifecycleCommand.RESET) in TRANSITIONS
    assert all(state is not S.FAULT for state, _ in TIMED.items())
    assert not any(c is LifecycleCommand.TRIP for _, c in TRANSITIONS)


@pytest.mark.parametrize("value", [-1.0, float("inf"), float("nan")])
def test_invalid_timers_are_rejected(value: float) -> None:
    with pytest.raises(ValueError):
        LifecycleTimers(precharge_s=value)


def test_negative_dt_is_rejected() -> None:
    with pytest.raises(ValueError):
        Lifecycle().advance(-0.1, 0.0)

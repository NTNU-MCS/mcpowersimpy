"""PMS state machine on a small network (WP4 commit c; D4.2 Sec. 5.2.1).

Network: bus A held by an ideal source ``sa`` (Vdc); converter ``c`` (DcDcConverter, eta 0.95)
from A holds bus B (Vdc); load ``lb`` on B (20 kW, off until switched). Sequence ``seq``: start
S_A (start ``sa``), S_B (start ``c``); stop T_B (stop ``c``), T_A (stop ``sa``).
"""

from __future__ import annotations

import copy
from typing import Any

import pytest

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control.interface import Commands
from mcpowersimpy.core.engine import Engine


def base(timeline: list, steps: int = 20, **seq_over: Any) -> dict[str, Any]:
    seq = {
        "roles": {"c": "Vdc"},
        "start": [
            {
                "name": "S_A",
                "do": [
                    {
                        "action": "lifecycle",
                        "unit": "sa",
                        "command": "START",
                        "run_when_ready": True,
                    }
                ],
                "wait": [{"bus": {"name": "A", "v_pu": 1.0}}],
                "timeout_s": 5.0,
            },
            {
                "name": "S_B",
                "do": [
                    {"action": "lifecycle", "unit": "c", "command": "START", "run_when_ready": True}
                ],
                "wait": [{"bus": {"name": "B", "v_pu": 1.0}}],
                "timeout_s": 5.0,
            },
        ],
        "stop": [
            {
                "name": "T_B",
                "do": [
                    {"action": "mode", "unit": "lb", "mode": "off"},
                    {"action": "lifecycle", "unit": "c", "command": "STOP"},
                ],
                "wait": [{"state": {"unit": "c", "in": ["OFF"]}}],
                "timeout_s": 5.0,
            },
            {
                "name": "T_A",
                "do": [{"action": "lifecycle", "unit": "sa", "command": "STOP"}],
                "wait": [{"state": {"unit": "sa", "in": ["OFF"]}}],
                "timeout_s": 5.0,
            },
        ],
        **seq_over,
    }
    return {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": steps},
        "buses": [
            {"name": "A", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
            {"name": "B", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
        ],
        "units": [
            {
                "name": "sa",
                "type": "PowerSource",
                "bus": "A",
                "mode": "Vdc",
                "lifecycle": {"initial": "OFF", "precharge_s": 1.0},
            },
            {
                "name": "c",
                "type": "DcDcConverter",
                "ports": {"dc_in": "A", "dc_out": "B"},
                "mode": "Vdc",
                "lifecycle": {"initial": "OFF", "precharge_s": 2.0, "stopping_s": 1.0},
                "params": {"efficiency": {"type": "constant", "eta": 0.95}},
            },
            {
                "name": "lb",
                "type": "ConstantPowerLoad",
                "bus": "B",
                "mode": "off",
                "params": {"p_w": 20e3},
            },
        ],
        "pms": {"sequences": {"seq": seq}},
        "timeline": timeline,
    }


def run(d: dict[str, Any], unserved_kwh: float = 0.0) -> tuple[Engine, Any, list[dict[str, float]]]:
    eng = Engine(validate_scenario(d))
    out = eng.run()
    rows = list(out.timeseries)
    for r in rows:
        assert r["system.max_abs_bus_residual_pu"] < 1e-9
    assert out.summary["kpis"]["total_unserved_energy_kwh"] == pytest.approx(
        unserved_kwh, rel=1e-9, abs=1e-12
    )
    return eng, out, rows


def fsm(out: Any) -> list[tuple[float, str, str, str]]:
    return [(e["t_s"], e["to"], e["step"], e["cause"]) for e in out.summary["pms_events"]]


START = {"at_s": 1.0, "action": "pms", "command": "start", "sequence": "seq"}
STOP = {"at_s": 12.0, "action": "pms", "command": "stop"}


def test_ordered_start_and_stop() -> None:
    """1 s: S_A entered, START sa (precharge 1 s). 2 s: sa READY -> RUN; the guard reads the
    present topology, so bus A is live in the same tick -> S_B entered, START c (precharge 2 s).
    4 s: c READY -> RUN, bus B live -> RUN. 8 s: load on. 12 s: stop: T_B (c STOP, stopping 1 s:
    OFF at 13 s); 13 s: T_A (sa STOP, stopping 0: OFF at once); 14 s: IDLE."""
    tl = [START, {"at_s": 8.0, "action": "mode", "unit": "lb", "mode": "P"}, STOP]
    _, out, rows = run(base(tl))
    assert fsm(out) == [
        (1.0, "STARTING", "", "start seq"),
        (1.0, "STARTING", "S_A", "enter"),
        (2.0, "STARTING", "S_B", "enter"),
        (4.0, "RUN", "S_B", "start complete"),
        (12.0, "STOPPING", "", "stop command"),
        (12.0, "STOPPING", "T_B", "enter"),
        (13.0, "STOPPING", "T_A", "enter"),
        (14.0, "IDLE", "T_A", "stop complete"),
    ]
    # Actions once per step entry: one START per unit.
    starts = [e for e in out.summary["events"] if e.get("command") == "START"]
    assert [e["unit"] for e in starts] == ["sa", "c"]
    assert [r["pms.state"] for r in rows][:8] == [0, 1, 1, 1, 2, 2, 2, 2]
    assert rows[9]["unit.c.dc_in.P_W"] == pytest.approx(20e3 / 0.95, rel=1e-9)
    assert rows[-1]["pms.state"] == 0.0
    assert out.summary["kpis"]["pms"]["final_state"] == "IDLE"


def test_timeout_leads_to_the_safe_state_then_fault_and_reset() -> None:
    """S_B waits for bus B at 0.9 pu (the converter holds 1.0): timeout 5 s after entry (2 s) at
    7 s -> TIMEOUT:S_B, stop sequence, FAULT; units OFF; reset at 15 s -> IDLE."""
    d = base([START, {"at_s": 15.0, "action": "pms", "command": "reset"}])
    d["pms"]["sequences"]["seq"]["start"][1]["wait"] = [
        {"bus": {"name": "B", "v_pu": 0.9, "tol_pu": 0.01}}
    ]
    _, out, rows = run(d)
    ev = fsm(out)
    assert (7.0, "STOPPING", "S_B", "timeout S_B") in ev
    assert ev[-2][1] == "FAULT" and ev[-1] == (15.0, "IDLE", "", "reset")
    k = out.summary["kpis"]["pms"]
    assert k["timeouts"] == 1 and k["alarms"] == 1
    assert rows[12]["pms.alarm"] == 1.0 and rows[12]["pms.state"] == 4.0
    assert rows[12]["unit.c.dc_out.P_W"] == 0.0 and rows[12]["unit.sa.terminal.P_W"] == 0.0


def test_timeout_with_on_timeout_trip_stops_everything_at_once() -> None:
    """Emergency stop: sources and converters of the sequence stop at once; consumers only
    with ``emergency_stop.include_consumers`` (the load ``lb`` is a sequence unit, named in a
    stop step)."""
    for include, expected in (
        (False, [("c", 7.0), ("sa", 7.0)]),
        (True, [("c", 7.0), ("lb", 7.0), ("sa", 7.0)]),
    ):
        d = base([START], on_timeout="trip", emergency_stop={"include_consumers": include})
        d["pms"]["sequences"]["seq"]["start"][1]["wait"] = [
            {"bus": {"name": "B", "v_pu": 0.9, "tol_pu": 0.01}}
        ]
        _, out, _ = run(d)
        assert fsm(out)[-1] == (7.0, "FAULT", "S_B", "emergency stop (timeout S_B)")
        ev = out.summary["events"]
        stops = [(e["unit"], e["t_s"]) for e in ev if e.get("command") == "STOP"]
        assert sorted(stops) == expected


@pytest.mark.parametrize(
    ("reaction", "final"),
    [("stop", "FAULT"), ("trip", "FAULT"), ("degrade", "RUN")],
)
def test_fault_rules(reaction: str, final: str) -> None:
    """Trip of the converter at 8 s in RUN. Bus B then has no balancing unit; the load keeps its
    20 kW demand (consumers are not stopped by the bus-loss interlock or the emergency stop),
    booked as unserved power from 8 s to the end (12 steps of 1 s), except with ``stop``, whose
    first stop step switches the load off in the same tick."""
    tl = [
        START,
        {"at_s": 7.0, "action": "mode", "unit": "lb", "mode": "P"},
        {"at_s": 8.0, "action": "lifecycle", "unit": "c", "command": "TRIP", "code": "x"},
    ]
    d = base(tl, faults=[{"units": ["c"], "reaction": reaction}])
    unserved = 0.0 if reaction == "stop" else 20e3 * 12.0 / 3.6e6
    _, out, rows = run(d, unserved_kwh=unserved)
    assert rows[8]["bus.B.unserved_w"] == (0.0 if reaction == "stop" else 20e3)
    assert out.summary["kpis"]["pms"]["final_state"] == final
    assert out.summary["kpis"]["pms"]["alarm"] == "TRIP:c"
    causes = [e["cause"] for e in out.summary["pms_events"]]
    expected = {"stop": "trip c", "trip": "emergency stop (trip c)", "degrade": "degraded: trip c"}
    assert expected[reaction] in causes


def test_degrade_escalates_when_the_unit_does_not_return() -> None:
    tl = [START, {"at_s": 8.0, "action": "lifecycle", "unit": "c", "command": "TRIP"}]
    d = base(
        tl,
        steps=25,
        faults=[{"units": ["c"], "reaction": "degrade", "escalate_after_s": 5.0}],
    )
    # The stop sequence waits for c OFF; a tripped unit is FAULT, so accept both.
    d["pms"]["sequences"]["seq"]["stop"][0]["wait"] = [
        {"state": {"unit": "c", "in": ["OFF", "FAULT"]}}
    ]
    _, out, _ = run(d)
    causes = [(e["t_s"], e["cause"]) for e in out.summary["pms_events"]]
    assert (13.0, "escalation c") in causes
    assert out.summary["kpis"]["pms"]["final_state"] == "FAULT"


def test_static_check_rejects_a_follower_before_its_balancer() -> None:
    """Start the load on B before the converter that forms B: B energised without balancer."""
    d = base([START])
    d["pms"]["sequences"]["seq"]["start"].insert(
        0, {"name": "EARLY", "do": [{"action": "mode", "unit": "lb", "mode": "P"}]}
    )
    with pytest.raises(ValueError, match="step 'EARLY'.*no balancing unit"):
        Engine(validate_scenario(d))


def test_static_check_rejects_a_tie_merging_two_grid_forming_units() -> None:
    """Two AC sources in Vf on buses joined by a tie action: no droop set (PowerSysSim 2.3.3)."""
    ac = {"kind": "AC", "v_base_v": 690.0, "s_base_va": 1.0e6, "f_base_hz": 50.0}
    d = {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 3},
        "buses": [{"name": "X", **ac}, {"name": "Y", **ac}],
        "ties": [{"name": "t", "bus_a": "X", "bus_b": "Y", "closed": False}],
        "units": [
            {"name": "g1", "type": "PowerSource", "bus": "X", "mode": "Vf", "balance_priority": 1},
            {"name": "g2", "type": "PowerSource", "bus": "Y", "mode": "Vf", "balance_priority": 2},
        ],
        "pms": {
            "sequences": {
                "s": {
                    "start": [
                        {"name": "MERGE", "do": [{"action": "tie", "tie": "t", "closed": True}]}
                    ],
                    "stop": [
                        {"name": "SPLIT", "do": [{"action": "tie", "tie": "t", "closed": False}]}
                    ],
                }
            }
        },
    }
    with pytest.raises(ValueError, match="step 'MERGE'.*grid-forming units"):
        Engine(validate_scenario(d))


def test_role_lock_rejects_timeline_and_supervisor_role_changes() -> None:
    tl = [START, {"at_s": 8.0, "action": "mode", "unit": "c", "mode": "P"}]
    eng, out, _ = run(base(tl))
    rej = [e for e in out.summary["events"] if e.get("accepted") is False]
    assert len(rej) == 1 and "role locked (balancing)" in rej[0]["reason"]
    # Supervisor reference command on the locked balancing unit: skipped and counted.
    cmds = Commands()
    cmds.follow(eng.net.units["c"], -10e3)
    n0 = eng.ops.n_rejected
    eng._apply_commands(cmds)
    assert eng.net.units["c"].mode.value == "Vdc" and eng.ops.n_rejected == n0 + 1


def test_sequence_role_change_needs_handover() -> None:
    """In RUN, a stop step switches the running converter to P: rejected without handover,
    accepted with it."""
    for handover, accepted in ((False, False), (True, True)):
        d = base([START, STOP])
        d["pms"]["sequences"]["seq"]["stop"].insert(
            0,
            {
                "name": "HAND",
                "do": [
                    {"action": "mode", "unit": "c", "mode": "P", "handover": handover},
                    {"action": "mode", "unit": "c", "mode": "Vdc", "handover": handover},
                ],
            },
        )
        _, out, _ = run(d)
        modes = [e for e in out.summary["events"] if e.get("action") == "mode" and e["unit"] == "c"]
        assert modes[0]["accepted"] is accepted


def test_live_bus_initial_state_and_stop() -> None:
    d = base([{"at_s": 3.0, "action": "pms", "command": "stop"}], steps=10)
    for u in d["units"][:2]:
        u["lifecycle"]["initial"] = "RUN"
    d["pms"]["initial"] = {"case": "live_bus", "sequence": "seq"}
    _, out, rows = run(d)
    assert rows[0]["pms.state"] == 2.0
    assert fsm(out)[-1] == (5.0, "IDLE", "T_A", "stop complete")


def test_commands_in_the_wrong_state_are_rejected() -> None:
    tl = [
        {"at_s": 0.0, "action": "pms", "command": "stop"},
        START,
        {"at_s": 8.0, "action": "pms", "command": "start", "sequence": "seq"},
        {"at_s": 9.0, "action": "pms", "command": "reset"},
    ]
    _, out, _ = run(base(tl))
    rej = [
        e["reason"] for e in out.summary["events"] if e.get("action") == "pms" and not e["accepted"]
    ]
    assert rej == [
        "stop not allowed in IDLE",
        "start not allowed in RUN",
        "reset not allowed in RUN",
    ]
    assert out.summary["kpis"]["pms"]["rejected_commands"] == 3


def test_reference_ramp_of_a_sequence_step() -> None:
    """Last start step RAMP (entered at 4 s): a P-mode source on B starts and its reference is
    ramped at 5 kW/s to 20 kW (moves from 5 s on); the signal guard sees -20 kW in the row of
    8 s, so RUN follows at 9 s. The stop sequence stops it before the converter."""
    d = base([START], steps=14)
    d["units"].append(
        {
            "name": "p",
            "type": "PowerSource",
            "bus": "B",
            "mode": "P",
            "lifecycle": {"initial": "OFF"},
            "reference": {"p_w": 0.0},
        }
    )
    d["pms"]["sequences"]["seq"]["stop"][0]["do"].insert(
        0, {"action": "lifecycle", "unit": "p", "command": "STOP"}
    )
    d["pms"]["sequences"]["seq"]["start"].append(
        {
            "name": "RAMP",
            "do": [
                {"action": "lifecycle", "unit": "p", "command": "START", "run_when_ready": True},
                {"action": "reference", "unit": "p", "p_w": -20e3, "ramp_w_per_s": 5e3},
            ],
            "wait": [{"signal": {"channel": "unit.p.terminal.P_W", "max": -19999.0}}],
        }
    )
    _, out, rows = run(d)
    p = [r["unit.p.terminal.P_W"] for r in rows]
    assert p[4:10] == pytest.approx([0.0, -5e3, -10e3, -15e3, -20e3, -20e3], abs=1e-6)
    assert fsm(out)[-1] == (9.0, "RUN", "RAMP", "start complete")


def test_schema_checks_of_sequences() -> None:
    d = base([{"at_s": 1.0, "action": "pms", "command": "start", "sequence": "nope"}])
    with pytest.raises(ValueError, match="unknown sequence 'nope'"):
        validate_scenario(d)
    d = base([START])
    d["pms"]["sequences"]["seq"]["roles"] = {"c": "Vf"}
    with pytest.raises(ValueError, match="does not support mode 'Vf'"):
        validate_scenario(d)
    d = base([START])
    d["pms"]["sequences"]["seq"]["start"][0]["wait"] = [
        {"dwell_s": 1.0, "tie": {"name": "x", "closed": True}}
    ]
    with pytest.raises(ValueError, match="exactly one of"):
        validate_scenario(d)
    d = copy.deepcopy(base([START]))
    d["pms"] = None
    with pytest.raises(ValueError, match="no pms sequences"):
        validate_scenario(d)

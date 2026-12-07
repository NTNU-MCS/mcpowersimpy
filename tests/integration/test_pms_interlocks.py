"""PMS plant operations and interlocks on small networks (WP4 commit b): start permissives, rule
interlocks with a delay (reverse power), bus-loss interlock, derating, tie close guard, supervisor
tap command. Ideal sources (``PowerSource``) and constant loads keep the hand calculations short.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control.interface import Commands
from mcpowersimpy.core.engine import Engine

REPO = Path(__file__).resolve().parents[2]


def dc_bus(name: str) -> dict[str, Any]:
    return {"name": name, "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6}


def src(name: str, bus: str, mode: str = "Vdc", **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": "PowerSource", "bus": bus, "mode": mode, **extra}


def load(name: str, bus: str, p_w: float, **extra: Any) -> dict[str, Any]:
    return {"name": name, "type": "ConstantPowerLoad", "bus": bus, "params": {"p_w": p_w}, **extra}


def conv(name: str, a: str, b: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": "DcDcConverter",
        "ports": {"dc_in": a, "dc_out": b},
        "mode": "Vdc",
        "params": {"efficiency": {"type": "constant", "eta": 0.95}},
        **extra,
    }


def doc(units: list, timeline: list, steps: int = 6, **extra: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": steps},
        "buses": [dc_bus("A"), dc_bus("B")],
        "units": units,
        "timeline": timeline,
        **extra,
    }


def run(d: dict[str, Any]) -> tuple[Any, list[dict[str, float]]]:
    out = Engine(validate_scenario(d)).run()
    rows = list(out.timeseries)
    for r in rows:
        assert r["system.max_abs_bus_residual_pu"] < 1e-9
    return out, rows


def test_start_permissive_rejects_until_the_supply_bus_is_live() -> None:
    """The converter A -> B may start only with bus A energised. 1 s: START rejected (A dead);
    2 s: the A source starts; 3 s: START and RUN accepted; the B load (40 kW) is then served
    through the converter (draw 40 / 0.95 kW at A)."""
    d = doc(
        [
            src("src_a", "A", lifecycle={"initial": "OFF"}),
            conv("c", "A", "B", lifecycle={"initial": "OFF"}),
            load("lb", "B", 40e3, mode="off"),
        ],
        [
            {"at_s": 1.0, "action": "lifecycle", "unit": "c", "command": "START"},
            {"at_s": 2.0, "action": "lifecycle", "unit": "src_a", "command": "START"},
            {"at_s": 2.0, "action": "lifecycle", "unit": "src_a", "command": "RUN"},
            {"at_s": 3.0, "action": "lifecycle", "unit": "c", "command": "START"},
            {"at_s": 3.0, "action": "lifecycle", "unit": "c", "command": "RUN"},
            {"at_s": 3.0, "action": "mode", "unit": "lb", "mode": "P"},
        ],
        pms={"permissives": {"c": [{"bus": {"name": "A"}}]}},
    )
    out, rows = run(d)
    ev = out.summary["events"]
    assert ev[0]["accepted"] is False
    assert ev[0]["reason"] == "permissive not met: bus A energised"
    assert all(e["accepted"] for e in ev[1:])
    assert out.summary["kpis"]["pms"]["rejected_commands"] == 1
    assert rows[3]["unit.c.dc_in.P_W"] == pytest.approx(40e3 / 0.95, rel=1e-9)


def test_signal_guard_permissive_uses_the_last_committed_step() -> None:
    """Permissive on a signal: START of src_b only while the A source delivers less than 50 kW
    (p_pu of its terminal above -0.05). The A load is 80 kW from 0 s to 2 s and 20 kW after."""
    d = doc(
        [
            src("src_a", "A"),
            load("la", "A", 80e3),
            load("la2", "A", 20e3, mode="off"),
            src("src_b", "B", lifecycle={"initial": "OFF"}),
        ],
        [
            {"at_s": 1.0, "action": "lifecycle", "unit": "src_b", "command": "START"},
            {"at_s": 2.0, "action": "mode", "unit": "la", "mode": "off"},
            {"at_s": 2.0, "action": "mode", "unit": "la2", "mode": "P"},
            {"at_s": 4.0, "action": "lifecycle", "unit": "src_b", "command": "START"},
        ],
        pms={
            "permissives": {
                "src_b": [{"signal": {"channel": "unit.src_a.terminal.p_pu", "min": -0.05}}]
            }
        },
    )
    out, _ = run(d)
    starts = [e for e in out.summary["events"] if e.get("unit") == "src_b"]
    assert [e["accepted"] for e in starts] == [False, True]
    assert "signal unit.src_a.terminal.p_pu" in starts[0]["reason"]


def test_reverse_power_protection_trips_after_the_delay() -> None:
    """Generic reverse-power protection (PowerSysSim Sec. 2.2.6): a genset-formed AC bus feeds a
    DC bus through an AFE (Vdc, Q3 allowed). At 2 s a DC injection of 150 kW exceeds the 50 kW DC
    load: the AFE reverses (100 kW into the AFE at dc, p_pu = 0.1). Rule: dc p_pu above 0.05 for
    3 s -> TRIP code reverse_power. The condition holds in the committed row of 2 s (observed at
    3 s, one-step detection lag); the delay counts from 2 s, so the trip follows at 5 s. The DC
    bus then has no balancing unit: the bus-loss interlock stops the DC injection; the DC load
    keeps its 50 kW demand, unserved from 5 s to the end (4 steps of 1 s)."""
    d = {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 9},
        "buses": [
            {"name": "AC", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1.0e6, "f_base_hz": 50.0},
            dc_bus("DC"),
        ],
        "units": [
            src("gen", "AC", mode="Vf"),
            load("ac_load", "AC", 200e3),
            {
                "name": "afe",
                "type": "AFEMvacMvdcConverter",
                "ports": {"ac": "AC", "dc": "DC"},
                "mode": "Vdc",
                "params": {"efficiency": {"type": "constant", "eta": 0.98}, "p_min_pu": -0.5},
            },
            load("dc_load", "DC", 50e3),
            src("pv", "DC", mode="P", reference={"p_w": 0.0}),
        ],
        "timeline": [{"at_s": 2.0, "action": "reference", "unit": "pv", "p_w": -150e3}],
        "pms": {
            "interlocks": [
                {
                    "name": "afe_reverse_power",
                    "when": [{"signal": {"channel": "unit.afe.dc.p_pu", "min": 0.05}}],
                    "delay_s": 3.0,
                    "do": [
                        {
                            "action": "lifecycle",
                            "unit": "afe",
                            "command": "TRIP",
                            "code": "reverse_power",
                        }
                    ],
                }
            ]
        },
    }
    out, rows = run(d)
    assert rows[2]["unit.afe.dc.P_W"] == pytest.approx(100e3, rel=1e-9)
    trips = [e for e in out.summary["events"] if e.get("source") == "interlock:afe_reverse_power"]
    assert [(e["t_s"], e["command"]) for e in trips] == [(5.0, "TRIP")]
    lc = [e for e in out.summary["lifecycle_events"] if e["unit"] == "afe"]
    assert lc[-1]["to"] == "FAULT" and lc[-1]["cause"] == "TRIP reverse_power"
    stopped = {e["unit"] for e in out.summary["events"] if e.get("source") == "interlock:bus_loss"}
    assert stopped == {"pv"}
    assert rows[5]["bus.DC.unserved_w"] == pytest.approx(50e3)
    assert out.summary["kpis"]["total_unserved_energy_kwh"] == pytest.approx(50e3 * 4 / 3.6e6)
    assert rows[4]["unit.afe.dc.P_W"] == pytest.approx(100e3, rel=1e-9)
    assert rows[5]["unit.afe.dc.P_W"] == 0.0 and rows[5]["unit.pv.terminal.P_W"] == 0.0
    assert out.summary["kpis"]["pms"]["interlocks_fired"] == 1


def test_trip_cascade_rule() -> None:
    """Rule: when src_a is in FAULT, trip the B load (delay 0, same step). The bus-loss
    interlock trips the A load too, because consumers are included explicitly here."""
    d = doc(
        [src("src_a", "A"), load("la", "A", 10e3), src("src_b", "B"), load("lb", "B", 10e3)],
        [{"at_s": 2.0, "action": "lifecycle", "unit": "src_a", "command": "TRIP", "code": "x"}],
        pms={
            "interlocks": [
                {
                    "name": "cascade",
                    "when": [{"state": {"unit": "src_a", "in": ["FAULT"]}}],
                    "do": [{"action": "lifecycle", "unit": "lb", "command": "TRIP", "code": "c"}],
                }
            ],
            "bus_loss": {"action": "trip", "include_consumers": True},
        },
    )
    out, rows = run(d)
    assert rows[2]["unit.lb.terminal.P_W"] == 0.0 and rows[1]["unit.lb.terminal.P_W"] == 10e3
    by_unit = {e["unit"]: e for e in out.summary["lifecycle_events"] if e["to"] == "FAULT"}
    assert by_unit["lb"]["cause"] == "TRIP c" and by_unit["lb"]["t_s"] == 2.0
    assert by_unit["la"]["cause"] == "TRIP bus_loss:A"  # bus_loss: trip


def test_bus_loss_off_keeps_the_topology_error() -> None:
    d = doc(
        [src("src_a", "A"), load("la", "A", 10e3)],
        [{"at_s": 2.0, "action": "lifecycle", "unit": "src_a", "command": "TRIP"}],
        pms={"bus_loss": "off"},
    )
    with pytest.raises(Exception, match="no balancing unit"):
        run(d)


def test_derate_limits_the_output_and_the_next_unit_takes_over() -> None:
    """Two sources on A by priority (1 MW each on 1 MVA); load 800 kW. At 2 s src1 is derated
    to 0.5 (500 kW): src2 delivers 300 kW. At 4 s factor 1 restores src1."""
    d = doc(
        [
            src("src1", "A", balance_priority=1),
            src("src2", "A", balance_priority=2),
            load("la", "A", 800e3),
        ],
        [
            {"at_s": 2.0, "action": "derate", "unit": "src1", "factor": 0.5},
            {"at_s": 4.0, "action": "derate", "unit": "src1", "factor": 1.0},
        ],
    )
    _, rows = run(d)
    s1 = [r["unit.src1.terminal.P_W"] for r in rows]
    s2 = [r["unit.src2.terminal.P_W"] for r in rows]
    tol = 1.0e-3  # solver tolerance: 1e-9 pu on 1 MVA
    assert s1 == pytest.approx([-800e3, -800e3, -500e3, -500e3, -800e3, -800e3], abs=tol)
    assert s2 == pytest.approx([0.0, 0.0, -300e3, -300e3, 0.0, 0.0], abs=tol)


def tie_doc(v_b: float, prio: bool, b_live: bool = True) -> dict[str, Any]:
    units = [
        src("src_a", "A", **({"balance_priority": 1} if prio else {})),
        load("la", "A", 10e3),
        load("lb", "B", 20e3),
    ]
    if b_live:
        units.insert(
            1, src("src_b", "B", v_ref_pu=v_b, **({"balance_priority": 2} if prio else {}))
        )
    return doc(
        units,
        [{"at_s": 1.0, "action": "tie", "tie": "t", "closed": True}],
        steps=3,
        ties=[{"name": "t", "bus_a": "A", "bus_b": "B", "closed": False}],
    )


def test_tie_close_needs_synchronism() -> None:
    out, _ = run(tie_doc(v_b=0.8, prio=True))
    e = out.summary["events"][0]
    assert e["accepted"] is False and "not in synchronism" in e["reason"]


def test_tie_close_that_would_merge_two_unordered_balancing_units_is_rejected() -> None:
    out, _ = run(tie_doc(v_b=1.0, prio=False))
    e = out.summary["events"][0]
    assert e["accepted"] is False and "invalid island" in e["reason"]


def test_tie_close_in_synchronism_and_onto_a_dead_bus() -> None:
    out, rows = run(tie_doc(v_b=1.0, prio=True))
    assert out.summary["events"][0]["accepted"] is True
    assert rows[1]["unit.src_a.terminal.P_W"] == pytest.approx(-30e3)  # priority 1 takes both
    # Dead bus B (no source; its load is fed only after the close).
    d = tie_doc(v_b=1.0, prio=False, b_live=False)
    d["units"][-1]["mode"] = "off"
    d["timeline"].append({"at_s": 1.0, "action": "mode", "unit": "lb", "mode": "P"})
    out, rows = run(d)
    assert out.summary["events"][0]["accepted"] is True
    assert rows[1]["tie.t.p_w"] == pytest.approx(20e3)


def test_supervisor_tap_command_holds_until_the_next_run() -> None:
    eng = Engine(load_scenario_v1(REPO / "tests/fixtures/scenarios/units/ac_transformer.yaml"))
    tr = eng.net.units["tr1"]
    configured = tr.tap
    cmds = Commands()
    cmds.tap(tr, 2.0)
    eng._apply_commands(cmds)
    assert tr.tap == 2.0
    eng._restore()
    assert tr.tap == configured
    with pytest.raises(ValueError, match="no tap changer"):
        Commands().tap(eng.net.units["gen_source"], 1.0)

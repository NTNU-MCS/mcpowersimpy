"""EEMS access to the PMS (WP5; D4.2 Ch. 7: the PMS keeps authority): sequence and unit
requests are queued and executed at the next PMS tick, through the state machine, the genset
groups and the plant operations with permissives and the role lock."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest
from helpers import FIXTURES

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control import supervisor_factory
from mcpowersimpy.control.eems import CommandResult, EemsStrategy
from mcpowersimpy.core.engine import Engine

GFM = FIXTURES / "systems" / "sst_gfm_start_stop.yaml"
GENSETS = FIXTURES / "systems" / "conventional_ac_genset_pms.yaml"


def _engine(path, doc: dict[str, Any]):
    return Engine(validate_scenario(doc, base_dir=path.parent)).run()


def _script(monkeypatch, plan: dict[float, list[tuple[str, str, str | None]]]):
    """Strategy issuing PMS requests at given times; collects the results."""
    results: list[CommandResult] = []
    delivered: list[CommandResult] = []

    class Script(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            delivered.extend(self.io.observe().results)
            for target, cmd, name in plan.get(t_s, []):
                if target == "sequence":
                    results.append(self.io.pms.sequence(cmd, name))
                else:
                    results.append(self.io.pms.unit(name or "", cmd))
            return {}

    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Script", Script)
    return results, delivered


def test_sequence_requests_equal_the_timeline_commands(monkeypatch) -> None:
    """Requests at 0 s and 149 s run at the PMS ticks of 1 s and 150 s, the times of the
    timeline commands of the scenario: identical state-machine log and time series."""
    base = load_document(GFM)
    ref = _engine(GFM, copy.deepcopy(base))
    doc = copy.deepcopy(base)
    doc["timeline"] = [e for e in doc["timeline"] if e["action"] != "pms"]
    results, delivered = _script(
        monkeypatch,
        {
            0.0: [("sequence", "start", "gfm")],
            5.0: [("sequence", "start", "gfm"), ("unit", "stop", "dab_role")],
            100.0: [("unit", "stop", "dab_role")],
            149.0: [("sequence", "stop", None)],
        },
    )
    doc["supervisor"] = {"type": "Script", "units": {"dab_role": "dab"}}
    out = _engine(GFM, doc)
    assert out.summary["pms_events"] == ref.summary["pms_events"]
    assert out.summary["lifecycle_events"] == ref.summary["lifecycle_events"]
    for name in ref.timeseries.names:
        np.testing.assert_array_equal(out.timeseries.column(name), ref.timeseries.column(name))
    got = [(r.t_s, r.kind, r.accepted, r.code) for r in results]
    assert got == [
        (0.0, "pms_sequence", True, ""),
        (5.0, "pms_sequence", False, "rejected"),  # start not allowed in STARTING
        (5.0, "pms_unit", False, "sequence_owned"),
        (100.0, "pms_unit", False, "sequence_owned"),
        (149.0, "pms_sequence", True, ""),
    ]
    assert "start not allowed in STARTING" in results[1].reason
    assert [r.t_s for r in delivered] == [0.0, 5.0, 5.0, 100.0, 149.0]  # final, next run
    eems_cmds = [e for e in out.summary["events"] if e.get("source") == "eems"]
    assert [e["t_s"] for e in eems_cmds if e.get("action") == "pms"] == [1.0, 6.0, 150.0]
    assert out.summary["kpis"]["eems"]["pms_requests"] == 5


def _genset_doc(method: str) -> dict[str, Any]:
    doc = copy.deepcopy(load_document(GENSETS))
    doc["runtime"]["steps"] = 200
    doc["timeline"] = [{"at_s": 10.0, "action": "mode", "unit": "step1", "mode": "P"}]
    grp = doc["pms"]["gensets"][0]
    grp["method"] = method
    if method == "eems":
        grp.pop("table")
    doc["supervisor"] = {
        "type": "Script",
        "units": {f"g{i}": f"genset{i}" for i in range(1, 5)},
    }
    return doc


def _lifecycle(out, unit: str) -> list[tuple[float, str]]:
    return [(e["t_s"], e["to"]) for e in out.summary["lifecycle_events"] if e["unit"] == unit]


def test_genset_start_stop_by_the_eems(monkeypatch) -> None:
    """``method: eems``: start at 20 s (executed 21 s): engine start 10 s, READY 31 s,
    synchronisation 5 s, breaker close (RUN) 36 s. Stop at 120 s (executed 121 s): offload ramp
    over 5 s from the power P_0 delivered in the last committed row (120 s), so genset2 delivers
    P_0 (1 - (t - 121) / 5) at 122 to 125 s (WP8); STOP 126 s, engine stop 30 s, OFF 156 s.
    Requests while a start or stop is under way, or below n_min, are rejected."""
    results, _ = _script(
        monkeypatch,
        {
            20.0: [("unit", "start", "g2")],
            25.0: [("unit", "start", "g3")],
            120.0: [("unit", "stop", "g2")],
            123.0: [("unit", "stop", "g1")],
            170.0: [("unit", "stop", "g1"), ("unit", "start", "g1")],
        },
    )
    out = _engine(GENSETS, _genset_doc("eems"))
    assert _lifecycle(out, "genset2") == [
        (21.0, "PRECHARGE"),
        (31.0, "READY"),
        (36.0, "RUN"),
        (126.0, "STOPPING"),
        (156.0, "OFF"),
    ]
    assert _lifecycle(out, "genset3") == []
    got = [(r.t_s, r.unit, r.accepted, r.reason) for r in results]
    assert got == [
        (20.0, "genset2", True, ""),
        (25.0, "genset3", False, "a genset start or stop is under way"),
        (120.0, "genset2", True, ""),
        (123.0, "genset1", False, "a genset start or stop is under way"),
        (170.0, "genset1", False, "n_min = 1 gensets must stay online"),
        (170.0, "genset1", False, "start not allowed in RUN"),
    ]
    ts = out.timeseries
    t = ts.column("t_s")
    g2 = -ts.column("unit.genset2.ac.P_W")
    p0 = g2[t == 120.0][0]
    ramp = (t >= 122.0) & (t < 126.0)
    assert p0 > 1.0e5
    assert g2[ramp] == pytest.approx(p0 * (1.0 - (t[ramp] - 121.0) / 5.0), rel=1e-9)  # offload
    assert np.all(g2[(t >= 126.0) & (t < 156.0)] == pytest.approx(0.0, abs=1e-6))  # open
    assert out.summary["kpis"]["pms"]["gensets"]["main"] == {"starts": 1, "stops": 1}
    assert out.summary["kpis"]["total_unserved_energy_kwh"] == 0.0


def test_requests_to_an_automatic_genset_group_are_rejected(monkeypatch) -> None:
    results, _ = _script(monkeypatch, {5.0: [("unit", "start", "g3")]})
    out = _engine(GENSETS, _genset_doc("start_stop_table"))
    assert [(r.accepted, r.code) for r in results] == [(False, "pms_managed")]
    assert "managed by start_stop_table" in results[0].reason
    assert out.summary["kpis"]["eems"]["by_reason"] == {"pms_managed": 1}


def test_references_to_a_locked_unit_are_rejected(monkeypatch) -> None:
    """A strategy commands the DAB (locked as balancing by the running GFM sequence) from 60 s
    to 100 s: 41 commands, all rejected by the role lock, counted once each in kpis.eems and
    kpis.pms, logged with source eems; the run equals the reference."""
    base = load_document(GFM)
    ref = _engine(GFM, copy.deepcopy(base))

    class Pushy(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            if 60.0 <= t_s <= 100.0:
                self.io.refs.p_out("dab", 0.1)
            return {}

    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Pushy", Pushy)
    doc = copy.deepcopy(base)
    doc["supervisor"] = {"type": "Pushy", "units": {"dab": "dab"}}
    out = _engine(GFM, doc)
    k = out.summary["kpis"]["eems"]
    assert (k["commands"], k["accepted"], k["rejected"]) == (41, 0, 41)
    assert k["by_reason"] == {"role_lock": 41} and k["by_kind"] == {"p": 41}
    assert out.summary["kpis"]["pms"]["role_rejections"] == 41
    logged = [e for e in out.summary["events"] if e.get("action") == "eems:p_out"]
    assert len(logged) == 41 and logged[0]["t_s"] == 60.0
    assert all(e["source"] == "eems" and e["accepted"] is False for e in logged)
    for name in ref.timeseries.names:
        np.testing.assert_array_equal(out.timeseries.column(name), ref.timeseries.column(name))

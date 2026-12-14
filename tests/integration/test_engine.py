"""v1 engine with ideal units: routing, supervisor commands, timeline (WP1 step 5).

Network (all DC, S_base 1 MVA):

    src (MV, Vdc, <= 40 kW) -- link (MV -> LV, eta 0.98, priority 1) --+
    bess (ESS, Vdc) -------- path (ESS -> LV, eta 0.97, priority 2) ---+-- LV -- load 200 kW

Hand calculation of the routing case: the link's source limits it to 40 kW at MV, so it
delivers 0.98 * 40 = 39.2 kW at LV and the storage path the rest, 200 - 39.2 = 160.8 kW
(0 W unserved). The reference model assigned the link its full 50 kW and left an MV residual.
"""

from __future__ import annotations

import math
from typing import Any

import pytest
from ideal_units import ideal_registry

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control import supervisor_factory
from mcpowersimpy.control.eems.api import EemsStrategy
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.core.network import TopologyError

REG = ideal_registry()


def doc(**over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "schema_version": 1,
        "meta": {"name": "engine_test"},
        "runtime": {"dt_s": 1.0, "steps": 4},
        "buses": [
            {"name": n, "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6}
            for n in ("MV", "LV", "ESS")
        ],
        "units": [
            {
                "name": "src",
                "type": "IdealSource",
                "bus": "MV",
                "mode": "Vdc",
                "params": {"p_max_w": 40.0e3},
            },
            {
                "name": "link",
                "type": "EtaTwoPort",
                "ports": {"a": "MV", "b": "LV"},
                "mode": "Vdc",
                "balance_priority": 1,
                "params": {"eta": 0.98, "p_max_w": 50.0e3},
            },
            {
                "name": "bess",
                "type": "IdealSource",
                "bus": "ESS",
                "mode": "Vdc",
                "params": {"p_max_w": 1.0e6, "p_absorb_max_w": 1.0e6},
            },
            {
                "name": "path",
                "type": "EtaTwoPort",
                "ports": {"a": "ESS", "b": "LV"},
                "mode": "Vdc",
                "balance_priority": 2,
                "params": {"eta": 0.97},
            },
            {"name": "load", "type": "IdealLoad", "bus": "LV", "params": {"p_w": 200.0e3}},
        ],
    }
    d.update(over)
    return d


def run(d: dict[str, Any]) -> list[dict[str, Any]]:
    return Engine(validate_scenario(d, registry=REG), REG).run().timeseries


def test_routing_moves_the_deficit_to_the_storage_path() -> None:
    for r in run(doc()):
        assert r["unit.src.dc.P_W"] == pytest.approx(-40.0e3, abs=1e-3)
        assert r["unit.link.b.P_W"] == pytest.approx(-39.2e3, abs=1e-3)
        assert r["unit.path.b.P_W"] == pytest.approx(-160.8e3, abs=1e-3)
        assert r["unit.bess.dc.P_W"] == pytest.approx(-160.8e3 / 0.97, abs=1e-3)
        assert r["system.unserved_power_w"] == 0.0
        assert max(abs(r[f"bus.{b}.p_residual_pu"]) for b in ("MV", "LV", "ESS")) < 1e-9
        assert r["unit.link.flag_limiting"] == 1.0


def strategy(fn) -> type[EemsStrategy]:  # noqa: ANN001
    """EEMS strategy class whose ``step`` calls ``fn(io, t_s)``."""

    class _Strategy(EemsStrategy):
        config_model = None

        def step(self, t_s: float) -> dict[str, float]:
            return fn(self.io, t_s)

    return _Strategy


def _with_supervisor(monkeypatch: pytest.MonkeyPatch, fn, **spec: Any) -> dict[str, Any]:
    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "TestSupervisor", strategy(fn))
    return doc(
        supervisor={
            "type": "TestSupervisor",
            "units": {"dc_link": "link"},
            "bus_roles": {"lv": "LV"},
            **spec,
        }
    )


def test_supervisor_reference_holds_one_run_and_is_restored(monkeypatch) -> None:
    def sup(io, t_s: float) -> dict[str, float]:  # noqa: ANN001
        if round(t_s) % 2 == 0:
            io.refs.p_out("dc_link", 0.02)  # deliver 20 kW at LV
        return {"commanded": float(round(t_s) % 2 == 0)}

    rows = run(_with_supervisor(monkeypatch, sup))
    for r in rows:
        if r["supervisor.commanded"]:
            assert r["unit.link.b.P_W"] == pytest.approx(-20.0e3, abs=1e-3)
            assert r["unit.path.b.P_W"] == pytest.approx(-180.0e3, abs=1e-3)
            assert r["unit.src.dc.P_W"] == pytest.approx(-20.0e3 / 0.98, abs=1e-3)
        else:  # configured state restored: the link balances LV again (routing case)
            assert r["unit.link.b.P_W"] == pytest.approx(-39.2e3, abs=1e-3)


def test_commands_hold_until_the_next_supervisor_run(monkeypatch) -> None:
    def sup(io, t_s: float) -> dict[str, float]:  # noqa: ANN001
        if round(t_s) == 0:
            io.refs.limit("dc_link", 0.01)  # cap the link at 10 kW
        return {}

    rows = run(_with_supervisor(monkeypatch, sup, every_n_steps=2))
    link = [r["unit.link.b.P_W"] for r in rows]
    assert link[0] == pytest.approx(-10.0e3, abs=1e-3)
    assert link[1] == pytest.approx(-10.0e3, abs=1e-3)  # no supervisor run at k = 1
    assert link[2] == pytest.approx(-39.2e3, abs=1e-3)  # run at k = 2 without command
    assert link[3] == pytest.approx(-39.2e3, abs=1e-3)
    assert rows[0]["unit.path.b.P_W"] == pytest.approx(-190.0e3, abs=1e-3)


def test_command_leaving_an_island_without_balancing_unit_stops_the_run(monkeypatch) -> None:
    def sup(io, t_s: float) -> dict[str, float]:  # noqa: ANN001
        io.refs.p("src", -10.0e3)
        return {}

    with pytest.raises(TopologyError, match="island 'MV'.*no balancing unit"):
        run(_with_supervisor(monkeypatch, sup))


def test_timeline_reference_mode_and_lifecycle_events() -> None:
    d = doc(runtime={"dt_s": 1.0, "steps": 6})
    d["units"][1]["lifecycle"] = {"stopping_s": 1.0}
    d["timeline"] = [
        {"at_s": 1.0, "action": "mode", "unit": "link", "mode": "P"},
        {"at_s": 1.0, "action": "reference", "unit": "link", "p_w": -30.0e3},
        {"at_s": 3.0, "action": "lifecycle", "unit": "link", "command": "STOP"},
    ]
    eng = Engine(validate_scenario(d, registry=REG), REG)
    rows = eng.run().timeseries
    link = [r["unit.link.b.P_W"] for r in rows]
    path = [r["unit.path.b.P_W"] for r in rows]
    assert link[0] == pytest.approx(-39.2e3, abs=1e-3)
    assert link[1] == link[2] == pytest.approx(-30.0e3)
    assert path[1] == pytest.approx(-170.0e3, abs=1e-3)
    assert link[3] == link[4] == link[5] == 0.0  # STOPPING, then OFF: no power
    assert path[3] == pytest.approx(-200.0e3, abs=1e-3)
    states = [
        (e.from_state.value, e.to_state.value) for e in eng.net.units["link"].lifecycle.events
    ]
    assert states == [("RUN", "STOPPING"), ("STOPPING", "OFF")]
    assert [e["action"] for e in eng.event_log] == ["mode", "reference", "lifecycle"]


def test_tie_event_merges_buses() -> None:
    d = doc(runtime={"dt_s": 1.0, "steps": 3})
    d["buses"].append({"name": "LV2", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6})
    d["units"].append(
        {
            "name": "load2",
            "type": "IdealLoad",
            "bus": "LV2",
            "params": {"p_w": 10.0e3},
            "lifecycle": {"initial": "OFF"},
        }
    )
    d["ties"] = [{"name": "t1", "bus_a": "LV", "bus_b": "LV2", "closed": False}]
    d["timeline"] = [
        {"at_s": 1.0, "action": "tie", "tie": "t1", "closed": True},
        {"at_s": 1.0, "action": "lifecycle", "unit": "load2", "command": "START"},
        {"at_s": 1.0, "action": "lifecycle", "unit": "load2", "command": "RUN"},
    ]
    rows = run(d)
    assert rows[0]["tie.t1.p_w"] == 0.0 and rows[0]["unit.load2.dc.P_W"] == 0.0
    # Tie flow from LV to LV2 carries the second load.
    assert rows[1]["tie.t1.p_w"] == pytest.approx(10.0e3)
    assert rows[1]["unit.path.b.P_W"] == pytest.approx(-170.8e3, abs=1e-3)
    assert math.isclose(rows[2]["system.unserved_power_w"], 0.0)


def test_routing_of_a_surplus_into_storage() -> None:
    # 100 kW injected at LV with no load: the link (priority 1) would push it into MV, where
    # src cannot absorb; routing reduces the link to 0 and the storage path absorbs it.
    d = doc(runtime={"dt_s": 1.0, "steps": 2})
    d["units"][4]["params"]["p_w"] = 0.0
    d["units"].append(
        {"name": "pv", "type": "IdealSource", "bus": "LV", "mode": "P", "params": {"p_w": 100.0e3}}
    )
    for r in run(d):
        assert r["unit.link.b.P_W"] == pytest.approx(0.0, abs=1e-3)
        assert r["unit.path.b.P_W"] == pytest.approx(100.0e3, abs=1e-3)
        assert r["unit.bess.dc.P_W"] == pytest.approx(97.0e3, abs=1e-3)
        assert r["system.curtailed_power_w"] == 0.0


def _dab_doc(initialization: str) -> dict[str, Any]:
    # 900 kW LVDC load behind a DAB that starts at p = 0 with a 1 pu/s power ramp (dt 0.1 s).
    return {
        "schema_version": 1,
        "runtime": {"dt_s": 0.1, "steps": 3, "initialization": initialization},
        "buses": [
            {"name": "MV", "kind": "DC", "v_base_v": 5000.0, "s_base_va": 1.0e6},
            {"name": "LV", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
        ],
        "units": [
            {"name": "src", "type": "PowerSource", "bus": "MV", "mode": "Vdc"},
            {
                "name": "dab",
                "type": "DABMvdcLvdcConverter",
                "ports": {"mv": "MV", "lv": "LV"},
                "mode": "Vdc",
                "params": {"ramp_p_pu_per_s": 1.0, "delta_max_rad": 1.2, "k_l": 1.3},
            },
            {"name": "load", "type": "ConstantPowerLoad", "bus": "LV", "params": {"p_w": 900.0e3}},
        ],
    }


def test_steady_state_initialization_lifts_ramps_at_step_0_only() -> None:
    cold = Engine(validate_scenario(_dab_doc("none"))).run().timeseries
    # From p = 0 the DAB reaches 0.1 pu per step: 100, 200, 300 kW; the rest is unserved.
    assert [round(-r["unit.dab.lv.P_W"]) for r in cold] == [100_000, 200_000, 300_000]
    assert cold[0]["system.unserved_power_w"] == pytest.approx(800.0e3, abs=1e-3)
    warm = Engine(validate_scenario(_dab_doc("steady_state"))).run().timeseries
    assert all(r["unit.dab.lv.P_W"] == pytest.approx(-900.0e3, abs=1e-3) for r in warm)
    assert all(r["system.unserved_power_w"] == 0.0 for r in warm)

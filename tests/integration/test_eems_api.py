"""EEMS API (WP5): observation, command results, achieved values, v*, objectives, plans and the
rate contract, on the ideal routing network of ``test_engine.py``.

    src (MV, Vdc, <= 40 kW) -- link (MV -> LV, eta 0.98, Vdc on LV, priority 1) --+
    bess (ESS, Vdc) -------- path (ESS -> LV, eta 0.97, Vdc on LV, priority 2) ---+-- LV -- load
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import pytest
from ideal_units import ideal_registry
from pydantic import BaseModel, ConfigDict

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control import supervisor_factory
from mcpowersimpy.control.eems import (
    CommandResult,
    EemsStrategy,
    Observation,
    Plan,
    PlanFollower,
    RefTrajectory,
)
from mcpowersimpy.core.engine import Engine

REG = ideal_registry()


def doc(steps: int = 4, **over: Any) -> dict[str, Any]:
    d: dict[str, Any] = {
        "schema_version": 1,
        "meta": {"name": "eems_test"},
        "runtime": {"dt_s": 1.0, "steps": steps},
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


def run_with(monkeypatch: pytest.MonkeyPatch, cls: type, steps: int = 4, **spec: Any):
    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "TestStrategy", cls)
    sup = {
        "type": "TestStrategy",
        "units": {"dc_link": "link", "load": "load", "path": "path", "ghost": "src"},
        "bus_roles": {"lv": "LV"},
        **spec.pop("supervisor", {}),
    }
    d = doc(steps, supervisor=sup, **spec)
    eng = Engine(validate_scenario(d, registry=REG), REG)
    return eng, eng.run()


def test_observation_equals_the_last_committed_row(monkeypatch) -> None:
    seen: list[Observation] = []

    class Watch(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            seen.append(self.io.observe())
            return {}

    _, out = run_with(monkeypatch, Watch)
    rows = out.timeseries
    assert [o.k for o in seen] == [0, 1, 2, 3]
    assert seen[0].age_s == 0.0 and all(o.age_s == 1.0 for o in seen[1:])
    for o, prev in zip(seen[1:], rows, strict=False):  # observation at k reads row k - 1
        link = o.units["link"]
        assert link.ports["b"].p_w == prev["unit.link.b.P_W"]
        assert link.ports["b"].bus == "LV"
        assert link.ports["b"].i_a == pytest.approx(abs(prev["unit.link.b.P_W"]) / 800.0)
        assert link.p_loss_w == prev["unit.link.P_loss_W"]
        assert link.flags["flag_limiting"] is bool(prev["unit.link.flag_limiting"])
        assert link.state == "RUN" and link.mode == "Vdc" and link.role == "balancing"
        assert link.locked is None and link.soc is None
        lv = o.buses["LV"]
        assert lv.v_pu == prev["bus.LV.v_pu"] and lv.v_v == 800.0 * prev["bus.LV.v_pu"]
        injected = -prev["unit.link.b.P_W"] - prev["unit.path.b.P_W"]
        assert lv.p_in_w == pytest.approx(injected, rel=1e-12)
        assert lv.i_a == pytest.approx(injected / 800.0, rel=1e-12)
        assert lv.energised and lv.base.s_base_va == 1.0e6 and lv.f_hz is None
        assert o.units["load"].role == "following"
        assert o.pms.state == "NONE" and o.results == ()
    # Capability (the unit's own window, not the network limit) and headroom at its output:
    # 50 kW window, 39.2 kW delivered (the source limits the link).
    cap = seen[2].units["link"].capability["b"]
    assert cap[0] == pytest.approx(-50.0e3, abs=1e-6)
    assert seen[2].units["link"].margins["p_headroom_w"] == pytest.approx(10.8e3, abs=1e-6)
    # Recent KPIs: prime energy of the two producers (src 40 kW, bess 160.8 / 0.97 kW) over the
    # three committed steps; the 60 s window holds the whole run.
    prime = 3 * (40.0e3 + 160.8e3 / 0.97) / 3.6e6
    assert seen[3].kpis.cumulative["prime_energy_kwh"] == pytest.approx(prime, rel=1e-12)
    assert seen[3].kpis.window["prime_energy_kwh"] == seen[3].kpis.cumulative["prime_energy_kwh"]


def test_api_1_1_unit_names_rating_and_output_port(monkeypatch) -> None:
    """API 1.1 (WP8): a unit name that is not a declared role addresses the unit; a declared
    role wins over a unit of the same name; ``UnitObs.output_port`` and ``rating_w``."""
    results: list[CommandResult] = []
    seen: list[Observation] = []

    class ByName(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            seen.append(self.io.observe())
            if t_s == 0.0:
                results.append(self.io.refs.p_out("link", 0.02))  # unit name, no role
                results.append(self.io.refs.p_out("nobody", 0.02))
            if t_s == 1.0:
                results.append(self.io.refs.p_out("src", 0.01))  # role 'src' -> unit 'path'
            return {}

    _, out = run_with(monkeypatch, ByName, supervisor={"units": {"src": "path"}})
    assert [(r.unit, r.accepted, r.code) for r in results] == [
        ("link", True, ""),
        (None, False, "unknown_role"),
        ("path", True, ""),
    ]
    rows = out.timeseries
    assert rows[0]["unit.link.b.P_W"] == pytest.approx(-20.0e3, abs=1e-6)
    assert rows[1]["unit.path.b.P_W"] == pytest.approx(-10.0e3, abs=1e-6)
    link = seen[1].units["link"]
    assert (link.output_port, seen[1].units["src"].output_port) == ("b", "dc")
    assert link.rating_w is None  # the ideal test units declare no rating


def test_command_results_rejections_and_achieved(monkeypatch) -> None:
    results: list[CommandResult] = []
    delivered: list[tuple[CommandResult, ...]] = []

    class Commander(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            delivered.append(self.io.observe().results)
            r = self.io.refs
            if t_s == 0.0:
                results.append(r.p_out("dc_link", 0.02))  # accepted: 20 kW at LV
                results.append(r.p_out("nobody", 0.1))
                results.append(r.p("load", math.nan))
                results.append(r.i("dc_link", 10.0))  # EtaTwoPort has no mode I
                results.append(r.v("load", 1.01))  # a load is not balancing
                results.append(r.p("dc_link", 1.0, port="a"))  # not its reference port
            if t_s == 1.0:
                results.append(r.limit("dc_link", 0.01))  # 10 kW cap
            return {}

    eng, out = run_with(monkeypatch, Commander)
    codes = [(r.kind, r.accepted, r.code) for r in results]
    assert codes == [
        ("p_out", True, ""),
        ("p_out", False, "unknown_role"),
        ("p", False, "non_finite"),
        ("i", False, "mode_not_supported"),
        ("v", False, "not_balancing"),
        ("p", False, "mode_not_supported"),
        ("limit", True, ""),
    ]
    rows = out.timeseries
    assert results[0].achieved == pytest.approx(0.02, rel=1e-12)
    assert rows[0]["unit.link.b.P_W"] == pytest.approx(-20.0e3, abs=1e-6)
    assert results[6].achieved == pytest.approx(10.0e3, rel=1e-9)
    # Results of run k are delivered with the observation of run k + 1.
    assert [r.kind for r in delivered[1]] == ["p_out", "p", "i", "v", "p", "p_out"]
    assert [r.kind for r in delivered[2]] == ["limit"]
    rejected = [e for e in out.summary["events"] if e.get("source") == "eems"]
    assert len(rejected) == 5 and all(e["accepted"] is False and e["reason"] for e in rejected)
    k = out.summary["kpis"]["eems"]
    assert (k["commands"], k["accepted"], k["rejected"]) == (7, 2, 5)
    assert k["by_kind"] == {"i": 1, "limit": 1, "p": 4, "v": 1} and k["via_view"] == 0
    assert k["by_reason"] == {
        "mode_not_supported": 2,
        "non_finite": 1,
        "not_balancing": 1,
        "unknown_role": 1,
    }


def test_voltage_setpoint_holds_one_run_and_is_restored(monkeypatch) -> None:
    """v* of the first unit of the LV balancing set (the link, priority 1) sets the LV voltage;
    a later unit of a priority set does not (L1: the bus is held at the setpoint of the first
    balancing unit)."""
    res: list[CommandResult] = []

    class Volt(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            if t_s == 1.0:
                res.append(self.io.refs.v("dc_link", 1.02))
            if t_s == 2.0:
                res.append(self.io.refs.v("path", 1.03))
            return {}

    eng, out = run_with(monkeypatch, Volt)
    v = [r["bus.LV.v_pu"] for r in out.timeseries]
    assert v == [1.0, 1.02, 1.0, 1.0]
    assert res[0].accepted and res[0].achieved == 1.02
    assert res[1].accepted and res[1].achieved == 1.0  # reached value reported, not commanded
    assert eng.net.units["link"].v_ref_pu == 1.0 and eng.net.units["path"].v_ref_pu == 1.0


def test_objectives_event_and_plan_follower(monkeypatch) -> None:
    seen: list[tuple[float, float | None]] = []
    plans: list[float] = []

    class Follow(PlanFollower):
        def plan(self, t_s: float, h_s: float) -> Plan | None:
            plans.append(t_s)
            return Plan(t_s, 1.0, {"dc_link": RefTrajectory("p_out", (0.01, 0.02))})

        def step(self, t_s: float) -> Mapping[str, float]:
            seen.append((t_s, self.objectives.soc_ref))
            return super().step(t_s)

    _, out = run_with(
        monkeypatch,
        Follow,
        steps=5,
        supervisor={
            "objectives": {"soc_ref": 0.5},
            "plan": {"every_s": 2.0, "horizon_s": 2.0, "step_s": 1.0},
        },
        timeline=[{"at_s": 2.0, "action": "objectives", "set": {"soc_ref": 0.7}}],
    )
    assert plans == [0.0, 2.0, 4.0]
    assert seen == [(0.0, 0.5), (1.0, 0.5), (2.0, 0.7), (3.0, 0.7), (4.0, 0.7)]
    link = [r["unit.link.b.P_W"] for r in out.timeseries]
    assert link == pytest.approx([-10e3, -20e3, -10e3, -20e3, -10e3], abs=1e-6)
    ev = [e for e in out.summary["events"] if e["action"] == "objectives"]
    assert ev == [
        {
            "t_s": 2.0,
            "action": "objectives",
            "source": "timeline",
            "accepted": True,
            "set": {"soc_ref": 0.7},
        }
    ]


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gain: float


class _Configured(EemsStrategy):
    config_model = _Cfg

    def step(self, t_s: float) -> Mapping[str, float]:
        return {"gain": self.config.gain}


def test_load_time_checks(monkeypatch) -> None:
    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Configured", _Configured)

    def check(sup: dict[str, Any], **over: Any) -> None:
        validate_scenario(doc(supervisor={"type": "Configured", **sup}, **over), registry=REG)

    check({"config": {"gain": 2.0}})
    with pytest.raises(ValueError, match="supervisor.config of 'Configured'"):
        check({"config": {"gain": 2.0, "extra": 1}})
    with pytest.raises(ValueError, match="unknown supervisor type 'Nope'"):
        validate_scenario(doc(supervisor={"type": "Nope"}), registry=REG)
    with pytest.raises(ValueError, match="multiple of pms.every_n_steps"):
        check({"config": {"gain": 1.0}, "every_n_steps": 3}, pms={"every_n_steps": 2})
    check({"config": {"gain": 1.0}, "every_n_steps": 4}, pms={"every_n_steps": 2})
    with pytest.raises(ValueError, match="plan.every_s"):
        check(
            {
                "config": {"gain": 1.0},
                "every_n_steps": 2,
                "plan": {"every_s": 3.0, "horizon_s": 4.0, "step_s": 1.0},
            }
        )
    with pytest.raises(ValueError, match="no supervisor"):
        validate_scenario(
            doc(timeline=[{"at_s": 1.0, "action": "objectives", "set": {"soc_ref": 0.5}}]),
            registry=REG,
        )
    with pytest.raises(ValueError, match="soc_min <= soc_ref"):
        check(
            {"config": {"gain": 1.0}, "objectives": {"soc_min": 0.4}},
            timeline=[{"at_s": 1.0, "action": "objectives", "set": {"soc_ref": 0.3}}],
        )


def test_default_config_must_be_empty(monkeypatch) -> None:
    class Bare(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            return {}

    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Bare", Bare)
    with pytest.raises(ValueError, match="supervisor.config of 'Bare'"):
        validate_scenario(doc(supervisor={"type": "Bare", "config": {"x": 1}}), registry=REG)


def test_recent_kpi_window(monkeypatch) -> None:
    seen: list[Observation] = []

    class Watch(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            seen.append(self.io.observe())
            return {}

    run_with(monkeypatch, Watch, steps=5, supervisor={"observation": {"kpi_window_s": 2.0}})
    per_step = (40.0e3 + 160.8e3 / 0.97) / 3.6e6
    k = seen[4].kpis  # four committed steps, window of two
    assert k.window_s == 2.0
    assert k.cumulative["prime_energy_kwh"] == pytest.approx(4 * per_step, rel=1e-12)
    assert k.window["prime_energy_kwh"] == pytest.approx(2 * per_step, rel=1e-12)


def test_legacy_view_commands_are_counted(monkeypatch) -> None:
    """Commands a supervisor function issues through the legacy view count in kpis.eems (by
    kind, ``via_view``), so baselines and API strategies compare in paired runs."""

    def sup(view, cfg):  # noqa: ANN001 - legacy supervisor signature
        u = view.unit("dc_link")
        view.follow_output(u, 0.01)
        view.follow_output(u, 0.02)  # replaces the first; both are issued commands
        view.limit_output(view.unit("path"), 0.5)
        return {}

    _, out = run_with(monkeypatch, sup)
    k = out.summary["kpis"]["eems"]
    assert (k["commands"], k["accepted"], k["rejected"], k["via_view"]) == (12, 12, 0, 12)
    assert k["by_kind"] == {"limit": 4, "p": 8}
    assert out.timeseries[0]["unit.link.b.P_W"] == pytest.approx(-20.0e3, abs=1e-6)

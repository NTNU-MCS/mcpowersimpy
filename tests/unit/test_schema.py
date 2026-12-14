"""Scenario schema v1: strict validation, cross-checks and network build."""

from __future__ import annotations

import copy
import math
from pathlib import Path
from typing import Any

import pytest
from ideal_units import ideal_registry
from pydantic import ValidationError

from mcpowersimpy.config.build import build_network, solver_settings
from mcpowersimpy.config.schema import ModeEvent, Scenario, TieEvent, validate_scenario
from mcpowersimpy.core.contract import Mode
from mcpowersimpy.core.lifecycle import LifecycleState
from mcpowersimpy.core.network import TopologyError
from mcpowersimpy.core.solver import BalanceSolver

REG = ideal_registry()


def base_doc() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "meta": {"name": "two_bus"},
        "runtime": {"dt_s": 1.0, "steps": 10},
        "buses": [
            {"name": "MV", "kind": "DC", "v_base_v": 1500.0, "s_base_va": 1.0e6},
            {"name": "LV", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
        ],
        "units": [
            {"name": "src", "type": "IdealSource", "bus": "MV", "mode": "Vdc"},
            {
                "name": "conv",
                "type": "EtaTwoPort",
                "ports": {"a": "MV", "b": "LV"},
                "mode": "Vdc",
                "params": {"eta": 0.95},
            },
            {"name": "load", "type": "IdealLoad", "bus": "LV", "params": {"p_w": 95.0e3}},
        ],
    }


def validate(doc: dict[str, Any]) -> Scenario:
    return validate_scenario(doc, registry=REG)


def rejects(doc: dict[str, Any], fragment: str) -> None:
    with pytest.raises(ValidationError) as exc:
        validate(doc)
    assert fragment in str(exc.value), str(exc.value)


def test_valid_scenario_resolves_defaults() -> None:
    sc = validate(base_doc())
    load = sc.units[2]
    assert load.ports == {"dc": "LV"} and load.bus is None
    assert load.mode == "P"  # type default made explicit
    assert load.params == {"p_w": 95.0e3, "p_max_w": math.inf, "profile": None}
    assert load.lifecycle.initial is LifecycleState.RUN
    assert sc.logging.profile == "standard" and sc.logging.format == "parquet"
    assert sc.runtime.duration_s == 10.0
    assert solver_settings(sc).tol_pu == 1.0e-9


def test_built_network_balances() -> None:
    net = build_network(validate(base_doc()), REG)
    sol = BalanceSolver(net).solve(0.0, 1.0)
    assert sol.converged and sol.max_residual_pu < 1e-6
    assert sol.flows["src"]["dc"].p_w == pytest.approx(-100.0e3)


# -- strictness ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "key"),
    [
        ((), "extra_top"),
        (("runtime",), "dt"),
        (("buses", 0), "nominal_v"),
        (("units", 0), "category"),
        (("meta",), "author"),
    ],
)
def test_unknown_keys_are_rejected(path: tuple, key: str) -> None:
    doc = base_doc()
    target: Any = doc
    for p in path:
        target = target[p]
    target[key] = 1
    rejects(doc, "Extra inputs are not permitted")


def test_unknown_and_mistyped_params_are_rejected() -> None:
    doc = base_doc()
    doc["units"][1]["params"]["etta"] = 0.9
    rejects(doc, "unit 'conv' params")
    doc = base_doc()
    doc["units"][1]["params"]["eta"] = "high"
    rejects(doc, "unit 'conv' params")
    doc = base_doc()
    doc["units"][1]["params"]["eta"] = 1.2
    rejects(doc, "less than or equal to 1")


def test_document_without_schema_version_is_rejected() -> None:
    rejects({"runtime": {"dt": 1.0}, "modules": []}, "no 'schema_version: 1'")
    doc = base_doc()
    del doc["schema_version"]
    rejects(doc, "schema_version")
    doc = base_doc()
    doc["schema_version"] = 2
    rejects(doc, "schema_version")


@pytest.mark.parametrize("value", [math.nan, math.inf, 0.0, -1.0])
def test_non_finite_or_non_positive_dt_is_rejected(value: float) -> None:
    doc = base_doc()
    doc["runtime"]["dt_s"] = value
    with pytest.raises(ValidationError):
        validate(doc)


# -- buses, ports, modes ---------------------------------------------------------------------


def test_bus_rules() -> None:
    doc = base_doc()
    doc["buses"].append({"name": "AC", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1e6})
    rejects(doc, "needs f_base_hz")
    doc = base_doc()
    doc["buses"][0]["f_base_hz"] = 50.0
    rejects(doc, "must not define f_base_hz")
    doc = base_doc()
    doc["buses"][0]["s_base_va"] = 0.0
    rejects(doc, "greater than 0")
    doc = base_doc()
    doc["buses"][0]["kind"] = "HVDC"
    rejects(doc, "kind")


def test_unknown_type_lists_registered_types() -> None:
    doc = base_doc()
    doc["units"][0]["type"] = "Gizmo"
    rejects(doc, "unknown unit type 'Gizmo' (registered: AcDcEtaTwoPort")


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        ({"bus": "MV"}, "exactly one of 'bus' or 'ports'"),  # conv has ports already
        ({"ports": None}, "exactly one of 'bus' or 'ports'"),
        ({"ports": {"a": "MV", "c": "LV"}}, "do not match EtaTwoPort ports"),
        ({"ports": {"a": "MV", "b": "XX"}}, "unknown bus 'XX'"),
        ({"mode": "I"}, "does not support mode 'I'"),
        ({"mode": "turbo"}, "unknown mode 'turbo'"),
        ({"droop": {"k_w": 1e6}}, "droop law is given only in mode droop"),
        ({"balance_priority": -1}, "greater than or equal to 0"),
        ({"shed_priority": True}, "valid integer"),
        ({"v_ref_pu": 0.0}, "greater than 0"),
    ],
)
def test_unit_cross_checks(change: dict, fragment: str) -> None:
    doc = base_doc()
    doc["units"][1].update(change)
    rejects(doc, fragment)


def test_single_port_shorthand_on_two_port_type() -> None:
    doc = base_doc()
    doc["units"][1] = {"name": "conv", "type": "EtaTwoPort", "bus": "MV"}
    rejects(doc, "use 'ports'")


def test_port_kind_must_match_bus_kind() -> None:
    doc = base_doc()
    doc["units"].append({"name": "g", "type": "IdealAcSource", "bus": "MV"})
    rejects(doc, "port 'ac' is AC, bus 'MV' is DC")


def test_droop_mode_requires_law() -> None:
    doc = base_doc()
    doc["units"][0]["mode"] = "droop"
    rejects(doc, "mode droop needs a droop law")
    doc["units"][0]["droop"] = {"k_w": 1.0e6, "p0_w": 0.0}
    validate(doc)


def test_reactive_reference_needs_ac_port() -> None:
    doc = base_doc()
    doc["units"][2]["reference"] = {"p_w": 0.0, "q_var": 1.0}
    rejects(doc, "reactive reference needs an AC port")


def test_duplicate_names_are_rejected() -> None:
    doc = base_doc()
    doc["units"].append(copy.deepcopy(doc["units"][2]))
    rejects(doc, "duplicate unit name 'load'")
    doc = base_doc()
    doc["buses"].append(copy.deepcopy(doc["buses"][0]))
    rejects(doc, "duplicate bus name 'MV'")


def test_tie_checks() -> None:
    for tie, fragment in [
        ({"name": "T", "bus_a": "MV", "bus_b": "ZZ"}, "unknown bus"),
        ({"name": "T", "bus_a": "MV", "bus_b": "MV"}, "to itself"),
    ]:
        doc = base_doc()
        doc["ties"] = [tie]
        rejects(doc, fragment)
    doc = base_doc()
    doc["buses"].append(
        {"name": "AC", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1e6, "f_base_hz": 50.0}
    )
    doc["ties"] = [{"name": "T", "bus_a": "MV", "bus_b": "AC"}]
    rejects(doc, "different kind")


def test_lifecycle_spec() -> None:
    doc = base_doc()
    doc["units"][2]["lifecycle"] = {"initial": "PRECHARGE"}
    rejects(doc, "must not be PRECHARGE")
    doc["units"][2]["lifecycle"] = {"initial": "OFF", "precharge_s": 2.0}
    sc = validate(doc)
    net = build_network(sc, REG)
    lc = net.units["load"].lifecycle
    assert lc.state is LifecycleState.OFF and lc.timers.precharge_s == 2.0


# -- timeline, supervisor, logging ------------------------------------------------------------


def test_timeline_events_parse_and_cross_check() -> None:
    doc = base_doc()
    doc["ties"] = [{"name": "T", "bus_a": "MV", "bus_b": "LV", "closed": False}]
    doc["timeline"] = [
        {"at_s": 2.0, "action": "mode", "unit": "conv", "mode": "P"},
        {"at_s": 3.0, "action": "reference", "unit": "conv", "p_w": -5e3},
        {"at_s": 4.0, "action": "lifecycle", "unit": "load", "command": "TRIP", "code": "X"},
        {"at_s": 5.0, "action": "tie", "tie": "T", "closed": True},
    ]
    sc = validate(doc)
    assert isinstance(sc.timeline[0], ModeEvent) and isinstance(sc.timeline[3], TieEvent)
    bad = [
        ({"at_s": 1.0, "action": "mode", "unit": "nope", "mode": "P"}, "unknown unit 'nope'"),
        ({"at_s": 1.0, "action": "mode", "unit": "load", "mode": "Vdc"}, "does not support"),
        ({"at_s": 1.0, "action": "tie", "tie": "Q", "closed": True}, "unknown tie 'Q'"),
        ({"at_s": 99.0, "action": "tie", "tie": "T", "closed": True}, "after the end"),
        (
            {"at_s": 1.0, "action": "reference", "unit": "conv", "p_w": 0.0, "q_var": 2.0},
            "reactive reference",
        ),
        ({"at_s": 1.0, "action": "explode", "unit": "conv"}, "action"),
        ({"at_s": -1.0, "action": "tie", "tie": "T", "closed": True}, "greater than or equal"),
        ({"at_s": 1.0, "action": "lifecycle", "unit": "load", "command": "BOOM"}, "command"),
        (
            {"at_s": 1.0, "action": "current_reference", "unit": "conv", "i_a": 5.0},
            "has no mode I for a current reference",
        ),
        (
            {"at_s": 1.0, "action": "current_reference", "unit": "conv", "i_a": math.inf},
            "finite",
        ),
        ({"at_s": 1.0, "action": "current_reference", "unit": "conv"}, "i_a"),
    ]
    for ev, fragment in bad:
        d = copy.deepcopy(doc)
        d["timeline"] = [ev]
        rejects(d, fragment)


def test_supervisor_references() -> None:
    doc = base_doc()
    doc["supervisor"] = {
        "type": "SocChargePlan",
        "units": {"dab": "conv"},
        "config": {"soc_ref": 0.8},
        "bus_roles": {"lvdc": "LV"},
    }
    assert validate(doc).supervisor.every_n_steps == 1
    doc["supervisor"]["units"]["battery"] = "nope"
    doc["supervisor"]["bus_roles"]["lvac"] = "NOPE"
    rejects(doc, "unknown unit 'nope'")
    rejects(doc, "unknown bus 'NOPE'")
    doc["supervisor"] = {"type": "X"}
    rejects(doc, "unknown supervisor type 'X'")


def test_eems_specs() -> None:
    """WP5: objectives, plan, forecast and observation blocks of ``supervisor``."""
    doc = base_doc()
    doc["supervisor"] = {
        "type": "SocChargePlan",
        "config": {"soc_ref": 0.8},
        "objectives": {"soc_min": 0.2, "soc_ref": 0.5, "soc_max": 0.8, "fuel_price_per_kg": {}},
        "plan": {"every_s": 2.0, "horizon_s": 10.0, "step_s": 2.5},
        "forecast": {"kind": "persistence", "sigma_pu": 0.1},
        "observation": {
            "kpi_window_s": 30.0,
            "latency": [{"channels": ["unit.*.soc"], "kind": "delay", "delay_s": 2.0}],
            "noise": [{"channels": ["bus.*.demand_w"], "sigma_pu": 0.02}],
        },
    }
    sup = validate(doc).supervisor
    assert sup.plan.step_s == 2.5 and sup.forecast.kind == "persistence"
    bad = [
        ({"objectives": {"soc_min": 0.6, "soc_ref": 0.5}}, "soc_min <= soc_ref"),
        ({"objectives": {"fuel_price_per_kg": {"diesel": -1.0}}}, "fuel prices"),
        ({"plan": {"every_s": 5.0, "horizon_s": 4.0, "step_s": 1.0}}, "horizon_s must be"),
        ({"plan": {"every_s": 1.0, "horizon_s": 10.0, "step_s": 3.0}}, "step_s must divide"),
        ({"forecast": {"kind": "oracle"}}, "kind"),
        (
            {"observation": {"latency": [{"channels": ["x"], "kind": "delay", "tau_s": 1.0}]}},
            "delay needs delay_s",
        ),
        ({"observation": {"latency": [{"channels": ["x"], "kind": "lag"}]}}, "lag needs tau_s"),
        ({"observation": {"noise": [{"channels": ["x"]}]}}, "exactly one of sigma"),
        ({"observation": {"noise": [{"channels": [], "sigma": 1.0}]}}, "at least 1"),
    ]
    for extra, fragment in bad:
        d = copy.deepcopy(doc)
        d["supervisor"].update(extra)
        rejects(d, fragment)
    d = copy.deepcopy(doc)
    d["timeline"] = [{"at_s": 1.0, "action": "objectives", "set": {"nope": 1.0}}]
    rejects(d, "unknown fields ['nope']")
    d["pms"] = {"gensets": [{"name": "g", "units": ["src"], "method": "eems"}]}
    d["timeline"] = []
    assert validate(d).pms.gensets[0].method == "eems"  # no table needed


def test_kpi_spec() -> None:
    """WP5: settings of the KPI book."""
    doc = base_doc()
    assert validate(doc).kpi.dc_link_tol_pu == 0.01  # chosen default
    doc["kpi"] = {
        "dc_link_tol_pu": 0.02,
        "soc_ref": 0.6,
        "reserve_target_w": 1.0e5,
        "weights": {"alpha_cyc": 1.0, "beta_j": 2.0},
        "prices": {"fuel_per_kg": {"diesel": 1.1}, "bess_cost": 5.0e5, "soh_eol": 0.7},
    }
    k = validate(doc).kpi
    assert k.weights.alpha_rate == 0.0 and k.prices.soh_eol == 0.7
    for bad, fragment in (
        ({"prices": {"soh_eol": 1.0}}, "less than 1"),
        ({"weights": {"alpha_cyc": -1.0}}, "greater than or equal to 0"),
        ({"dc_link_tol_pu": 0.0}, "greater than 0"),
        ({"bogus": 1}, "bogus"),
    ):
        d = copy.deepcopy(doc)
        d["kpi"] = bad
        rejects(d, fragment)


def test_logging_spec() -> None:
    doc = base_doc()
    doc["logging"] = {"profile": "full", "format": "csv", "decimation": 10}
    assert validate(doc).logging.decimation == 10
    doc["logging"] = {"profile": "verbose"}
    rejects(doc, "profile")
    doc["logging"] = {"decimation": 0}
    rejects(doc, "greater than or equal to 1")


# -- data files ------------------------------------------------------------------------------


def test_data_files_must_exist_and_resolve(tmp_path: Path) -> None:
    doc = base_doc()
    doc["units"][2]["params"]["profile"] = (
        "src/mcpowersimpy/share/data/generic/battery/ocv_linear.csv"
    )
    sc = validate(doc)
    resolved = Path(sc.units[2].params["profile"])
    assert resolved.is_absolute() and resolved.exists()
    doc["units"][2]["params"]["profile"] = "src/mcpowersimpy/share/data/generic/no_such_file.csv"
    rejects(doc, "Could not resolve")
    local = tmp_path / "profile.csv"
    local.write_text("t_s,p_w\n0,1\n", encoding="utf-8")
    doc["units"][2]["params"]["profile"] = "profile.csv"
    sc = validate_scenario(doc, base_dir=tmp_path, registry=REG)
    assert Path(sc.units[2].params["profile"]) == local.resolve()


# -- topology checks at build time -----------------------------------------------------------


def test_build_rejects_island_without_balancing_unit() -> None:
    doc = base_doc()
    doc["units"][1]["mode"] = "P"
    with pytest.raises(TopologyError, match="no balancing unit"):
        build_network(validate(doc), REG)


def test_build_rejects_two_unordered_balancing_units() -> None:
    doc = base_doc()
    doc["units"].append({"name": "src2", "type": "IdealSource", "bus": "MV", "mode": "Vdc"})
    with pytest.raises(TopologyError, match="distinct balance_priority"):
        build_network(validate(doc), REG)
    doc["units"][0]["balance_priority"] = 1
    doc["units"][3]["balance_priority"] = 2
    net = build_network(validate(doc), REG)
    assert net.units["src2"].mode is Mode.VDC


def test_build_passes_unit_fields() -> None:
    doc = base_doc()
    doc["units"][0].update({"v_ref_pu": 1.02})
    doc["units"][2].update({"shed_priority": 3, "reference": {"p_w": 0.0}})
    doc["units"][1].update({"mode": "P", "reference": {"p_w": -10e3}})
    doc["units"].append(
        {"name": "c2", "type": "EtaTwoPort", "ports": {"a": "MV", "b": "LV"}, "mode": "Vdc"}
    )
    net = build_network(validate(doc), REG)
    assert net.units["src"].voltage_setpoint().v_ref_pu == 1.02
    assert net.units["load"].shed_priority == 3
    assert net.units["conv"].reference(None).p_w == -10e3  # type: ignore[arg-type]


# -- runtime.duration_s (WP6) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("runtime", "steps", "duration"),
    [
        ({"dt_s": 1.0, "duration_s": 2100.0}, 2100, 2100.0),
        ({"dt_s": 0.1, "duration_s": 12.0}, 120, 12.0),  # 12 / 0.1 = 119.99999999999999
        ({"dt_s": 0.5, "steps": 7}, 7, 3.5),
        ({"dt_s": 1.0, "steps": 10, "duration_s": 10.0}, 10, 10.0),  # both, consistent
    ],
)
def test_duration_derives_steps(runtime: dict, steps: int, duration: float) -> None:
    doc = base_doc()
    doc["runtime"] = runtime
    rt = validate(doc).runtime
    assert rt.steps == steps
    assert rt.duration_s == duration


@pytest.mark.parametrize(
    ("runtime", "fragment"),
    [
        ({"dt_s": 1.0}, "needs steps or duration_s"),
        ({"dt_s": 1.0, "duration_s": 10.5}, "not a whole number of steps"),
        ({"dt_s": 1.0, "steps": 10, "duration_s": 12.0}, "disagree"),
        ({"dt_s": 1.0, "duration_s": 0.0}, "greater than 0"),
    ],
)
def test_duration_errors(runtime: dict, fragment: str) -> None:
    doc = base_doc()
    doc["runtime"] = runtime
    rejects(doc, fragment)


def test_duration_bounds_the_timeline_and_survives_a_round_trip() -> None:
    doc = base_doc()
    doc["runtime"] = {"dt_s": 1.0, "duration_s": 10.0}
    doc["timeline"] = [{"at_s": 11.0, "action": "mode", "unit": "load", "mode": "off"}]
    rejects(doc, "after the end of the run")
    doc["timeline"] = []
    rt = validate(doc).runtime
    again = type(rt).model_validate(rt.model_dump())  # both fields set, consistent
    assert again.steps == 10 and again.duration_s == 10.0


def test_overrides_set_the_other_field_to_null() -> None:
    from mcpowersimpy.config.sweep import set_path

    doc = base_doc()
    set_path(doc, "runtime.duration_s", 4.0)
    rejects(copy.deepcopy(doc), "disagree")
    set_path(doc, "runtime.steps", None)
    assert validate(doc).runtime.steps == 4

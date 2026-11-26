"""v0.1 to schema v1 migration rules (with a test type table over the ideal units)."""

from __future__ import annotations

import copy
import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from ideal_units import ideal_registry

from mcpowersimpy.config.build import build_network
from mcpowersimpy.config.migrate_v01 import V01_TYPE_MAP, MigrationError, TypeMap, migrate
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.solver import BalanceSolver

REG = ideal_registry()

# Test table: v0.1-like type names mapped onto the ideal units.
TMAP = {
    "Load": TypeMap("IdealLoad", "load", {"bus": "dc"}),
    "Source": TypeMap("IdealSource", "source", {"bus": "dc"}),
    "Battery": TypeMap(
        "IdealSource", "storage", {"bus": "dc"}, rename_params={"p_charge_max_w": "p_absorb_max_w"}
    ),
    "Conv": TypeMap(
        "EtaTwoPort",
        "converter",
        {"in_bus": "a", "out_bus": "b"},
        regulates="b",
        drop_params=("legacy_flag",),
    ),
    "Gen": TypeMap("IdealAcSource", "source", {"bus": "ac"}),
    "Trafo": TypeMap("AcEtaTwoPort", "passive", {"in_bus": "a", "out_bus": "b"}),
    "Afe": TypeMap("AcDcEtaTwoPort", "converter", {"in_bus": "a", "out_bus": "b"}, regulates="b"),
}

BESS_SPLIT_V01: dict[str, Any] = {
    "meta": {"name": "bess_split", "description": "split BESS"},
    "runtime": {"dt": 0.1, "steps": 20, "seed": 123, "dispatch_max_iter": 8},
    "buses": [
        {"name": "MVDC", "kind": "DC", "nominal_v": 1500.0, "v_base_v": 1500.0, "s_base_va": 2.0e6},
        {"name": "LVDC", "kind": "DC", "nominal_v": 800.0, "v_base_v": 800.0, "s_base_va": 1.0e6},
        {"name": "ESS_DC", "kind": "DC", "nominal_v": 800.0, "v_base_v": 800.0, "s_base_va": 1.0e6},
    ],
    "modules": [
        {
            "name": "hotel",
            "type": "Load",
            "category": "power_consumers",
            "bus": "LVDC",
            "params": {"p_w": 200e3},
        },
        {
            "name": "sst",
            "type": "Conv",
            "category": "power_converters",
            "in_bus": "MVDC",
            "out_bus": "LVDC",
            "params": {"eta": 0.98, "p_max_w": 100e3, "mode": "power_control", "legacy_flag": 1},
        },
        {"name": "gen", "type": "Source", "category": "power_producers", "bus": "MVDC"},
        {
            "name": "ess_conv",
            "type": "Conv",
            "category": "power_converters",
            "in_bus": "ESS_DC",
            "out_bus": "LVDC",
            "params": {"eta": 0.97},
        },
        {
            "name": "battery",
            "type": "Battery",
            "category": "power_cs_producers",
            "bus": "ESS_DC",
            "params": {"running": True, "p_charge_max_w": 50e3},
        },
    ],
}


def test_bess_split_structure_and_balancing_order() -> None:
    res = migrate(BESS_SPLIT_V01, TMAP)
    doc = res.document
    assert list(doc) == ["schema_version", "meta", "runtime", "buses", "units"]
    assert doc["runtime"] == {"dt_s": 0.1, "steps": 20, "seed": 123}
    assert doc["buses"][0] == {"name": "MVDC", "kind": "DC", "v_base_v": 1500.0, "s_base_va": 2.0e6}
    u = {x["name"]: x for x in doc["units"]}
    assert u["hotel"] == {
        "name": "hotel",
        "type": "IdealLoad",
        "ports": {"dc": "LVDC"},
        "params": {"p_w": 200e3},
        "mode": "P",
    }
    assert u["sst"]["ports"] == {"a": "MVDC", "b": "LVDC"}
    assert u["sst"]["params"] == {"eta": 0.98, "p_max_w": 100e3}
    # LVDC: plain converter first, storage path second (v0.1 dispatch order, D2).
    assert (u["sst"]["mode"], u["sst"]["balance_priority"]) == ("Vdc", 1)
    assert (u["ess_conv"]["mode"], u["ess_conv"]["balance_priority"]) == ("Vdc", 2)
    assert u["gen"]["mode"] == "Vdc" and "balance_priority" not in u["gen"]
    assert u["battery"]["mode"] == "Vdc" and u["battery"]["params"] == {"p_absorb_max_w": 50e3}
    assert all("category" not in x for x in doc["units"])
    text = "\n".join(res.notes)
    assert "dispatch_max_iter dropped" in text
    assert "'mode': 'power_control'" in text and "'legacy_flag': 1" in text
    assert "'running': True" in text


def test_migrated_document_validates_builds_and_balances() -> None:
    doc = migrate(BESS_SPLIT_V01, TMAP).document
    sc = validate_scenario(doc, registry=REG)
    sol = BalanceSolver(build_network(sc, REG)).solve(0.0, 0.1)
    assert sol.converged and sol.max_residual_pu < 1e-6 and sol.loss_problems == []
    # sst carries its 100 kW cap, the storage path fills the remaining 100 kW.
    assert sol.flows["sst"]["b"].p_w == pytest.approx(-100e3)
    assert sol.flows["ess_conv"]["b"].p_w == pytest.approx(-100e3)
    assert sol.flows["battery"]["dc"].p_w == pytest.approx(-100e3 / 0.97)


def test_voltage_owners_ac_island_and_setpoints() -> None:
    v01 = {
        "meta": {"name": "genset_chain"},
        "runtime": {"dt": 1.0, "steps": 5, "residual_tol_w": 10.0},
        "control": {
            "operation_case": "gfm_genset",
            "strict_voltage_ownership": True,
            "bus_voltage_owners": {
                "GEN_AC": {
                    "unit": "gen",
                    "variable": "ac_voltage_frequency",
                    "v_ref_pu": 1.02,
                    "f_ref_hz": 60.0,
                },
                "MVAC": {"unit": "gen", "variable": "ac_voltage_frequency", "f_ref_hz": 60.0},
                "MVDC": {"unit": "load", "variable": "dc_voltage"},
            },
        },
        "buses": [
            {
                "name": "GEN_AC",
                "kind": "AC",
                "nominal_v": 440.0,
                "v_base_v": 440.0,
                "s_base_va": 1e6,
            },
            {
                "name": "MVAC",
                "kind": "AC",
                "nominal_v": 3300.0,
                "v_base_v": 3300.0,
                "s_base_va": 1e6,
            },
            {"name": "LVAC", "kind": "AC", "nominal_v": 690.0, "v_base_v": 690.0, "s_base_va": 1e6},
            {
                "name": "MVDC",
                "kind": "DC",
                "nominal_v": 5000.0,
                "v_base_v": 4800.0,
                "s_base_va": 1e6,
            },
        ],
        "modules": [
            {"name": "gen", "type": "Gen", "bus": "GEN_AC"},
            {
                "name": "tr",
                "type": "Trafo",
                "in_bus": "GEN_AC",
                "out_bus": "MVAC",
                "params": {"eta": 0.99, "mode": "run"},
            },
            {
                "name": "afe",
                "type": "Afe",
                "in_bus": "MVAC",
                "out_bus": "MVDC",
                "params": {"eta": 0.98},
            },
            {"name": "load", "type": "Load", "bus": "MVDC", "params": {"p_w": 100e3}},
        ],
        "supervisor": {
            "enabled": True,
            "type": "RuleBasedPmsEems",
            "units": {"genset": "gen"},
            "bess": {"soc_target": 0.5},
        },
    }
    res = migrate(v01, TMAP)
    doc = res.document
    assert doc["meta"]["operation_case"] == "gfm_genset"
    buses = {b["name"]: b for b in doc["buses"]}
    assert buses["GEN_AC"]["f_base_hz"] == 60.0 and buses["LVAC"]["f_base_hz"] == 50.0
    u = {x["name"]: x for x in doc["units"]}
    assert u["gen"]["mode"] == "Vf" and u["gen"]["v_ref_pu"] == 1.02
    assert u["tr"]["mode"] == "passive" and u["afe"]["mode"] == "Vdc"
    assert doc["supervisor"] == {
        "type": "RuleBasedPmsEems",
        "units": {"genset": "gen"},
        "bus_roles": {},
        "config": {"bess": {"soc_target": 0.5}},
    }
    text = "\n".join(res.notes)
    assert "bus 'MVAC': v0.1 owner 'gen' balances it through a passive unit" in text
    assert "bus 'MVDC': v0.1 owner 'load' is not balancing in v1" in text
    assert "bus 'LVAC' has no balancing unit after migration" in text
    assert "bus 'LVAC': f_base_hz set to 50 Hz" in text
    assert "nominal_v 5000.0 differs" in text
    assert "residual_tol_w dropped" in text
    # MVAC took 60 Hz as f_base from its owner; LVAC has no units, so the build passes.
    doc["buses"] = [b for b in doc["buses"] if b["name"] != "LVAC"]
    doc.pop("supervisor")
    sc = validate_scenario(doc, registry=REG)
    net = build_network(sc, REG)
    sol = BalanceSolver(net).solve(0.0, 1.0)
    assert sol.converged and sol.max_residual_pu < 1e-6
    assert net.buses["MVAC"].v_pu == pytest.approx(1.02)


def test_several_sources_on_one_bus_get_priorities_and_a_note() -> None:
    v01 = copy.deepcopy(BESS_SPLIT_V01)
    v01["modules"].append({"name": "gen2", "type": "Source", "bus": "MVDC"})
    res = migrate(v01, TMAP)
    u = {x["name"]: x for x in res.document["units"]}
    assert (u["gen"]["balance_priority"], u["gen2"]["balance_priority"]) == (1, 2)
    assert any("shared by capacity" in n for n in res.notes)


def test_disabled_supervisor_is_omitted() -> None:
    v01 = dict(BESS_SPLIT_V01, supervisor={"enabled": False, "type": "X"})
    res = migrate(v01, TMAP)
    assert "supervisor" not in res.document
    assert any("disabled" in n for n in res.notes)


@pytest.mark.parametrize(
    ("change", "fragment"),
    [
        (
            lambda d: d["modules"].append({"name": "x", "type": "Warp", "bus": "LVDC"}),
            "v0.1 type 'Warp' is not mapped",
        ),
        (lambda d: d.update(extra=1), "unknown v0.1 top-level keys"),
        (lambda d: d["runtime"].update(turbo=1), "unknown runtime keys"),
        (lambda d: d["modules"][1].pop("out_bus"), "missing 'out_bus'"),
        (lambda d: d["modules"][0].update(in_bus="MVDC"), "'in_bus' is not a port of Load"),
        (lambda d: d["buses"][0].update(colour="red"), "unknown keys ['colour']"),
        (lambda d: d.update(schema_version=1), "already has schema_version"),
    ],
)
def test_migration_errors(change, fragment: str) -> None:
    v01 = copy.deepcopy(BESS_SPLIT_V01)
    change(v01)
    with pytest.raises(MigrationError, match=fragment.replace("[", r"\[").replace("]", r"\]")):
        migrate(v01, TMAP)


def test_input_document_is_not_mutated() -> None:
    before = copy.deepcopy(BESS_SPLIT_V01)
    migrate(BESS_SPLIT_V01, TMAP)
    assert BESS_SPLIT_V01 == before


def _tool():
    path = Path(__file__).resolve().parents[2] / "tools" / "migrate_v01.py"
    spec = importlib.util.spec_from_file_location("migrate_v01_tool", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_cli_writes_output_and_notes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setitem(V01_TYPE_MAP, "Load", TMAP["Load"])
    monkeypatch.setitem(V01_TYPE_MAP, "Source", TMAP["Source"])
    src = tmp_path / "v01.yaml"
    src.write_text(
        yaml.safe_dump(
            {
                "runtime": {"dt": 1.0, "steps": 3},
                "buses": [{"name": "B", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1e6}],
                "modules": [
                    {"name": "s", "type": "Source", "bus": "B"},
                    {"name": "l", "type": "Load", "bus": "B", "params": {"p_w": 1e3}},
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "v1.yaml"
    assert _tool().main([str(src), "-o", str(out)]) == 0
    doc = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert doc["schema_version"] == 1 and doc["units"][0]["mode"] == "Vdc"
    assert out.read_bytes().count(b"\r\n") == 0


def test_cli_reports_unmapped_types(tmp_path: Path, capsys) -> None:
    src = tmp_path / "v01.yaml"
    src.write_text(
        yaml.safe_dump({"modules": [{"name": "x", "type": "Gizmo", "bus": "B"}]}), encoding="utf-8"
    )
    assert _tool().main([str(src)]) == 2
    assert "v0.1 type 'Gizmo' is not mapped" in capsys.readouterr().err
    sys.modules.pop("migrate_v01_tool", None)


# -- WP1 step 5 rules (real v0.1 type table) -------------------------------------------------

DC = {"kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6}


def _chain(**battery_params: Any) -> dict[str, Any]:
    return {
        "runtime": {"dt": 1.0, "steps": 2},
        "buses": [{"name": "LV", **DC}, {"name": "ESS", **DC}],
        "modules": [
            {"name": "src", "type": "DispatchablePowerSource", "bus": "LV"},
            {
                "name": "conv",
                "type": "BidirDCLinkConverter",
                "in_bus": "ESS",
                "out_bus": "LV",
                "params": {"eta": 0.97},
            },
            {
                "name": "bat",
                "type": "BatteryPack",
                "bus": "ESS",
                "params": {"soc_init": 0.4, **battery_params},
            },
        ],
    }


def test_charging_plan_becomes_soc_charge_plan_supervisor() -> None:
    res = migrate(_chain(charge_enable=True, soc_ref=0.8, charge_via="conv", k_charge=2.0))
    sup = res.document["supervisor"]
    assert sup == {
        "type": "SocChargePlan",
        "units": {"battery": "bat", "bess_converter": "conv"},
        "config": {"soc_ref": 0.8, "k_charge": 2.0, "p_charge_max_pu": 0.0},
    }
    bat = next(u for u in res.document["units"] if u["name"] == "bat")
    assert bat["params"] == {"soc_init": 0.4}
    # Inactive plan: dropped with a note, no supervisor.
    res = migrate(_chain(charge_enable=False, soc_ref=0.8))
    assert "supervisor" not in res.document
    assert any("inactive v0.1 charging plan" in n for n in res.notes)
    with pytest.raises(MigrationError, match="charge_via"):
        migrate(_chain(charge_enable=True, soc_ref=0.8, charge_via="nope"))
    both = _chain(charge_enable=True, soc_ref=0.8, charge_via="conv")
    both["supervisor"] = {"enabled": True, "type": "RuleBasedPmsEems"}
    with pytest.raises(MigrationError, match="together with a supervisor"):
        migrate(both)


def test_supervisor_type_roles_and_enabled_default() -> None:
    v01 = {
        "runtime": {"dt": 1.0, "steps": 2},
        "buses": [
            {"name": "MV", "kind": "DC", "v_base_v": 5000.0, "s_base_va": 1.0e6},
            {"name": "LVX", **DC},
            {"name": "ACX", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1.0e6},
        ],
        "modules": [
            {"name": "src", "type": "DispatchablePowerSource", "bus": "MV"},
            {"name": "d", "type": "DABMvdcLvdcConverter", "in_bus": "MV", "out_bus": "LVX"},
            {"name": "inv", "type": "LvdcLvacInverter", "in_bus": "LVX", "out_bus": "ACX"},
            {"name": "l", "type": "ConstantPowerLoad", "bus": "ACX", "params": {"p_w": 1e3}},
        ],
        "supervisor": {
            "enabled": True,
            "type": "RuleBasedPmsEems",
            "mode": "average_fuel_strategic_loading",
            "units": {"dab": "d"},
            "bess": {"soc_target": 0.5},
        },
    }
    res = migrate(v01)
    sup = res.document["supervisor"]
    assert sup["type"] == "AverageFuelStrategicLoadingPms"  # v0.1 selected by mode
    assert sup["bus_roles"] == {"lvdc": "LVX", "lvac": "ACX"}
    assert sup["config"] == {"mode": "average_fuel_strategic_loading", "bess": {"soc_target": 0.5}}
    assert any("unit role 'battery' not set" in n for n in res.notes)
    validate_scenario(res.document)
    del v01["supervisor"]["enabled"]  # v0.1 default: disabled
    assert "supervisor" not in migrate(v01).document


def test_controls_key_dropped_and_fc_converter_modes(tmp_path: Path) -> None:
    def fc(mode: str) -> dict[str, Any]:
        return {
            "runtime": {"dt": 1.0, "steps": 2},
            "controls": {"setpoints_pu": {"c": 0.5}},
            "buses": [{"name": "FC", **DC}, {"name": "LV", **DC}],
            "modules": [
                {
                    "name": "c",
                    "type": "FcLvdcConv",
                    "in_bus": "FC",
                    "out_bus": "LV",
                    "params": {"mode": mode, "v_set_pu": 1.02, "i_set_a": 5.0},
                }
            ],
        }

    res = migrate(fc("CP"))
    assert "controls" not in res.document
    assert any("'controls' dropped" in n for n in res.notes)
    c = res.document["units"][0]
    assert c["mode"] == "Vdc" and c["v_ref_pu"] == 1.02  # v0.1 CP carried the LV demand
    assert migrate(fc("CV")).document["units"][0]["mode"] == "Vdc"
    cc = migrate(fc("CC")).document["units"][0]
    assert cc["mode"] == "I" and "v_set_pu" not in cc["params"] and "v_ref_pu" not in cc


def test_fuel_cell_csv_references_drop_type() -> None:
    from mcpowersimpy.config.migrate_v01 import _t_fuel_cell

    params = {"electrical_performance": {"type": "csv", "file": "a.csv"}, "p_max_w": 1.0}
    out, fields = _t_fuel_cell(params, {}, [])
    assert out["electrical_performance"] == {"file": "a.csv"} and fields == {}


def test_cli_carries_trailing_parameter_comments(tmp_path: Path) -> None:
    src = tmp_path / "v01.yaml"
    src.write_text(
        "runtime: {dt: 1.0, steps: 2}\n"
        "buses:\n"
        "  - {name: A, kind: AC, v_base_v: 690.0, s_base_va: 1.0e6}  # not carried\n"
        "  - {name: B, kind: AC, v_base_v: 400.0, s_base_va: 1.0e6}\n"
        "modules:\n"
        "  - name: g\n"
        "    type: ACGeneratorSet\n"
        "    bus: A\n"
        "    params:\n"
        "      # block comment, not carried\n"
        "      r_stator_pu: 0.01   # stator resistance from a datasheet\n"
        "  - name: t\n"
        "    type: AcTransformer\n"
        "    in_bus: A\n"
        "    out_bus: B\n"
        "    params:\n"
        "      core_loss_w: 100.0  # EU 548/2014 example\n",
        encoding="utf-8",
    )
    out = tmp_path / "v1.yaml"
    assert _tool().main([str(src), "-o", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# Schema v1 scenario, migrated from v0.1")
    assert "rs_pu: 0.01  # stator resistance from a datasheet" in text  # renamed parameter
    assert "core_loss_w: 100.0  # EU 548/2014 example" in text
    assert "not carried" not in text
    assert yaml.safe_load(text)["units"][0]["params"]["rs_pu"] == 0.01
    sys.modules.pop("migrate_v01_tool", None)

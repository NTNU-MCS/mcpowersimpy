"""Scenario overlays: extends, deep merge by name, removal of units, buses and ties."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from ideal_units import ideal_registry

from mcpowersimpy.config.build import build_network
from mcpowersimpy.config.overlay import (
    OverlayError,
    load_document,
    load_scenario_v1,
    merge_documents,
)
from mcpowersimpy.core.solver import BalanceSolver

REG = ideal_registry()

BASE: dict[str, Any] = {
    "schema_version": 1,
    "meta": {"name": "base", "description": "two buses with a tie"},
    "runtime": {"dt_s": 1.0, "steps": 10},
    "buses": [
        {"name": "B1", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
        {"name": "B2", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
    ],
    "ties": [{"name": "T", "bus_a": "B1", "bus_b": "B2", "closed": False}],
    "units": [
        {
            "name": "s1",
            "type": "IdealSource",
            "bus": "B1",
            "mode": "Vdc",
            "params": {"p_max_w": 200e3},
        },
        {"name": "s2", "type": "IdealSource", "bus": "B2", "mode": "Vdc"},
        {"name": "l1", "type": "IdealLoad", "bus": "B1", "params": {"p_w": 50e3}},
        {"name": "l2", "type": "IdealLoad", "bus": "B2", "params": {"p_w": 30e3}},
    ],
    "timeline": [{"at_s": 1.0, "action": "tie", "tie": "T", "closed": True}],
}


def write(path: Path, doc: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    return path


def names(doc: dict[str, Any], key: str) -> list[str]:
    return [it["name"] for it in doc.get(key, [])]


def test_deep_merge_of_params_and_mappings(tmp_path: Path) -> None:
    write(tmp_path / "base.yaml", BASE)
    over = write(
        tmp_path / "over.yaml",
        {
            "extends": "base.yaml",
            "meta": {"name": "over"},
            "runtime": {"steps": 20},
            "units": [{"name": "l1", "params": {"p_w": 70e3}}],
        },
    )
    doc = load_document(over)
    assert doc["meta"] == {"name": "over", "description": "two buses with a tie"}
    assert doc["runtime"] == {"dt_s": 1.0, "steps": 20}
    l1 = doc["units"][names(doc, "units").index("l1")]
    assert l1 == {"name": "l1", "type": "IdealLoad", "bus": "B1", "params": {"p_w": 70e3}}
    assert "extends" not in doc


def test_add_and_remove_units_buses_and_ties(tmp_path: Path) -> None:
    write(tmp_path / "base.yaml", BASE)
    over = write(
        tmp_path / "single_bus.yaml",
        {
            "extends": "base.yaml",
            "buses": [{"name": "B2", "remove": True}],
            "ties": [{"name": "T", "remove": True}],
            "units": [
                {"name": "s2", "remove": True},
                {"name": "l2", "remove": True},
                {"name": "l3", "type": "IdealLoad", "bus": "B1", "params": {"p_w": 10e3}},
            ],
            "timeline": [],
        },
    )
    doc = load_document(over)
    assert names(doc, "buses") == ["B1"]
    assert doc["ties"] == []
    assert names(doc, "units") == ["s1", "l1", "l3"]
    assert doc["timeline"] == []
    sc = load_scenario_v1(over, REG)
    sol = BalanceSolver(build_network(sc, REG)).solve(0.0, 1.0)
    assert sol.flows["s1"]["dc"].p_w == pytest.approx(-60e3)


def test_type_change_replaces_the_item(tmp_path: Path) -> None:
    write(tmp_path / "base.yaml", BASE)
    over = write(
        tmp_path / "over.yaml",
        {
            "extends": "base.yaml",
            "units": [
                {
                    "name": "l1",
                    "type": "IdealSource",
                    "bus": "B1",
                    "mode": "P",
                    "params": {"p_w": 5e3},
                }
            ],
        },
    )
    l1 = next(u for u in load_document(over)["units"] if u["name"] == "l1")
    assert l1 == {
        "name": "l1",
        "type": "IdealSource",
        "bus": "B1",
        "mode": "P",
        "params": {"p_w": 5e3},
    }


def test_three_level_chain_with_relative_paths(tmp_path: Path) -> None:
    (tmp_path / "base").mkdir()
    (tmp_path / "cases").mkdir()
    write(tmp_path / "base" / "base.yaml", BASE)
    write(
        tmp_path / "cases" / "mid.yaml",
        {
            "extends": "../base/base.yaml",
            "units": [{"name": "l2", "remove": True}],
        },
    )
    top = write(
        tmp_path / "cases" / "top.yaml",
        {
            "extends": "mid.yaml",
            "units": [{"name": "l2", "type": "IdealLoad", "bus": "B2", "params": {"p_w": 1e3}}],
        },
    )
    doc = load_document(top)
    assert names(doc, "units") == ["s1", "s2", "l1", "l2"]
    assert doc["units"][3]["params"] == {"p_w": 1e3}


@pytest.mark.parametrize(
    ("overlay", "fragment"),
    [
        ({"units": [{"name": "ghost", "remove": True}]}, "removes unknown unit 'ghost'"),
        ({"buses": [{"name": "B9", "remove": True}]}, "removes unknown bus 'B9'"),
        ({"units": [{"name": "l1", "remove": True, "params": {}}]}, "takes no other keys"),
        ({"units": [{"name": "l1", "remove": False}]}, "remove must be true"),
        (
            {"units": [{"name": "l1", "remove": True}, {"name": "l1", "remove": True}]},
            "removes unknown unit 'l1'",
        ),
        (
            {"units": [{"name": "l1", "remove": True}, {"name": "l1", "type": "IdealLoad"}]},
            "removed and redefined",
        ),
        ({"units": [{"type": "IdealLoad"}]}, "without name"),
        ({"units": {"name": "l1"}}, "must be a list"),
    ],
)
def test_overlay_errors(overlay: dict[str, Any], fragment: str) -> None:
    with pytest.raises(OverlayError, match=fragment):
        merge_documents(BASE, overlay)


def test_remove_in_a_file_without_base_is_rejected(tmp_path: Path) -> None:
    doc = dict(BASE, units=[{"name": "l1", "remove": True}])
    with pytest.raises(OverlayError, match="only valid in a file that extends"):
        load_document(write(tmp_path / "x.yaml", doc))


def test_extends_cycle_is_rejected(tmp_path: Path) -> None:
    write(tmp_path / "a.yaml", {"extends": "b.yaml"})
    write(tmp_path / "b.yaml", {"extends": "a.yaml"})
    with pytest.raises(OverlayError, match="extends cycle"):
        load_document(tmp_path / "a.yaml")


def test_extends_must_be_a_single_path(tmp_path: Path) -> None:
    with pytest.raises(OverlayError, match="single path"):
        load_document(write(tmp_path / "x.yaml", {"extends": ["a.yaml", "b.yaml"]}))


def test_base_document_is_not_mutated() -> None:
    import copy

    before = copy.deepcopy(BASE)
    merge_documents(
        BASE, {"units": [{"name": "l1", "params": {"p_w": 1.0}}, {"name": "s2", "remove": True}]}
    )
    assert BASE == before


def test_mapping_with_another_type_replaces_the_base_mapping() -> None:
    """WP8: a mapping that changes its ``type`` replaces the base mapping (as a named item that
    changes ``type``); with the same type the mappings merge key by key."""
    base = {
        "supervisor": {"type": "A", "units": {"r": "u"}, "config": {"x": 1, "y": {"z": 2}}},
        "units": [{"name": "c", "type": "T", "params": {"eff": {"type": "k1", "eta": 0.9}}}],
    }
    other = merge_documents(base, {"supervisor": {"type": "B", "config": {"w": 3}}})
    assert other["supervisor"] == {"type": "B", "config": {"w": 3}}
    same = merge_documents(base, {"supervisor": {"type": "A", "config": {"y": {"q": 4}}}})
    assert same["supervisor"] == {
        "type": "A",
        "units": {"r": "u"},
        "config": {"x": 1, "y": {"z": 2, "q": 4}},
    }
    eff = merge_documents(
        base, {"units": [{"name": "c", "params": {"eff": {"type": "k2", "file": "f.csv"}}}]}
    )
    assert eff["units"][0]["params"]["eff"] == {"type": "k2", "file": "f.csv"}

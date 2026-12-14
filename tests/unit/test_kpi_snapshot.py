"""``tools/kpi_snapshot.py``: flattening and comparison of KPI snapshots (no scenario runs)."""

from __future__ import annotations

import importlib.util
import math
import sys

from helpers import REPO_ROOT

_spec = importlib.util.spec_from_file_location("kpi_snapshot", REPO_ROOT / "tools/kpi_snapshot.py")
kpi_snapshot = importlib.util.module_from_spec(_spec)
sys.modules["kpi_snapshot"] = kpi_snapshot  # dataclasses resolve their module by name
_spec.loader.exec_module(kpi_snapshot)


def test_flatten() -> None:
    nested = {"a": 1.0, "b": {"c": [1, {"d": "x"}], "e": {}}, "f": []}
    assert kpi_snapshot.flatten(nested) == {
        "a": 1.0,
        "b.c[0]": 1,
        "b.c[1].d": "x",
        "b.e": {},
        "f": [],
    }


def _snap(kpis: dict, sha: str = "s1", error: str | None = None) -> dict:
    entry = {"sha256": sha, "kpis": kpis}
    if error:
        entry = {"sha256": sha, "error": error}
    return {"scenarios": {"x.yaml": entry}}


def test_compare_reports_changes_new_removed_and_errors() -> None:
    old = _snap({"a": 1.0, "b": 2.0, "c": "RUN", "gone": 1.0, "n": math.nan})
    new = _snap({"a": 1.0, "b": 2.0 * (1 + 1e-9), "c": "FAULT", "new": 3.0, "n": math.nan})
    res = kpi_snapshot.compare_snapshots(old, new, rel=1e-12)
    assert [(k, a, b) for _, k, a, b in res.changed] == [
        ("b", 2.0, 2.0 * (1 + 1e-9)),
        ("c", "RUN", "FAULT"),
    ]
    assert res.removed_keys == [("x.yaml", "gone")]
    assert res.new_keys == [("x.yaml", "new", 3.0)]
    assert not res.clean


def test_compare_tolerances_and_clean() -> None:
    old = _snap({"a": 1.0, "z": 0.0, "i": 3})
    new = _snap({"a": 1.0 + 1e-13, "z": 1e-20, "i": 3.0, "extra": 1.0})
    assert kpi_snapshot.compare_snapshots(old, new, rel=1e-12).changed == [
        ("x.yaml", "z", 0.0, 1e-20)
    ]
    res = kpi_snapshot.compare_snapshots(old, new, rel=1e-12, abs_tol=1e-15)
    assert res.changed == [] and res.clean  # a new key alone is not a change


def test_compare_scenario_sets_and_errors() -> None:
    old = {"scenarios": {"a.yaml": {"kpis": {}}, "b.yaml": {"kpis": {}}}}
    new = {"scenarios": {"b.yaml": {"error": "ValueError: x"}, "c.yaml": {"kpis": {}}}}
    res = kpi_snapshot.compare_snapshots(old, new)
    assert res.removed_scenarios == ["a.yaml"] and res.new_scenarios == ["c.yaml"]
    assert res.errors == [("b.yaml", "ValueError: x")]
    assert not res.clean


def test_edited_scenario_flagged_only_with_both_hashes() -> None:
    assert kpi_snapshot.compare_snapshots(_snap({}, "s1"), _snap({}, "s2")).sha_changed == [
        "x.yaml"
    ]
    old = {"scenarios": {"x.yaml": {"kpis": {}}}}  # older snapshot without hashes
    assert kpi_snapshot.compare_snapshots(old, _snap({}, "s2")).sha_changed == []


def test_by_content_pairs_moved_scenarios() -> None:
    old = {
        "scenarios": {
            "old/a.yaml": {"sha256": "h1", "kpis": {"k": 1.0}},
            "old/b.yaml": {"sha256": "h2", "kpis": {"k": 2.0}},
            "old/gone.yaml": {"sha256": "h3", "kpis": {}},
        }
    }
    new = {
        "scenarios": {
            "new/a.yaml": {"sha256": "h1", "kpis": {"k": 1.0}},
            "new/b.yaml": {"sha256": "h2", "kpis": {"k": 2.5, "extra": 1.0}},
            "new/added.yaml": {"sha256": "h4", "kpis": {}},
        }
    }
    plain = kpi_snapshot.compare_snapshots(old, new)
    assert len(plain.removed_scenarios) == 3 and plain.moved == [] and not plain.clean
    res = kpi_snapshot.compare_snapshots(old, new, by_content=True)
    assert res.moved == [("old/a.yaml", "new/a.yaml"), ("old/b.yaml", "new/b.yaml")]
    assert res.removed_scenarios == ["old/gone.yaml"]
    assert res.new_scenarios == ["new/added.yaml"]
    assert res.changed == [("new/b.yaml", "k", 2.0, 2.5)]
    assert res.new_keys == [("new/b.yaml", "extra", 1.0)]
    assert res.sha_changed == []


def test_by_content_identical_move_is_clean() -> None:
    old = {"scenarios": {"a/x.yaml": {"sha256": "h", "kpis": {"k": 1.0}}}}
    new = {"scenarios": {"b/x.yaml": {"sha256": "h", "kpis": {"k": 1.0}}}}
    res = kpi_snapshot.compare_snapshots(old, new, by_content=True)
    assert res.clean and res.moved == [("a/x.yaml", "b/x.yaml")]


def test_default_scenarios_follow_discovery() -> None:
    files = kpi_snapshot.default_scenarios()
    assert files and all(not f.endswith(".mission.yaml") for f in files)
    assert all(
        f.startswith(
            (
                "src/mcpowersimpy/share/templates/",
                "src/mcpowersimpy/share/examples/",
                "tests/fixtures/scenarios/",
            )
        )
        for f in files
    )

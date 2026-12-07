"""Scenario layout and discovery (templates, examples, fixtures; mission specs are not run)."""

from __future__ import annotations

import yaml
from scenario_discovery import (
    EXAMPLES,
    FIXTURES,
    MISSION_SUFFIX,
    REPO_ROOT,
    SCENARIO_ROOTS,
    TEMPLATES,
    all_scenarios,
    discover_scenarios,
)


def _yaml_files(root):
    return sorted(root.rglob("*.yaml")) if root.is_dir() else []


def test_every_yaml_below_the_roots_is_a_scenario_or_a_mission_spec() -> None:
    found = set(all_scenarios())
    for root in SCENARIO_ROOTS:
        for path in _yaml_files(root):
            assert (path in found) != path.name.endswith(MISSION_SUFFIX), path


def test_mission_specs_are_not_scenarios() -> None:
    specs = [
        p for r in (TEMPLATES, EXAMPLES) for p in _yaml_files(r) if p.name.endswith(MISSION_SUFFIX)
    ]
    assert specs, "the mission-generator specs live beside their examples and templates"
    for path in specs:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert "units" not in doc and "schema_version" not in doc, path


def test_scenarios_are_schema_v1_named_by_their_stem_and_unique() -> None:
    stems: dict[str, str] = {}
    for path in all_scenarios():
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        if "extends" not in doc:
            assert doc.get("schema_version") == 1, path
        assert doc["meta"]["name"] == path.stem, path
        assert path.stem not in stems, f"{path} and {stems[path.stem]} share a name"
        stems[path.stem] = str(path)


def test_no_scenario_outside_the_roots() -> None:
    allowed = (TEMPLATES, EXAMPLES, REPO_ROOT / "scenarios" / "STEESMAT")
    for path in (REPO_ROOT / "scenarios").rglob("*.yaml"):
        assert any(path.is_relative_to(a) for a in allowed), path


def test_fixture_tiers_are_flat() -> None:
    for tier in ("units", "subsystems", "systems"):
        flat = discover_scenarios(FIXTURES / tier, recursive=False)
        assert flat == discover_scenarios(FIXTURES / tier), tier
        assert flat, tier

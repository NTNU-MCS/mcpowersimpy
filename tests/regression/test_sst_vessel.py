"""Regression: generic SST vessel (DeWaTra type) cases C1 to C3 against fixed KPIs.

The reference KPIs were captured with the v0.1 engine from the v0.1 scenario files (kept under
``scenarios/legacy_v01``, SHA-256 checked). The v1 scenario files are their migration; the v1
engine must reproduce the KPIs within 0.1 % (WP1 decision D1).
"""

from __future__ import annotations

import json

import pytest
import yaml
from _kpis import (
    CASE_SETS,
    REFERENCE_DIR,
    REPO_ROOT,
    compute_kpis,
    kpi_mismatches,
    legacy_path,
    migrated_document,
    scenario_sha256,
)
from helpers import run_clean_problems, run_in_memory

REF_FILE, CASES = CASE_SETS["sst_vessel"]
REFERENCE = json.loads((REFERENCE_DIR / REF_FILE).read_text(encoding="utf-8"))


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_sst_vessel_scenario_is_the_migrated_reference(case_id: str) -> None:
    path = REPO_ROOT / CASES[case_id]
    legacy = REPO_ROOT / legacy_path(CASES[case_id])
    expected_sha = REFERENCE["metadata"]["scenarios"][case_id]["sha256"]
    assert scenario_sha256(legacy) == expected_sha, (
        f"{legacy.name} changed since the reference was captured; re-run "
        "tests/regression/capture_reference.py sst_vessel and record the change in CHANGELOG.md"
    )
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == migrated_document(legacy)


@pytest.mark.slow
@pytest.mark.parametrize("case_id", sorted(CASES))
def test_sst_vessel_kpis(case_id: str) -> None:
    scenario, outputs = run_in_memory(REPO_ROOT / CASES[case_id])
    assert outputs.summary["engine"] == "v1"
    assert run_clean_problems(outputs) == []
    assert kpi_mismatches(compute_kpis(scenario, outputs), REFERENCE["cases"][case_id]) == []

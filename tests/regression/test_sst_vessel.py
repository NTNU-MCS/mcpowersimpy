"""Regression: generic SST vessel (DeWaTra type) cases C1 to C3 against fixed KPIs."""

from __future__ import annotations

import json

import pytest
from _kpis import CASE_SETS, REFERENCE_DIR, REPO_ROOT, compute_kpis, kpi_mismatches, scenario_sha256
from helpers import run_clean_problems, run_in_memory

REF_FILE, CASES = CASE_SETS["sst_vessel"]
REFERENCE = json.loads((REFERENCE_DIR / REF_FILE).read_text(encoding="utf-8"))


@pytest.mark.slow
@pytest.mark.parametrize("case_id", sorted(CASES))
def test_sst_vessel_kpis(case_id: str) -> None:
    path = REPO_ROOT / CASES[case_id]
    expected_sha = REFERENCE["metadata"]["scenarios"][case_id]["sha256"]
    assert scenario_sha256(path) == expected_sha, (
        f"{path.name} changed since the reference was captured; re-run "
        "tests/regression/capture_reference.py sst_vessel and record the change in CHANGELOG.md"
    )

    scenario, outputs = run_in_memory(path)
    assert run_clean_problems(outputs) == []
    assert kpi_mismatches(compute_kpis(scenario, outputs), REFERENCE["cases"][case_id]) == []

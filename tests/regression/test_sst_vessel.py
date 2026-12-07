"""Regression: behaviour snapshot of the generic SST vessel (DeWaTra type) cases C1 to C3.

The reference KPIs were captured from the curated v1 examples (WP7, v1 models with public data);
the v0.1 snapshot they replace is recorded in docs/verification/wp7_v0_1_to_v1.md. The
snapshot is re-captured (``capture_reference.py``) with a CHANGELOG entry whenever a deliberate
physics change shifts its KPIs. The SHA-256 of each v1 file is recorded in the reference
metadata, so a scenario change also requires a deliberate re-capture.
"""

from __future__ import annotations

import json

import pytest
from _kpis import (
    CASE_SETS,
    REFERENCE_DIR,
    REPO_ROOT,
    compute_kpis,
    kpi_mismatches,
    scenario_sha256,
)
from helpers import run_clean_problems, run_in_memory

REF_FILE, CASES = CASE_SETS["sst_vessel"]
REFERENCE = json.loads((REFERENCE_DIR / REF_FILE).read_text(encoding="utf-8"))


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_sst_vessel_scenario_is_the_reference_scenario(case_id: str) -> None:
    path = REPO_ROOT / CASES[case_id]
    expected_sha = REFERENCE["metadata"]["scenarios"][case_id]["sha256"]
    assert scenario_sha256(path) == expected_sha, (
        f"{path.name} changed since the reference was captured; re-run "
        "tests/regression/capture_reference.py sst_vessel and record the change in CHANGELOG.md"
    )


@pytest.mark.slow
@pytest.mark.parametrize("case_id", sorted(CASES))
def test_sst_vessel_kpis(case_id: str) -> None:
    scenario, outputs = run_in_memory(REPO_ROOT / CASES[case_id])
    assert run_clean_problems(outputs) == []
    assert kpi_mismatches(compute_kpis(scenario, outputs), REFERENCE["cases"][case_id]) == []

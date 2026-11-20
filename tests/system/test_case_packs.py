"""Project case-pack scenarios (git-ignored folder) run clean; skipped when absent.

Only the scenarios directly in the case-pack folder are collected; subfolders (for example
reference missions) are covered by the regression tests. Known defects of case-pack
scenarios are listed in the pack itself (``known_issues.yaml``: stem -> reason), so no case
names appear in tracked code.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from helpers import CASE_PACK_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

pytestmark = [
    pytest.mark.case_pack,
    pytest.mark.skipif(not CASE_PACK_SCENARIOS.is_dir(), reason="case-pack folder absent"),
]


def _case_pack_params() -> list:
    if not CASE_PACK_SCENARIOS.is_dir():
        return []
    issues_file = CASE_PACK_SCENARIOS / "known_issues.yaml"
    known = {}
    if issues_file.is_file():
        known = yaml.safe_load(issues_file.read_text(encoding="utf-8")) or {}
    return scenario_params(CASE_PACK_SCENARIOS, known, exclude=frozenset({"known_issues"}))


PARAMS = _case_pack_params()


@pytest.mark.parametrize("path", PARAMS)
def test_case_pack_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert run_clean_problems(outputs) == []

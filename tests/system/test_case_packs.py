"""Project case-pack scenarios (git-ignored folder) run clean; skipped when absent.

Only the scenarios directly in the case-pack folder are collected; subfolders (for example
reference missions and the v0.1 originals) are covered by the regression tests. The pack's
``known_issues.yaml`` lists, so that no case names appear in tracked code:

- ``<stem>: <reason>``: a known defect; the scenario is a strict xfail;
- ``expected_unserved: {<stem>: {kwh: <value>, reason: <text>}}``: a scenario with a physical
  shortfall; it must run clean except for the unserved energy, which must equal ``kwh``
  within 0.1 %.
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

EXPECTED_REL_TOL = 1.0e-3


def _known() -> dict:
    issues_file = CASE_PACK_SCENARIOS / "known_issues.yaml"
    if not issues_file.is_file():
        return {}
    return yaml.safe_load(issues_file.read_text(encoding="utf-8")) or {}


KNOWN = _known() if CASE_PACK_SCENARIOS.is_dir() else {}
EXPECTED_UNSERVED: dict[str, dict] = dict(KNOWN.get("expected_unserved") or {})
XFAILS = {k: str(v) for k, v in KNOWN.items() if k != "expected_unserved"}


def _case_pack_params() -> list:
    if not CASE_PACK_SCENARIOS.is_dir():
        return []
    return scenario_params(CASE_PACK_SCENARIOS, XFAILS, exclude=frozenset({"known_issues"}))


PARAMS = _case_pack_params()


@pytest.mark.parametrize("path", PARAMS)
def test_case_pack_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    expected = EXPECTED_UNSERVED.get(path.stem)
    if expected is None:
        assert run_clean_problems(outputs) == []
        return
    assert run_clean_problems(outputs, check_unserved=False) == []
    unserved = float(outputs.summary["kpis"]["total_unserved_energy_kwh"])
    assert unserved == pytest.approx(float(expected["kwh"]), rel=EXPECTED_REL_TOL), expected.get(
        "reason", ""
    )

"""Project case-pack scenarios (git-ignored folder) are verified; skipped when absent.

Each scenario directly in the case-pack folder passes ``verification.verify_run`` (the D4.2
Ch. 8 list and terminal energy closure: generic properties only). Subfolders (for example
reference missions, the v0.1 originals and overlay parts) are not collected. The pack's
``known_issues.yaml`` lists, so that no case names or values appear in tracked code:

- ``<stem>: <reason>``: a known defect; the scenario is a strict xfail;
- ``expected_unserved: {<stem>: {kwh: <value>, reason: <text>}}``: a scenario with a physical
  shortfall; it must be verified except for the unserved energy, which must equal ``kwh``
  within 0.1 %;
- ``expected_alarms: {<stem>: {count: <n>, reason: <text>}}``: a scenario with intended PMS
  alarms (for example a trip); the alarm count must equal ``count``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from helpers import CASE_PACK_SCENARIOS, run_in_memory, scenario_params
from verification import CLOSURE_TOL, verify_run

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
EXPECTED_ALARMS: dict[str, dict] = dict(KNOWN.get("expected_alarms") or {})
XFAILS = {k: str(v) for k, v in KNOWN.items() if k not in ("expected_unserved", "expected_alarms")}


def _case_pack_params() -> list:
    if not CASE_PACK_SCENARIOS.is_dir():
        return []
    return scenario_params(CASE_PACK_SCENARIOS, XFAILS, exclude=frozenset({"known_issues"}))


PARAMS = _case_pack_params()


@pytest.mark.parametrize("path", PARAMS)
def test_case_pack_scenario_is_verified(path: Path) -> None:
    scenario, outputs = run_in_memory(path)
    expected = EXPECTED_UNSERVED.get(path.stem)
    alarms = int((EXPECTED_ALARMS.get(path.stem) or {}).get("count", 0))
    problems, report = verify_run(
        scenario, outputs, expected_alarms=alarms, check_unserved=expected is None
    )
    assert problems == []
    assert abs(report["closure_rel"]) <= CLOSURE_TOL
    if expected is not None:
        unserved = float(outputs.summary["kpis"]["total_unserved_energy_kwh"])
        assert unserved == pytest.approx(float(expected["kwh"]), rel=EXPECTED_REL_TOL), (
            expected.get("reason", "")
        )

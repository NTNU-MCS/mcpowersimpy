"""Single-unit scenarios (one unit between ideal source and load) run clean."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

KNOWN_ISSUES: dict[str, str] = {}


@pytest.mark.parametrize("path", scenario_params(GENERIC_SCENARIOS / "units", KNOWN_ISSUES))
def test_unit_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    assert run_clean_problems(outputs) == []

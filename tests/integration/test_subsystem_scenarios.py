"""Subsystem scenarios (two to four units) run clean: bus balance and loss closure."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

# Pre-existing defects (strict xfails; remove an entry when its scenario passes).
KNOWN_ISSUES: dict[str, str] = {}


@pytest.mark.parametrize(
    "path", scenario_params(GENERIC_SCENARIOS / "subsystems", KNOWN_ISSUES)
)
def test_subsystem_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    assert run_clean_problems(outputs) == []

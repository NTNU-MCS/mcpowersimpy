"""Subsystem scenarios (two to four units) run clean: bus balance and loss closure."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

# Pre-existing v0.1 defects, planned to be resolved by the WP1 network balance.
KNOWN_ISSUES = {
    "bess_split": "v0.1: ESS_DC/LVDC residual up to 5.5e-3 pu and 0.006 kWh unserved",
    "genset_transformer_afe_dab": "v0.1: LVDC residual 0.44 pu and 0.244 kWh unserved",
}


@pytest.mark.parametrize(
    "path", scenario_params(GENERIC_SCENARIOS / "subsystems", KNOWN_ISSUES)
)
def test_subsystem_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    assert run_clean_problems(outputs) == []

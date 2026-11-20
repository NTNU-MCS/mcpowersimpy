"""Complete system scenarios run clean (D4.2 verification list: residual, losses, numerics)."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

# Pre-existing v0.1 defects, planned to be resolved in WP1. (hybrid_bess_support omits
# setpoint keys after t = 6 s; this is a logging gap, not a run defect, and is tracked for
# the WP1 logging rework.)
KNOWN_ISSUES: dict[str, str] = {}
# 6 h missions.
SLOW = frozenset({"sst_vessel_bess_avg_fuel_duration"})
# Covered by tests/regression/test_sst_vessel.py (same checks plus fixed KPIs).
EXCLUDE = frozenset(
    {
        "sst_vessel_c1_no_bess",
        "sst_vessel_c2_bess_peak_shaving",
        "sst_vessel_c3_bess_strategic_loading",
    }
)


@pytest.mark.parametrize(
    "path", scenario_params(GENERIC_SCENARIOS / "systems", KNOWN_ISSUES, SLOW, EXCLUDE)
)
def test_system_scenario_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    assert run_clean_problems(outputs) == []

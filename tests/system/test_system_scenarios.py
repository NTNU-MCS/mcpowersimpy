"""Complete system scenarios run clean (D4.2 verification list: residual, losses, numerics)."""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory, scenario_params

# Pre-existing defects (strict xfails).
KNOWN_ISSUES: dict[str, str] = {}
# Intended shortfalls (blackout KPI): unserved energy in kWh, checked against its hand value
# (sst_gfm_timeout: 20 kW hotel load without supply from 61 s to 120 s; test_wp4_scenarios.py).
EXPECTED_UNSERVED_KWH: dict[str, float] = {"sst_gfm_timeout": 20.0e3 * 59.0 / 3.6e6}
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
    expected = EXPECTED_UNSERVED_KWH.get(path.stem)
    assert run_clean_problems(outputs, check_unserved=expected is None) == []
    if expected is not None:
        unserved = outputs.summary["kpis"]["total_unserved_energy_kwh"]
        assert unserved == pytest.approx(expected, rel=1e-9)

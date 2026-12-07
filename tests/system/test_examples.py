"""User-facing scenarios (``scenarios/examples/``, ``scenarios/templates/``) run clean.

Same generic checks as the fixture tiers (D4.2 verification list: residual, losses, numerics).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from helpers import EXAMPLES, TEMPLATES, run_clean_problems, run_in_memory, scenario_params

KNOWN_ISSUES: dict[str, str] = {}
# Covered by tests/regression/test_sst_vessel.py (same checks plus fixed KPIs).
EXCLUDE = frozenset(
    {
        "sst_vessel_c1_no_bess",
        "sst_vessel_c2_bess_peak_shaving",
        "sst_vessel_c3_bess_strategic_loading",
    }
)
PARAMS = scenario_params(EXAMPLES, KNOWN_ISSUES, exclude=EXCLUDE, recursive=True)
PARAMS += scenario_params(TEMPLATES, KNOWN_ISSUES, recursive=True)


@pytest.mark.parametrize("path", PARAMS)
def test_example_runs_clean(path: Path) -> None:
    _, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    assert run_clean_problems(outputs) == []

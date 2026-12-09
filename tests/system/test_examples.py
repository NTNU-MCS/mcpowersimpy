"""User-facing scenarios (``scenarios/examples/``, ``scenarios/templates/``) are verified.

Every example and template passes ``verification.verify_run``: the D4.2 Ch. 8 "verified" list
(residual, losses, numerics, sequences, limits, stage efficiencies) and terminal energy closure
within 1e-8 (target 1e-9; results in ``docs/verification/wp7_examples.md``). The 6 h SST vessel
cases C1 to C3 and the C2 plant with the generic EEMS (WP8) run in the slow tier (their KPIs are also fixed by
``tests/regression/test_sst_vessel.py``).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from helpers import EXAMPLES, TEMPLATES, run_in_memory, scenario_params
from verification import CLOSURE_TOL, verify_run

KNOWN_ISSUES: dict[str, str] = {}
SST_VESSEL = frozenset(
    {
        "sst_vessel_c1_no_bess",
        "sst_vessel_c2_bess_peak_shaving",
        "sst_vessel_c3_bess_strategic_loading",
        "sst_vessel_c2_generic_eems",
    }
)
# The scale-up exemplar is verified in tests/system/test_scale_up.py (windows fast, 3 h slow).
SCALE_UP = frozenset(
    {"scale_up", "scale_up_split", "scale_up_degraded", "scale_up_eems", "scale_up_split_eems"}
)
PARAMS = scenario_params(EXAMPLES, KNOWN_ISSUES, exclude=SST_VESSEL | SCALE_UP, recursive=True)
PARAMS += scenario_params(TEMPLATES, KNOWN_ISSUES, recursive=True)
SLOW_PARAMS = [p for p in sorted((EXAMPLES / "sst_vessel").glob("*.yaml")) if p.stem in SST_VESSEL]


def _verified(path: Path):
    scenario, outputs = run_in_memory(path)
    assert outputs.summary["scenario"] == path.stem
    problems, report = verify_run(scenario, outputs)
    assert problems == []
    assert abs(report["closure_rel"]) <= CLOSURE_TOL
    return outputs, report


@pytest.mark.parametrize("path", PARAMS)
def test_example_is_verified(path: Path) -> None:
    _verified(path)


@pytest.mark.slow
@pytest.mark.parametrize("path", SLOW_PARAMS, ids=lambda p: p.stem)
def test_sst_vessel_example_is_verified(path: Path) -> None:
    outputs, report = _verified(path)
    assert report["e_load_kwh"] == pytest.approx(3895.116215277778, rel=1e-12)  # same demand
    # Headroom at the 1 MVA genset (C1 peak 0.989 pu on the v1 models; zero unserved above).
    peak = float(np.max(-np.asarray(outputs.timeseries.column("unit.genset1.ac.P_W"))))
    assert peak <= 1.0e6


def test_examples_cover_the_sst_vessel_cases() -> None:
    assert {p.stem for p in SLOW_PARAMS} == SST_VESSEL

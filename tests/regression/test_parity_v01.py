"""Parity of the v1 engine with the v0.1 engine (WP1 decision D1; removed in WP1 step 7).

Every generic scenario that runs clean in v0.1 is run twice: the v0.1 file
(``scenarios/legacy_v01/generic``) on the v0.1 engine and its migration
(``scenarios/generic``) on the v1 engine. The regression KPIs (fuel, CO2, genset energy and
peak, load energy, battery energies and SoC) agree within 0.1 % (SoC 1e-3 absolute). The two
v0.1 known-defect subsystems are excluded (they do not balance in v0.1); the SST vessel cases
C1 to C3 are covered against fixed KPIs by ``test_sst_vessel.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _kpis import compute_kpis, kpi_mismatches
from helpers import GENERIC_SCENARIOS, LEGACY_GENERIC_SCENARIOS, run_clean_problems, run_in_memory

V01_KNOWN_DEFECTS = frozenset({"bess_split", "genset_transformer_afe_dab"})
COVERED_ELSEWHERE = frozenset(
    {
        "sst_vessel_c1_no_bess",
        "sst_vessel_c2_bess_peak_shaving",
        "sst_vessel_c3_bess_strategic_loading",
    }
)
SLOW = frozenset({"sst_vessel_bess_avg_fuel_duration"})


def _params() -> list:
    out = []
    for legacy in sorted(LEGACY_GENERIC_SCENARIOS.glob("*/*.yaml")):
        if legacy.stem in V01_KNOWN_DEFECTS | COVERED_ELSEWHERE:
            continue
        rel = legacy.relative_to(LEGACY_GENERIC_SCENARIOS)
        marks = [pytest.mark.slow] if legacy.stem in SLOW else []
        out.append(pytest.param(rel, id=rel.as_posix(), marks=marks))
    return out


@pytest.mark.parametrize("rel", _params())
def test_v1_engine_reproduces_v01(rel: Path) -> None:
    s0, o0 = run_in_memory(LEGACY_GENERIC_SCENARIOS / rel)
    s1, o1 = run_in_memory(GENERIC_SCENARIOS / rel)
    assert o0.summary.get("engine") != "v1" and o1.summary["engine"] == "v1"
    assert run_clean_problems(o0) == []
    assert run_clean_problems(o1) == []
    assert kpi_mismatches(compute_kpis(s1, o1), compute_kpis(s0, o0)) == []

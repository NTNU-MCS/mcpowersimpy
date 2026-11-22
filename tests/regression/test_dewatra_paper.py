"""Regression: DeWaTra 2026 paper cases C1 to C3 (local case pack; skipped when absent).

The v1 scenario files are the migration of the v0.1 paper inputs (kept under
``scenarios/STEESMAT/legacy_v01``). Two references:
1. Full-precision v0.1 KPIs (reference/dewatra_paper_v0_1.json, 0.1 % tolerance).
2. The published values of the paper, Table 3 (rounded to one decimal; checked to rounding).

Reference: S. Sakhrieh and R. Skjetne, "Modular Scenario-Driven Simulator for Hybrid-Electric
Ship Power Systems", DeWaTra 2026.
"""

from __future__ import annotations

import json

import pytest
import yaml
from _kpis import (
    CASE_SETS,
    REFERENCE_DIR,
    REPO_ROOT,
    compute_kpis,
    kpi_mismatches,
    legacy_path,
    migrated_document,
)
from helpers import run_clean_problems, run_in_memory

REF_FILE, CASES = CASE_SETS["dewatra_paper"]
PACK_PRESENT = all(
    (REPO_ROOT / p).is_file() and (REPO_ROOT / legacy_path(p)).is_file() for p in CASES.values()
)

pytestmark = [
    pytest.mark.slow,
    pytest.mark.case_pack,
    pytest.mark.skipif(not PACK_PRESENT, reason="DeWaTra paper case pack absent"),
]

# Paper Table 3 (published). Energies in kWh, mass in kg, power in kW, SoC in %.
PAPER_TABLE_3 = {
    "c1": {"load_energy_kwh": 3895.1, "genset_energy_kwh": 4035.3, "fuel_kg": 769.1,
           "co2_kg": 2465.7, "peak_genset_kw": 978.1},
    "c2": {"load_energy_kwh": 3895.1, "genset_energy_kwh": 4039.5, "fuel_kg": 767.1,
           "co2_kg": 2459.3, "peak_genset_kw": 811.3, "battery_throughput_kwh": 95.3,
           "soc_min_pct": 46.4, "soc_final_pct": 50.0},
    "c3": {"load_energy_kwh": 3895.1, "genset_energy_kwh": 4038.9, "fuel_kg": 766.3,
           "co2_kg": 2456.6, "peak_genset_kw": 811.3, "battery_throughput_kwh": 107.1,
           "soc_min_pct": 45.7, "soc_final_pct": 49.9},
}


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_dewatra_paper_kpis(case_id: str) -> None:
    path = REPO_ROOT / CASES[case_id]
    assert yaml.safe_load(path.read_text(encoding="utf-8")) == migrated_document(
        REPO_ROOT / legacy_path(CASES[case_id])
    )
    scenario, outputs = run_in_memory(path)
    assert run_clean_problems(outputs) == []
    kpis = compute_kpis(scenario, outputs)

    reference = json.loads((REFERENCE_DIR / REF_FILE).read_text(encoding="utf-8"))
    assert kpi_mismatches(kpis, reference["cases"][case_id]) == []

    for key, published in PAPER_TABLE_3[case_id].items():
        value = 100.0 * kpis[key[: -len("_pct")]] if key.endswith("_pct") else kpis[key]
        assert round(value, 1) == pytest.approx(published, abs=1e-9), (key, value, published)

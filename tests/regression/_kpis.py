"""In-memory regression KPIs of v1 runs (no file is written).

The references were captured with the v0.1 engine from the v0.1 scenario files (SHA-256 in the
reference metadata as ``v0_1_sha256``) and are kept as the guard of the v1 engine; the schema v1
scenario files are their migration (``sha256``).

Units are identified by type, category and logged channels, never by name:

- fuel consumers: units logging ``fuel_flow_kg_s`` (and ``co2_flow_kg_s``); their electrical
  output is minus the sum of their port powers;
- loads: units of category consumer, energy from |port power|;
- batteries: units of type ``BatteryPack``; SoC from ``soc``, throughput from the terminal power
  (discharge + charge at the battery terminals, as in the DeWaTra 2026 paper, Table 3).

Fuel follows paper Eq. (5): m_fuel = sum_k max(mdot_k, 0) * dt, matching
``reporting.report_run._integrate_flow_kg``.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
REFERENCE_DIR = Path(__file__).resolve().parent / "reference"

# Regression sets: name -> (reference file, {case id: scenario path relative to repo root}).
CASE_SETS: dict[str, tuple[str, dict[str, str]]] = {
    "sst_vessel": (
        "sst_vessel_v0_1.json",
        {
            "c1": "scenarios/generic/systems/sst_vessel_c1_no_bess.yaml",
            "c2": "scenarios/generic/systems/sst_vessel_c2_bess_peak_shaving.yaml",
            "c3": "scenarios/generic/systems/sst_vessel_c3_bess_strategic_loading.yaml",
        },
    ),
    # Local case pack (git-ignored): exact DeWaTra 2026 paper inputs.
    "dewatra_paper": (
        "dewatra_paper_v0_1.json",
        {
            "c1": "scenarios/STEESMAT/dewatra_paper/c1_sst_no_bess.yaml",
            "c2": "scenarios/STEESMAT/dewatra_paper/c2_sst_bess.yaml",
            "c3": "scenarios/STEESMAT/dewatra_paper/c3_sst_bess_strategic_loading.yaml",
        },
    ),
}

# Relative tolerance (0.1 %) for energy-like KPIs; absolute tolerance for SoC.
REL_TOL = 1.0e-3
SOC_ABS_TOL = 1.0e-3
REL_KPIS = (
    "fuel_kg",
    "co2_kg",
    "genset_energy_kwh",
    "peak_genset_kw",
    "load_energy_kwh",
    "battery_discharge_kwh",
    "battery_charge_kwh",
    "battery_throughput_kwh",
)
SOC_KPIS = ("soc_min", "soc_final")


def scenario_sha256(path: Path) -> str:
    """SHA-256 of the scenario text with line endings normalised to LF."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def compute_kpis(scenario: Any, outputs: Any) -> dict[str, float]:
    """Regression KPIs of a v1 engine run (``EngineOutputs``).

    Energies integrate the recorded rows (dt times the log decimation).
    """
    from mcpowersimpy.core.contract import Category
    from mcpowersimpy.core.registry import default_registry

    reg = default_registry()
    rows = outputs.timeseries
    # Row spacing: dt times the log decimation (energies integrate the recorded rows).
    dt = float(outputs.summary["dt"]) * int(outputs.summary.get("logging", {}).get("decimation", 1))
    first = set(rows.names)
    ports = {u.name: list((u.ports or {}).keys()) for u in scenario.units}
    gen_units = sorted(
        {k.split(".")[1] for k in first if k.startswith("unit.") and k.endswith(".fuel_flow_kg_s")}
    )
    fuel_cols = [f"unit.{u}.fuel_flow_kg_s" for u in gen_units]
    co2_cols = [f"unit.{u}.co2_flow_kg_s" for u in gen_units if f"unit.{u}.co2_flow_kg_s" in first]
    gen_cols = [f"unit.{u}.{p}.P_W" for u in gen_units for p in ports[u]]
    load_cols = [
        f"unit.{u.name}.{p}.P_W"
        for u in scenario.units
        if reg.get(u.type).cls.category is Category.CONSUMER
        for p in ports[u.name]
    ]
    batteries = [u.name for u in scenario.units if u.type == "BatteryPack"]
    if len(batteries) > 1:
        raise NotImplementedError("regression KPIs support at most one battery")
    soc_col = f"unit.{batteries[0]}.soc" if batteries else None
    bat_cols = [f"unit.{batteries[0]}.{p}.P_W" for p in ports[batteries[0]]] if batteries else []

    def col(name: str) -> np.ndarray:
        return np.asarray(rows.column(name), dtype=float)

    def total(cols: list[str]) -> np.ndarray:
        return sum((col(c) for c in cols), np.zeros(len(rows)))

    fuel = float(sum(np.maximum(col(c), 0.0).sum() for c in fuel_cols)) * dt
    co2 = float(sum(np.maximum(col(c), 0.0).sum() for c in co2_cols)) * dt
    p_gen = np.maximum(-total(gen_cols), 0.0)
    e_gen = float(p_gen.sum()) * dt
    peak_gen = float(p_gen.max()) if len(p_gen) else 0.0
    e_load = float(sum(np.abs(col(c)).sum() for c in load_cols)) * dt
    e_dis = e_ch = 0.0
    soc_min = math.inf
    if bat_cols:
        p_b = -total(bat_cols)
        e_dis = float(np.maximum(p_b, 0.0).sum()) * dt
        e_ch = float(np.maximum(-p_b, 0.0).sum()) * dt
        soc_min = float(col(soc_col).min())

    j_per_kwh = 3.6e6
    kpis = {
        "fuel_kg": fuel,
        "co2_kg": co2,
        "genset_energy_kwh": e_gen / j_per_kwh,
        "peak_genset_kw": peak_gen / 1e3,
        "load_energy_kwh": e_load / j_per_kwh,
    }
    if bat_cols:
        kpis.update(
            {
                "battery_discharge_kwh": e_dis / j_per_kwh,
                "battery_charge_kwh": e_ch / j_per_kwh,
                "battery_throughput_kwh": (e_dis + e_ch) / j_per_kwh,
                "soc_min": soc_min,
                "soc_final": float(col(soc_col)[-1]),
            }
        )
    return kpis


def kpi_mismatches(actual: dict[str, float], reference: dict[str, float]) -> list[str]:
    """Compare KPIs against a reference; return human-readable mismatches."""
    problems = []
    if set(actual) != set(reference):
        problems.append(f"KPI set differs: {sorted(set(actual) ^ set(reference))}")
    for key in REL_KPIS:
        if key in actual and key in reference:
            ref, act = reference[key], actual[key]
            if abs(act - ref) > REL_TOL * max(abs(ref), 1e-9):
                problems.append(f"{key}: {act:.6f} vs reference {ref:.6f} (> {REL_TOL:.1%})")
    for key in SOC_KPIS:
        if key in actual and key in reference:
            if abs(actual[key] - reference[key]) > SOC_ABS_TOL:
                problems.append(f"{key}: {actual[key]:.6f} vs reference {reference[key]:.6f}")
    return problems

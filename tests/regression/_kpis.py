"""In-memory regression KPIs (no CSV is written).

``compute_kpis`` dispatches on the engine of the run: v1 runs (schema v1 scenarios) use
``compute_kpis_v1``, v0.1 runs ``compute_kpis_v01`` (removed with the v0.1 engine in WP1 step 7).
The references were captured with the v0.1 engine from the v0.1 scenario files, which are kept
under ``scenarios/legacy_v01`` (``legacy_path``); the v1 files are their migration
(``migrated_document``).

v0.1 runs. Units are identified by type and logged channels, never by name:

- fuel consumers: units logging ``fuel_flow_kg_s`` (and ``co2_flow_kg_s``); their ``p_out_w``
  is the genset electrical output;
- loads: modules of category ``power_consumers``, energy from ``|p_w|``;
- batteries: modules of type ``BatteryPack``; SoC from ``soc``, throughput from ``p_bus_w``
  (discharge + charge at the battery terminals, as in the DeWaTra 2026 paper, Table 3).

Fuel follows paper Eq. (5): m_fuel = sum_k max(mdot_k, 0) * dt, matching
``reporting.report_run._integrate_flow_kg``.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import yaml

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


def legacy_path(rel: str) -> str:
    """Path of the v0.1 file a v1 scenario was migrated from (relative to the repo root)."""
    parts = Path(rel).parts
    if parts[:2] == ("scenarios", "STEESMAT"):
        return str(Path("scenarios", "STEESMAT", "legacy_v01", *parts[2:]).as_posix())
    return str(Path("scenarios", "legacy_v01", *parts[1:]).as_posix())


def migrated_document(path: Path) -> dict[str, Any]:
    """Schema v1 document produced by the migration of the v0.1 file ``path``."""
    from mcpowersimpy.config.migrate_v01 import migrate

    return migrate(yaml.safe_load(Path(path).read_text(encoding="utf-8"))).document


def compute_kpis(scenario: Any, outputs: Any) -> dict[str, float]:
    if outputs.summary.get("engine") == "v1":
        return compute_kpis_v1(scenario, outputs)
    return compute_kpis_v01(scenario, outputs)


def compute_kpis_v01(scenario: Any, outputs: Any) -> dict[str, float]:
    rows = outputs.timeseries
    dt = float(outputs.summary["dt"])
    first = rows[0]
    fuel_cols = [k for k in first if k.startswith("unit.") and k.endswith(".fuel_flow_kg_s")]
    co2_cols = [k for k in first if k.startswith("unit.") and k.endswith(".co2_flow_kg_s")]
    gen_units = sorted({k.split(".")[1] for k in fuel_cols})
    gen_cols = [f"unit.{u}.p_out_w" for u in gen_units if f"unit.{u}.p_out_w" in first]
    load_cols = [
        f"unit.{m.name}.p_w"
        for m in scenario.modules
        if m.category == "power_consumers" and f"unit.{m.name}.p_w" in first
    ]
    batteries = [m.name for m in scenario.modules if m.type == "BatteryPack"]
    if len(batteries) > 1:
        raise NotImplementedError("regression KPIs support at most one battery")
    soc_col = f"unit.{batteries[0]}.soc" if batteries else None
    bat_col = f"unit.{batteries[0]}.p_bus_w" if batteries else None

    fuel = co2 = e_gen = e_load = e_dis = e_ch = 0.0
    peak_gen = 0.0
    soc_min = math.inf
    for r in rows:
        fuel += sum(max(float(r[c]), 0.0) for c in fuel_cols) * dt
        co2 += sum(max(float(r[c]), 0.0) for c in co2_cols) * dt
        p_gen = sum(max(float(r[c]), 0.0) for c in gen_cols)
        e_gen += p_gen * dt
        peak_gen = max(peak_gen, p_gen)
        e_load += sum(abs(float(r[c])) for c in load_cols) * dt
        if bat_col:
            p_b = float(r[bat_col])
            e_dis += max(p_b, 0.0) * dt
            e_ch += max(-p_b, 0.0) * dt
            soc_min = min(soc_min, float(r[soc_col]))

    j_per_kwh = 3.6e6
    kpis = {
        "fuel_kg": fuel,
        "co2_kg": co2,
        "genset_energy_kwh": e_gen / j_per_kwh,
        "peak_genset_kw": peak_gen / 1e3,
        "load_energy_kwh": e_load / j_per_kwh,
    }
    if bat_col:
        kpis.update(
            {
                "battery_discharge_kwh": e_dis / j_per_kwh,
                "battery_charge_kwh": e_ch / j_per_kwh,
                "battery_throughput_kwh": (e_dis + e_ch) / j_per_kwh,
                "soc_min": soc_min,
                "soc_final": float(rows[-1][soc_col]),
            }
        )
    return kpis


def compute_kpis_v1(scenario: Any, outputs: Any) -> dict[str, float]:
    """The KPIs of ``compute_kpis`` from a v1 engine run (schema v1 scenario).

    Fuel consumers log ``fuel_flow_kg_s``; their electrical output is minus the sum of their
    port powers. Loads are units of category consumer (energy from |port power|). The battery
    terminal power is minus its port power (discharge positive).
    """
    from mcpowersimpy.core.contract import Category
    from mcpowersimpy.core.registry import default_registry

    reg = default_registry()
    rows = outputs.timeseries
    dt = float(outputs.summary["dt"])
    first = rows[0]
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

    fuel = co2 = e_gen = e_load = e_dis = e_ch = 0.0
    peak_gen = 0.0
    soc_min = math.inf
    for r in rows:
        fuel += sum(max(float(r[c]), 0.0) for c in fuel_cols) * dt
        co2 += sum(max(float(r[c]), 0.0) for c in co2_cols) * dt
        p_gen = max(-sum(float(r[c]) for c in gen_cols), 0.0)
        e_gen += p_gen * dt
        peak_gen = max(peak_gen, p_gen)
        e_load += sum(abs(float(r[c])) for c in load_cols) * dt
        if bat_cols:
            p_b = -sum(float(r[c]) for c in bat_cols)
            e_dis += max(p_b, 0.0) * dt
            e_ch += max(-p_b, 0.0) * dt
            soc_min = min(soc_min, float(r[soc_col]))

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
                "soc_final": float(rows[-1][soc_col]),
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

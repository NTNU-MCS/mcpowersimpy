"""Helpers shared by the test tiers (imported as ``helpers``; tests/ is on sys.path)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from mcpowersimpy.cli import is_schema_v1
from mcpowersimpy.config.loader import load_scenario
from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.runtime import run_scenario

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERIC_SCENARIOS = REPO_ROOT / "scenarios" / "generic"
CASE_PACK_SCENARIOS = REPO_ROOT / "scenarios" / "STEESMAT"
# v0.1 originals of the migrated scenarios (v0.1 engine and parity tests; removed in step 7).
LEGACY_GENERIC_SCENARIOS = REPO_ROOT / "scenarios" / "legacy_v01" / "generic"
LEGACY_CASE_PACK_SCENARIOS = CASE_PACK_SCENARIOS / "legacy_v01"

# D4.2 verification list: bus residual <= 1e-3 pu.
RESIDUAL_TOL_PU = 1.0e-3
# Unit losses must be non-negative; allow round-off only.
LOSS_TOL_W = -1.0e-6
UNSERVED_TOL_KWH = 1.0e-9


def run_in_memory(path: Path) -> tuple[Any, Any]:
    """Load and run a scenario without writing any output files.

    Schema v1 files run on the v1 engine, v0.1 files on the v0.1 engine (until WP1 step 7).
    """
    path = Path(path)
    if is_schema_v1(path):
        scenario = load_scenario_v1(path)
        return scenario, run_scenario_v1(scenario)
    scenario = load_scenario(path)
    return scenario, run_scenario(scenario)


def run_clean_problems(
    outputs: Any, residual_tol_pu: float = RESIDUAL_TOL_PU, check_unserved: bool = True
) -> list[str]:
    """Return the violations of the generic run checks (empty list = clean run).

    Checks: all numeric channels finite, max |bus residual| <= tolerance, every unit loss
    >= 0 (channel ``P_loss_W``, v0.1 ``p_loss_w``), no unserved energy; for the v1 engine also
    solver convergence and the per-step unit flow checks. ``check_unserved=False`` skips the
    unserved-energy check (scenarios with an expected physical shortfall).
    """
    nonfinite: set[str] = set()
    worst_res: dict[str, float] = {}
    negative_loss: dict[str, float] = {}
    for row in outputs.timeseries:
        for key, value in row.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            v = float(value)
            if not math.isfinite(v):
                nonfinite.add(key)
                continue
            if key.startswith("bus.") and key.endswith(".p_residual_pu"):
                worst_res[key] = max(worst_res.get(key, 0.0), abs(v))
            elif key.endswith((".p_loss_w", ".P_loss_W")) and v < LOSS_TOL_W:
                negative_loss[key] = min(negative_loss.get(key, 0.0), v)

    problems: list[str] = []
    if nonfinite:
        problems.append(f"non-finite values in {sorted(nonfinite)}")
    for key, v in sorted(worst_res.items()):
        if v > residual_tol_pu:
            problems.append(f"{key} max |residual| {v:.3g} pu > {residual_tol_pu:g}")
    for key, v in sorted(negative_loss.items()):
        problems.append(f"{key} negative loss {v:.3g} W")
    kpis = outputs.summary["kpis"]
    unserved = float(kpis["total_unserved_energy_kwh"])
    if check_unserved and unserved > UNSERVED_TOL_KWH:
        problems.append(f"unserved energy {unserved:.3g} kWh")
    if kpis.get("nonconverged_steps", 0):
        problems.append(f"solver not converged in {kpis['nonconverged_steps']} steps")
    if kpis.get("loss_problem_steps", 0):
        problems.append(f"unit flow problems in {kpis['loss_problem_steps']} steps: "
                        f"{kpis.get('loss_problems', [])[:3]}")
    return problems


def scenario_params(
    folder: Path,
    known_issues: dict[str, str],
    slow: frozenset[str] = frozenset(),
    exclude: frozenset[str] = frozenset(),
) -> list:
    """Parametrize over the YAML scenarios directly in ``folder`` (subfolders not included).

    ``known_issues`` maps a scenario stem to the reason of a pre-existing defect; such cases
    are strict xfails, so a fix makes them fail until the entry is removed. Stems in
    ``exclude`` are covered elsewhere (for example by the regression tests).
    """
    params = []
    for path in sorted(folder.glob("*.yaml")):
        if path.stem in exclude:
            continue
        marks = []
        if path.stem in known_issues:
            marks.append(pytest.mark.xfail(reason=known_issues[path.stem], strict=True))
        if path.stem in slow:
            marks.append(pytest.mark.slow)
        params.append(pytest.param(path, id=path.stem, marks=marks))
    return params

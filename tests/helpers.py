"""Helpers shared by the test tiers (imported as ``helpers``; tests/ is on sys.path)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from mcpowersimpy.config.loader import load_scenario
from mcpowersimpy.core.runtime import RunOutputs, run_scenario

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERIC_SCENARIOS = REPO_ROOT / "scenarios" / "generic"
CASE_PACK_SCENARIOS = REPO_ROOT / "scenarios" / "STEESMAT"

# D4.2 verification list: bus residual <= 1e-3 pu.
RESIDUAL_TOL_PU = 1.0e-3
# Unit losses must be non-negative; allow round-off only.
LOSS_TOL_W = -1.0e-6
UNSERVED_TOL_KWH = 1.0e-9


def run_in_memory(path: Path) -> tuple[Any, RunOutputs]:
    """Load and run a scenario without writing any output files."""
    scenario = load_scenario(Path(path))
    return scenario, run_scenario(scenario)


def run_clean_problems(outputs: RunOutputs, residual_tol_pu: float = RESIDUAL_TOL_PU) -> list[str]:
    """Return the violations of the generic run checks (empty list = clean run).

    Checks: all numeric channels finite, max |bus residual| <= tolerance, every unit loss
    >= 0, no unserved energy.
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
            elif key.endswith(".p_loss_w") and v < LOSS_TOL_W:
                negative_loss[key] = min(negative_loss.get(key, 0.0), v)

    problems: list[str] = []
    if nonfinite:
        problems.append(f"non-finite values in {sorted(nonfinite)}")
    for key, v in sorted(worst_res.items()):
        if v > residual_tol_pu:
            problems.append(f"{key} max |residual| {v:.3g} pu > {residual_tol_pu:g}")
    for key, v in sorted(negative_loss.items()):
        problems.append(f"{key} negative loss {v:.3g} W")
    unserved = float(outputs.summary["kpis"]["total_unserved_energy_kwh"])
    if unserved > UNSERVED_TOL_KWH:
        problems.append(f"unserved energy {unserved:.3g} kWh")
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

"""Helpers shared by the test tiers (imported as ``helpers``; tests/ is on sys.path)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest
from scenario_discovery import EXAMPLES as EXAMPLES  # re-exported for the tests
from scenario_discovery import FIXTURES as FIXTURES
from scenario_discovery import REPO_ROOT, discover_scenarios
from scenario_discovery import TEMPLATES as TEMPLATES

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import EngineOutputs, run_scenario_v1

CASE_PACK_SCENARIOS = REPO_ROOT / "scenarios" / "STEESMAT"

# D4.2 verification list: bus residual <= 1e-3 pu.
RESIDUAL_TOL_PU = 1.0e-3
# Unit losses must be non-negative; allow round-off only.
LOSS_TOL_W = -1.0e-6
UNSERVED_TOL_KWH = 1.0e-9


def run_in_memory(path: Path) -> tuple[Any, EngineOutputs]:
    """Load and run a schema v1 scenario without writing any output files."""
    scenario = load_scenario_v1(Path(path))
    return scenario, run_scenario_v1(scenario)


def run_clean_problems(
    outputs: Any, residual_tol_pu: float = RESIDUAL_TOL_PU, check_unserved: bool = True
) -> list[str]:
    """Return the violations of the generic run checks (empty list = clean run).

    Checks: all numeric channels finite, max |bus residual| <= tolerance, every unit loss
    >= 0 (channel ``P_loss_W``), no unserved energy, solver convergence and the per-step unit
    flow checks. ``check_unserved=False`` skips the unserved-energy check (scenarios with an
    expected physical shortfall)."""
    nonfinite: set[str] = set()
    worst_res: dict[str, float] = {}
    negative_loss: dict[str, float] = {}
    ts = outputs.timeseries
    for key in ts.names:  # supervisor metrics may be NaN (not returned at that step)
        col = ts.column(key)
        bad = np.isinf(col) if key.startswith("supervisor.") else ~np.isfinite(col)
        if bad.any():
            nonfinite.add(key)
            continue
        if key.startswith("bus.") and key.endswith(".p_residual_pu") and len(col):
            worst_res[key] = float(np.max(np.abs(col)))
        elif key.endswith(".P_loss_W") and len(col) and float(col.min()) < LOSS_TOL_W:
            negative_loss[key] = float(col.min())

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
        problems.append(
            f"unit flow problems in {kpis['loss_problem_steps']} steps: "
            f"{kpis.get('loss_problems', [])[:3]}"
        )
    return problems


def scenario_params(
    folder: Path,
    known_issues: dict[str, str],
    slow: frozenset[str] = frozenset(),
    exclude: frozenset[str] = frozenset(),
    recursive: bool = False,
) -> list:
    """Parametrize over the scenarios in ``folder`` (``scenario_discovery``: mission specs
    ``*.mission.yaml`` excluded; subfolders only with ``recursive``).

    ``known_issues`` maps a scenario stem to the reason of a pre-existing defect; such cases
    are strict xfails, so a fix makes them fail until the entry is removed. Stems in
    ``exclude`` are covered elsewhere (for example by the regression tests).
    """
    params = []
    for path in discover_scenarios(folder, recursive=recursive):
        if path.stem in exclude:
            continue
        marks = []
        if path.stem in known_issues:
            marks.append(pytest.mark.xfail(reason=known_issues[path.stem], strict=True))
        if path.stem in slow:
            marks.append(pytest.mark.slow)
        params.append(pytest.param(path, id=path.stem, marks=marks))
    return params

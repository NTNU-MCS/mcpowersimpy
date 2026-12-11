"""Helpers shared by the test tiers (imported as ``helpers``; tests/ is on sys.path)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from scenario_discovery import EXAMPLES as EXAMPLES  # re-exported for the tests
from scenario_discovery import FIXTURES as FIXTURES
from scenario_discovery import REPO_ROOT, discover_scenarios
from scenario_discovery import TEMPLATES as TEMPLATES

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import EngineOutputs, run_scenario_v1
from mcpowersimpy.verification.checks import (  # noqa: F401  (re-exported for the tests)
    LOSS_TOL_W,
    RESIDUAL_TOL_PU,
    UNSERVED_TOL_KWH,
    run_clean_problems,
)

CASE_PACK_SCENARIOS = REPO_ROOT / "scenarios" / "STEESMAT"


def run_in_memory(path: Path) -> tuple[Any, EngineOutputs]:
    """Load and run a schema v1 scenario without writing any output files."""
    scenario = load_scenario_v1(Path(path))
    return scenario, run_scenario_v1(scenario)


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

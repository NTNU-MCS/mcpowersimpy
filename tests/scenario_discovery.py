"""Discovery of runnable scenario files (shared by the test tiers and ``tools/kpi_snapshot.py``).

Layout: ``share/templates/`` and ``share/examples/`` hold the user-facing scenarios,
``tests/fixtures/scenarios/`` the development scenarios used by the tests. A scenario is any
``*.yaml`` file below these roots except mission-generator specifications (``*.mission.yaml``),
which are inputs to ``mcpowersimpy trace`` and are not run. The rules live in
``mcpowersimpy.config.discovery`` (package API, also used by ``mcpowersimpy snapshot`` and
``mcpowersimpy reports``).
"""

from __future__ import annotations

from pathlib import Path

from mcpowersimpy.config.discovery import (  # noqa: F401 (re-exported for tests and tools)
    MISSION_SUFFIX,
    discover_scenarios,
    is_scenario_file,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "src" / "mcpowersimpy" / "share" / "templates"
EXAMPLES = REPO_ROOT / "src" / "mcpowersimpy" / "share" / "examples"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "scenarios"
SCENARIO_ROOTS = (TEMPLATES, EXAMPLES, FIXTURES)


def all_scenarios() -> list[Path]:
    """Every runnable scenario of the repository (templates, examples, fixtures)."""
    return [p for root in SCENARIO_ROOTS for p in discover_scenarios(root)]

"""Discovery of runnable scenario files (shared by the test tiers and ``tools/kpi_snapshot.py``).

Layout: ``share/templates/`` and ``share/examples/`` hold the user-facing scenarios,
``tests/fixtures/scenarios/`` the development scenarios used by the tests. A scenario is any
``*.yaml`` file below these roots except mission-generator specifications (``*.mission.yaml``),
which are inputs to ``mcpowersimpy trace`` and are not run. Standard library only, so the
snapshot tool can import it without the test dependencies.
"""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "src" / "mcpowersimpy" / "share" / "templates"
EXAMPLES = REPO_ROOT / "src" / "mcpowersimpy" / "share" / "examples"
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "scenarios"
SCENARIO_ROOTS = (TEMPLATES, EXAMPLES, FIXTURES)
MISSION_SUFFIX = ".mission.yaml"


def is_scenario_file(path: Path) -> bool:
    """True for a runnable scenario file (a ``.yaml`` file that is not a mission spec)."""
    return path.is_file() and path.suffix == ".yaml" and not path.name.endswith(MISSION_SUFFIX)


def discover_scenarios(root: Path, recursive: bool = True) -> list[Path]:
    """Sorted scenario files below ``root`` (directly in ``root`` if ``recursive`` is False)."""
    if not root.is_dir():
        return []
    candidates = root.rglob("*.yaml") if recursive else root.glob("*.yaml")
    return sorted(p for p in candidates if is_scenario_file(p))


def all_scenarios() -> list[Path]:
    """Every runnable scenario of the repository (templates, examples, fixtures)."""
    return [p for root in SCENARIO_ROOTS for p in discover_scenarios(root)]

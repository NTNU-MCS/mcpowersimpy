"""Discovery of runnable scenario files below a folder or a data root (WP7, package API in WP9).

A scenario is any ``*.yaml`` file below the given folder except mission-generator specifications
(``*.mission.yaml``), which are inputs to ``mcpowersimpy trace`` and are not run. A root is a
folder or a root-qualified reference ``@<root>/<path>`` (for example ``@mcpowersimpy/examples``,
or ``@<case>/scenarios`` of an installed case pack); each file is labelled with the root as
written plus its relative path, so labels do not depend on where the package is installed.
"""

from __future__ import annotations

from pathlib import Path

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


def resolve_root(root: str | Path) -> Path:
    """Folder of a root argument: a directory or ``@<root>[/<path>]``."""
    text = str(root).replace("\\", "/").rstrip("/")
    if text.startswith("@"):
        from mcpowersimpy.core.resources import data_root

        name, _, rel = text[1:].partition("/")
        folder = data_root(name) / rel if rel else data_root(name)
    else:
        folder = Path(text)
    if not folder.is_dir():
        raise FileNotFoundError(f"scenario root '{root}' is not a folder")
    return folder.resolve()


def labelled_scenarios(roots: list[str | Path]) -> dict[str, Path]:
    """Scenario files of the roots, keyed by label ``<root as written>/<relative path>``."""
    out: dict[str, Path] = {}
    for root in roots:
        label = str(root).replace("\\", "/").rstrip("/")
        folder = resolve_root(root)
        for p in discover_scenarios(folder):
            out[f"{label}/{p.relative_to(folder).as_posix()}"] = p
    return dict(sorted(out.items()))

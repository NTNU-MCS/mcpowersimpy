from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from mcpowersimpy.core.provenance import sha256_file


def find_repo_root(start: Path) -> Path:
    """Find repo root by searching for pyproject.toml upwards."""
    start = start.resolve()
    for p in [start] + list(start.parents):
        if (p / "pyproject.toml").exists():
            return p
    return start


def resolve_data_path(path_str: str, base_dir: Path) -> Path:
    """
    Resolve a file path using:
      1) absolute path
      2) relative to scenario base_dir
      3) relative to repo root (pyproject.toml)
    """
    p = Path(path_str)

    if p.is_absolute() and p.exists():
        return p

    cand = (base_dir / p).resolve()
    if cand.exists():
        return cand

    root = find_repo_root(base_dir)
    cand = (root / p).resolve()
    if cand.exists():
        return cand

    raise FileNotFoundError(f"Could not resolve '{path_str}' from base_dir={base_dir}")


def register_provenance(prov: List[Dict[str, Any]], path: Path, kind: str) -> None:
    path = path.resolve()
    for item in prov:
        if item.get("path") == str(path):
            return
    prov.append({"kind": kind, "path": str(path), "sha256": sha256_file(path)})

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


BUILTIN_DATA_ROOTS = ("generic",)


def data_root(name: str) -> Path:
    """Directory of the named data root (``@<name>/<path>`` in scenario files).

    Built-in: ``generic`` = ``data/generic`` of the repository checkout. Other roots come from
    the entry-point group ``mcpowersimpy.data_roots`` (a callable returning a directory). All
    roots pass through this function, so the generic data can later be served as package data
    (``importlib.resources``) without a change in scenario syntax (package review S1, WP9).
    """
    if name == "generic":
        return find_repo_root(Path(__file__).resolve().parent) / "data" / "generic"
    from mcpowersimpy.core.plugins import GROUP_DATA_ROOTS, load_group

    plugins = load_group(GROUP_DATA_ROOTS, BUILTIN_DATA_ROOTS)
    if name not in plugins:
        known = sorted([*BUILTIN_DATA_ROOTS, *plugins])
        raise FileNotFoundError(f"unknown data root '@{name}' (known: {known})")
    root = plugins[name].obj
    return Path(root() if callable(root) else root)


def resolve_data_path(path_str: str, base_dir: Path) -> Path:
    """
    Resolve a file path using:
      0) ``@<root>/<path>``: relative to the named data root (``data_root``)
      1) absolute path
      2) relative to scenario base_dir
      3) relative to repo root (pyproject.toml) above base_dir
      4) relative to the checkout holding the package (WP5: an overlay outside the repository
         that extends a repository scenario keeps its ``data/generic/...`` paths)
    """
    if path_str.startswith("@"):
        name, _, rel = path_str[1:].partition("/")
        cand = (data_root(name) / rel).resolve()
        if not rel or not cand.exists():
            raise FileNotFoundError(f"Could not resolve '{path_str}' (data root '@{name}')")
        return cand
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

    own = find_repo_root(Path(__file__).resolve().parent)
    cand = (own / p).resolve()
    if cand.exists():
        return cand

    raise FileNotFoundError(f"Could not resolve '{path_str}' from base_dir={base_dir}")


def register_provenance(prov: List[Dict[str, Any]], path: Path, kind: str) -> None:
    path = path.resolve()
    for item in prov:
        if item.get("path") == str(path):
            return
    prov.append({"kind": kind, "path": str(path), "sha256": sha256_file(path)})

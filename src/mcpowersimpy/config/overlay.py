"""Scenario overlays: ``extends`` with deep merge and removal (``docs/modules/scenario_schema.md``).

A scenario file may name a base file with ``extends: <path>`` (relative to the file) or with a
root-qualified ``extends: "@<root>/<path>"`` (for example
``"@mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml"`` from a case pack). The base is
loaded first (recursively; cycles are an error) and the file is merged onto it:

- mappings merge key by key, recursively; a mapping that changes its ``type`` (for example
  ``supervisor`` with another strategy, or an ``efficiency`` model of another kind) replaces the
  base mapping, as a named item that changes ``type`` does (WP8);
- the top-level lists ``units``, ``buses`` and ``ties`` merge item by item on ``name``:
  an item with a new name is appended; an item with an existing name is deep-merged into it,
  unless it changes ``type``, in which case it replaces the base item; an item
  ``{name: X, remove: true}`` deletes item X (removing an unknown name is an error);
- every other value, including other lists (for example ``timeline``), replaces the base value.

Data file paths in the merged document resolve against the folder of the top-level file, then
the project root; a base meant to be extended from elsewhere therefore names its data with a data
root (``@generic/...``, ``@<case>/...``), as the packaged examples and templates do.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from mcpowersimpy.config.schema import Scenario, validate_scenario
from mcpowersimpy.core.registry import UnitRegistry

NAMED_LISTS = ("units", "buses", "ties")
_SINGULAR = {"units": "unit", "buses": "bus", "ties": "tie"}


class OverlayError(ValueError):
    """Invalid overlay or extends chain."""


def _merge_value(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        if "type" in over and "type" in base and over["type"] != base["type"]:
            return copy.deepcopy(over)
        out = dict(base)
        for k, v in over.items():
            out[k] = _merge_value(base[k], v) if k in base else copy.deepcopy(v)
        return out
    return copy.deepcopy(over)


def _merge_named(key: str, base: list[Any], over: list[Any]) -> list[Any]:
    out = [copy.deepcopy(b) for b in base]
    index = {}
    for k, item in enumerate(out):
        if not isinstance(item, dict) or "name" not in item:
            raise OverlayError(f"base '{key}' item {k} has no name")
        index[item["name"]] = k
    removed: set[str] = set()
    for item in over:
        if not isinstance(item, dict) or "name" not in item:
            raise OverlayError(f"overlay '{key}' item without name: {item!r}")
        name = item["name"]
        if item.get("remove", False) is True:
            if set(item) != {"name", "remove"}:
                raise OverlayError(f"overlay '{key}' item '{name}': 'remove' takes no other keys")
            if name not in index or name in removed:
                raise OverlayError(f"overlay removes unknown {_SINGULAR[key]} '{name}'")
            removed.add(name)
            continue
        if "remove" in item:
            raise OverlayError(f"overlay '{key}' item '{name}': remove must be true")
        if name in removed:
            raise OverlayError(f"overlay '{key}' item '{name}' is removed and redefined")
        if name in index:
            k = index[name]
            if "type" in item and item["type"] != out[k].get("type"):
                out[k] = copy.deepcopy(item)
            else:
                out[k] = _merge_value(out[k], item)
        else:
            index[name] = len(out)
            out.append(copy.deepcopy(item))
    return [it for it in out if it["name"] not in removed]


def merge_documents(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    """Merge an overlay document onto a base document (both without ``extends``)."""
    out = copy.deepcopy(base)
    for key, value in over.items():
        if key in NAMED_LISTS:
            if not isinstance(value, list):
                raise OverlayError(f"'{key}' must be a list")
            out[key] = _merge_named(key, list(base.get(key, [])), value)
        elif key in base:
            out[key] = _merge_value(base[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _check_no_remove(doc: dict[str, Any], path: Path) -> None:
    for key in NAMED_LISTS:
        for item in doc.get(key, []) or []:
            if isinstance(item, dict) and "remove" in item:
                raise OverlayError(f"{path}: 'remove' is only valid in a file that extends a base")


def resolve_scenario_ref(ref: Path | str, base_dir: Path | None = None) -> Path:
    """Path of a scenario reference: ``@<root>/<path>`` resolves through the data roots
    (``core.resources``; for example ``@mcpowersimpy/examples/sst_vessel/sst_vessel.yaml`` in the
    installed package, or ``@<case>/...`` of a case pack); any other path is taken relative to
    ``base_dir`` (the folder of the extending file), or as given when ``base_dir`` is None."""
    from mcpowersimpy.core.resources import resolve_data_path

    text = str(ref).replace("\\", "/")
    if text.startswith("@"):
        return resolve_data_path(text, Path("."))
    p = Path(ref)
    return (base_dir / p).resolve() if base_dir is not None else p.resolve()


def load_document(path: Path | str, _chain: tuple[Path, ...] = ()) -> dict[str, Any]:
    """Load a scenario YAML file and resolve its ``extends`` chain into one document.

    ``extends`` names the base file relative to the extending file, or root-qualified as
    ``@<root>/<path>`` (``resolve_scenario_ref``)."""
    path = resolve_scenario_ref(path)
    if path in _chain:
        cycle = " -> ".join(str(p) for p in (*_chain, path))
        raise OverlayError(f"extends cycle: {cycle}")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise OverlayError(f"{path}: scenario must be a mapping")
    base_ref = data.pop("extends", None)
    if base_ref is None:
        _check_no_remove(data, path)
        return data
    if not isinstance(base_ref, str):
        raise OverlayError(f"{path}: 'extends' must be a single path")
    base = load_document(resolve_scenario_ref(base_ref, path.parent), (*_chain, path))
    return merge_documents(base, data)


def document_chain(path: Path | str) -> list[Path]:
    """The scenario file and the bases it extends, top file first (resolved paths)."""
    chain: list[Path] = []
    nxt: Path | None = resolve_scenario_ref(path)
    while nxt is not None:
        if nxt in chain:
            raise OverlayError(f"extends cycle at {nxt}")
        chain.append(nxt)
        data = yaml.safe_load(nxt.read_text(encoding="utf-8")) or {}
        ref = data.get("extends") if isinstance(data, dict) else None
        nxt = resolve_scenario_ref(ref, nxt.parent) if isinstance(ref, str) else None
    return chain


def load_scenario_v1(path: Path | str, registry: UnitRegistry | None = None) -> Scenario:
    """Load, merge and validate a schema v1 scenario file (a path or ``@<root>/<path>``)."""
    path = resolve_scenario_ref(path)
    return validate_scenario(load_document(path), base_dir=path.parent, registry=registry)

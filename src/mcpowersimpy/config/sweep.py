"""Parameter sweeps over a scenario (WP5; ``docs/modules/cli.md``).

A sweep varies dotted paths of the (merged) scenario document. List items with a ``name`` (buses,
ties, units, genset groups) are addressed by name, as in overlays::

    units.genset1.params.p_max_pu=0.8,1.0
    supervisor.config.bess.soc_ref=0.5,0.6
    runtime.dt_s=1,0.5

Values are parsed as YAML scalars. ``grid`` takes every combination (cartesian product), ``zip``
pairs the i-th values (equal lengths). Each case is validated, run and written to
``<out>/<case_id>/`` (with ``case.json`` holding its settings); ``sweep.csv`` and ``sweep.json``
collect the settings and the flattened KPI book of every case.
"""

from __future__ import annotations

import copy
import csv
import itertools
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

import yaml


def parse_set(arg: str) -> tuple[str, list[Any]]:
    """``PATH=v1,v2,...`` to the path and the parsed values."""
    path, sep, values = arg.partition("=")
    if not sep or not path or not values:
        raise ValueError(f"--set expects PATH=v1,v2,... (got '{arg}')")
    return path.strip(), [yaml.safe_load(v) for v in values.split(",")]


def set_path(doc: dict[str, Any], path: str, value: Any) -> None:
    """Set a dotted path in a scenario document (list items by ``name``)."""
    keys = path.split(".")
    node: Any = doc
    for i, key in enumerate(keys):
        last = i == len(keys) - 1
        if isinstance(node, list):
            match = [it for it in node if isinstance(it, dict) and it.get("name") == key]
            if not match:
                raise KeyError(f"sweep path '{path}': no item named '{key}'")
            if last:
                raise KeyError(f"sweep path '{path}': cannot replace a named item")
            node = match[0]
            continue
        if not isinstance(node, dict):
            raise KeyError(f"sweep path '{path}': '{key}' is below a value")
        if last:
            node[key] = value
        else:
            node = node.setdefault(key, {})


def build_cases(sets: list[tuple[str, list[Any]]], mode: str = "grid") -> list[dict[str, Any]]:
    paths = [p for p, _ in sets]
    if len(set(paths)) != len(paths):
        raise ValueError("a sweep path is given twice")
    if mode == "grid":
        combos = list(itertools.product(*(v for _, v in sets)))
    elif mode == "zip":
        lengths = {len(v) for _, v in sets}
        if len(lengths) > 1:
            raise ValueError("zip sweep: every --set needs the same number of values")
        combos = list(zip(*(v for _, v in sets), strict=True))
    else:
        raise ValueError(f"unknown sweep mode '{mode}' (grid, zip)")
    return [dict(zip(paths, c, strict=True)) for c in combos]


def flatten(d: Any, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        out[prefix] = float(d)
    return out


def _run_case(args: tuple[str, dict[str, Any], str, str, str]) -> dict[str, Any]:
    case_id, settings, scenario_path, out_dir, fmt = args
    from mcpowersimpy.config.overlay import load_document
    from mcpowersimpy.config.schema import validate_scenario
    from mcpowersimpy.core.engine import run_scenario_v1
    from mcpowersimpy.io.writers import write_run

    path = Path(scenario_path)
    doc = copy.deepcopy(load_document(path))
    for p, v in settings.items():
        set_path(doc, p, v)
    case_dir = Path(out_dir) / case_id
    try:
        sc = validate_scenario(doc, base_dir=path.parent)
        t0 = time.perf_counter()
        outputs = run_scenario_v1(sc)
        write_run(case_dir, sc, outputs, path, fmt or None, time.perf_counter() - t0)
        (case_dir / "case.json").write_text(
            json.dumps({"case": case_id, "settings": settings}, indent=2) + "\n", encoding="utf-8"
        )
        return {"case": case_id, "settings": settings, "kpis": flatten(outputs.summary["kpis"])}
    except Exception as exc:  # noqa: BLE001 - a failing case is reported, the sweep goes on
        return {"case": case_id, "settings": settings, "error": f"{type(exc).__name__}: {exc}"}


def run_sweep(
    scenario_path: Path | str,
    sets: list[tuple[str, list[Any]]],
    out_dir: Path | str,
    mode: str = "grid",
    jobs: int = 1,
    fmt: str | None = None,
) -> dict[str, Any]:
    cases = build_cases(sets, mode)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    width = max(3, len(str(len(cases) - 1)))
    args = [
        (f"case_{i:0{width}d}", c, str(scenario_path), str(out_dir), fmt or "")
        for i, c in enumerate(cases)
    ]
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as ex:
            results = list(ex.map(_run_case, args))
    else:
        results = [_run_case(a) for a in args]
    summary = {
        "scenario": str(scenario_path),
        "mode": mode,
        "paths": [p for p, _ in sets],
        "cases": results,
    }
    (out_dir / "sweep.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    keys = sorted({k for r in results for k in r.get("kpis", {})})
    paths = summary["paths"]
    with (out_dir / "sweep.csv").open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["case", *paths, "error", *keys])
        for r in results:
            k = r.get("kpis", {})
            wr.writerow(
                [
                    r["case"],
                    *(r["settings"][p] for p in paths),
                    r.get("error", ""),
                    *(repr(k[x]) if x in k else "" for x in keys),
                ]
            )
    return summary

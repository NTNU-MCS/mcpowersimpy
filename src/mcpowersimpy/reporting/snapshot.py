"""Full-precision KPI snapshots of scenario runs and their comparison (repository tool and package API).

``capture`` runs every scenario of the given roots (folders or ``@<root>/<path>``; discovery as
``config.discovery``) in a process pool and stores, per scenario label, the SHA-256 of the file
(LF text), the flattened run KPIs (``summary["kpis"]``: dotted keys, list items as ``[i]``) or the
run error. ``compare`` lists every changed key (old, new, relative difference), every new and
removed key, new, removed and moved scenarios and run errors; a comparison is clean when nothing
changed or was removed (new keys and new scenarios alone do not count).

Snapshots key scenarios by label, so a moved file appears as removed plus new: ``by_content``
pairs a removed and a new scenario with the same file SHA-256, ``mapping`` pairs renamed or edited
files explicitly (reported as MOVED, compared key by key).

Command line: ``mcpowersimpy snapshot capture ROOT ... --out FILE`` and ``mcpowersimpy snapshot
compare OLD NEW`` (``docs/modules/cli.md``). The repository tool ``tools/kpi_snapshot.py`` uses
the same functions with repository paths as labels and the regression KPIs of the test suite.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SNAPSHOT_VERSION = 1
Extra = Callable[[Any, Any], dict[str, Any]]


def flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    """Flatten nested dicts and lists into dotted keys (lists as ``key[i]``)."""
    out: dict[str, Any] = {}
    if isinstance(obj, dict):
        if not obj and prefix:
            out[prefix] = {}
        for k, v in obj.items():
            out.update(flatten(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(obj, (list, tuple)):
        if not obj and prefix:
            out[prefix] = []
        for i, v in enumerate(obj):
            out.update(flatten(v, f"{prefix}[{i}]"))
    else:
        out[prefix] = obj
    return out


def text_sha256(path: Path) -> str:
    """SHA-256 of a text file with line endings normalized to LF."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def run_one(path: Path | str, extra: Extra | None = None) -> dict[str, Any]:
    """Run one scenario file and return its snapshot entry (``extra(scenario, outputs)`` adds
    keys under ``regression.``)."""
    from mcpowersimpy.config.overlay import load_scenario_v1
    from mcpowersimpy.core.engine import run_scenario_v1

    t0 = time.perf_counter()
    path = Path(path)
    entry: dict[str, Any] = {"sha256": text_sha256(path)}
    try:
        scenario = load_scenario_v1(path)
        outputs = run_scenario_v1(scenario)
        kpis = flatten(outputs.summary["kpis"])
        if extra is not None:
            kpis.update({f"regression.{k}": v for k, v in extra(scenario, outputs).items()})
        entry["kpis"] = kpis
        import mcpowersimpy

        entry["package"] = Path(mcpowersimpy.__file__).resolve().parent.as_posix()
    except Exception as exc:  # noqa: BLE001 - a failing scenario is part of the snapshot
        entry["error"] = f"{type(exc).__name__}: {exc}"
    entry["wall_s"] = time.perf_counter() - t0
    return entry


def _run_labeled(args: tuple[str, str]) -> tuple[str, dict[str, Any]]:
    label, path = args
    return label, run_one(path)


def capture(files: dict[str, Path], jobs: int = 4) -> dict[str, Any]:
    """Snapshot of the labeled scenario files (``config.discovery.labeled_scenarios``)."""
    import mcpowersimpy

    t0 = time.perf_counter()
    work = [(label, str(p)) for label, p in sorted(files.items())]
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as ex:
            results = dict(ex.map(_run_labeled, work))
    else:
        results = dict(map(_run_labeled, work))
    return {
        "snapshot_version": SNAPSHOT_VERSION,
        "package_version": mcpowersimpy.__version__,
        "wall_s": time.perf_counter() - t0,
        "scenarios": results,
    }


def summary_line(snapshot: dict[str, Any], out: Path) -> list[str]:
    results = snapshot["scenarios"]
    n_keys = sum(len(v.get("kpis", {})) for v in results.values())
    errors = [k for k, v in results.items() if "error" in v]
    lines = [f"{len(results)} scenarios, {n_keys} KPI keys, {len(errors)} errors -> {out}"]
    lines += [f"  ERROR {k}: {results[k]['error']}" for k in errors]
    return lines


def write(snapshot: dict[str, Any], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=1, default=str) + "\n", encoding="utf-8")


def _differs(a: Any, b: Any, rel: float, abs_tol: float) -> bool:
    num = (int, float)
    if isinstance(a, num) and isinstance(b, num) and not isinstance(a, bool):
        if isinstance(b, bool):
            return True
        a, b = float(a), float(b)
        if math.isnan(a) or math.isnan(b):
            return not (math.isnan(a) and math.isnan(b))
        if a == b:
            return False
        if math.isinf(a) or math.isinf(b):
            return True
        return abs(a - b) > max(abs_tol, rel * max(abs(a), abs(b)))
    return a != b


@dataclass
class Comparison:
    changed: list[tuple[str, str, Any, Any]] = field(default_factory=list)
    new_keys: list[tuple[str, str, Any]] = field(default_factory=list)
    removed_keys: list[tuple[str, str]] = field(default_factory=list)
    new_scenarios: list[str] = field(default_factory=list)
    removed_scenarios: list[str] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)
    sha_changed: list[str] = field(default_factory=list)
    moved: list[tuple[str, str]] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.changed or self.removed_keys or self.removed_scenarios or self.errors)


def _pair_by_content(o: dict[str, Any], n: dict[str, Any]) -> list[tuple[str, str]]:
    """Pairs (old label, new label) of a removed and a new scenario with the same file SHA-256
    (sorted order when several files share one hash)."""
    removed = sorted(s for s in o if s not in n and o[s].get("sha256"))
    added = sorted(s for s in n if s not in o and n[s].get("sha256"))
    pairs: list[tuple[str, str]] = []
    for s_old in removed:
        match = next((s for s in added if n[s]["sha256"] == o[s_old]["sha256"]), None)
        if match is not None:
            added.remove(match)
            pairs.append((s_old, match))
    return pairs


def _compare_entry(
    res: Comparison, label: str, eo: dict[str, Any], en: dict[str, Any], rel: float, abs_tol: float
) -> None:
    if "error" in en:
        res.errors.append((label, en["error"]))
        return
    sha_o, sha_n = eo.get("sha256"), en.get("sha256")
    if sha_o and sha_n and sha_o != sha_n:
        res.sha_changed.append(label)
    ko, kn = eo.get("kpis", {}), en.get("kpis", {})
    for k in sorted(set(ko) | set(kn)):
        if k not in ko:
            res.new_keys.append((label, k, kn[k]))
        elif k not in kn:
            res.removed_keys.append((label, k))
        elif _differs(ko[k], kn[k], rel, abs_tol):
            res.changed.append((label, k, ko[k], kn[k]))


def compare_snapshots(
    old: dict[str, Any],
    new: dict[str, Any],
    rel: float = 1e-12,
    abs_tol: float = 0.0,
    by_content: bool = False,
    mapping: dict[str, str] | None = None,
) -> Comparison:
    o, n = old["scenarios"], new["scenarios"]
    res = Comparison()
    pairs = [(a, b) for a, b in (mapping or {}).items() if a in o and b in n]
    if by_content:
        mapped = {x for pair in pairs for x in pair}
        pairs += [(a, b) for a, b in _pair_by_content(o, n) if a not in mapped and b not in mapped]
    paired_old = {a for a, _ in pairs}
    paired_new = {b for _, b in pairs}
    for s in sorted(set(o) | set(n)):
        if s in paired_old or s in paired_new:
            continue
        if s not in o:
            res.new_scenarios.append(s)
            if "error" in n[s]:
                res.errors.append((s, n[s]["error"]))
            continue
        if s not in n:
            res.removed_scenarios.append(s)
            continue
        _compare_entry(res, s, o[s], n[s], rel, abs_tol)
    for s_old, s_new in pairs:
        res.moved.append((s_old, s_new))
        _compare_entry(res, s_new, o[s_old], n[s_new], rel, abs_tol)
    return res


def _rel_diff(a: Any, b: Any) -> str:
    try:
        a, b = float(a), float(b)
    except (TypeError, ValueError):
        return ""
    if not (math.isfinite(a) and math.isfinite(b)):
        return ""
    d = max(abs(a), abs(b))
    return f"  (rel {abs(a - b) / d:.3g})" if d > 0.0 else ""


def comparison_lines(res: Comparison, old_label: str, new_label: str) -> list[str]:
    lines = [f"KPI snapshot comparison {old_label} -> {new_label}"]
    lines += [f"NEW SCENARIO      {s}" for s in res.new_scenarios]
    lines += [f"REMOVED SCENARIO  {s}" for s in res.removed_scenarios]
    lines += [f"MOVED             {a} -> {b}" for a, b in res.moved]
    lines += [f"SCENARIO EDITED   {s}" for s in res.sha_changed]
    lines += [f"ERROR             {s}: {err}" for s, err in res.errors]
    lines += [f"CHANGED  {s} :: {k}: {a!r} -> {b!r}{_rel_diff(a, b)}" for s, k, a, b in res.changed]
    lines += [f"REMOVED  {s} :: {k}" for s, k in res.removed_keys]
    lines += [f"new      {s} :: {k} = {v!r}" for s, k, v in res.new_keys]
    lines.append(
        f"{len(res.changed)} changed, {len(res.removed_keys)} removed, {len(res.new_keys)} new"
        f" keys; {len(res.new_scenarios)} new, {len(res.removed_scenarios)} removed,"
        f" {len(res.moved)} moved scenarios; {len(res.errors)} errors"
    )
    return lines


def print_comparison(res: Comparison, old_label: str, new_label: str) -> None:
    print("\n".join(comparison_lines(res, old_label, new_label)))


def snapshot_label(snapshot: dict[str, Any], fallback: str) -> str:
    return str(snapshot.get("commit") or snapshot.get("package_version") or fallback)

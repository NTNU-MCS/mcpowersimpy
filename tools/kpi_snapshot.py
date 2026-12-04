"""Full-precision KPI snapshot of scenario runs, and comparison of two snapshots.

Used before every commit proposal that touches the engine, solver, PMS, EEMS or plant models:
capture a snapshot on the previous commit and on the working tree, then compare them. The
regression tests check C1 to C3 only to 0.1 %; this tool compares every KPI of every scenario.

Usage (from the repository root)::

    python tools/kpi_snapshot.py capture [--out FILE] [--glob PATTERN ...] [--jobs N]
                                         [--include-local]
    python tools/kpi_snapshot.py compare OLD NEW [--rel 1e-12] [--abs 0]

``capture`` runs every scenario (default ``scenarios/generic/{units,subsystems,systems}/*.yaml``;
other folders such as ``missions/`` hold inputs that are not scenarios) in a process pool and
stores the flattened run KPIs (``summary["kpis"]``: dotted keys, list items as ``[i]``). For the
regression scenarios of ``tests/regression/_kpis.CASE_SETS`` it adds their regression KPIs under
``regression.``. Each snapshot records the git commit, the dirty flag of ``src``, ``scenarios``
and ``data``, and the SHA-256 (LF text) of every scenario file. Default output:
``outputs/kpi_snapshots/<short commit>[-dirty].json`` (``outputs/`` is git-ignored).

``--include-local`` adds the scenarios directly under ``scenarios/STEESMAT/`` (git-ignored
partner case pack). Such snapshots must stay under ``outputs/``; the tool refuses another
location for them.

``compare`` prints every changed key (old, new, relative difference), every new and removed key,
new and removed scenarios and run errors. Exit code 0 when nothing changed or was removed, 1
otherwise (new keys and new scenarios alone do not count as a change).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_GLOBS = tuple(f"scenarios/generic/{d}/*.yaml" for d in ("units", "subsystems", "systems"))
LOCAL_DIR = "scenarios/STEESMAT"
SNAPSHOT_VERSION = 1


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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def _use_this_tree() -> None:
    """Import the package and the test helpers from this checkout (also in a git worktree of an
    older commit, where an editable install would point at another tree)."""
    for p in (str(REPO), str(REPO / "src")):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)


def _regression_paths() -> set[str]:
    _use_this_tree()
    from tests.regression._kpis import CASE_SETS

    return {p for _, cases in CASE_SETS.values() for p in cases.values()}


def run_one(rel: str) -> tuple[str, dict[str, Any]]:
    """Run one scenario (path relative to the repository root) and return its KPIs."""
    _use_this_tree()
    from mcpowersimpy.config.overlay import load_scenario_v1
    from mcpowersimpy.core.engine import run_scenario_v1

    t0 = time.perf_counter()
    path = REPO / rel
    entry: dict[str, Any] = {"sha256": _sha256(path)}
    try:
        scenario = load_scenario_v1(path)
        outputs = run_scenario_v1(scenario)
        kpis = flatten(outputs.summary["kpis"])
        if rel in _regression_paths():
            from tests.regression._kpis import compute_kpis

            kpis.update({f"regression.{k}": v for k, v in compute_kpis(scenario, outputs).items()})
        entry["kpis"] = kpis
        import mcpowersimpy

        entry["package"] = Path(mcpowersimpy.__file__).resolve().parent.as_posix()
    except Exception as exc:  # noqa: BLE001 - a failing scenario is part of the snapshot
        entry["error"] = f"{type(exc).__name__}: {exc}"
    entry["wall_s"] = time.perf_counter() - t0
    return rel, entry


def scenario_files(globs: list[str], include_local: bool) -> list[str]:
    files: set[str] = set()
    for g in globs:
        files |= {p.relative_to(REPO).as_posix() for p in REPO.glob(g) if p.is_file()}
    if include_local and (REPO / LOCAL_DIR).is_dir():
        files |= {p.relative_to(REPO).as_posix() for p in (REPO / LOCAL_DIR).glob("*.yaml")}
    return sorted(files)


def capture(out: Path | None, globs: list[str], jobs: int, include_local: bool) -> Path:
    commit = _git("rev-parse", "--short", "HEAD") or "unknown"
    dirty = bool(_git("status", "--porcelain", "--", "src", "scenarios", "data"))
    if out is None:
        out = REPO / "outputs" / "kpi_snapshots" / f"{commit}{'-dirty' if dirty else ''}.json"
    if include_local:
        try:
            out.resolve().relative_to((REPO / "outputs").resolve())
        except ValueError:
            raise SystemExit("snapshots with --include-local must be written under outputs/")
    files = scenario_files(globs, include_local)
    if not files:
        raise SystemExit("no scenario files matched")
    t0 = time.perf_counter()
    if jobs > 1:
        with ProcessPoolExecutor(jobs) as ex:
            results = dict(ex.map(run_one, files))
    else:
        results = dict(map(run_one, files))
    snapshot = {
        "snapshot_version": SNAPSHOT_VERSION,
        "commit": commit,
        "dirty": dirty,
        "include_local": include_local,
        "wall_s": time.perf_counter() - t0,
        "scenarios": results,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=1, default=str) + "\n", encoding="utf-8")
    n_keys = sum(len(v.get("kpis", {})) for v in results.values())
    errors = [k for k, v in results.items() if "error" in v]
    print(f"{len(results)} scenarios, {n_keys} KPI keys, {len(errors)} errors -> {out}")
    for k in errors:
        print(f"  ERROR {k}: {results[k]['error']}")
    return out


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

    @property
    def clean(self) -> bool:
        return not (self.changed or self.removed_keys or self.removed_scenarios or self.errors)


def compare_snapshots(
    old: dict[str, Any], new: dict[str, Any], rel: float = 1e-12, abs_tol: float = 0.0
) -> Comparison:
    o, n = old["scenarios"], new["scenarios"]
    res = Comparison()
    for s in sorted(set(o) | set(n)):
        if s not in o:
            res.new_scenarios.append(s)
            if "error" in n[s]:
                res.errors.append((s, n[s]["error"]))
            continue
        if s not in n:
            res.removed_scenarios.append(s)
            continue
        if "error" in n[s]:
            res.errors.append((s, n[s]["error"]))
            continue
        sha_o, sha_n = o[s].get("sha256"), n[s].get("sha256")
        if sha_o and sha_n and sha_o != sha_n:
            res.sha_changed.append(s)
        ko, kn = o[s].get("kpis", {}), n[s].get("kpis", {})
        for k in sorted(set(ko) | set(kn)):
            if k not in ko:
                res.new_keys.append((s, k, kn[k]))
            elif k not in kn:
                res.removed_keys.append((s, k))
            elif _differs(ko[k], kn[k], rel, abs_tol):
                res.changed.append((s, k, ko[k], kn[k]))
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


def print_comparison(res: Comparison, old_label: str, new_label: str) -> None:
    print(f"KPI snapshot comparison {old_label} -> {new_label}")
    for s in res.new_scenarios:
        print(f"NEW SCENARIO      {s}")
    for s in res.removed_scenarios:
        print(f"REMOVED SCENARIO  {s}")
    for s in res.sha_changed:
        print(f"SCENARIO EDITED   {s}")
    for s, err in res.errors:
        print(f"ERROR             {s}: {err}")
    for s, k, a, b in res.changed:
        print(f"CHANGED  {s} :: {k}: {a!r} -> {b!r}{_rel_diff(a, b)}")
    for s, k in res.removed_keys:
        print(f"REMOVED  {s} :: {k}")
    for s, k, v in res.new_keys:
        print(f"new      {s} :: {k} = {v!r}")
    print(
        f"{len(res.changed)} changed, {len(res.removed_keys)} removed, {len(res.new_keys)} new"
        f" keys; {len(res.new_scenarios)} new, {len(res.removed_scenarios)} removed scenarios;"
        f" {len(res.errors)} errors"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="kpi_snapshot", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture", help="run the scenarios and write a snapshot")
    c.add_argument("--out", type=Path, default=None)
    c.add_argument("--glob", action="append", default=None, help="scenario glob (repeatable)")
    c.add_argument("--jobs", type=int, default=4)
    c.add_argument("--include-local", action="store_true")
    m = sub.add_parser("compare", help="compare two snapshots")
    m.add_argument("old", type=Path)
    m.add_argument("new", type=Path)
    m.add_argument("--rel", type=float, default=1e-12)
    m.add_argument("--abs", dest="abs_tol", type=float, default=0.0)
    args = ap.parse_args(argv)
    if args.cmd == "capture":
        capture(args.out, args.glob or list(DEFAULT_GLOBS), args.jobs, args.include_local)
        return 0
    old = json.loads(args.old.read_text(encoding="utf-8"))
    new = json.loads(args.new.read_text(encoding="utf-8"))
    res = compare_snapshots(old, new, args.rel, args.abs_tol)
    print_comparison(res, old.get("commit", str(args.old)), new.get("commit", str(args.new)))
    return 0 if res.clean else 1


if __name__ == "__main__":
    sys.exit(main())

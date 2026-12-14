"""Full-precision KPI snapshot of scenario runs, and comparison of two snapshots.

Used before every commit proposal that touches the engine, solver, PMS, EEMS or plant models:
capture a snapshot on the previous commit and on the working tree, then compare them. The
regression tests check the SST vessel examples only to 0.1 %; this tool compares every KPI of
every scenario.

Usage (from the repository root)::

    python tools/kpi_snapshot.py capture [--out FILE] [--glob PATTERN ...] [--jobs N]
                                         [--include-local]
    python tools/kpi_snapshot.py compare OLD NEW [--rel 1e-12] [--abs 0] [--by-content]
                                         [--map OLD_PATH=NEW_PATH ...]

``capture`` runs every scenario (default: every runnable file found by
``tests/scenario_discovery.py`` below ``scenarios/templates/``, ``scenarios/examples/`` and
``tests/fixtures/scenarios/``, recursively; mission-generator specs ``*.mission.yaml`` are inputs,
not scenarios, and are skipped; ``--glob`` replaces the default) in a process pool and stores the flattened run KPIs (``summary["kpis"]``: dotted keys, list items as ``[i]``). For the
regression scenarios of ``tests/regression/_kpis.CASE_SETS`` it adds their regression KPIs under
``regression.``. Each snapshot records the git commit, the dirty flag of ``src``, ``scenarios``
and ``data``, and the SHA-256 (LF text) of every scenario file. Default output:
``outputs/kpi_snapshots/<short commit>[-dirty].json`` (``outputs/`` is git-ignored).

``--include-local`` adds the scenarios directly under ``scenarios/STEESMAT/`` (git-ignored
partner case pack). Such snapshots must stay under ``outputs/``; the tool refuses another
location for them.

``compare`` prints every changed key (old, new, relative difference), every new and removed key,
new and removed scenarios and run errors. Exit code 0 when nothing changed or was removed, 1
otherwise (new keys and new scenarios alone do not count as a change). Snapshots key scenarios
by path, so a moved file appears as removed plus new; ``--by-content`` pairs a removed and a new
scenario with the same file SHA-256 as MOVED and compares their KPIs key by key (a moved file
with identical KPIs is clean). ``--map OLD_PATH=NEW_PATH`` pairs a renamed or edited scenario
explicitly (reported as MOVED and compared key by key).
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


def default_scenarios() -> list[str]:
    """Every runnable scenario of this tree (``tests/scenario_discovery.py``), repo-relative."""
    _use_this_tree()
    from tests.scenario_discovery import all_scenarios

    return [p.relative_to(REPO).as_posix() for p in all_scenarios()]


def scenario_files(globs: list[str] | None, include_local: bool) -> list[str]:
    files: set[str] = set()
    if globs is None:
        files |= set(default_scenarios())
    for g in globs or []:
        files |= {p.relative_to(REPO).as_posix() for p in REPO.glob(g) if p.is_file()}
    if include_local and (REPO / LOCAL_DIR).is_dir():
        files |= {p.relative_to(REPO).as_posix() for p in (REPO / LOCAL_DIR).glob("*.yaml")}
    return sorted(files)


def capture(out: Path | None, globs: list[str] | None, jobs: int, include_local: bool) -> Path:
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
    moved: list[tuple[str, str]] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not (self.changed or self.removed_keys or self.removed_scenarios or self.errors)


def _pair_by_content(o: dict[str, Any], n: dict[str, Any]) -> list[tuple[str, str]]:
    """Pairs (old path, new path) of a removed and a new scenario with the same file SHA-256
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


def print_comparison(res: Comparison, old_label: str, new_label: str) -> None:
    print(f"KPI snapshot comparison {old_label} -> {new_label}")
    for s in res.new_scenarios:
        print(f"NEW SCENARIO      {s}")
    for s in res.removed_scenarios:
        print(f"REMOVED SCENARIO  {s}")
    for a, b in res.moved:
        print(f"MOVED             {a} -> {b}")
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
        f" keys; {len(res.new_scenarios)} new, {len(res.removed_scenarios)} removed,"
        f" {len(res.moved)} moved scenarios; {len(res.errors)} errors"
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
    m.add_argument("--by-content", action="store_true", help="pair moved scenarios by file SHA-256")
    m.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="OLD_PATH=NEW_PATH",
        help="pair a renamed scenario explicitly (repeatable)",
    )
    args = ap.parse_args(argv)
    if args.cmd == "capture":
        capture(args.out, args.glob, args.jobs, args.include_local)
        return 0
    old = json.loads(args.old.read_text(encoding="utf-8"))
    new = json.loads(args.new.read_text(encoding="utf-8"))
    mapping = dict(item.split("=", 1) for item in args.map)
    res = compare_snapshots(old, new, args.rel, args.abs_tol, args.by_content, mapping)
    print_comparison(res, old.get("commit", str(args.old)), new.get("commit", str(args.new)))
    return 0 if res.clean else 1


if __name__ == "__main__":
    sys.exit(main())

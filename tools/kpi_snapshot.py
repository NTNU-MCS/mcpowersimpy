"""Full-precision KPI snapshot of scenario runs, and comparison of two snapshots (repository tool).

The snapshot and comparison logic is the package module ``mcpowersimpy.reporting.snapshot``
(``mcpowersimpy snapshot``); this tool adds what only the repository has: scenario labels by
repository path, the regression KPIs of ``tests/regression``, the git commit and dirty flag, and
imports from its own tree (so it also captures an older commit in a git worktree).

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
``tests/scenario_discovery.py`` below ``share/templates/``, ``share/examples/`` and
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
import json
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
LOCAL_DIR = "scenarios/STEESMAT"


def _use_this_tree() -> None:
    """Import the package and the test helpers from this checkout (also in a git worktree of an
    older commit, where an editable install would point at another tree)."""
    for p in (str(REPO), str(REPO / "src")):
        if p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)


_use_this_tree()

import mcpowersimpy.reporting.snapshot as _snap  # noqa: E402

SNAPSHOT_VERSION = _snap.SNAPSHOT_VERSION
Comparison = _snap.Comparison
compare_snapshots = _snap.compare_snapshots
flatten = _snap.flatten
print_comparison = _snap.print_comparison
_run_file = _snap.run_one

__all__ = ["Comparison", "compare_snapshots", "default_scenarios", "flatten", "run_one"]


def _git(*args: str) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip()


def _regression_paths() -> set[str]:
    _use_this_tree()
    from tests.regression._kpis import CASE_SETS

    return {p for _, cases in CASE_SETS.values() for p in cases.values()}


def _regression_kpis(scenario: Any, outputs: Any) -> dict[str, Any]:
    from tests.regression._kpis import compute_kpis

    return compute_kpis(scenario, outputs)


def run_one(rel: str) -> tuple[str, dict[str, Any]]:
    """Run one scenario (path relative to the repository root) and return its KPIs."""
    _use_this_tree()
    extra = _regression_kpis if rel in _regression_paths() else None
    return rel, _run_file(REPO / rel, extra)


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
    dirty = bool(_git("status", "--porcelain", "--", "src", "tests/fixtures"))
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

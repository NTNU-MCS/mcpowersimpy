"""Command line (``docs/modules/cli.md``).

    mcpowersimpy run SCENARIO [--out DIR] [--format parquet|csv]
    mcpowersimpy report RUN_DIR [--recompute-book]
    mcpowersimpy verify RUN_DIR [--scenario FILE] [--fit-evidence FILE ...] [--dt-study FILE]
                        [--strict]
    mcpowersimpy compare BASE_RUN OPT_RUN [--out DIR] [--weights FILE] [--strict]
    mcpowersimpy sweep SCENARIO --set PATH=v1,v2 [--set ...] [--mode grid|zip] [--out DIR]
                       [--jobs N] [--format parquet|csv]
    mcpowersimpy trace mission SPEC [--out FILE.csv|FILE.parquet]
    mcpowersimpy trace mcsimpy SPEC [--out FILE.csv|FILE.parquet]   (needs mcsimpy)
    mcpowersimpy examples [--copy DIR]
    mcpowersimpy reports [ROOT ...] [--out DIR] [--jobs N] [--page FILE] [--only NAME ...]
    mcpowersimpy snapshot capture [ROOT ...] --out FILE [--jobs N]
    mcpowersimpy snapshot compare OLD NEW [--rel R] [--abs A] [--by-content] [--map OLD=NEW ...]

Scenario and spec arguments are file paths or root-qualified references ``@<root>/<path>``, for
example ``@mcpowersimpy/examples/sst_vessel/sst_vessel.yaml`` (the examples shipped with the
package) or ``@<case>/...`` of an installed case pack.

``python -m mcpowersimpy SCENARIO [--out DIR] [--format ...]`` (no subcommand) and
``mcpowersimpy-run`` keep the short form of ``run``; ``mcpowersimpy-report`` is ``report``.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

COMMANDS = (
    "run",
    "report",
    "verify",
    "compare",
    "sweep",
    "trace",
    "examples",
    "reports",
    "snapshot",
)
DEFAULT_ROOTS = ("@mcpowersimpy/examples", "@mcpowersimpy/templates")


def _path(ref: str) -> Path:
    """A scenario or spec argument: a file path or ``@<root>/<path>`` (absolute path)."""
    from mcpowersimpy.config.overlay import resolve_scenario_ref

    return resolve_scenario_ref(ref)


def _run(args: argparse.Namespace) -> int:
    from mcpowersimpy.config.overlay import load_scenario_v1
    from mcpowersimpy.core.engine import run_scenario_v1
    from mcpowersimpy.io.writers import write_run

    scenario_path = _path(args.scenario)
    out_dir = Path(args.out)
    scenario = load_scenario_v1(scenario_path)
    t0 = time.perf_counter()
    outputs = run_scenario_v1(scenario)
    wall = time.perf_counter() - t0
    write_run(out_dir, scenario, outputs, scenario_path, args.format, wall)
    print(f"[mcpowersimpy] Wrote outputs to: {out_dir.resolve()}")
    return 0


def _report(args: argparse.Namespace) -> int:
    from mcpowersimpy.reporting.report_run import generate_report

    report = generate_report(Path(args.run_dir), args.recompute_book)
    print(f"[mcpowersimpy] Report written to: {report}")
    return 0


def _verify(args: argparse.Namespace) -> int:
    from mcpowersimpy.verification.folder import verify_run_dir
    from mcpowersimpy.verification.verdict import ITEM_TITLES

    ev = [Path(p) for p in args.fit_evidence] if args.fit_evidence else None
    dt = [Path(args.dt_study)] if args.dt_study else None
    scenario = _path(args.scenario) if args.scenario else None
    res = verify_run_dir(Path(args.run_dir), scenario, ev, dt)
    for k, it in res["items"].items():
        print(f"  {k} {ITEM_TITLES[k]:<13s} {it['verdict']}")
    state = "verified" if res["verified"] else "NOT verified"
    print(f"[mcpowersimpy] {res['scenario']}: {state} -> {Path(args.run_dir) / 'verify.md'}")
    return 1 if args.strict and not res["verified"] else 0


def _compare(args: argparse.Namespace) -> int:
    import yaml

    from mcpowersimpy.reporting.compare import compare_runs, write_compare

    weights = None
    if args.weights:
        weights = yaml.safe_load(Path(args.weights).read_text(encoding="utf-8")) or {}
        unknown = sorted(set(weights) - {"alpha_cyc", "alpha_rate", "beta_v", "beta_j"})
        if unknown:
            raise SystemExit(f"--weights: unknown keys {unknown}")
    res = compare_runs(args.base, args.opt, weights)
    out = Path(args.out) if args.out else Path(args.opt).parent / "compare"
    paths = write_compare(res, out)
    for name, g in res["gains"].items():
        print(f"  gain {name}: {g['gain']}")
    print(f"[mcpowersimpy] Comparison written to: {paths['md'].parent.resolve()}")
    if not res["fair"]:
        print("[mcpowersimpy] warning: the pair is not fair (compare.md)", file=sys.stderr)
        if args.strict:
            return 2
    return 0


def _sweep(args: argparse.Namespace) -> int:
    from mcpowersimpy.config.sweep import parse_set, run_sweep

    sets = [parse_set(s) for s in args.set]
    summary = run_sweep(_path(args.scenario), sets, args.out, args.mode, args.jobs, args.format)
    errors = [c for c in summary["cases"] if "error" in c]
    print(f"[mcpowersimpy] {len(summary['cases'])} cases, {len(errors)} failed -> {args.out}")
    for c in errors:
        print(f"  {c['case']}: {c['error']}", file=sys.stderr)
    return 1 if errors else 0


def _trace_mission(args: argparse.Namespace) -> int:
    from mcpowersimpy.loads.mission import load_mission_spec, write_mission

    spec = load_mission_spec(_path(args.spec))
    out = Path(args.out) if args.out else Path("outputs/traces") / f"{spec.name}.csv"
    meta = write_mission(spec, out)
    energy = ", ".join(f"{k} {v:.6g} kWh" for k, v in meta["energy_kwh"].items())
    print(f"[mcpowersimpy] Trace {out.resolve()} ({meta['rows']} rows; {energy})")
    return 0


def _trace_mcsimpy(args: argparse.Namespace) -> int:
    from mcpowersimpy.loads.mcsimpy_bridge import load_bridge_spec, write_gunnerus_trace

    spec = load_bridge_spec(_path(args.spec))
    out = Path(args.out) if args.out else Path("outputs/traces") / f"{spec.name}.csv"
    meta = write_gunnerus_trace(spec, out)
    energy = ", ".join(f"{k} {v:.6g} kWh" for k, v in meta["energy_kwh"].items())
    print(f"[mcpowersimpy] Trace {out.resolve()} ({meta['rows']} rows; {energy})")
    return 0


def _examples(args: argparse.Namespace) -> int:
    """List the examples and templates shipped with the package; ``--copy DIR`` copies them (and
    the catalog ``README.md``) for editing. The copies keep their data paths (``@generic/...``),
    so they run from anywhere."""
    import shutil

    from mcpowersimpy.core.resources import data_root

    share = data_root("mcpowersimpy")
    files = sorted(
        p for d in ("examples", "templates") for p in (share / d).rglob("*.yaml") if p.is_file()
    )
    for p in files:
        kind = "spec    " if p.name.endswith(".mission.yaml") else "scenario"
        print(f"  {kind} @mcpowersimpy/{p.relative_to(share).as_posix()}")
    if args.copy:
        dest = Path(args.copy)
        for d in ("examples", "templates"):
            shutil.copytree(share / d, dest / d, dirs_exist_ok=True)
        shutil.copy2(share / "README.md", dest / "README.md")
        print(f"[mcpowersimpy] Copied examples and templates to: {dest.resolve()}")
    return 0


def _reports(args: argparse.Namespace) -> int:
    from mcpowersimpy.reporting.batch import run_reports

    return run_reports(args.roots or list(DEFAULT_ROOTS), args.out, args.jobs, args.page, args.only)


def _snapshot_capture(args: argparse.Namespace) -> int:
    from mcpowersimpy.config.discovery import labeled_scenarios
    from mcpowersimpy.reporting import snapshot as snap

    roots = args.roots or list(DEFAULT_ROOTS)
    files = labeled_scenarios(roots)
    if not files:
        raise SystemExit(f"no scenario files below {roots}")
    result = snap.capture(files, args.jobs)
    result["roots"] = roots
    out = Path(args.out)
    snap.write(result, out)
    print("\n".join(snap.summary_line(result, out)))
    return 1 if any("error" in v for v in result["scenarios"].values()) else 0


def _snapshot_compare(args: argparse.Namespace) -> int:
    import json

    from mcpowersimpy.reporting import snapshot as snap

    old = json.loads(Path(args.old).read_text(encoding="utf-8"))
    new = json.loads(Path(args.new).read_text(encoding="utf-8"))
    mapping = dict(item.split("=", 1) for item in args.map)
    res = snap.compare_snapshots(old, new, args.rel, args.abs_tol, args.by_content, mapping)
    snap.print_comparison(
        res, snap.snapshot_label(old, str(args.old)), snap.snapshot_label(new, str(args.new))
    )
    return 0 if res.clean else 1


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mcpowersimpy",
        description="Simulate, verify and report hybrid ship power systems (docs/modules/cli.md).",
    )
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run", help="run a scenario and write the run folder")
    r.add_argument("scenario", help="schema v1 YAML scenario file")
    r.add_argument("--out", default="outputs/run", help="output folder")
    r.add_argument("--format", choices=("parquet", "csv"), default=None)
    r.set_defaults(fn=_run)
    rp = sub.add_parser("report", help="report of a run folder")
    rp.add_argument("run_dir")
    rp.add_argument("--recompute-book", action="store_true")
    rp.set_defaults(fn=_report)
    v = sub.add_parser("verify", help="D4.2 Ch. 8 verdicts of a run folder (verify.json, .md)")
    v.add_argument("run_dir")
    v.add_argument("--scenario", default=None, help="scenario file (default: the recorded one)")
    v.add_argument(
        "--fit-evidence",
        action="append",
        default=None,
        help="additional fit evidence JSON, added to the packaged generic evidence (repeatable)",
    )
    v.add_argument("--dt-study", default=None, help="dt-study record JSON")
    v.add_argument("--strict", action="store_true", help="exit code 1 if not verified")
    v.set_defaults(fn=_verify)
    c = sub.add_parser("compare", help="paired-run comparison (D4.2 Ch. 8 gains)")
    c.add_argument("base", help="baseline run folder")
    c.add_argument("opt", help="optimized run folder")
    c.add_argument("--out", default=None, help="output folder (default: <opt>/../compare)")
    c.add_argument(
        "--weights", default=None, help="YAML/JSON: alpha_cyc, alpha_rate, beta_v, beta_j"
    )
    c.add_argument("--strict", action="store_true", help="exit code 2 if the pair is not fair")
    c.set_defaults(fn=_compare)
    s = sub.add_parser("sweep", help="parameter sweep over a scenario")
    s.add_argument("scenario")
    s.add_argument("--set", action="append", required=True, help="PATH=v1,v2,... (repeatable)")
    s.add_argument("--mode", choices=("grid", "zip"), default="grid")
    s.add_argument("--out", default="outputs/sweep")
    s.add_argument("--jobs", type=int, default=1)
    s.add_argument("--format", choices=("parquet", "csv"), default=None)
    s.set_defaults(fn=_sweep)
    t = sub.add_parser("trace", help="generate a load trace (trace format v1 with sidecar)")
    tsub = t.add_subparsers(dest="generator", required=True)
    tm = tsub.add_parser("mission", help="segmented mission (Najjaran et al.)")
    tm.add_argument("spec", help="mission spec YAML")
    tm.add_argument("--out", default=None, help="trace file (default: outputs/traces/<name>.csv)")
    tm.set_defaults(fn=_trace_mission)
    tc = tsub.add_parser("mcsimpy", help="mcsimpy Gunnerus speed mission (needs mcsimpy)")
    tc.add_argument("spec", help="bridge spec YAML")
    tc.add_argument("--out", default=None, help="trace file (default: outputs/traces/<name>.csv)")
    tc.set_defaults(fn=_trace_mcsimpy)
    e = sub.add_parser("examples", help="list (and copy) the examples and templates of the package")
    e.add_argument("--copy", default=None, help="copy them to this folder for editing")
    e.set_defaults(fn=_examples)
    rr = sub.add_parser(
        "reports", help="run, verify, report and compare every scenario of the roots"
    )
    rr.add_argument("roots", nargs="*", help="folders or @root/path (default: package examples)")
    rr.add_argument("--out", default="outputs/reports")
    rr.add_argument("--jobs", type=int, default=2)
    rr.add_argument("--page", default=None, help="write a verification page (no run times)")
    rr.add_argument("--only", nargs="*", default=None, help="scenario names (file stems)")
    rr.set_defaults(fn=_reports)
    sn = sub.add_parser("snapshot", help="full-precision KPI snapshots and their comparison")
    snsub = sn.add_subparsers(dest="action", required=True)
    sc = snsub.add_parser("capture", help="run the scenarios of the roots and write a snapshot")
    sc.add_argument("roots", nargs="*", help="folders or @root/path (default: package examples)")
    sc.add_argument("--out", required=True)
    sc.add_argument("--jobs", type=int, default=4)
    sc.set_defaults(fn=_snapshot_capture)
    sm = snsub.add_parser("compare", help="compare two snapshots (exit 1 if a KPI changed)")
    sm.add_argument("old")
    sm.add_argument("new")
    sm.add_argument("--rel", type=float, default=1e-12)
    sm.add_argument("--abs", dest="abs_tol", type=float, default=0.0)
    sm.add_argument("--by-content", action="store_true", help="pair moved files by SHA-256")
    sm.add_argument("--map", action="append", default=[], metavar="OLD=NEW")
    sm.set_defaults(fn=_snapshot_compare)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] not in COMMANDS and not argv[0].startswith("-"):
        argv = ["run", *argv]  # short form: SCENARIO [--out] [--format]
    args = _parser().parse_args(argv)
    return int(args.fn(args))


def run_main() -> int:
    """``mcpowersimpy-run`` (short form of ``run``)."""
    return main(["run", *sys.argv[1:]])


def report_main() -> int:
    """``mcpowersimpy-report``."""
    return main(["report", *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())

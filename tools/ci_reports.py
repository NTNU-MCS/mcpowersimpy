"""Regenerate the KPI reports of the curated examples and templates (WP8; D4.2 Conclusion:
"continuous-integration recipes that regenerate KPI reports").

    python tools/ci_reports.py [--out outputs/ci_reports] [--jobs 2] [--page FILE] [--only NAME ...]

For every scenario under ``share/examples`` and ``share/templates``: ``mcpowersimpy run``
(run folder), ``mcpowersimpy verify`` (``verify.json``, ``verify.md``; D4.2 Ch. 8 items 1 to 6)
and ``mcpowersimpy report``; then ``mcpowersimpy compare`` for the paired runs in ``PAIRS``. Writes
``summary.md`` (verdict table, also appended to ``$GITHUB_STEP_SUMMARY`` when set) and, with
``--page``, the verification page of the repository. Exit code 1 if a scenario is not verified or
a step fails. Used by ``.github/workflows/kpi-reports.yml``.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAIRS = [
    ("sst_vessel", "sst_vessel_eems"),
    ("scale_up", "scale_up_eems"),
]
ITEMS = ("1", "2", "3", "4", "5", "6")


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "mcpowersimpy", *args], cwd=ROOT, capture_output=True, text=True
    )


def _one(args: tuple[str, str]) -> dict:
    rel, out = args
    name = Path(rel).stem
    run_dir = Path(out) / name
    if run_dir.exists():
        shutil.rmtree(run_dir)
    res: dict = {"scenario": rel, "name": name, "run_dir": run_dir.as_posix()}
    t0 = time.perf_counter()
    for step, cmd in (
        ("run", ("run", rel, "--out", str(run_dir))),
        ("verify", ("verify", str(run_dir))),
        ("report", ("report", str(run_dir))),
    ):
        p = _cli(*cmd)
        if p.returncode != 0:
            res["error"] = f"{step}: {p.stderr.strip()[-800:]}"
            return res
    res["wall_s"] = time.perf_counter() - t0
    v = json.loads((run_dir / "verify.json").read_text(encoding="utf-8"))
    res["verified"] = v["verified"]
    res["items"] = {k: v["items"][k]["verdict"] for k in ITEMS}
    rec = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    book = rec["kpis"]["book"]
    res["fuel_kg"] = book["fuel"]["total_kg"]
    res["closure_rel"] = v["items"]["2"]["closure_rel"]
    res["soc_rest_rel"] = v["items"]["2"]["soc_basis"]["rest_rel"]
    res["steps"] = rec["runtime"]["steps"]
    return res


def _scenarios(only: list[str] | None) -> list[str]:
    sys.path.insert(0, str(ROOT / "tests"))
    from scenario_discovery import EXAMPLES, TEMPLATES, discover_scenarios

    paths = [
        *discover_scenarios(EXAMPLES, recursive=True),
        *discover_scenarios(TEMPLATES, recursive=True),
    ]
    rels = sorted(Path(p).resolve().relative_to(ROOT).as_posix() for p in paths)
    return [r for r in rels if not only or Path(r).stem in only]


def _table(results: list[dict], with_times: bool) -> list[str]:
    head = (
        "| Scenario | Steps | Verified | "
        + " | ".join(f"Item {k}" for k in ITEMS)
        + " | Fuel (kg) | Closure | SoC-basis rest |"
    )
    if with_times:
        head += " Wall (s) |"
    lines = [head, "|" + "---|" * (head.count("|") - 1)]
    for r in results:
        if "error" in r:
            lines.append(f"| `{r['scenario']}` | | ERROR | {r['error'][:120]} |")
            continue
        row = (
            f"| `{r['scenario']}` | {r['steps']} | {'yes' if r['verified'] else 'NO'} | "
            + " | ".join(r["items"][k] for k in ITEMS)
            + f" | {r['fuel_kg']:.4f} | {r['closure_rel']:.2e} | {r['soc_rest_rel']:.2e} |"
        )
        if with_times:
            row += f" {r['wall_s']:.1f} |"
        lines.append(row)
    return lines


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="outputs/ci_reports")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--page", default=None, help="write the verification page (no run times)")
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rels = _scenarios(args.only)
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.jobs) as ex:
        results = list(ex.map(_one, [(r, str(out)) for r in rels]))
    by_name = {r["name"]: r for r in results}
    compares = []
    for base, opt in PAIRS:
        if (
            base in by_name
            and opt in by_name
            and "error" not in by_name[base]
            and "error" not in by_name[opt]
        ):
            cdir = out / f"compare_{base}__{opt}"
            p = _cli(
                "compare", by_name[base]["run_dir"], by_name[opt]["run_dir"], "--out", str(cdir)
            )
            compares.append((base, opt, p.returncode, cdir.as_posix()))
    lines = [
        "# KPI reports of the curated examples and templates",
        "",
        f"{len(results)} scenarios in {time.perf_counter() - t0:.0f} s. Verdicts per D4.2 Ch. 8 item: "
        "1 sequences, 2 conservation, 3 limits, 4 loss maps, 5 numerics, 6 KPI targets "
        "(`mcpowersimpy verify`).",
        "",
        *_table(results, True),
        "",
        "Paired runs (`mcpowersimpy compare`):",
        "",
        *[
            f"- {b} vs {o}: {'ok' if rc == 0 else f'exit {rc}'} (`{d}/compare.md`)"
            for b, o, rc, d in compares
        ],
    ]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    if args.page:
        page = [
            "# Verification of the curated examples and templates",
            "",
            "Generated by `python tools/ci_reports.py --page docs/verification/examples.md` "
            "(the CI recipe `.github/workflows/kpi-reports.yml` runs the same script). Each "
            "scenario is run, verified with `mcpowersimpy verify` against the D4.2 Ch. 8 "
            "'verified' list and reported (`docs/modules/verification.md`):",
            "",
            "1. sequences: no PMS alarm, timeout, rejected command or role rejection beyond the "
            "declared counts;",
            "2. conservation: max |bus residual| <= 1e-3 pu, every unit loss >= 0, terminal and "
            "SoC-basis energy closure (target 1e-9, tolerance 1e-8; closure = (E_src - E_load - "
            "E_conv + E_unserved - E_curtailed) / max(E_src, E_load) from the logged port powers);",
            "3. limits: battery SoC inside [soc_min, soc_max], DC links within tolerance, unserved "
            "and curtailed energy zero or as declared;",
            "4. loss maps: stage efficiency in (0, 1] at every step with through power, each "
            "loss-model source against the fit evidence (`@generic/efficiency/"
            "fit_evidence.json`, +-0.3 % absolute; proxies N/A);",
            "5. numerics: all channels finite, solver converged, time-step sensitivity from "
            "`@mcpowersimpy/verification/dt_study.json` (page `docs/verification/dt_study.md`);",
            "6. KPI targets: assessed with optimised strategies in T4.4 "
            "(`docs/verification/generic_eems.md`).",
            "",
            "Verdicts: PASS, FAIL, PASS (flagged) (passes with a stated limitation: proxies, "
            "per-unit curves, dt not assessed) and N/A (with the reason in `verify.md`).",
            "",
            *_table(results, False),
            "",
        ]
        Path(args.page).write_text("\n".join(page), encoding="utf-8", newline="\n")
    print("\n".join(lines))
    bad = [r for r in results if "error" in r or not r.get("verified")]
    bad_cmp = [c for c in compares if c[2] not in (0, 2)]
    return 1 if bad or bad_cmp else 0


if __name__ == "__main__":
    raise SystemExit(main())

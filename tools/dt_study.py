"""Time-step sensitivity of the curated examples (WP8; D4.2 Ch. 8 item 5).

    python tools/dt_study.py [--jobs 4] [--only NAME ...] [--render]
                             [--root DIR|@root/path] [--json FILE] [--md FILE]

For every scenario under ``share/examples`` the run is repeated at dt = 0.25, 0.5, 1 and
2 s over one horizon H (the original duration rounded down to a multiple of 2 s, so that every
dt covers the same time). The supervisor and PMS periods are held in seconds
(``every_n_steps`` = T / dt with T the original period; where T / dt is not an integer, the
period becomes dt, stated per scenario). Timeline events fire at the first step with
t >= at_s (``core/timebase.py``), so an event off the 2 s grid is up to 1 s late at dt = 2 s;
for such scenarios dt = 2 s is reported without bounds.

Metrics: fuel, H2, specific fuel (g per served kWh), total losses, SoC-corrected prime energy,
served load, final and minimum SoC per battery, unserved energy, genset starts, terminal and
SoC-basis closure. Reference: dt = 0.25 s. Bounds (dt = 0.5 and 1 s, and 2 s where the events
lie on its grid): fuel, H2 and specific fuel within 0.5 % relative, total losses within 1 %,
SoC within 0.005 absolute, closures within ``CLOSURE_TOL`` at every dt. Stochastic loads draw
one sample per step, so their realisation depends on dt; the served energy per dt is reported
and the specific fuel is the bounded fuel metric.

Writes ``docs/verification/dt_study.md`` and ``share/verification/dt_study.json`` (deterministic:
no run times). ``mcpowersimpy verify`` reads the JSON by scenario fingerprint (item 5). With
``--root`` (a folder or ``@<root>/<path>``, for example a case pack's scenarios) the study covers
that root instead, keyed by ``<root>/<relative path>``; ``--json`` and ``--md`` set the outputs
(pass the JSON to ``mcpowersimpy verify --dt-study``).
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DTS = (0.25, 0.5, 1.0, 2.0)
REF_DT = 0.25
BOUNDS = {"fuel_kg": 0.005, "h2_kg": 0.005, "specific_fuel_g_per_kwh": 0.005, "losses_kwh": 0.01}
SOC_BOUND = 0.005
OUT_MD = ROOT / "docs" / "verification" / "dt_study.md"
OUT_JSON = ROOT / "src" / "mcpowersimpy" / "share" / "verification" / "dt_study.json"


def _variant(doc: dict[str, Any], dt: float, horizon: float) -> tuple[dict[str, Any], list[str]]:
    d = copy.deepcopy(doc)
    base_dt = float(doc["runtime"]["dt_s"])
    notes = []
    d["runtime"] = {k: v for k, v in d["runtime"].items() if k not in ("steps", "duration_s")}
    d["runtime"]["dt_s"] = dt
    d["runtime"]["duration_s"] = horizon
    for key in ("supervisor", "pms"):
        block = d.get(key)
        if not block:
            continue
        period = int(block.get("every_n_steps", 1)) * base_dt
        n = period / dt
        if abs(n - round(n)) < 1e-9 and round(n) >= 1:
            block["every_n_steps"] = int(round(n))
        else:
            block["every_n_steps"] = 1
            notes.append(f"{key} period {period:g} s -> {dt:g} s")
    d["timeline"] = [e for e in d.get("timeline", []) if float(e["at_s"]) < horizon]
    return d, notes


def _metrics(path: Path, doc: dict[str, Any]) -> dict[str, Any]:
    sys.path.insert(0, str(ROOT / "src"))
    from mcpowersimpy.config.schema import validate_scenario
    from mcpowersimpy.core.engine import run_scenario_v1
    from mcpowersimpy.verification.checks import verify_run

    sc = validate_scenario(doc, base_dir=path.parent)
    out = run_scenario_v1(sc)
    b = out.summary["kpis"]["book"]
    e = b["energy"]
    served = e["load_served_kwh"]
    fuel = b["fuel"]["total_kg"]
    _, rep = verify_run(sc, out, check_unserved=False, check_curtailed=False)
    storage = b.get("storage") or {}
    gens = b.get("gensets") or {}
    return {
        "steps": sc.runtime.steps,
        "fuel_kg": fuel,
        "h2_kg": (b.get("h2") or {}).get("total_kg", 0.0),
        "specific_fuel_g_per_kwh": 1000.0 * fuel / served if served > 0.0 else 0.0,
        "losses_kwh": b["losses"]["total_kwh"],
        "prime_soc_corrected_kwh": e["prime_soc_corrected_kwh"],
        "served_kwh": served,
        "unserved_kwh": b["supply"]["unserved_kwh"],
        "soc_final": {n: v.get("soc_final") for n, v in storage.items()},
        "soc_min": {n: v.get("soc_min") for n, v in storage.items()},
        "genset_starts": sum(
            int(v.get("starts") or 0) for v in gens.values() if isinstance(v, dict)
        ),
        "closure_rel": rep["closure_rel"],
        "soc_basis_rest_rel": rep["soc_basis"]["rest_rel"],
    }


def _run_case(args: tuple[str, str, float]) -> tuple[str, float, dict[str, Any]]:
    rel, file, dt = args
    sys.path.insert(0, str(ROOT / "src"))
    from mcpowersimpy.config.overlay import load_document

    path = Path(file)
    doc = load_document(path)
    horizon = _horizon(doc)
    variant, notes = _variant(doc, dt, horizon)
    m = _metrics(path, variant)
    m["notes"] = notes
    return rel, dt, m


def _horizon(doc: dict[str, Any]) -> float:
    rt = doc["runtime"]
    dur = rt.get("duration_s")
    if dur is None:
        dur = float(rt["dt_s"]) * int(rt["steps"])
    return math.floor(float(dur) / 2.0 + 1e-9) * 2.0


def _rel(a: float, b: float) -> float:
    return abs(a - b) / abs(b) if b else (0.0 if a == b else math.inf)


def _assess(rel: str, runs: dict[float, dict[str, Any]], events_on_2s: bool) -> dict[str, Any]:
    from mcpowersimpy.verification.checks import CLOSURE_TOL

    ref = runs[REF_DT]
    rows: dict[str, Any] = {}
    fails: list[str] = []
    for dt in DTS:
        m = runs[dt]
        dev = {k: _rel(m[k], ref[k]) for k in BOUNDS}
        dsoc = max(
            [abs((m["soc_final"].get(n) or 0) - (v or 0)) for n, v in ref["soc_final"].items()]
            + [abs((m["soc_min"].get(n) or 0) - (v or 0)) for n, v in ref["soc_min"].items()]
            + [0.0]
        )
        bounded = dt != REF_DT and (dt <= 1.0 or events_on_2s)
        ok_closure = (
            abs(m["closure_rel"]) <= CLOSURE_TOL and abs(m["soc_basis_rest_rel"]) <= CLOSURE_TOL
        )
        if not ok_closure:
            fails.append(f"dt {dt:g}: closure")
        if bounded:
            fails += [f"dt {dt:g}: {k} {100 * dev[k]:.3f} %" for k in BOUNDS if dev[k] > BOUNDS[k]]
            if dsoc > SOC_BOUND:
                fails.append(f"dt {dt:g}: SoC {dsoc:.4f}")
        rows[f"{dt:g}"] = {**m, "dev": dev, "dsoc": dsoc, "bounded": bounded}
    summary = _summary(rows, events_on_2s)
    return {"verdict": "FAIL" if fails else "PASS", "fails": fails, "summary": summary, "dt": rows}


def _summary(rows: dict[str, Any], events_on_2s: bool) -> str:
    worst = max(
        (r["dev"]["specific_fuel_g_per_kwh"] for r in rows.values() if r["bounded"]), default=0.0
    )
    return f"specific fuel within {100 * worst:.2g} % of dt 0.25 s" + (
        " for dt <= 2 s"
        if events_on_2s
        else " for dt <= 1 s; dt 2 s without bounds (events off the 2 s grid)"
    )


def _scenarios(only: list[str] | None) -> list[Path]:
    sys.path.insert(0, str(ROOT / "tests"))
    from scenario_discovery import EXAMPLES, discover_scenarios

    paths = sorted(Path(p).resolve() for p in discover_scenarios(EXAMPLES, recursive=True))
    return [p for p in paths if not only or p.stem in only]


def _md(res: dict[str, Any]) -> str:
    L = [
        "# Time-step sensitivity of the curated examples",
        "",
        "Generated by `tools/dt_study.py` (D4.2 Ch. 8 item 5; method in the tool docstring). Runs at "
        "dt = 0.25, 0.5, 1 and 2 s over a common horizon (a multiple of 2 s); reference dt = 0.25 s. "
        "Bounds for dt = 0.5 and 1 s, and for 2 s where every timeline event lies on the 2 s grid: "
        "fuel, H2 and specific fuel (g per served kWh) within 0.5 %, total losses within 1 %, SoC "
        "within 0.005 absolute; terminal and SoC-basis closure within 1e-8 at every dt. Events "
        "fire at the first step with t >= at_s, so at dt = 2 s an event at an odd second is up to "
        "1 s late. Stochastic loads draw one sample per step (realisation depends on dt).",
        "",
        "| Scenario | Verdict | dt (s) | Steps | Fuel (kg) | Specific fuel (g/kWh) | Losses (kWh) | Served (kWh) | SoC final | Starts | Dev. fuel / spec. / losses (%) | Closure | Notes |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for rel, r in res["scenarios"].items():
        for dt, m in r["dt"].items():
            socs = ", ".join(f"{v:.5f}" for v in m["soc_final"].values()) or "-"
            dev = m["dev"]
            devs = (
                f"{100 * dev['fuel_kg']:.2e} / {100 * dev['specific_fuel_g_per_kwh']:.2e} / "
                f"{100 * dev['losses_kwh']:.2e}"
                + ("" if m["bounded"] or dt == "0.25" else " (no bound)")
            )
            L.append(
                f"| {Path(rel).stem if dt == '0.25' else ''} | {r['verdict'] if dt == '0.25' else ''} "
                f"| {dt} | {m['steps']} | {m['fuel_kg']:.4f} | {m['specific_fuel_g_per_kwh']:.4f} "
                f"| {m['losses_kwh']:.4f} | {m['served_kwh']:.4f} | {socs} | {m['genset_starts']} "
                f"| {devs} | {m['closure_rel']:.2e} | {'; '.join(m['notes'])} |"
            )
    fails = {rel: r["fails"] for rel, r in res["scenarios"].items() if r["fails"]}
    L += [
        "",
        "Result: "
        + ("all scenarios within the bounds." if not fails else f"outside the bounds: {fails}"),
    ]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Time-step sensitivity of the curated examples (D4.2 Ch. 8 item 5)."
    )
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", nargs="*", default=None)
    ap.add_argument("--render", action="store_true", help="only re-render the page from the JSON")
    ap.add_argument(
        "--root", default=None, help="scenario folder or @root/path (default: examples)"
    )
    ap.add_argument("--json", type=Path, default=OUT_JSON, help="dt-study record (JSON)")
    ap.add_argument("--md", type=Path, default=OUT_MD, help="dt-study page (Markdown)")
    args = ap.parse_args()
    out_json, out_md = args.json, args.md
    if args.render:  # page and summaries from the stored results (no runs)
        res = json.loads(out_json.read_text(encoding="utf-8"))
        for r in res["scenarios"].values():
            r["summary"] = _summary(r["dt"], r["dt"]["2"]["bounded"])
        out_json.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8", newline="\n")
        out_md.write_text(_md(res), encoding="utf-8", newline="\n")
        return
    sys.path.insert(0, str(ROOT / "src"))
    from mcpowersimpy.config.overlay import load_document
    from mcpowersimpy.verification.verdict import chain_fingerprint

    if args.root:
        from mcpowersimpy.config.discovery import labelled_scenarios

        keyed = {k: p for k, p in labelled_scenarios([args.root]).items()}
        keyed = {k: p for k, p in keyed.items() if not args.only or p.stem in args.only}
    else:
        keyed = {p.relative_to(ROOT).as_posix(): p for p in _scenarios(args.only)}
    paths = list(keyed.values())
    cases = [(k, str(p), dt) for k, p in keyed.items() for dt in DTS]
    t0 = time.perf_counter()
    with ProcessPoolExecutor(args.jobs) as ex:
        out = list(ex.map(_run_case, cases))
    runs: dict[str, dict[float, Any]] = {}
    for rel, dt, m in out:
        runs.setdefault(rel, {})[dt] = m
    res: dict[str, Any] = {
        "schema": 1,
        "dts": list(DTS),
        "reference_dt": REF_DT,
        "bounds": {**BOUNDS, "soc_abs": SOC_BOUND},
        "scenarios": {},
    }
    for rel, p in keyed.items():
        doc = load_document(p)
        on2 = all(
            abs(float(e["at_s"]) / 2.0 - round(float(e["at_s"]) / 2.0)) < 1e-9
            for e in doc.get("timeline", [])
        )
        res["scenarios"][rel] = {"sha256": chain_fingerprint(p), **_assess(rel, runs[rel], on2)}
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(res, indent=1) + "\n", encoding="utf-8", newline="\n")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(_md(res), encoding="utf-8", newline="\n")
    print(f"{len(paths)} scenarios x {len(DTS)} dt in {time.perf_counter() - t0:.0f} s -> {out_md}")
    for rel, r in res["scenarios"].items():
        print(f"  {Path(rel).stem}: {r['verdict']} ({r['summary']}) {r['fails']}")


if __name__ == "__main__":
    main()

"""Paired-run comparison (WP5; D4.2 Ch. 8; ``docs/modules/cli.md``).

``compare_books(base, opt, weights)`` forms the D4.2 gains from two KPI books (``kpis.book``):

    Gain_energy    = 1 - E_prime,opt / E_prime,base   (also on the SoC-corrected prime energy)
    Gain_fuel      = 1 - m_fuel,opt / m_fuel,base
    Gain_H2        = 1 - m_H2,opt / m_H2,base
    Gain_CO2       = 1 - m_CO2,opt / m_CO2,base
    Gain_BESS_life = 1 - Aging_opt / Aging_base,   Aging = sum over batteries of
                     alpha_cyc EFC + alpha_rate mean|C|
    Gain_FC_life   = 1 - Degrad_opt / Degrad_base, Degrad = sum over fuel cells of
                     beta_v V_decay + beta_j Phi_J

A gain is None when the baseline value is 0 or a weight set is missing (the aging and degradation
inputs EFC, mean|C|, V_decay and Phi_J are listed side by side in any case). ``compare_runs``
reads two run folders, checks that the pair is fair (same dt and steps, load demand equal to
1e-9 relative, same load data files, end SoC difference reported) and lists every numeric book
KPI with base, opt, difference and relative difference. The gains depend only on the books, so
the table regenerated from the run folders equals the in-memory gains bit for bit.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

GAIN_KEYS = (
    ("energy", ("energy", "prime_kwh")),
    ("energy_soc_corrected", ("energy", "prime_soc_corrected_kwh")),
    ("fuel", ("fuel", "total_kg")),
    ("h2", ("h2", "total_kg")),
    ("co2", ("emissions", "co2", "kg")),
)
WEIGHT_KEYS = ("alpha_cyc", "alpha_rate", "beta_v", "beta_j")


def _get(d: dict[str, Any], path: tuple[str, ...]) -> Any:
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def gain(base: float | None, opt: float | None) -> float | None:
    if base is None or opt is None or base == 0.0:
        return None
    return 1.0 - opt / base


def aging(book: dict[str, Any], w: dict[str, float] | None) -> float | None:
    if w is None:
        return None
    parts = [
        w["alpha_cyc"] * s["efc"] + w["alpha_rate"] * s["mean_abs_c_rate"]
        for s in book.get("storage", {}).values()
        if "efc" in s and "mean_abs_c_rate" in s
    ]
    return math.fsum(parts) if parts else None


def degrad(book: dict[str, Any], w: dict[str, float] | None) -> float | None:
    if w is None:
        return None
    parts = [
        w["beta_v"] * f["v_decay_v_per_ah"] + w["beta_j"] * f["phi_j"]
        for f in book.get("fuel_cells", {}).values()
        if f.get("v_decay_v_per_ah") is not None and f.get("phi_j") is not None
    ]
    return math.fsum(parts) if parts else None


def compare_books(
    base: dict[str, Any], opt: dict[str, Any], weights: dict[str, float] | None = None
) -> dict[str, Any]:
    """Gains and the aging and degradation inputs of two KPI books."""
    w = None if weights is None else {k: float(weights.get(k, 0.0)) for k in WEIGHT_KEYS}
    gains: dict[str, Any] = {}
    for name, path in GAIN_KEYS:
        b, o = _get(base, path), _get(opt, path)
        gains[name] = {"base": b, "opt": o, "gain": gain(b, o)}
    a_b, a_o = aging(base, w), aging(opt, w)
    d_b, d_o = degrad(base, w), degrad(opt, w)
    gains["bess_life"] = {"base": a_b, "opt": a_o, "gain": gain(a_b, a_o)}
    gains["fc_life"] = {"base": d_b, "opt": d_o, "gain": gain(d_b, d_o)}
    side: dict[str, Any] = {"storage": {}, "fuel_cells": {}}
    for sect, keys in (
        ("storage", ("efc", "mean_abs_c_rate", "throughput_ah", "soc_final", "dsoh")),
        ("fuel_cells", ("v_decay_v_per_ah", "phi_j", "dv_v", "k_eol_used", "h2_kg")),
    ):
        for unit in sorted(set(base.get(sect, {})) | set(opt.get(sect, {}))):
            side[sect][unit] = {
                k: {
                    "base": base.get(sect, {}).get(unit, {}).get(k),
                    "opt": opt.get(sect, {}).get(unit, {}).get(k),
                }
                for k in keys
            }
    return {"weights": w, "gains": gains, "health_inputs": side}


def _flat(d: Any, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flat(v, f"{prefix}.{k}" if prefix else str(k)))
    elif isinstance(d, (int, float)) and not isinstance(d, bool):
        out[prefix] = float(d)
    return out


def _load(run_dir: Path) -> dict[str, Any]:
    rec = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if "book" not in rec.get("kpis", {}):
        from mcpowersimpy.kpi.book import from_run

        rec.setdefault("kpis", {})["book"] = from_run(run_dir)
    return rec


def _load_files(rec: dict[str, Any]) -> set[tuple[str, str]]:
    consumers = {u["name"] for u in rec.get("units", []) if u["category"] == "consumer"}
    return {
        (e["unit"], e.get("sha256", ""))
        for e in rec.get("provenance", [])
        if e.get("unit") in consumers
    }


def fairness(base: dict[str, Any], opt: dict[str, Any]) -> list[dict[str, Any]]:
    """Checks that the two runs see the same loads and time base."""
    out = []
    rb, ro = base["runtime"], opt["runtime"]
    out.append(
        {
            "check": "same dt and steps",
            "ok": rb["dt_s"] == ro["dt_s"] and rb["steps"] == ro["steps"],
            "detail": f"{rb['dt_s']} s x {rb['steps']} vs {ro['dt_s']} s x {ro['steps']}",
        }
    )
    db = base["kpis"]["book"].get("energy", {}).get("load_demand_kwh")
    do = opt["kpis"]["book"].get("energy", {}).get("load_demand_kwh")
    ok = db is not None and do is not None and abs(db - do) <= 1e-9 * max(abs(db), abs(do), 1e-12)
    out.append({"check": "load demand equal (rel 1e-9)", "ok": ok, "detail": f"{db} vs {do} kWh"})
    fb, fo = _load_files(base), _load_files(opt)
    out.append(
        {
            "check": "same load data files (SHA-256)",
            "ok": fb == fo,
            "detail": f"{len(fb)} files" if fb == fo else f"{sorted(fb ^ fo)}",
        }
    )
    sb = base["kpis"]["book"].get("storage", {})
    so = opt["kpis"]["book"].get("storage", {})
    for unit in sorted(set(sb) & set(so)):
        a, b = sb[unit].get("soc_final"), so[unit].get("soc_final")
        if a is not None and b is not None:
            out.append(
                {
                    "check": f"end SoC {unit} (information)",
                    "ok": True,
                    "detail": f"{a:.6f} vs {b:.6f} (difference {b - a:+.6f}); see the "
                    "SoC-corrected energy gain",
                }
            )
    return out


def compare_runs(
    base_dir: Path | str, opt_dir: Path | str, weights: dict[str, float] | None = None
) -> dict[str, Any]:
    base_dir, opt_dir = Path(base_dir), Path(opt_dir)
    base, opt = _load(base_dir), _load(opt_dir)
    bb, bo = base["kpis"]["book"], opt["kpis"]["book"]
    res = compare_books(bb, bo, weights)
    fb, fo = _flat(bb), _flat(bo)
    table = []
    for key in sorted(set(fb) | set(fo)):
        if key in ("book_version", "rows", "dt_s"):
            continue
        a, b = fb.get(key), fo.get(key)
        diff = None if a is None or b is None else b - a
        rel = None if diff is None or a == 0.0 else diff / abs(a)
        table.append({"kpi": key, "base": a, "opt": b, "diff": diff, "rel_diff": rel})
    checks = fairness(base, opt)
    return {
        "base": {"dir": str(base_dir), "scenario": base["scenario"]["name"]},
        "opt": {"dir": str(opt_dir), "scenario": opt["scenario"]["name"]},
        "fair": all(c["ok"] for c in checks),
        "fairness": checks,
        **res,
        "table": table,
    }


def _f(x: Any) -> str:
    if x is None:
        return "n/a"
    return f"{x:.6g}" if isinstance(x, float) else str(x)


def write_compare(result: dict[str, Any], out_dir: Path | str) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {"json": out_dir / "compare.json", "csv": out_dir / "compare.csv"}
    paths["json"].write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with paths["csv"].open("w", encoding="utf-8", newline="") as f:
        wr = csv.writer(f)
        wr.writerow(["kpi", "base", "opt", "diff", "rel_diff"])
        for r in result["table"]:
            wr.writerow(
                [
                    r["kpi"],
                    *(
                        repr(r[k]) if r[k] is not None else ""
                        for k in ("base", "opt", "diff", "rel_diff")
                    ),
                ]
            )
    L = [
        f"# Paired runs: {result['base']['scenario']} (baseline) vs {result['opt']['scenario']}",
        "",
    ]
    if not result["fair"]:
        L += ["**Warning: the pair is not fair (see the checks below).**", ""]
    L += ["| Check | OK | Detail |", "|---|---|---|"]
    L += [f"| {c['check']} | {c['ok']} | {c['detail']} |" for c in result["fairness"]]
    L += [
        "",
        "## Gains (D4.2 Ch. 8)",
        "",
        "| Gain | Baseline | Optimised | Gain |",
        "|---|---|---|---|",
    ]
    for name, g in result["gains"].items():
        L.append(f"| {name} | {_f(g['base'])} | {_f(g['opt'])} | {_f(g['gain'])} |")
    w = result["weights"]
    L += ["", f"Weights: {w if w else 'none (aging and degradation gains n/a)'}.", ""]
    for sect, units in result["health_inputs"].items():
        for unit, vals in units.items():
            L += [f"### {sect}: {unit}", "", "| KPI | Baseline | Optimised |", "|---|---|---|"]
            L += [f"| {k} | {_f(v['base'])} | {_f(v['opt'])} |" for k, v in vals.items()]
            L.append("")
    L += [f"All {len(result['table'])} numeric KPIs of the books: `compare.csv`."]
    paths["md"] = out_dir / "compare.md"
    paths["md"].write_text("\n".join(L) + "\n", encoding="utf-8")
    return paths

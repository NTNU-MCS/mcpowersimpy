"""Run report from a run folder (WP5 rework; package review S4; ``docs/modules/cli.md``).

``generate_report(run_dir)`` reads ``run.json`` and the time series (Parquet or CSV) of a v1 run
folder and writes ``run_dir/report/``:

- ``kpi_report.md``: run information, the D4.2 verification checks, energy and fuel, emissions,
  power flow per stage, storage, fuel cells, gensets, supply and compliance, PMS, EEMS, costs;
- ``power_flow_report.{csv,md}``: one row per unit (energy in and out, loss, efficiency, share);
- ``event_log.{csv,md}``: timeline and EEMS events, PMS plant operations, the state-machine log
  (``pms_events``) and the lifecycle transitions, merged by time with their source;
- ``plots/*.png``.

The figures come from the KPI book (``kpis.book``); for a run folder written before WP5 the book
is recomputed from the logged channels (``kpi.book.from_run``; marked in the report). Units are
selected by category and type from the run record, never by name. Plots use the logged channels
and are skipped when a channel is not logged.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")  # the report only writes files; no GUI backend (Tk) is needed
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from mcpowersimpy.io.writers import read_timeseries
from mcpowersimpy.kpi.book import FC_TYPES, GENSET_TYPES, PMS_STATES, from_run

RESIDUAL_TOL_PU = 1.0e-3  # D4.2 Ch. 8 verification target
J_PER_KWH = 3.6e6


# -- reading -------------------------------------------------------------------------------------


def read_run(run_dir: Path, recompute_book: bool = False) -> tuple[dict[str, Any], Any, str]:
    """Run record, time series and the source of the book (``engine`` or ``recomputed``)."""
    run_path = run_dir / "run.json"
    if not run_path.exists():
        raise FileNotFoundError(
            f"no run.json in {run_dir} (v1 run folders only; v0.1 folders: tag v0.1-dewatra)"
        )
    rec = json.loads(run_path.read_text(encoding="utf-8"))
    df = read_timeseries(run_dir / (rec.get("logging", {}).get("file") or "timeseries.parquet"))
    kpis = rec.setdefault("kpis", {})
    source = "engine"
    if recompute_book or "book" not in kpis:
        kpis["book"] = from_run(run_dir)
        exact = kpis["book"]["recomputed"]["exact"]
        source = (
            "recomputed (exact)" if exact else "recomputed (approximate: profile or decimation)"
        )
    return rec, df, source


def _units(rec: dict[str, Any], *, category: str | None = None, types=None) -> list[dict]:
    out = []
    for u in rec.get("units", []):
        if category is not None and u["category"] != category:
            continue
        if types is not None and u["type"] not in types:
            continue
        out.append(u)
    return out


def _fmt(x: Any, digits: int = 6) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, bool):
        return str(x)
    if isinstance(x, (int, np.integer)):
        return str(int(x))
    if isinstance(x, float):
        if math.isnan(x):
            return "n/a"
        return f"{x:.{digits}f}" if abs(x) < 1e6 else f"{x:.{digits}g}"
    return str(x)


def _table(header: list[str], rows: list[list[Any]], digits: int = 6) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_fmt(c, digits) for c in r) + " |" for r in rows]
    return lines


def _dt_rows(rec: dict[str, Any]) -> float:
    return float(rec["runtime"]["dt_s"]) * int(rec.get("logging", {}).get("decimation", 1) or 1)


# -- power flow ----------------------------------------------------------------------------------


def power_flow(rec: dict[str, Any], df: pd.DataFrame) -> pd.DataFrame:
    """One row per unit: energy into and out of the unit at its ports (direction-free sums of
    the logged port powers), loss and efficiency from the book (genset efficiency on the air-gap
    power)."""
    dt = _dt_rows(rec)
    stages = rec["kpis"]["book"].get("losses", {}).get("stages", {})
    rows = []
    for u in rec.get("units", []):
        cols = [f"unit.{u['name']}.{p}.P_W" for p in u["ports"]]
        e_in = e_out = math.nan
        if all(c in df.columns for c in cols):
            pm = df[cols].to_numpy(dtype=float)
            e_in = float(np.sum(np.maximum(pm, 0.0))) * dt / J_PER_KWH
            e_out = float(np.sum(np.maximum(-pm, 0.0))) * dt / J_PER_KWH
        st = stages.get(u["name"], {})
        rows.append(
            {
                "unit": u["name"],
                "type": u["type"],
                "category": u["category"],
                "energy_in_kwh": e_in,
                "energy_out_kwh": e_out,
                "loss_kwh": st.get("kwh", math.nan),
                "efficiency": st.get("eta"),
                "loss_share": st.get("share"),
            }
        )
    return pd.DataFrame(rows)


# -- event log -----------------------------------------------------------------------------------


def event_log(rec: dict[str, Any]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for e in rec.get("events", []):
        detail = {
            k: v
            for k, v in e.items()
            if k not in ("t_s", "action", "source", "unit", "accepted", "reason")
        }
        rows.append(
            {
                "t_s": e.get("t_s"),
                "source": e.get("source", "timeline"),
                "kind": e.get("action", ""),
                "unit": e.get("unit") or e.get("tie") or e.get("sequence") or "",
                "detail": json.dumps(detail, sort_keys=True) if detail else "",
                "accepted": e.get("accepted"),
                "reason": e.get("reason", ""),
            }
        )
    for e in rec.get("pms_events", []):
        rows.append(
            {
                "t_s": e.get("t_s"),
                "source": "pms_fsm",
                "kind": f"{e.get('from')} -> {e.get('to')}",
                "unit": e.get("sequence") or "",
                "detail": f"{e.get('part', '')} {e.get('step', '')}".strip(),
                "accepted": True,
                "reason": e.get("cause", ""),
            }
        )
    for e in rec.get("lifecycle_events", []):
        kind = f"{e.get('from')} -> {e.get('to')}"
        if "to_label" in e:
            kind += f" ({e.get('from_label')} -> {e.get('to_label')})"
        rows.append(
            {
                "t_s": e.get("t_s"),
                "source": "lifecycle",
                "kind": kind,
                "unit": e.get("unit", ""),
                "detail": "",
                "accepted": True,
                "reason": e.get("cause", ""),
            }
        )
    df = pd.DataFrame(
        rows, columns=["t_s", "source", "kind", "unit", "detail", "accepted", "reason"]
    )
    return df.sort_values("t_s", kind="stable").reset_index(drop=True)


# -- plots ---------------------------------------------------------------------------------------


def _save(fig: Any, path: Path) -> None:
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def _lines(t: np.ndarray, series: dict[str, np.ndarray], path: Path, ylabel: str, title: str):
    if not series:
        return None
    fig, ax = plt.subplots(figsize=(10, 4.5))
    for label, y in series.items():
        ax.plot(t, y, label=label, linewidth=1.0, drawstyle="steps-post")
    ax.set_xlabel("time (s)")
    ax.set_ylabel(ylabel)
    ax.set_title(title)
    ax.grid(True, alpha=0.3)
    if len(series) <= 12:
        ax.legend(fontsize=8)
    _save(fig, path)
    return path


def _p_out(df: pd.DataFrame, u: dict[str, Any]) -> np.ndarray | None:
    cols = [f"unit.{u['name']}.{p}.P_W" for p in u["ports"]]
    if not all(c in df.columns for c in cols):
        return None
    return -df[cols].to_numpy(dtype=float).sum(axis=1)


def make_plots(rec: dict[str, Any], df: pd.DataFrame, plots: Path) -> list[Path]:
    plots.mkdir(parents=True, exist_ok=True)
    t = df["t_s"].to_numpy(dtype=float)
    dt = _dt_rows(rec)
    out: list[Path | None] = []
    supply: dict[str, np.ndarray] = {}
    load = np.zeros(len(df))
    have_load = False
    for u in rec.get("units", []):
        p = _p_out(df, u)
        if p is None:
            continue
        if u["category"] == "consumer":
            load += -p
            have_load = True
        elif u["category"] in ("producer", "storage"):
            supply[f"{u['name']} ({u['type']})"] = p / 1e3
    if have_load:
        supply = {"load (sum of consumers)": load / 1e3, **supply}
    out.append(_lines(t, supply, plots / "load_and_supply.png", "kW", "Load and supply"))
    storage = {}
    soc = {}
    for u in _units(rec, category="storage"):
        p = _p_out(df, u)
        if p is not None:
            storage[u["name"]] = p / 1e3
        c = f"unit.{u['name']}.soc"
        if c in df.columns:
            soc[u["name"]] = df[c].to_numpy(dtype=float)
    out.append(_lines(t, storage, plots / "storage_power.png", "kW (discharge > 0)", "Storage"))
    out.append(_lines(t, soc, plots / "storage_soc.png", "SoC (-)", "State of charge"))
    losses = {
        u["name"]: df[f"unit.{u['name']}.P_loss_W"].to_numpy(dtype=float) / 1e3
        for u in rec.get("units", [])
        if f"unit.{u['name']}.P_loss_W" in df.columns
    }
    out.append(_lines(t, losses, plots / "losses.png", "kW", "Unit losses"))
    res = {
        c.split(".")[1]: df[c].to_numpy(dtype=float)
        for c in df.columns
        if c.endswith(".p_residual_pu")
    }
    out.append(_lines(t, res, plots / "bus_residuals.png", "pu", "Bus power residuals"))
    sysc = {
        label: df[c].to_numpy(dtype=float) / 1e3
        for label, c in (
            ("unserved", "system.unserved_power_w"),
            ("curtailed", "system.curtailed_power_w"),
            ("clipped", "system.clipped_power_w"),
        )
        if c in df.columns
    }
    out.append(
        _lines(t, sysc, plots / "supply_shortfall.png", "kW", "Unserved, curtailed, clipped")
    )
    volts = {
        c.split(".")[1]: df[c].to_numpy(dtype=float)
        for c in df.columns
        if c.endswith(".v_pu") and c.startswith("bus.")
    }
    out.append(_lines(t, volts, plots / "bus_voltages.png", "pu", "Bus voltages"))
    flags: dict[str, np.ndarray] = {}
    for u in rec.get("units", []):
        cols = [c for c in df.columns if c.startswith(f"unit.{u['name']}.flag_")]
        if cols:
            n = (df[cols].to_numpy(dtype=float) > 0.5).sum(axis=1)
            if n.any():
                flags[u["name"]] = n
    out.append(_lines(t, flags, plots / "limit_flags.png", "active flags", "Limit flags"))
    cum: dict[str, np.ndarray] = {}
    for label, metric, units in (
        ("fuel (kg)", "fuel_flow_kg_s", _units(rec, types=GENSET_TYPES)),
        ("CO2 (kg)", "co2_flow_kg_s", _units(rec, types=GENSET_TYPES)),
        ("H2 (kg)", "mdot_h2_kg_s", _units(rec, types=FC_TYPES)),
    ):
        cols = [
            f"unit.{u['name']}.{metric}"
            for u in units
            if f"unit.{u['name']}.{metric}" in df.columns
        ]
        if cols:
            cum[label] = np.cumsum(df[cols].to_numpy(dtype=float).sum(axis=1)) * dt
    out.append(
        _lines(t, cum, plots / "cumulative_fuel_co2_h2.png", "kg", "Cumulative fuel, CO2, H2")
    )
    pms: dict[str, np.ndarray] = {}
    if "pms.state" in df.columns:
        pms["state machine (0 IDLE .. 4 FAULT)"] = df["pms.state"].to_numpy(dtype=float)
    for u in rec.get("units", []):
        c = f"unit.{u['name']}.lc_state"
        if c in df.columns and u["type"] in GENSET_TYPES + FC_TYPES:
            pms[f"{u['name']} lifecycle (3 RUN)"] = df[c].to_numpy(dtype=float)
    out.append(_lines(t, pms, plots / "pms_states.png", "state code", "PMS and lifecycle states"))
    eems = {
        c: df[c].to_numpy(dtype=float) for c in df.columns if c.startswith(("supervisor.", "meas."))
    }
    out.append(
        _lines(t, eems, plots / "eems_signals.png", "value", "EEMS metrics and measured signals")
    )
    book = rec["kpis"]["book"]
    e = book.get("energy", {})
    bars = {
        "prime": e.get("prime_kwh"),
        "served": e.get("load_served_kwh"),
        "losses": book.get("losses", {}).get("total_kwh"),
        "stored change": e.get("storage_delta_kwh"),
    }
    bars = {k: v for k, v in bars.items() if v is not None}
    if bars:
        fig, ax = plt.subplots(figsize=(7, 4))
        ax.bar(list(bars), list(bars.values()))
        ax.set_ylabel("kWh")
        ax.set_title("Energy summary")
        _save(fig, plots / "energy_summary.png")
        out.append(plots / "energy_summary.png")
    stages = book.get("losses", {}).get("stages", {})
    if stages:
        names = sorted(stages, key=lambda n: -stages[n]["kwh"])
        fig, ax = plt.subplots(figsize=(9, 4))
        ax.bar(names, [stages[n]["kwh"] for n in names])
        ax.set_ylabel("kWh")
        ax.set_title("Loss per stage")
        ax.tick_params(axis="x", rotation=45)
        _save(fig, plots / "stage_losses.png")
        out.append(plots / "stage_losses.png")
    return [p for p in out if p is not None]


# -- report --------------------------------------------------------------------------------------


def _checks(rec: dict[str, Any]) -> list[list[Any]]:
    k = rec["kpis"]
    res = k.get("max_abs_bus_residual_pu")
    rows = [
        [
            "max bus residual <= 1e-3 pu",
            res,
            "PASS" if res is not None and res <= RESIDUAL_TOL_PU else "FAIL",
        ],
        [
            "unserved energy (kWh)",
            k.get("total_unserved_energy_kwh"),
            "PASS" if not k.get("total_unserved_energy_kwh") else "CHECK",
        ],
        [
            "non-converged steps",
            k.get("nonconverged_steps"),
            "PASS" if not k.get("nonconverged_steps") else "FAIL",
        ],
        [
            "unit flow problems (loss < 0, non-finite)",
            k.get("loss_problem_steps"),
            "PASS" if not k.get("loss_problem_steps") else "FAIL",
        ],
    ]
    return rows


def _genset_models(rec: dict[str, Any]) -> list[str]:
    """Loss model, fuel power basis and ratings per genset (run record ``ratings``), so a
    lossless generator (loss model ``none``, P_int = D) is visible in the report."""
    rows = []
    for u in _units(rec, types=GENSET_TYPES):
        r = u.get("ratings", {})
        if "loss_model" not in r:  # run records before WP7
            continue
        rows.append(
            [
                u["name"],
                r["loss_model"],
                r.get("fuel_power_basis"),
                r.get("s_rating_va"),
                r.get("engine_rated_power_w", "n/a"),
            ]
        )
    if not rows:
        return []
    head = ["Unit", "loss_model", "fuel_power_basis", "s_rating_va", "engine_rated_power_w"]
    return ["Genset models (run record):", ""] + _table(head, rows) + [""]


def write_kpi_report(
    rec: dict[str, Any],
    flow: pd.DataFrame,
    events: pd.DataFrame,
    plots: list[Path],
    path: Path,
    source: str,
) -> None:
    book = rec["kpis"]["book"]
    rt = rec["runtime"]
    lg = rec.get("logging", {})
    git = rec.get("git") or {}
    L: list[str] = [f"# Run report: {rec['scenario']['name']}", ""]
    L += _table(
        ["Item", "Value"],
        [
            ["created (UTC)", rec.get("created_utc")],
            [
                "git commit",
                (git.get("commit") or "n/a")[:12] + (" (dirty)" if git.get("dirty") else ""),
            ],
            [
                "dt (s), steps, duration (s)",
                f"{rt['dt_s']}, {rt['steps']}, {rt['dt_s'] * rt['steps']:g}",
            ],
            ["seed", rt.get("seed")],
            ["log profile, decimation", f"{lg.get('profile')}, {lg.get('decimation')}"],
            ["run record version", rec.get("record_version")],
            ["KPI book", source],
        ],
    )
    checks = _checks(rec)
    status = "PASS" if all(r[2] == "PASS" for r in checks) else "CHECK"
    L += ["", f"## Checks (D4.2 Ch. 8): {status}", ""]
    L += _table(["Check", "Value", "Result"], checks, 9)
    vpath = path.parent.parent / "verify.json"
    if vpath.exists():  # written by `mcpowersimpy verify` (WP8)
        from mcpowersimpy.verification.verdict import ITEM_TITLES

        ver = json.loads(vpath.read_text(encoding="utf-8"))
        state = "verified" if ver.get("verified") else "NOT verified"
        L += ["", f"## Verification (D4.2 Ch. 8 'verified' list): {state}", ""]
        L += _table(
            ["Item", "Verdict", "Basis"],
            [
                [f"{k} {ITEM_TITLES.get(k, '')}", it["verdict"], "; ".join(it["reasons"])]
                for k, it in ver["items"].items()
            ],
        )
        L += ["", "Per-unit loss-map verdicts: `verify.md` in the run folder."]
    e, f, h2, em = (
        book.get("energy", {}),
        book.get("fuel", {}),
        book.get("h2", {}),
        book.get("emissions", {}),
    )
    fc_out = sum(
        e.get("sources", {}).get(u["name"], {}).get("out_kwh", 0.0)
        for u in _units(rec, types=FC_TYPES)
    )
    rows = [
        ["Prime energy (kWh)", e.get("prime_kwh")],
        ["Prime energy, SoC-corrected (kWh)", e.get("prime_soc_corrected_kwh")],
        ["Stored-energy change (kWh)", e.get("storage_delta_kwh")],
        ["Load energy served (kWh)", e.get("load_served_kwh")],
        ["Load energy demanded (kWh)", e.get("load_demand_kwh")],
        ["Total fuel consumed (kg)", f.get("total_kg")],
        ["Fuel energy, LHV (kWh)", f.get("energy_kwh")],
        ["Fuel-cell electrical output (kWh)", fc_out],
        ["Total hydrogen consumed (kg)", h2.get("total_kg")],
        ["CO2 (kg)", em.get("co2", {}).get("kg")],
        ["CO2 per kWh served (g/kWh)", em.get("co2", {}).get("g_per_kwh_served")],
    ]
    if "nox" in em:
        rows.append(["NOx (kg)", em["nox"]["kg"]])
    L += ["", "## Energy, fuel and emissions", ""] + _table(["KPI", "Value"], rows)
    if f.get("units"):
        L += ["", "Fuel per genset:", ""]
        L += _table(
            ["Unit", "Fuel", "kg", "mean SFOC (g/kWh)"],
            [[n, v["fuel"], v["kg"], v["sfoc_mean_g_per_kwh"]] for n, v in f["units"].items()],
        )
    L += ["", "## Power flow per stage", ""]
    L += _table(
        [
            "Unit",
            "Type",
            "Category",
            "E_in (kWh)",
            "E_out (kWh)",
            "Loss (kWh)",
            "Efficiency",
            "Loss share",
        ],
        flow[
            [
                "unit",
                "type",
                "category",
                "energy_in_kwh",
                "energy_out_kwh",
                "loss_kwh",
                "efficiency",
                "loss_share",
            ]
        ].values.tolist(),
    )
    lo = book.get("losses", {})
    L += [
        "",
        f"Total losses {_fmt(lo.get('total_kwh'))} kWh; share of prime energy {_fmt(lo.get('share_of_prime'))}. "
        "Converters: energy out / in at their ports; gensets: on the air-gap power; consumers: useful / in.",
        "",
    ]
    st = book.get("storage", {})
    if st:
        L += ["## Storage", ""]
        keys = [
            "throughput_kwh",
            "throughput_ah",
            "efc",
            "mean_abs_c_rate",
            "max_abs_c_rate",
            "soc_min",
            "soc_max",
            "soc_final",
            "dsoh",
            "soc_dev_h",
            "e_nom_kwh",
            "aging",
        ]
        L += _table(["Unit", *keys], [[n, *[v.get(k) for k in keys]] for n, v in st.items()])
        L += ["", "EFC on the Ah basis: throughput_ah / (2 Q_nom).", ""]
    fc = book.get("fuel_cells", {})
    if fc:
        L += ["## Fuel cells", ""]
        keys = [
            "h2_kg",
            "dv_v",
            "q_through_ah",
            "v_decay_v_per_ah",
            "phi_j",
            "k_eol",
            "dk_eol",
            "n_starts",
            "degrad",
        ]
        L += _table(["Unit", *keys], [[n, *[v.get(k) for k in keys]] for n, v in fc.items()]) + [""]
    gs = book.get("gensets", {})
    if gs:
        L += ["## Gensets", ""]
        keys = ["energy_kwh", "fuel_kg", "starts", "stops", "running_h", "mean_load_pu"]
        L += _table(["Unit", *keys], [[n, *[v.get(k) for k in keys]] for n, v in gs.items()]) + [""]
        L += _genset_models(rec)
    sup, grid, comp = book.get("supply", {}), book.get("grid", {}), book.get("compliance", {})
    L += ["## Supply, grid and compliance", ""]
    rows = [
        ["Unserved energy (kWh)", sup.get("unserved_kwh")],
        ["Unserved duration (s)", sup.get("unserved_duration_s")],
        [
            "Blackout (dead island) events, longest (s)",
            f"{sup.get('blackout', {}).get('events')}, {_fmt(sup.get('blackout', {}).get('max_duration_s'))}",
        ],
        [
            "Saturation (energised, balancing set saturated) events, longest (s)",
            f"{sup.get('saturation', {}).get('events')}, {_fmt(sup.get('saturation', {}).get('max_duration_s'))}",
        ],
        ["Clipped energy (kWh)", sup.get("clipped_kwh")],
        ["Curtailed energy (kWh)", sup.get("curtailed_kwh")],
        ["Max bus residual (pu)", grid.get("max_abs_residual_pu")],
        ["Spinning reserve, minimum (W)", comp.get("reserve", {}).get("min_w")],
        ["Time below reserve target (s)", comp.get("reserve", {}).get("below_target_s")],
    ]
    for b, v in grid.get("dc", {}).items():
        rows.append(
            [
                f"DC bus {b}: max |v - 1| (pu), time outside +-{grid.get('dc_link_tol_pu')} (s)",
                f"{_fmt(v['max_abs_v_dev_pu'])}, {_fmt(v['time_outside_tol_s'])}",
            ]
        )
    for n, v in comp.get("ramp", {}).items():
        if v["events"]:
            rows.append(
                [
                    f"Ramp violations {n}: events, time (s), max ratio",
                    f"{v['events']}, {_fmt(v['time_s'])}, {_fmt(v['max_ratio'])}",
                ]
            )
    L += _table(["KPI", "Value"], rows, 9)
    short = [
        [cond, b, v["kwh"], v["events"], v["max_duration_s"]]
        for cond in ("blackout", "saturation")
        for b, v in (sup.get(cond, {}).get("by_bus") or {}).items()
    ]
    if short:
        loads = {
            u["name"]: set((u.get("ports") or {}).values())
            for u in rec.get("units", [])
            if u.get("category") == "consumer"
        }
        L += [
            "",
            "Unserved energy by condition, booked at the island's root bus (blackout: dead "
            "island; saturation: energised island whose balancing set cannot cover the demand). "
            "Island shortfalls are not attributed to single loads; the per-load values in the "
            "KPI book are the flow reductions of sheddable loads (`P_unserved_W`).",
            "",
        ]
        L += _table(
            ["Condition", "Bus (island root)", "kWh", "Events", "Longest (s)", "Loads on the bus"],
            [
                [*r, ", ".join(sorted(n for n, bs in loads.items() if r[1] in bs)) or "-"]
                for r in short
            ],
            9,
        )
    lim = [[n, k, v] for n, d in comp.get("limits", {}).items() for k, v in d.items() if v > 0]
    if lim:
        L += ["", "Time with active limit flags:", ""] + _table(["Unit", "Flag", "Time (s)"], lim)
    clipped = [[n, v["kwh"]] for n, v in sup.get("clipped", {}).items() if v["kwh"] > 0]
    if clipped:
        L += ["", "Clipped energy per unit (transfer clip):", ""] + _table(["Unit", "kWh"], clipped)
    pms = book.get("pms", {})
    if pms:
        L += ["", "## PMS", ""]
        rows = [
            [f"time in {s} (s)", pms.get("time_in_state_s", {}).get(s)]
            for s in PMS_STATES.values()
            if "time_in_state_s" in pms
        ]
        rows += [
            [k, pms[k]]
            for k in ("alarms", "timeouts", "rejected_commands", "role_rejections")
            if k in pms
        ]
        rows += [
            [f"rejected commands from {s}", n] for s, n in pms.get("rejected_by_source", {}).items()
        ]
        rows += [
            [f"genset group {g}: starts, stops", f"{v.get('starts')}, {v.get('stops')}"]
            for g, v in pms.get("gensets", {}).items()
        ]
        L += _table(["KPI", "Value"], rows)
        n_fsm = int((events["source"] == "pms_fsm").sum()) if len(events) else 0
        L += ["", f"State-machine log: {n_fsm} entries (`event_log.md`, source `pms_fsm`)."]
    eems = rec["kpis"].get("eems")
    if eems:
        L += ["", "## EEMS", ""]
        rows = [
            [k, eems[k]]
            for k in ("commands", "accepted", "rejected", "via_view", "pms_requests")
            if k in eems
        ]
        rows += [[f"commands of kind {k}", v] for k, v in eems.get("by_kind", {}).items()]
        rows += [[f"rejected: {k}", v] for k, v in eems.get("by_reason", {}).items()]
        L += _table(["KPI", "Value"], rows)
    costs = book.get("costs")
    if costs:
        L += ["", "## Costs", ""] + _table(["Item", "Value"], [[k, v] for k, v in costs.items()])
    L += [
        "",
        "## Event log",
        "",
        f"{len(events)} entries in `event_log.md` (timeline, EEMS, PMS, state machine, lifecycle).",
    ]
    if plots:
        L += ["", "## Plots", ""] + [f"- `plots/{p.name}`" for p in plots]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


def _md(df: pd.DataFrame, path: Path, title: str) -> None:
    rows = df.astype(object).where(pd.notna(df), None).values.tolist()
    path.write_text(
        "\n".join([f"# {title}", "", *_table(list(df.columns), rows)]) + "\n", encoding="utf-8"
    )


def generate_report(output_dir: Path, recompute_book: bool = False) -> Path:
    """Write the report of a v1 run folder; returns the report folder."""
    run_dir = Path(output_dir).resolve()
    rec, df, source = read_run(run_dir, recompute_book)
    report = run_dir / "report"
    report.mkdir(parents=True, exist_ok=True)
    flow = power_flow(rec, df)
    flow.to_csv(report / "power_flow_report.csv", index=False)
    _md(flow, report / "power_flow_report.md", "Power flow per stage")
    events = event_log(rec)
    events.to_csv(report / "event_log.csv", index=False)
    _md(events, report / "event_log.md", "Event log")
    plots = make_plots(rec, df, report / "plots")
    write_kpi_report(rec, flow, events, plots, report / "kpi_report.md", source)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mcpowersimpy-report",
        description="Report (KPI book, power flow, event log, plots) of a run folder.",
    )
    parser.add_argument("output_dir", type=Path, help="run folder (run.json and the time series)")
    parser.add_argument(
        "--recompute-book",
        action="store_true",
        help="recompute the KPI book from the logged channels instead of using run.json",
    )
    args = parser.parse_args(argv)
    report = generate_report(args.output_dir, args.recompute_book)
    print(f"[mcpowersimpy] Report written to: {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

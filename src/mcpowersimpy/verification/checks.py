"""Run checks of the D4.2 Ch. 8 "verified" list, plus energy closure (WP7, WP8).

``verify_run(scenario, outputs)`` returns ``(problems, report)``; an empty problem list means the
run passes the checks. ``report["items"]`` holds the problems by D4.2 Ch. 8 item (1 sequences,
2 conservation, 3 limits, 4 loss maps, 5 numerics); the verdict per item, with the fit evidence
(item 4), the dt study (item 5) and the EEMS statement (item 6), is formed in
``verification.verdict``. Checks:

1. Sequences: no PMS alarm or timeout unless declared (``expected_alarms``,
   ``expected_timeouts``), no rejected command or role rejection.
2. Conservation: max |bus residual| <= ``RESIDUAL_TOL_PU`` (1e-3 pu), every unit loss >= 0
   (``P_loss_W`` >= ``LOSS_TOL_W``), no unit flow problem, terminal and SoC-basis energy closure.
3. Limits: battery SoC inside [soc_min, soc_max]; DC buses within the DC-link tolerance while
   live (``book.grid.dc.<bus>.time_outside_tol_s`` = 0); no unserved or curtailed energy unless
   declared (``check_unserved``, ``check_curtailed``; the caller then asserts the value).
4. Stage efficiency of every converter, at steps with through power P_out > ``P_TOL_W``:
   eta = P_out / P_in in (0, 1]. At zero through power the efficiency is not applicable (a
   standby loss a0 would give eta = 0); the standby energy is reported per converter.
5. Numerics: every channel finite (supervisor metrics may be NaN where not returned), solver
   converged at every step.

Terminal energy closure (item 2; with the port sign, power from the bus into the unit
positive):

    E_src  = sum over producers and storage of -integral(sum of port powers)  (net delivered)
    E_load = sum over consumers of integral(sum of port powers)               (demand at the
             terminals, unserved part included)
    E_conv = sum over converters of integral(sum of port powers)              (stage losses)
    E_uns, E_curt = integral of the unserved and curtailed power of the balance (island slack)
    closure = (E_src - E_load - E_conv + E_uns - E_curt) / max(E_src, E_load)

Target |closure| <= 1e-9, tolerance ``CLOSURE_TOL`` = 1e-8. Energies are rectangle sums of the
logged rows (dt times the log decimation) with ``math.fsum``. The closure residual equals minus
the integral of the solver's bus residuals (each step at most ``tol_pu`` S_base per island; a
residual of consistent sign accumulates over a run): ``bus_residual_kwh`` and
``closure_net_of_residual_rel`` are reported (WP8: ``templates/system`` closes to -1.02e-9, net
of the integrated residual to 5e-17; 900 steps of up to 0.999 mW on a 1 MVA base).

SoC-basis closure (item 2; ``soc_basis_closure``), from the KPI book with the stored energy on
the SoC basis (dE_book = Q_nom mean(SoH) [I(s_N) - I(s_0)], I(s) = int_0^s OCV ds):

    r_soc = E_prime - E_served - dE_book - E_inner - E_C - E_curt

with E_served the served load (unserved demand excluded), E_curt the curtailed energy of the
balance, E_inner the losses of the converters and the storage units (the battery loss includes
the charge-efficiency loss (1 - eta_c) OCV |i| since WP8) and E_C the energy into the battery RC
capacitors. The battery books OCV(s_k) i_eff per step at the start-of-step SoC s_k and SoH h_k,
so the energy booked into the store is, per battery and exactly,

    R = sum_k Q h_k OCV(s_k) (s_k+1 - s_k) = dE_true - F + q,
    dE_true = Q (h_N I(s_N) - h_0 I(s_0))                        (true stored-energy change)
    F = sum_k Q (h_k+1 - h_k) I(s_k+1)        (capacity fade: stored energy that changes with
                                               the SoH at constant SoC; < 0 as the SoH falls)
    q = sum_k Q h_k [OCV(s_k) ds_k - (I(s_k+1) - I(s_k))]   (quadrature of the start-of-step
                                                              OCV against the exact integral)

all computed from the logged SoC and SoH. With B = dE_true - dE_book (the book's mean-SoH basis)
the closure reads r_soc = B + q - F up to round-off. Checks: |r_soc - B - q + F| /
max(E_prime, E_served) <= ``CLOSURE_TOL``; |q| within its analytical bound
(1/2) Q h_max b_max sum_k ds_k^2 for a piecewise-linear OCV with slopes b (exact per step inside
a segment: -(1/2) b ds^2 Q h). F and B are computed and reported, not covered by a tolerance.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from mcpowersimpy.core.contract import Category
from mcpowersimpy.core.registry import default_registry

RESIDUAL_TOL_PU = 1.0e-3  # D4.2 Ch. 8 per-step bus residual
LOSS_TOL_W = -1.0e-6  # unit loss >= 0 to solver round-off
UNSERVED_TOL_KWH = 1.0e-9
CLOSURE_TARGET = 1.0e-9
CLOSURE_TOL = 1.0e-8
P_TOL_W = 1.0e-6  # through power below this is zero transfer
ETA_TOL = 1.0e-12

ITEMS = (1, 2, 3, 4, 5)


def _tagged() -> dict[int, list[str]]:
    return {i: [] for i in ITEMS}


def clean_run_checks(
    outputs: Any, residual_tol_pu: float = RESIDUAL_TOL_PU, check_unserved: bool = True
) -> dict[int, list[str]]:
    """Generic run checks by item: finite channels, solver convergence (5); bus residual, unit
    loss >= 0, unit flow checks (2); unserved energy (3, unless ``check_unserved`` is False)."""
    nonfinite: set[str] = set()
    worst_res: dict[str, float] = {}
    negative_loss: dict[str, float] = {}
    ts = outputs.timeseries
    for key in ts.names:  # supervisor metrics may be NaN (not returned at that step)
        col = np.asarray(ts.column(key), dtype=float)
        bad = np.isinf(col) if key.startswith("supervisor.") else ~np.isfinite(col)
        if bad.any():
            nonfinite.add(key)
            continue
        if key.startswith("bus.") and key.endswith(".p_residual_pu") and len(col):
            worst_res[key] = float(np.max(np.abs(col)))
        elif key.endswith(".P_loss_W") and len(col) and float(col.min()) < LOSS_TOL_W:
            negative_loss[key] = float(col.min())
    out = _tagged()
    if nonfinite:
        out[5].append(f"non-finite values in {sorted(nonfinite)}")
    for key, v in sorted(worst_res.items()):
        if v > residual_tol_pu:
            out[2].append(f"{key} max |residual| {v:.3g} pu > {residual_tol_pu:g}")
    for key, v in sorted(negative_loss.items()):
        out[2].append(f"{key} negative loss {v:.3g} W")
    kpis = outputs.summary["kpis"]
    unserved = float(kpis["total_unserved_energy_kwh"])
    if check_unserved and unserved > UNSERVED_TOL_KWH:
        out[3].append(f"unserved energy {unserved:.3g} kWh")
    if kpis.get("nonconverged_steps", 0):
        out[5].append(f"solver not converged in {kpis['nonconverged_steps']} steps")
    if kpis.get("loss_problem_steps", 0):
        out[2].append(
            f"unit flow problems in {kpis['loss_problem_steps']} steps: "
            f"{kpis.get('loss_problems', [])[:3]}"
        )
    return out


def run_clean_problems(
    outputs: Any, residual_tol_pu: float = RESIDUAL_TOL_PU, check_unserved: bool = True
) -> list[str]:
    """The generic run checks as one list (empty list = clean run)."""
    tagged = clean_run_checks(outputs, residual_tol_pu, check_unserved)
    return [p for i in ITEMS for p in tagged[i]]


def _ocv_integral(points: np.ndarray, s: np.ndarray) -> np.ndarray:
    """I(s) = integral of the piecewise-linear OCV from 0 to s (V), s clipped to [0, 1], flat
    outside the points (the basis of the KPI book's stored energy)."""
    xs, ys = points[:, 0], points[:, 1]
    grid = np.unique(np.concatenate([[0.0, 1.0], xs[(xs > 0.0) & (xs < 1.0)]]))
    yg = np.interp(grid, xs, ys)
    cum = np.concatenate([[0.0], np.cumsum(0.5 * (yg[1:] + yg[:-1]) * np.diff(grid))])
    s = np.clip(s, 0.0, 1.0)
    j = np.clip(np.searchsorted(grid, s, side="right") - 1, 0, len(grid) - 2)
    return cum[j] + 0.5 * (yg[j] + np.interp(s, xs, ys)) * (s - grid[j])


def _dt_log(summary: dict[str, Any]) -> float:
    return float(summary["dt"]) * int((summary.get("logging") or {}).get("decimation", 1))


def soc_basis_closure(outputs: Any) -> dict[str, float]:
    """SoC-basis energy closure terms (module docstring), in kWh and relative."""
    summary = outputs.summary
    ts = outputs.timeseries
    book = summary["kpis"]["book"]
    dt = _dt_log(summary)
    units = {u["name"]: u for u in summary["unit_info"]}
    inner = math.fsum(
        e["kwh"]
        for n, e in book["losses"]["stages"].items()
        if units[n]["category"] in ("converter", "storage")
    )
    batteries = [n for n, u in units.items() if u["type"] == "BatteryPack"]
    e_c = math.fsum(
        math.fsum((np.asarray(ts.column(f"unit.{n}.P_cap_W")) * dt).tolist()) / 3.6e6
        for n in batteries
    )
    e = book["energy"]
    d_book = e.get("storage_delta_kwh") or 0.0
    e_curt = book.get("supply", {}).get("curtailed_kwh") or 0.0
    r_soc = e["prime_kwh"] - e["load_served_kwh"] - d_book - inner - e_c - e_curt
    d_true = quad = fade = bound = 0.0
    for n in batteries:
        r = units[n]["ratings"]
        q_ah = float(r["q_nom_ah"])
        pts = np.asarray(r["ocv_points"], dtype=float)
        soc = np.asarray(ts.column(f"unit.{n}.soc"))
        soh = np.asarray(ts.column(f"unit.{n}.soh"))
        s0 = np.concatenate([[r["soc_init"]], soc[:-1]])
        h0 = np.concatenate([[r.get("soh_init", 1.0)], soh[:-1]])
        i0, i1 = _ocv_integral(pts, s0), _ocv_integral(pts, soc)
        ocv0 = np.interp(s0, pts[:, 0], pts[:, 1])
        # Wh: true stored-energy change, quadrature of the start-of-step OCV, capacity fade.
        d_true += q_ah * (soh[-1] * i1[-1] - h0[0] * i0[0]) / 1000.0
        quad += math.fsum((q_ah * h0 * (ocv0 * (soc - s0) - (i1 - i0))).tolist()) / 1000.0
        fade += math.fsum((q_ah * (soh - h0) * i1).tolist()) / 1000.0
        slopes = np.abs(np.diff(pts[:, 1]) / np.diff(pts[:, 0])) if len(pts) > 1 else [0.0]
        ds2 = math.fsum(((soc - s0) ** 2).tolist())
        bound += 0.5 * q_ah * float(np.max(h0)) * float(np.max(slopes)) * ds2 / 1000.0
    scale = max(abs(e["prime_kwh"]), abs(e["load_served_kwh"]), 1e-12)
    basis = d_true - d_book
    return {
        "r_soc_kwh": r_soc,
        "quadrature_kwh": quad,
        "quadrature_bound_kwh": bound,
        "fade_kwh": fade,
        "book_basis_kwh": basis,
        "rest_rel": (r_soc - basis - quad + fade) / scale,
    }


def _port_columns(ts: Any, unit: Any) -> list[np.ndarray]:
    return [np.asarray(ts.column(f"unit.{unit.name}.{p}.P_W")) for p in (unit.ports or {})]


def _count(x: Any) -> int:
    return len(x) if isinstance(x, (list, dict)) else int(x or 0)


def verify_run(
    scenario: Any,
    outputs: Any,
    expected_timeouts: int = 0,
    expected_alarms: int = 0,
    check_unserved: bool = True,
    check_curtailed: bool = True,
) -> tuple[list[str], dict[str, Any]]:
    """Problems (empty: verified) and a report of the closure, efficiency and limit checks;
    ``report["items"]`` holds the problems by D4.2 Ch. 8 item.

    Unserved and curtailed energy must be zero (tolerance ``UNSERVED_TOL_KWH``) unless the
    scenario declares a shortfall or surplus: then the caller passes ``check_unserved=False`` or
    ``check_curtailed=False`` and asserts the value itself. The slack terms always enter the
    closure; booking them there does not relax these checks."""
    reg = default_registry()
    ts = outputs.timeseries
    summary = outputs.summary
    book = summary["kpis"]["book"]
    items = clean_run_checks(outputs, check_unserved=check_unserved)
    report: dict[str, Any] = {}

    # 1. sequences
    pms = book.get("pms", {})
    for key in ("rejected_commands", "role_rejections"):
        n = _count(pms.get(key))
        if n:
            items[1].append(f"pms {key}: {n}")
    alarms, timeouts = _count(pms.get("alarms")), _count(pms.get("timeouts"))
    if alarms != expected_alarms:
        items[1].append(f"pms alarms {alarms} (expected {expected_alarms})")
    if timeouts != expected_timeouts:
        items[1].append(f"pms timeouts {timeouts} (expected {expected_timeouts})")
    report["pms_time_in_state_s"] = pms.get("time_in_state_s")
    report["pms_alarms"], report["pms_timeouts"] = alarms, timeouts

    # 3. limits
    for u in scenario.units:
        if u.type == "BatteryPack":
            soc = np.asarray(ts.column(f"unit.{u.name}.soc"))
            lo = float(u.params.get("soc_min", 0.05))
            hi = float(u.params.get("soc_max", 0.95))
            report.setdefault("soc", {})[u.name] = [float(soc.min()), float(soc.max())]
            if soc.min() < lo - 1e-12 or soc.max() > hi + 1e-12:
                items[3].append(
                    f"{u.name}: SoC {soc.min():.6f}..{soc.max():.6f} outside [{lo}, {hi}]"
                )
    for bus, v in (book.get("grid", {}).get("dc") or {}).items():
        if v.get("time_outside_tol_s"):
            items[3].append(f"DC bus {bus}: {v['time_outside_tol_s']} s outside the tolerance")

    # 4. stage efficiency and 2. terminal closure
    dt = _dt_log(summary)
    e_src: list[float] = []
    e_load: list[float] = []
    e_conv: list[float] = []
    eta_range: dict[str, list[float]] = {}
    standby: dict[str, float] = {}
    for u in scenario.units:
        cat = reg.get(u.type).cls.category
        cols = _port_columns(ts, u)
        net = np.sum(cols, axis=0) if cols else np.zeros(0)
        if cat in (Category.PRODUCER, Category.STORAGE):
            e_src += (-net * dt).tolist()
        elif cat is Category.CONSUMER:
            e_load += (net * dt).tolist()
        else:
            e_conv += (net * dt).tolist()
            p = np.array(cols)
            p_in = np.sum(np.where(p > 0.0, p, 0.0), axis=0)
            p_out = np.sum(np.where(p < 0.0, -p, 0.0), axis=0)
            through = p_out > P_TOL_W
            if through.any():
                eta = p_out[through] / p_in[through]
                eta_range[u.name] = [float(eta.min()), float(eta.max())]
                if eta.min() <= 0.0 or eta.max() > 1.0 + ETA_TOL:
                    items[4].append(
                        f"{u.name}: stage efficiency {eta.min():.6g}..{eta.max():.6g} "
                        "outside (0, 1]"
                    )
            idle = ~through & (p_in > P_TOL_W)
            standby[u.name] = math.fsum((p_in[idle] * dt).tolist()) / 3.6e6
    src, load, conv = (math.fsum(x) / 3.6e6 for x in (e_src, e_load, e_conv))
    slack = {}
    for key, ch in (
        ("unserved", "system.unserved_power_w"),
        ("curtailed", "system.curtailed_power_w"),
    ):
        x = np.asarray(ts.column(ch)) if ch in ts.names else np.zeros(1)
        slack[key] = math.fsum((x * dt).tolist()) / 3.6e6
    scale = max(abs(src), abs(load), 1e-12)
    residual = src - load - conv + slack["unserved"] - slack["curtailed"]
    closure = residual / scale
    # The closure residual is the integral of the solver's bus residuals (<= tol_pu S_base per
    # island and step); reported so that the closure net of it shows round-off (WP8).
    bases = summary.get("bus_info") or summary.get("buses") or {}
    res_parts: list[float] = []
    for bus, info in bases.items():
        ch = f"bus.{bus}.p_residual_pu"
        if ch in ts.names:
            res_parts += (np.asarray(ts.column(ch)) * float(info["s_base_va"]) * dt).tolist()
    e_res = math.fsum(res_parts) / 3.6e6
    report.update(
        {
            "e_src_kwh": src,
            "e_load_kwh": load,
            "e_conv_loss_kwh": conv,
            "e_unserved_kwh": slack["unserved"],
            "e_curtailed_kwh": slack["curtailed"],
            "closure_rel": closure,
            "closure_kwh": residual,
            "bus_residual_kwh": e_res,
            "closure_net_of_residual_rel": (residual + e_res) / scale,
            "stage_eta_range": eta_range,
            "standby_kwh": {k: v for k, v in standby.items() if v > 0.0},
        }
    )
    if check_curtailed and slack["curtailed"] > UNSERVED_TOL_KWH:
        items[3].append(f"curtailed energy {slack['curtailed']:.3g} kWh")
    if abs(closure) > CLOSURE_TOL:
        items[2].append(f"terminal energy closure {closure:.3g} > {CLOSURE_TOL:g}")
    soc = soc_basis_closure(outputs)
    report["soc_basis"] = soc
    if abs(soc["rest_rel"]) > CLOSURE_TOL:
        items[2].append(f"SoC-basis energy closure {soc['rest_rel']:.3g} > {CLOSURE_TOL:g}")
    if abs(soc["quadrature_kwh"]) > soc["quadrature_bound_kwh"] * (1.0 + 1e-9) + 1e-12:
        items[2].append(
            f"SoC-basis quadrature {soc['quadrature_kwh']:.3g} kWh above its bound "
            f"{soc['quadrature_bound_kwh']:.3g} kWh"
        )
    report["items"] = items
    return [p for i in ITEMS for p in items[i]], report

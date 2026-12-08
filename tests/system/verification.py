"""D4.2 Ch. 8 "verified" checks of one run, plus terminal energy closure (WP7 acceptance).

``verify_run(scenario, outputs)`` returns ``(problems, report)``; an empty problem list means the
run is verified. Kept in the tests for now; whether it becomes a package command (``verify``) is
decided in WP8. Checks:

1. Generic run checks (``helpers.run_clean_problems``): all channels finite, max |bus residual|
   <= 1e-3 pu, every unit loss >= 0, no unserved energy, solver converged, unit flow checks; and
   no curtailed energy. Unserved or curtailed energy is accepted only when the scenario declares
   it (``check_unserved``, ``check_curtailed``; the caller then asserts the value).
2. Sequences: no PMS alarm or timeout unless declared (``expected_alarms``,
   ``expected_timeouts``; for example a scenario with an intended trip), no rejected command or
   role rejection.
3. Limits: battery SoC inside [soc_min, soc_max]; DC buses within the DC-link tolerance while
   live (``book.grid.dc.<bus>.time_outside_tol_s`` = 0; a dead bus has no voltage to hold).
4. Stage efficiency of every converter, at steps with through power P_out > ``P_TOL_W``:
   eta = P_out / P_in in (0, 1]. At zero through power the efficiency is not applicable (a
   standby loss a0 would give eta = 0); the standby energy (loss at P_out = 0) is reported
   separately per converter.
5. Terminal energy closure (with the port sign, power from the bus into the unit positive):

       E_src  = sum over producers and storage of -integral(sum of port powers)  (net delivered)
       E_load = sum over consumers of integral(sum of port powers)               (demand at the
                terminals, unserved part included)
       E_conv = sum over converters of integral(sum of port powers)              (stage losses)
       E_uns, E_curt = integral of the unserved and curtailed power of the balance (island
                slack, ``system.unserved_power_w``, ``system.curtailed_power_w``)
       closure = (E_src - E_load - E_conv + E_uns - E_curt) / max(E_src, E_load)

   The slack terms are the balance's own bookings (a load step that the ramp-limited sources
   cannot follow within one step books curtailed power); they are reported separately. Clipped
   power changes the port flows and is not a slack.

   Target |closure| <= 1e-9, test tolerance ``CLOSURE_TOL`` = 1e-8. Energies are rectangle
   sums of the logged rows (dt times the log decimation) with ``math.fsum``. SoC-basis closure
   (storage energy from the SoC) and dt sensitivity are planned for WP8.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from helpers import UNSERVED_TOL_KWH, run_clean_problems

from mcpowersimpy.core.contract import Category
from mcpowersimpy.core.registry import default_registry

CLOSURE_TARGET = 1.0e-9
CLOSURE_TOL = 1.0e-8
P_TOL_W = 1.0e-6  # through power below this is zero transfer
ETA_TOL = 1.0e-12


def _port_columns(ts: Any, unit: Any) -> list[np.ndarray]:
    return [np.asarray(ts.column(f"unit.{unit.name}.{p}.P_W")) for p in (unit.ports or {})]


def verify_run(
    scenario: Any,
    outputs: Any,
    expected_timeouts: int = 0,
    expected_alarms: int = 0,
    check_unserved: bool = True,
    check_curtailed: bool = True,
) -> tuple[list[str], dict[str, Any]]:
    """Problems (empty: verified) and a report of the closure, efficiency and limit checks.

    Unserved and curtailed energy must be zero (tolerance ``UNSERVED_TOL_KWH``) unless the
    scenario declares a shortfall or surplus: then the caller passes ``check_unserved=False`` or
    ``check_curtailed=False`` and asserts the value itself. The slack terms always enter the
    closure; booking them there does not relax these checks."""
    reg = default_registry()
    ts = outputs.timeseries
    summary = outputs.summary
    book = summary["kpis"]["book"]
    problems = list(run_clean_problems(outputs, check_unserved=check_unserved))
    report: dict[str, Any] = {}

    # 2. sequences
    pms = book.get("pms", {})
    for key in ("rejected_commands", "role_rejections"):
        n = pms.get(key) or 0
        n = len(n) if isinstance(n, (list, dict)) else int(n)
        if n:
            problems.append(f"pms {key}: {n}")
    alarms = pms.get("alarms") or 0
    alarms = len(alarms) if isinstance(alarms, (list, dict)) else int(alarms)
    if alarms != expected_alarms:
        problems.append(f"pms alarms {alarms} (expected {expected_alarms})")
    timeouts = pms.get("timeouts") or 0
    timeouts = len(timeouts) if isinstance(timeouts, (list, dict)) else int(timeouts)
    if timeouts != expected_timeouts:
        problems.append(f"pms timeouts {timeouts} (expected {expected_timeouts})")
    report["pms_time_in_state_s"] = pms.get("time_in_state_s")

    # 3. limits
    for u in scenario.units:
        if u.type == "BatteryPack":
            soc = np.asarray(ts.column(f"unit.{u.name}.soc"))
            lo = float(u.params.get("soc_min", 0.05))
            hi = float(u.params.get("soc_max", 0.95))
            report.setdefault("soc", {})[u.name] = [float(soc.min()), float(soc.max())]
            if soc.min() < lo - 1e-12 or soc.max() > hi + 1e-12:
                problems.append(
                    f"{u.name}: SoC {soc.min():.6f}..{soc.max():.6f} outside [{lo}, {hi}]"
                )
    for bus, v in (book.get("grid", {}).get("dc") or {}).items():
        if v.get("time_outside_tol_s"):
            problems.append(f"DC bus {bus}: {v['time_outside_tol_s']} s outside the tolerance")

    # 4. stage efficiency and 5. closure
    dt = float(summary["dt"]) * int(summary.get("logging", {}).get("decimation", 1))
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
                    problems.append(
                        f"{u.name}: stage efficiency {eta.min():.6g}..{eta.max():.6g} outside (0, 1]"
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
    report.update(
        {
            "e_src_kwh": src,
            "e_load_kwh": load,
            "e_conv_loss_kwh": conv,
            "e_unserved_kwh": slack["unserved"],
            "e_curtailed_kwh": slack["curtailed"],
            "closure_rel": closure,
            "closure_kwh": residual,
            "stage_eta_range": eta_range,
            "standby_kwh": {k: v for k, v in standby.items() if v > 0.0},
        }
    )
    if check_curtailed and slack["curtailed"] > UNSERVED_TOL_KWH:
        problems.append(f"curtailed energy {slack['curtailed']:.3g} kWh")
    if abs(closure) > CLOSURE_TOL:
        problems.append(f"terminal energy closure {closure:.3g} > {CLOSURE_TOL:g}")
    return problems, report

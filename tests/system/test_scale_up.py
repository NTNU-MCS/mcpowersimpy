"""Two-sided scale-up exemplar (``share/examples/scale_up/``).

- every configuration verified (``verification.verify_run``): 900 s windows in the fast tier,
  the full 3 h missions in the slow tier;
- degraded configuration, BESS ride-through: on the AFE B trip the LVDC tie opens and DAB B
  regulates MVDC B from LVDC B, held by the side-B BESS converter; 30 s later DAB B returns to
  LVDC and both ties close. In maneuvering nothing is unserved, and DAB B power, BESS energy
  (LVDC side and battery terminals) and the SoC dip equal the hand values from the mission model
  and the Ghimire, Chen curves; in slow steaming the battery power limit (1.5 MW) binds and the
  shortfall is reported (not resized);
- LVDC tie: two DABs with equal ``balance_priority`` on the tied LVDC are rejected (no sharing
  rule at L1); with priorities A 1, B 2 DAB A carries the tied LVDC;
- islands without a coupling unit: with both ties of the base opened in memory, the sides are
  independent (a load change on side B leaves every side-A channel unchanged to the solver
  tolerance);
- generic EEMS variant (``scale_up_eems``): verified like the base files; with the EEMS in the degraded configuration the strategy releases the BESS
  converters while an AFE is not in RUN (``hold_off_units``), so the PMS ride-through acts alone
  and gives the hand values of the configuration without EEMS.
"""

from __future__ import annotations

import copy
import csv
from pathlib import Path

import numpy as np
import pytest
import yaml
from helpers import EXAMPLES, REPO_ROOT, run_in_memory
from verification import CLOSURE_TOL, verify_run

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.network import TopologyError

FOLDER = EXAMPLES / "scale_up"
NAMES = ("scale_up", "scale_up_degraded", "scale_up_eems")
G = REPO_ROOT / "src" / "mcpowersimpy" / "share" / "data" / "generic"
DELAY_S = 30.0  # interlock delay of scale_up_degraded.yaml


def _curve(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open(encoding="utf-8") as f:
        rows = [(float(r["load_pu"]), float(r["eta"])) for r in csv.DictReader(f)]
    return np.array([r[0] for r in rows]), np.array([r[1] for r in rows])


INV = _curve(G / "lvdc_lvac_inverter" / "ghimire2022_inverter_eta_vs_load.csv")
MOTOR = _curve(G / "drive" / "ghimire2022_motor_eta_vs_load.csv")
DAB_REV = _curve(G / "converters" / "dab_chen2023_reverse_pu.csv")
BOOST = _curve(G / "bess_converter" / "ghimire2022_boost_discharging_eta_vs_load.csv")
Q_AH = 1880.0  # battery_b capacity


def shaft_per_propulsor_w(speed_kn: float) -> float:
    """Mission model of scale_up.mission.yaml at constant speed: f P_e,max (U/U_s)^3 / 4."""
    return 0.83 * 8.0e6 * (speed_kn / 14.0) ** 3 / 4.0


def electrical_w(p_shaft_w: float) -> float:
    """Inverse drive chain on the output basis (motor 2.0 MW, inverter 2.1 MW), end values held."""
    p_motor_in = p_shaft_w / float(np.interp(p_shaft_w / 2.0e6, *MOTOR))
    return p_motor_in / float(np.interp(p_motor_in / 2.1e6, *INV))


def _window(name: str, steps: int, timeline: list | None = None, supervisor_of: str | None = None):
    sc = load_scenario_v1(FOLDER / f"{name}.yaml")
    upd: dict = {"runtime": sc.runtime.model_copy(update={"steps": steps, "duration_s": None})}
    if timeline is not None or supervisor_of is not None:
        doc = sc.model_dump(mode="json", by_alias=True, exclude_none=True)
        doc["runtime"] = {**doc["runtime"], "steps": steps}
        doc["runtime"].pop("duration_s", None)
        if timeline is not None:
            doc["timeline"] = timeline
        if supervisor_of is not None:
            other = load_scenario_v1(FOLDER / f"{supervisor_of}.yaml")
            doc["supervisor"] = other.model_dump(mode="json", by_alias=True, exclude_none=True)[
                "supervisor"
            ]
        sc = validate_scenario(doc, base_dir=REPO_ROOT)
    else:
        sc = sc.model_copy(update=upd)
    return sc, run_scenario_v1(sc)


@pytest.mark.parametrize("name", NAMES)
def test_window_is_verified(name: str) -> None:
    sc, out = _window(name, 900)
    problems, rep = verify_run(sc, out)
    assert problems == [] and abs(rep["closure_rel"]) <= CLOSURE_TOL


@pytest.mark.parametrize("eems", [False, True], ids=["pms", "pms_and_eems"])
def test_degraded_ride_through_hand_values_in_maneuvering(eems: bool) -> None:
    """AFE B trip at 600 s (maneuvering at 4 kn, thruster B at 600 kW). Over [600, 630) DAB B
    delivers the MVDC B load L = 2 P_e(b) + 600 kW from LVDC B (reverse Chen curve at its LVDC
    power), the BESS converter supplies DAB B, the LV inverter (Ghimire, hotel from the log) less
    the fuel cell, and the battery delivers that through the boost curve; nothing is unserved."""
    trip = [{"at_s": 600.0, "action": "lifecycle", "unit": "afe_b", "command": "TRIP", "code": "t"}]
    sc, out = _window("scale_up_degraded", 900, trip, "scale_up_eems" if eems else None)
    problems, rep = verify_run(sc, out)  # unserved and curtailed must be zero
    assert problems == []
    ts = out.timeseries
    col = lambda n: np.asarray(ts.column(n))  # noqa: E731
    w = slice(600, 630)
    load = 2.0 * electrical_w(shaft_per_propulsor_w(4.0)) + 600.0e3
    assert np.allclose(-col("unit.dab_b.mv.P_W")[w], load, rtol=1e-12, atol=0.0)
    p_lv = load
    for _ in range(100):  # P_lv eta_rev(P_lv / 1.5 MW) = L
        p_lv = load / float(np.interp(p_lv / 1.5e6, *DAB_REV))
    assert np.allclose(col("unit.dab_b.lv.P_W")[w], p_lv, rtol=1e-12, atol=0.0)
    hotel = col("unit.hotel_b.terminal.P_W")[w]
    bess_out = p_lv + hotel / np.interp(hotel / 1.0e6, *INV) + col("unit.fc_conv_b.dc_out.P_W")[w]
    run_out = -col("unit.bess_conv_b.dc_out.P_W")[w]
    assert np.allclose(run_out, bess_out, rtol=1e-12, atol=0.0)
    e_batt = float(np.sum(bess_out / np.interp(bess_out / 1.5e6, *BOOST))) / 3.6e6  # dt 1 s
    assert float(np.sum(-col("unit.battery_b.dc.P_W")[w])) / 3.6e6 == pytest.approx(
        e_batt, rel=1e-12
    )
    assert e_batt == pytest.approx(9.4467249, rel=1e-7)
    soc = col("unit.battery_b.soc")
    dip = soc[599] - soc[629]
    assert dip == pytest.approx(
        float(np.sum(col("unit.battery_b.I_b_A")[w])) / 3600.0 / Q_AH, rel=1e-9
    )
    assert dip == pytest.approx(e_batt * 3.6e6 / (820.0 * 3600.0 * Q_AH), rel=0.025)  # OCV(0.6)
    # Back to the normal roles after 30 s: DAB B on LVDC, ties closed, AFE A feeds MVDC B.
    assert np.all(col("unit.dab_b.mv.P_W")[630:] == 0.0)
    assert np.all(col("tie.mvdc_tie.p_w")[630:] != 0.0)
    assert np.all(col("system.unserved_power_w") <= 1e-6)
    if eems:  # released from the trip on (AFE B stays in FAULT): the PMS rules act alone
        assert np.all(col("supervisor.all.mode")[600:] == 0.0)
        assert out.summary["kpis"]["eems"]["rejected"] == 0


def test_lvdc_tie_needs_distinct_priorities() -> None:
    doc = yaml.safe_load((FOLDER / "scale_up.yaml").read_text(encoding="utf-8"))
    next(u for u in doc["units"] if u["name"] == "dab_b")["balance_priority"] = 1
    doc["runtime"] = {**doc["runtime"], "duration_s": 10.0}
    doc["timeline"] = []
    with pytest.raises(TopologyError, match="need distinct balance_priority or droop"):
        run_scenario_v1(validate_scenario(doc, base_dir=REPO_ROOT))


def test_tied_lvdc_is_held_by_dab_a() -> None:
    _, out = _window("scale_up", 600)
    ts = out.timeseries
    assert np.all(np.asarray(ts.column("unit.dab_b.lv.P_W")) == 0.0)
    assert np.all(np.asarray(ts.column("unit.dab_a.lv.P_W")) < 0.0)  # into LVDC


def test_open_ties_make_the_sides_independent() -> None:
    """The closed ties of the base opened (MVAC and LVDC; MVDC is open in the base): sides A and B
    form islands without a coupling unit, so a load change on side B must not change side A."""
    sc = load_scenario_v1(FOLDER / "scale_up.yaml")
    doc = sc.model_dump(mode="json", by_alias=True, exclude_none=True)
    doc["runtime"] = {**doc["runtime"], "steps": 600}
    doc["runtime"].pop("duration_s", None)
    for tie in doc["ties"]:
        tie["closed"] = False
    assert {t["name"] for t in doc["ties"]} == {"mvac_tie", "mvdc_tie", "lvdc_tie"}
    doc["timeline"] = [e for e in doc.get("timeline", []) if e["at_s"] < 600.0]  # in the window
    base = run_scenario_v1(validate_scenario(copy.deepcopy(doc), base_dir=REPO_ROOT))
    doc["timeline"] = [{"at_s": 100.0, "action": "reference", "unit": "thruster_b", "p_w": 200.0e3}]
    changed = run_scenario_v1(validate_scenario(copy.deepcopy(doc), base_dir=REPO_ROOT))
    a_cols = [
        n
        for n in base.timeseries.names
        if n.split(".")[0] in ("unit", "bus")
        and n.split(".")[1].endswith(("_a", "_a1", "_a2", "_A"))
    ]
    assert len(a_cols) > 50
    side_b = np.asarray(changed.timeseries.column("unit.thruster_b.terminal.P_W"))
    assert side_b[150] == 200.0e3  # the change took effect on side B
    # Independent to the solver tolerance (1e-9 pu of the 10 MVA base = 0.01 W): one Newton
    # iteration solves all islands jointly and stops on the largest island residual, so a change
    # on side B can change the iterations of side A (docs/modules/network_balance.md). Side A
    # differs by at most 0.009 W (genset air-gap power) at 6 of 600 steps, the rest is identical.
    for n in a_cols:
        a, b = base.timeseries.column(n), changed.timeseries.column(n)
        assert np.allclose(a, b, rtol=1e-8, atol=1e-2), n


@pytest.mark.slow
@pytest.mark.parametrize("name", NAMES)
def test_full_mission_is_verified(name: str) -> None:
    sc, out = run_in_memory(FOLDER / f"{name}.yaml")
    problems, rep = verify_run(sc, out, check_unserved=(name != "scale_up_degraded"))
    if name.endswith("_eems"):  # the EEMS acts: discharge and recharge both used
        modes = np.asarray(out.timeseries.column("supervisor.all.mode"))
        assert (modes > 0).any() and (modes < 0).any()
    assert problems == [] and abs(rep["closure_rel"]) <= CLOSURE_TOL
    ts = out.timeseries
    shed = sum(np.sum(ts.column(f"unit.thruster_{s}.P_shed_W")) for s in "ab")
    assert shed == 0.0
    if name != "scale_up_degraded":
        assert rep["e_unserved_kwh"] <= 1e-9
        return
    # Degraded, slow steaming (trip at 6600 s, 10 kn, thrusters off): the side-B demand through
    # DAB B, the inverter and the BESS converter exceeds the 1.5 MW battery power limit
    # (p_max_pu 0.75 of the 2 MVA ESS base), then its 1 C current limit binds. The shortfall
    # is unserved on side B over [6600, 6630) only (reported, not resized).
    uns = np.asarray(ts.column("system.unserved_power_w"))
    assert np.flatnonzero(uns > 1e-6).tolist() == list(range(6600, 6630))
    p_b = -np.asarray(ts.column("unit.battery_b.dc.P_W"))[6600:6630]
    assert p_b[0] == pytest.approx(1.5e6, rel=1e-9) and np.all(p_b <= 1.5e6 * (1.0 + 1e-9))
    limiting = np.asarray(ts.column("unit.battery_b.flag_limiting"))[6600:6630]
    assert np.all(limiting == 1.0)  # power limit, then also the 1 C current limit
    assert rep["e_unserved_kwh"] == pytest.approx(3.4043692, rel=1e-6)  # measured, see README
    # Energized islands with a saturated balancing set (BESS power limit), not a blackout.
    sup = out.summary["kpis"]["book"]["supply"]
    assert sup["blackout"]["events"] == 0 and sup["saturation"]["events"] == 1
    assert sup["saturation"]["max_duration_s"] == 30.0
    assert rep["e_unserved_kwh"] < DELAY_S * 2.0 * electrical_w(shaft_per_propulsor_w(10.0)) / 3.6e6
    afe_a = -np.asarray(ts.column("unit.afe_a.dc.P_W"))[6630:8100]
    assert afe_a.max() < 6.0e6  # within its rating after the tie closes

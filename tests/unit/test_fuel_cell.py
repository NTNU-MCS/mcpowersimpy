"""FuelCell (WP3 step b): hand calculations per area.

Synthetic stack (``plant_samples.write_fuel_cell_tables``, not derived from project data):
V = 300 - 0.3 i, BoP = 2 kW + 20 W/A, so P_net(i) = 280 i - 0.3 i^2 - 2000 W, 0 to 300 A;
SFC BoL/EoL 80/90, 60/66, 58/64, 62/(64) g/kWh at 0, 20, 40, 60 kW. Degradation rates in this
file are round test values, not data (generic rates are added with their source in step d).
"""

from __future__ import annotations

import math
import warnings
from pathlib import Path
from typing import Any

import pytest
from plant_samples import ctx, write_fuel_cell_tables

from mcpowersimpy.core.contract import Mode, PortFlow, StepContext
from mcpowersimpy.core.lifecycle import Lifecycle, LifecycleState, LifecycleTimers
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.producers.fc_stack import (
    FARADAY_C_PER_MOL,
    M_H2_KG_PER_MOL,
    DegVoltageDecay,
    decay_increments_uv,
)
from mcpowersimpy.plant.producers.fuel_cell import FuelCell

LHV_J = 33.33 * 3.6e6
S = LifecycleState


def p_net(i: float) -> float:
    return 280.0 * i - 0.3 * i * i - 2000.0


def new_params(folder: Path, **over: Any) -> dict[str, Any]:
    """New-format parameters on the synthetic tables (no degradation unless given)."""
    write_fuel_cell_tables(folder)
    elec = str(folder / "elec.csv")
    params: dict[str, Any] = {
        "p_rated_w": 55.0e3,
        "i_max_a": 300.0,
        "polarization": {"type": "table", "file": elec},
        "bop": {"type": "table", "file": elec},
        "fuel": {"basis": "sfc", "file": str(folder / "sfc.csv"), "eol_col": "SFC EoL [g/kWh]"},
    }
    params.update(over)
    return params


def fc(params: dict[str, Any], mode: str = "P", lifecycle: Lifecycle | None = None) -> FuelCell:
    cls = default_registry().get("FuelCell").cls
    return cls("fc", {"dc": "DC1"}, mode=mode, params=params, lifecycle=lifecycle)


def step(unit: FuelCell, p_w: float, dt: float = 1.0, t: float = 1.0) -> dict[str, float]:
    return unit.commit(ctx(t_s=t, dt_s=dt), {"dc": PortFlow(-p_w)}, dt)


# -- stack, BoP split, fuel and H2 --------------------------------------------------------------


def test_eta_net_mdot_and_bop_split_at_40_kw(tmp_path: Path) -> None:
    out = step(fc(new_params(tmp_path)), 40.0e3)
    # P_net(i) = 40 kW: 0.3 i^2 - 280 i + 42000 = 0, i = (280 - sqrt(28000)) / 0.6
    i = (280.0 - math.sqrt(28000.0)) / 0.6
    assert out["I_fc_A"] == pytest.approx(i, rel=1e-9) and i == pytest.approx(187.7800, abs=1e-4)
    v = 300.0 - 0.3 * i
    assert out["V_fc_V"] == pytest.approx(v, rel=1e-9)  # 243.666 V
    p_bop = 2000.0 + 20.0 * i  # 5755.6 W
    assert out["P_bop_W"] == pytest.approx(p_bop, rel=1e-9)
    assert out["P_gross_W"] - out["P_bop_W"] == pytest.approx(40.0e3, rel=1e-9)
    assert out["P_loss_W"] == pytest.approx(p_bop, rel=1e-9)  # loss = BoP
    # BoP current (C3): i_bop = P_bop / v_fc = 23.621 A, i_net = i - i_bop; i_net v_fc = P_net.
    assert out["I_bop_A"] == pytest.approx(p_bop / v, rel=1e-9)
    assert out["I_net_A"] * out["V_fc_V"] == pytest.approx(40.0e3, rel=1e-9)
    # SFC 58 g/kWh at 40 kW (k_eol = 1): eta_net = 1000 / (33.33 * 58) = 0.517293
    assert out["sfc_g_per_kwh"] == pytest.approx(58.0)
    assert out["eta_net"] == pytest.approx(1000.0 / (33.33 * 58.0), rel=1e-12)
    assert out["eta_net"] == pytest.approx(0.517293, abs=1e-6)
    # m_dot = P SFC / 3.6e9 = 40e3 * 58 / 3.6e9 = 6.4444e-4 kg/s; m_dot LHV eta = P_net.
    assert out["mdot_h2_kg_s"] == pytest.approx(6.444444e-4, rel=1e-6)
    assert out["mdot_h2_kg_s"] * LHV_J * out["eta_net"] == pytest.approx(40.0e3, rel=1e-12)
    assert out["m_h2_kg"] == pytest.approx(out["mdot_h2_kg_s"] * 1.0)


def test_faraday_basis_hand_calculation(tmp_path: Path) -> None:
    params = new_params(
        tmp_path, fuel={"basis": "faraday", "n_cells": 400, "fuel_utilisation": 0.95}
    )
    out = step(fc(params), p_net(50.0))  # 11250 W at 50 A
    assert out["I_fc_A"] == pytest.approx(50.0, rel=1e-9)
    # m_dot = n i M / (2 F u_f) = 400 * 50 * 2.01588e-3 / (2 * 96485.33212 * 0.95)
    mdot = 400 * 50.0 * M_H2_KG_PER_MOL / (2.0 * FARADAY_C_PER_MOL * 0.95)
    assert mdot == pytest.approx(2.199276e-4, rel=1e-6)  # 40.3176 / 183322.131
    assert out["mdot_h2_kg_s"] == pytest.approx(mdot, rel=1e-12)
    assert out["eta_net"] == pytest.approx(11250.0 / (mdot * LHV_J), rel=1e-12)  # 0.42632
    assert out["eta_net"] == pytest.approx(0.42632, abs=1e-5)
    assert out["sfc_g_per_kwh"] == pytest.approx(3.6e9 * mdot / 11250.0, rel=1e-12)
    with pytest.raises(ValueError, match="n_cells"):
        fc(new_params(tmp_path, fuel={"basis": "faraday", "fuel_utilisation": 0.95}))
    with pytest.raises(ValueError, match="fuel_utilisation"):
        fc(new_params(tmp_path, fuel={"basis": "faraday", "n_cells": 400}))


def test_h2_mass_consistent_with_net_energy_over_steps(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path))
    e_net = h2_energy = 0.0
    for k, p in enumerate([5.0e3, 11.0e3, 23.0e3, 37.0e3, 41.0e3, 30.0e3, 0.0, 12.5e3]):
        out = step(unit, p, dt=1.0, t=float(k))
        e_net += p * 1.0
        h2_energy += out["mdot_h2_kg_s"] * 1.0 * LHV_J * out["eta_net"]
    assert abs(h2_energy - e_net) / e_net <= 1.0e-6
    assert unit.summary_kpis()["h2_kg"] == pytest.approx(out["m_h2_kg"], rel=1e-15)


def test_eol_fallback_and_k_eol_lerp(tmp_path: Path) -> None:
    folder = tmp_path / "t"
    params = new_params(folder, fuel={"basis": "sfc", "file": str(folder / "sfc.csv")})
    params["degradation"] = {"type": "hours_at_load", "file": str(folder / "life.csv")}
    params["damage_init"] = 1.0  # k_eol = 0: EoL curve only
    out = step(fc(params), 40.0e3)
    assert out["k_eol"] == 0.0
    assert out["sfc_g_per_kwh"] == pytest.approx(58.0 / 0.9, rel=1e-12)  # BoL / (1 - 0.1)
    params["damage_init"] = 0.5
    params["fuel"]["eol_col"] = "SFC EoL [g/kWh]"
    out = step(fc(params), 40.0e3)
    k = out["k_eol"]
    assert k == pytest.approx(0.5, abs=1e-6)
    assert out["sfc_g_per_kwh"] == pytest.approx(k * 58.0 + (1 - k) * 64.0, rel=1e-12)


def test_linear_polarization_reddy_form(tmp_path: Path) -> None:
    pol = {
        "type": "linear",
        "e_oc_v": 900.0,
        "v_max_v": 800.0,
        "v_min_v": 430.0,
        "i_min_a": 20.0,
        "i_max_a": 280.0,
    }
    params = new_params(tmp_path, polarization=pol, p_rated_w=100.0e3)
    params.pop("i_max_a")
    del params["bop"]  # lumped
    unit = fc(params)
    k_opt = 370.0 / 260.0
    assert unit.v_fc(10.0) == pytest.approx(850.0)  # E_oc - k_act i, k_act = 100 / 20 = 5 V/A
    assert unit.v_fc(20.0) == pytest.approx(800.0)
    assert unit.v_fc(150.0) == pytest.approx(800.0 - k_opt * 130.0)  # 615.0 V
    assert unit.v_fc(280.0) == pytest.approx(430.0)
    assert unit.stack.i_cap == 280.0 and unit.p_bop(200.0) == 0.0
    assert unit.stack.p_net_max == pytest.approx(430.0 * 280.0)  # 120.4 kW
    bad = dict(pol, v_max_v=950.0)
    with pytest.raises(ValueError, match="e_oc_v > v_max_v > v_min_v"):
        fc(new_params(tmp_path, polarization=bad))


# -- modes and limits ---------------------------------------------------------------------------


def test_pr_and_cr_current_ramp(tmp_path: Path) -> None:
    params = new_params(tmp_path, di_max_a_per_s=50.0)
    pr = fc(params)
    cap = pr.capability(ctx())["dc"]
    assert -cap.p_min_w == pytest.approx(p_net(50.0)) == pytest.approx(11250.0)
    assert cap.p_max_w == pytest.approx(0.0)  # lowest: P_net(0) = 0
    cr = fc(dict(params, i_set_a=120.0), mode="I")
    assert cr.reference(ctx()).p_w == pytest.approx(-11250.0)  # 0 -> 50 A in 1 s
    step(cr, 11250.0)
    assert cr.reference(ctx()).p_w == pytest.approx(-p_net(100.0)) == pytest.approx(-23000.0)
    cr.set_current_reference(70.0)
    assert cr.reference(ctx()).p_w == pytest.approx(-p_net(70.0))  # inside the window


def test_power_ramp(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path, ramp_p_pu_per_s=0.1))  # 0.1 * 55 kW = 5.5 kW/s
    cap = unit.capability(ctx())["dc"]
    assert cap.p_min_w == pytest.approx(-5500.0) and cap.p_max_w == pytest.approx(0.0)
    step(unit, 5500.0)
    cap = unit.capability(ctx())["dc"]
    assert cap.p_min_w == pytest.approx(-11000.0) and cap.p_max_w == pytest.approx(0.0)


def test_minimum_load_power_and_current(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path, di_max_a_per_s=50.0, p_min_pu=0.2))  # 11 kW floor
    cap = unit.capability(ctx())["dc"]
    assert (cap.p_min_w, cap.p_max_w) == pytest.approx((-11250.0, -11000.0))
    slow = fc(new_params(tmp_path, di_max_a_per_s=10.0, p_min_pu=0.2))
    cap = slow.capability(ctx())["dc"]  # P_net(10 A) = 770 W < floor: hold the window top
    assert (cap.p_min_w, cap.p_max_w) == pytest.approx((-770.0, -770.0))
    by_i = fc(new_params(tmp_path, di_max_a_per_s=50.0, i_min_a=40.0))
    cap = by_i.capability(ctx())["dc"]  # P_net(40 A) = 8720 W
    assert (cap.p_min_w, cap.p_max_w) == pytest.approx((-11250.0, -8720.0))
    with pytest.raises(ValueError, match="at most one of 'p_min_pu' or 'i_min_a'"):
        fc(new_params(tmp_path, p_min_pu=0.1, i_min_a=10.0))


def test_reference_filter_tau(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path, tau_ref_s=10.0))
    unit.set_reference(-10.0e3)
    expected = -10.0e3 * (1.0 - math.exp(-0.1))  # exact lag, dt 1 s, tau 10 s: -951.63 W
    assert unit.reference(ctx()).p_w == pytest.approx(expected, rel=1e-12)
    step(unit, -expected)
    second = -10.0e3 + (expected + 10.0e3) * math.exp(-0.1)  # -1812.69 W
    assert unit.reference(ctx()).p_w == pytest.approx(second, rel=1e-12)
    unit.set_mode(Mode.VDC)  # inactive in Vdc: the follower reference is not used
    assert unit.is_balancing


def test_f8_cap_and_rating_check(tmp_path: Path) -> None:
    rows = ["Stack current [A],Stack voltage [V]"]
    rows += [f"{i},{300.0 - 0.6 * i}" for i in range(0, 301, 25)]
    (tmp_path / "peak.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    pol = {"type": "table", "file": str(tmp_path / "peak.csv")}
    base = new_params(tmp_path, polarization=pol, p_rated_w=37.0e3)
    del base["bop"]  # lumped: P_net = 300 i - 0.6 i^2, maximum 37.5 kW at 250 A < i_max 300 A
    with pytest.warns(UserWarning, match="capped there"):
        unit = fc(base)
    # The maximum is flat: the golden-section search resolves i to about 1e-5 A, P_net to
    # about 1e-10 W.
    assert unit.stack.i_cap == pytest.approx(250.0, abs=1e-4)
    assert unit.stack.p_net_max == pytest.approx(37500.0, rel=1e-9)
    assert unit.p_cap == 37.0e3
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(ValueError, match="exceeds the maximum net power 37500 W"):
            fc(dict(base, p_rated_w=40.0e3))
        with pytest.warns(UserWarning, match="capped"):
            capped = fc(dict(base, p_rated_w=40.0e3, rating_check="cap"))
    assert capped.p_cap == pytest.approx(37500.0, rel=1e-9)
    cap = capped.capability(StepContext(1.0, 1.0, ctx().buses, True))["dc"]  # ramp-free
    assert -cap.p_min_w == pytest.approx(37500.0, rel=1e-9)


def test_rating_check_on_the_linear_stack(tmp_path: Path) -> None:
    pol = {
        "type": "linear",
        "e_oc_v": 900.0,
        "v_max_v": 800.0,
        "v_min_v": 430.0,
        "i_min_a": 20.0,
        "i_max_a": 280.0,
    }
    params = new_params(tmp_path, polarization=pol, p_rated_w=100.0e3)
    del params["bop"], params["i_max_a"]
    assert fc(params).p_cap == 100.0e3  # 100 kW < 120.4 kW
    with pytest.raises(ValueError, match="exceeds the maximum net power 120400 W"):
        fc(dict(params, p_rated_w=125.0e3))


# -- states -------------------------------------------------------------------------------------


def test_state_codes_labels_timers_and_starts(tmp_path: Path) -> None:
    lc = Lifecycle(S.OFF, LifecycleTimers(precharge_s=2.0, stopping_s=1.0))
    unit = fc(new_params(tmp_path), lifecycle=lc)
    codes = []

    def tick(t: float, p: float = 0.0) -> dict[str, float]:
        out = step(unit, p, t=t)
        codes.append(out["fc_state"])
        lc.advance(1.0, t + 1.0)
        return out

    out = tick(0.0)
    assert out["I_fc_A"] == 0.0 and out["V_fc_V"] == 0.0 and out["P_loss_W"] == 0.0
    lc.command("START", 1.0)
    tick(1.0)  # START, 1 s of 2 s
    tick(2.0)  # START, timer expires at the end of this step
    assert lc.state is S.READY and unit.state_label() == "STBY"
    tick(3.0)
    lc.command("RUN", 4.0)
    tick(4.0, 11.0e3)
    lc.command("STOP", 5.0)
    tick(5.0)  # SHDN 1 s
    tick(6.0)
    lc.command("TRIP", 7.0, "H2 leak")
    out = tick(7.0)
    # OFF, START (2 s), STBY, RUN, SHDN (1 s), OFF, TRIP; codes OFF 0 STBY 1 START 2 RUN 3
    # SHDN 4 TRIP 5 (D4.2 order).
    assert codes == [0, 2, 2, 1, 3, 4, 0, 5]
    assert out["n_starts"] == 1.0
    assert [unit.state_label(s) for s in S] == ["OFF", "START", "STBY", "RUN", "SHDN", "TRIP"]


# -- degradation --------------------------------------------------------------------------------

DECAY = {
    "type": "voltage_decay",
    "n_cells": 100,
    "rate_low_uv_per_h": 10.0,
    "rate_high_uv_per_h": 12.0,
    "rate_transient_uv_per_pu": 0.2,
    "rate_start_stop_uv_per_cycle": 24.0,
    "v_cell_ref_v": 0.7,
}


def test_decay_increments_per_regime() -> None:
    d = DegVoltageDecay(**DECAY)
    inc = decay_increments_uv(d, 0.05, 0.0, 3600.0, True, 0)
    assert inc == {"low": 10.0, "high": 0.0, "transient": 0.0, "start_stop": 0.0}
    assert decay_increments_uv(d, 0.95, 0.0, 3600.0, True, 0)["high"] == 12.0
    mid = decay_increments_uv(d, 0.5, 0.5, 1800.0, True, 2)
    assert mid == pytest.approx({"low": 0.0, "high": 0.0, "transient": 0.1, "start_stop": 48.0})
    assert decay_increments_uv(d, 0.05, 0.0, 3600.0, False, 0)["low"] == 0.0  # only in RUN
    lin = DegVoltageDecay(**dict(DECAY, form="linear"))  # Reddy eqs. 10 and 11
    assert decay_increments_uv(lin, 0.05, 0.0, 3600.0, True, 0)["low"] == pytest.approx(5.0)
    assert decay_increments_uv(lin, 0.95, 0.0, 3600.0, True, 0)["high"] == pytest.approx(6.0)
    with pytest.raises(ValueError, match="p_low_pu must be less than p_high_pu"):
        DegVoltageDecay(**dict(DECAY, p_low_pu=0.5, p_high_pu=0.4))


def test_voltage_decay_lowers_voltage_power_and_k_eol(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path, degradation=DECAY))
    v_before = unit.v_fc(150.0)
    out = step(unit, 0.0, dt=3600.0)  # 1 h idle in RUN (p = 0 < 0.1): 10 µV per cell
    assert out["dv_v"] == pytest.approx(100 * 10.0e-6)  # 1 mV for the stack
    assert unit.v_fc(150.0) == pytest.approx(v_before - 1.0e-3)
    assert out["k_eol"] == pytest.approx(1.0 - 10.0e-6 / (0.1 * 0.7))
    out = step(unit, 52.0e3, dt=1.0)  # 0 -> 0.945 pu: transient 0.2 * 0.945 µV, high 12/3600 µV
    dv_cell = 10.0 + 0.2 * 52.0 / 55.0 + 12.0 / 3600.0
    assert out["dv_v"] == pytest.approx(100 * dv_cell * 1.0e-6, rel=1e-9)
    assert out["damage"] == pytest.approx(1.0 - out["k_eol"], rel=1e-12)
    # Default v_cell_ref: BoL cell voltage at the rated point, not E_oc. P_net(i) = 55 kW:
    # 0.3 i^2 - 280 i + 57000 = 0, i = (280 - 100) / 0.6 = 300 A, v = 210 V, 2.1 V per cell.
    dflt = fc(
        new_params(tmp_path, degradation={k: v for k, v in DECAY.items() if k != "v_cell_ref_v"})
    )
    assert dflt._v_cell_ref == pytest.approx(2.1, rel=1e-9)
    assert dflt._v_cell_ref != pytest.approx(dflt.v_fc(0.0) / 100)  # 3.0 V at i = 0
    # A stop from RUN adds the start-stop rate.
    lc = Lifecycle(S.RUN, LifecycleTimers(stopping_s=1.0))
    unit = fc(new_params(tmp_path, degradation=DECAY), lifecycle=lc)
    lc.command("STOP", 0.0)
    out = step(unit, 0.0)
    assert out["dv_v"] == pytest.approx(100 * 24.0e-6)


def test_phi_j_and_charge_throughput(tmp_path: Path) -> None:
    unit = fc(new_params(tmp_path, a_act_cm2=100.0, j_thr_a_cm2=1.0))  # threshold 100 A
    for k, i in enumerate([50.0, 150.0, 150.0, 50.0]):
        out = step(unit, p_net(i), t=float(k))
    assert out["phi_j"] == pytest.approx(0.5)  # 2 of 4 s at J >= 1 A/cm^2
    assert out["q_through_ah"] == pytest.approx(400.0 / 3600.0)  # 0.1111 Ah
    kpis = unit.summary_kpis()
    assert kpis["phi_j"] == pytest.approx(0.5) and kpis["q_through_ah"] == out["q_through_ah"]
    with pytest.raises(ValueError, match="given together"):
        fc(new_params(tmp_path, a_act_cm2=100.0))


# -- validation and the reference-model parameter set -------------------------------------------------------


def test_parameter_sources_are_exclusive(tmp_path: Path) -> None:
    legacy = write_fuel_cell_tables(tmp_path)
    p = new_params(tmp_path)
    with pytest.raises(ValueError, match="exactly one of 'electrical_performance'"):
        fc(dict(p, electrical_performance=legacy["electrical_performance"]))
    with pytest.raises(ValueError, match="do not also give 'bop'"):
        fc(dict(legacy, bop={"type": "lumped"}))
    with pytest.raises(ValueError, match="exactly one of 'sfc_curve' or 'fuel'"):
        fc({k: v for k, v in p.items() if k != "fuel"})
    with pytest.raises(ValueError, match="i_max_a is required"):
        fc({k: v for k, v in p.items() if k != "i_max_a"})
    with pytest.raises(ValueError, match="column 'nope'"):
        fc(dict(p, polarization=dict(p["polarization"], voltage_col="nope")))


def test_v01_parameter_set_maps_to_table_sfc_and_hours_at_load(tmp_path: Path) -> None:
    unit = fc(write_fuel_cell_tables(tmp_path))
    st = unit.stack
    assert type(st.pol).__name__ == "PolarizationTable" and type(st.bop_spec).__name__ == "BopTable"
    assert type(st.fuel).__name__ == "FuelSfc" and type(st.deg).__name__ == "DegHoursAtLoad"
    assert unit.p_cap == 55.0e3 and unit.p_max_w == 60.0e3
    # Reference-model provenance kinds; the electrical file serves polarization and BoP (listed once).
    assert [p["kind"] for p in unit.provenance] == [
        "fuelcell_electrical",
        "fuelcell_sfc",
        "fuelcell_lifetime",
    ]

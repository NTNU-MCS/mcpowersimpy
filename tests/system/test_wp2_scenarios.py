"""WP2 generic scenarios: each shows the behaviour stated in its header (hand-checked values)."""

from __future__ import annotations

import numpy as np
import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory


def col(out, name: str) -> np.ndarray:
    return np.asarray(out.timeseries.column(name), dtype=float)


def test_afe_q3_overload_budget() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "units" / "afe_q3_overload.yaml")
    assert run_clean_problems(out) == []
    p_dc = col(out, "unit.afe1.dc.P_W")  # positive: power drawn from MVDC (Q3)
    assert p_dc[:60] == pytest.approx(300e3)  # 1.5 x 200 kW for 60 s
    assert p_dc[60:] == pytest.approx(200e3)  # held at the rating, overload locked
    assert col(out, "unit.afe1.flag_overload_limit")[60:] == pytest.approx(1.0)
    assert col(out, "unit.afe1.ac.P_W")[0] == pytest.approx(-0.98 * 300e3)


def test_dab_regulates_lvdc_then_hub_takes_over() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "subsystems" / "dab_regulates_lvdc.yaml")
    assert run_clean_problems(out) == []
    hub = col(out, "unit.hub_conv.dc_out.P_W")
    dab = col(out, "unit.dab1.lv.P_W")
    assert hub[:30] == pytest.approx(0.0, abs=1e-6)
    assert dab[:30] == pytest.approx(-400e3)
    assert hub[30:] == pytest.approx(-400e3) and dab[30:] == pytest.approx(0.0, abs=1e-6)


def test_genset_droop_sharing_scenario() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "units" / "genset_droop_sharing.yaml")
    assert -col(out, "unit.genset1.ac.P_W")[-1] == pytest.approx(0.5e6)
    assert -col(out, "unit.genset2.ac.P_W")[-1] == pytest.approx(1.0e6)
    assert col(out, "unit.genset1.f_hz")[-1] == pytest.approx(51.0)


def test_propulsion_drive_loss() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "units" / "propulsion_drive.yaml")
    p = col(out, "unit.prop_load.terminal.P_W")
    assert col(out, "unit.prop_load.P_loss_W") == pytest.approx((1.0 - 0.927) * p)
    assert col(out, "unit.prop_load.P_shaft_W") == pytest.approx(0.927 * p)


def test_battery_envelope_thermal_soh_scenario() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "units" / "battery_envelope_thermal_soh.yaml")
    soh, temp = col(out, "unit.battery.soh"), col(out, "unit.battery.T_C")
    assert soh[-1] < soh[0] <= 1.0 and np.all(np.diff(soh) <= 0.0)
    assert temp[-1] > temp[0] == pytest.approx(25.0)
    r_dis = col(out, "unit.battery.r_dis_max")
    assert r_dis[0] > r_dis[-1]  # the discharge envelope narrows as the SoC falls


def test_hotel_stochastic_scenario() -> None:
    _, out = run_in_memory(GENERIC_SCENARIOS / "units" / "hotel_stochastic.yaml")
    t, d = col(out, "t_s"), col(out, "unit.hotel.P_demand_W")
    base, block = col(out, "unit.hotel.P_base_W"), col(out, "unit.hotel.P_block_W")
    assert base[t < 1800] == pytest.approx(150e3) and base[t >= 1800] == pytest.approx(220e3)
    assert block[(t >= 600) & (t < 1200)] == pytest.approx(80e3)
    assert np.all(d >= 0.0) and np.std(d - base - block) > 0.0

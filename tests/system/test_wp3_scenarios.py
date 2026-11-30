"""WP3 generic fuel-cell scenarios: each shows the behaviour stated in its header (hand-checked
values). Data: data/generic/SOURCES.md (Reddy et al. 2024 stack, Najjaran and Skjetne 2025
efficiency, Fletcher et al. 2016 decay rates, Ghimire et al. 2022 boost converter)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory

LHV = 33.33  # kWh/kg
N_CELLS = 900
UNITS, SUBSYSTEMS = GENERIC_SCENARIOS / "units", GENERIC_SCENARIOS / "subsystems"


def col(out, name: str) -> np.ndarray:
    return np.asarray(out.timeseries.column(name), dtype=float)


def h2_consistent(out, unit: str, p_name: str) -> None:
    """m_H2 = sum of P_ref / (LHV eta 3.6e6) dt over the run (sfc basis, dt = 1 s); P_ref is the
    stack net power (FuelCell port power, FuelCellSystem P_stack_W with a converter)."""
    p = np.abs(col(out, p_name))
    eta = col(out, f"unit.{unit}.eta_net")
    m = np.where(p > 0.0, p / (LHV * eta * 3.6e6), 0.0).sum()
    assert col(out, f"unit.{unit}.m_h2_kg")[-1] == pytest.approx(m, rel=1e-6)


def test_fuel_cell_pr_steps_ramp_decay_and_stop() -> None:
    _, out = run_in_memory(UNITS / "fuel_cell_pr.yaml")
    assert run_clean_problems(out) == []
    p = -col(out, "unit.fc.dc.P_W") / 1e3
    # Ramp 0.1 pu/s = 10 kW/s from zero; the first step meets the 10 kW minimum.
    assert p[[0, 1, 59, 60, 66, 67, 179, 180, 183, 184, 299]] == pytest.approx(
        [10, 20, 20, 30, 90, 95, 95, 85, 55, 50, 50]
    )
    assert p[300:] == pytest.approx(0.0) and col(out, "unit.fc.fc_state")[[299, 300, 310]] == (
        pytest.approx([3, 4, 0])  # RUN, SHDN (stopping_s 10), OFF
    )
    # Net efficiency at 20 kW (0.2 pu) between the vertices (0.15, 0.61) and (0.3075, 0.59925).
    # BoL/EoL lerp with k_eol (EoL fallback 0.9 eta_BoL): the decay so far lowers eta slightly.
    eta_20 = 0.61 + (0.2 - 0.15) / (0.3075 - 0.15) * (0.59925 - 0.61)
    k = col(out, "unit.fc.k_eol")[30]
    assert k < 1.0
    eta_k = k * eta_20 + (1.0 - k) * 0.9 * eta_20
    assert col(out, "unit.fc.eta_net")[30] == pytest.approx(eta_k, rel=1e-12)
    h2_consistent(out, "fc", "unit.fc.dc.P_W")
    # Voltage decay (Fletcher et al. 2016 per cell): transient sum |dp| = 0.1 + 0.1 + 0.75 +
    # 0.45 + 0.5 = 1.9 pu; high power (p = 0.95 > 0.9) for 113 s; one stop.
    dv = N_CELLS * 1e-6 * (0.21168 * 1.9 + 11.74 * 113 / 3600 + 23.91)
    assert col(out, "unit.fc.dv_v")[-1] == pytest.approx(dv, rel=1e-9)
    assert out.summary["kpis"]["units"]["fc"]["dv_v"] == pytest.approx(dv, rel=1e-9)


def test_fuel_cell_system_cr_reference_filter() -> None:
    _, out = run_in_memory(UNITS / "fuel_cell_system_cr.yaml")
    assert run_clean_problems(out) == []
    i = col(out, "unit.fcs.I_fc_A")
    # First-order filter, tau 10 s, exact discretisation, from 0 A towards 50 A (the current
    # slew 28 A/s does not bind); the first steps are held at the minimum (0.1 p_rated_w).
    for k in (10, 30, 79):
        assert i[k] == pytest.approx(50.0 * (1.0 - math.exp(-(k + 1) / 10.0)), rel=1e-9)
    assert -col(out, "unit.fcs.dc.P_W")[0] == pytest.approx(0.1 * 92551.947)  # P_min at LVDC
    assert i[-1] == pytest.approx(100.0, abs=0.05)  # settles to the last reference
    p_out = -col(out, "unit.fcs.dc.P_W")
    p_gross = col(out, "unit.fcs.P_gross_W")  # same stack current as eta_sys
    assert col(out, "unit.fcs.P_loss_W") == pytest.approx(p_gross - p_out, abs=1e-6)
    assert col(out, "unit.fcs.eta_sys") == pytest.approx(p_out / p_gross, rel=1e-12)
    h2_consistent(out, "fcs", "unit.fcs.P_stack_W")


def trip_checks(out, fc_unit: str, fc_out: str, steady_i: float) -> None:
    """LVDC balanced, BESS takes the load step (60 s) and the trip (120 s), no unserved energy."""
    assert run_clean_problems(out) == []
    assert np.abs(col(out, "bus.LVDC.p_residual_pu")).max() < 1e-9
    bess = col(out, "unit.bess_conv.dc_out.P_W")
    assert bess[60] - bess[59] == pytest.approx(-30.0e3, rel=1e-9)  # load step
    assert bess[120] - bess[119] == pytest.approx(-60.0e3, rel=1e-9)  # FC output lost
    assert bess[120:] == pytest.approx(-110.0e3, rel=1e-9)
    assert col(out, fc_out)[[59, 119]] == pytest.approx(-60.0e3, rel=1e-9)
    assert col(out, fc_out)[120:] == pytest.approx(0.0, abs=1e-9)
    assert col(out, f"unit.{fc_unit}.I_fc_A")[100] == pytest.approx(steady_i, rel=1e-6)
    assert col(out, f"unit.{fc_unit}.fc_state")[120:] == pytest.approx(5.0)  # TRIP (latched)
    kpis = out.summary["kpis"]
    # Numerical residuals only (solver tolerance 1e-9 pu on 100 kVA).
    assert kpis["total_unserved_energy_kwh"] < 1e-6
    assert kpis["total_curtailed_energy_kwh"] < 1e-6
    # WP4: the dead stack bus after the trip books no residue, and residues below the slack
    # tolerance do not count as unserved time.
    assert kpis["unserved_duration_s"] == 0.0
    for bus in kpis["bus"].values():
        assert bus["unserved_energy_kwh"] == 0.0


STEADY_I = 90.3003  # stack current for 60 kW at LVDC (63.21 kW at the stack, boost loss 3.21 kW)


def test_fc_bess_lvdc_trip_option_a() -> None:
    _, out = run_in_memory(SUBSYSTEMS / "fc_bess_lvdc_trip.yaml")
    trip_checks(out, "stack", "unit.fc_conv.dc_out.P_W", STEADY_I)
    # No power into the stack: the stack only delivers, the converter only draws from it.
    assert col(out, "unit.stack.dc.P_W").max() <= 1e-9
    assert col(out, "unit.fc_conv.dc_in.P_W").min() >= -1e-9
    # The first step holds the 10 kW minimum draw (the converter ramp alone would allow 8 kW).
    assert col(out, "unit.fc_conv.dc_in.P_W")[0] == pytest.approx(10.0e3, rel=1e-9)
    assert col(out, "unit.fc_conv.flag_p_min_limit")[0] == 1.0
    assert col(out, "unit.fc_conv.dc_in.P_W")[120:] == pytest.approx(0.0, abs=1e-9)  # stopped


def test_fc_system_bess_trip_option_b() -> None:
    _, out = run_in_memory(SUBSYSTEMS / "fc_system_bess_trip.yaml")
    trip_checks(out, "fcs", "unit.fcs.dc.P_W", STEADY_I)
    assert col(out, "unit.fcs.P_stack_W")[100] == pytest.approx(63206.3, rel=1e-6)

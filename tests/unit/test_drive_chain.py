"""WP6 commit (a): drive chain of a load, both directions (``plant/drive_chain.py``; D4.2
Sec. 4.7.1 and Fig. 9). Hand calculations in the comments; generic data only."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest

from mcpowersimpy.core.efficiency import (
    ConstantEfficiency,
    PiecewiseLinearEfficiency,
    PowerCsvSIEfficiency,
)
from mcpowersimpy.plant.drive_chain import DriveChain, DriveStage

REPO = Path(__file__).resolve().parents[2]
MOTOR = REPO / "src/mcpowersimpy/share/data/generic/drive/ghimire2022_motor_eta_vs_load.csv"
INVERTER = (
    REPO
    / "src/mcpowersimpy/share/data/generic/lvdc_lvac_inverter/ghimire2022_inverter_eta_vs_load.csv"
)
PWL = PiecewiseLinearEfficiency(((0.25, 0.90), (1.0, 0.96)))
R = 200e3


def curve(path: Path) -> PiecewiseLinearEfficiency:
    with path.open(encoding="utf-8") as f:
        pts = tuple((float(r["load_pu"]), float(r["eta"])) for r in csv.DictReader(f))
    return PiecewiseLinearEfficiency(pts)


def test_constant_stage_both_directions() -> None:
    st = DriveStage(ConstantEfficiency(0.95))
    assert st.forward(100e3, R) == (95e3, 0.95)
    p_in, eta = st.inverse(95e3, R)
    assert p_in == pytest.approx(100e3, rel=1e-15) and eta == pytest.approx(0.95, rel=1e-15)


def test_input_basis_inverse_by_hand() -> None:
    # knots 50 kW (0.90) and 200 kW (0.96): s = 0.06 / 150e3 = 4e-7 /W, a = 0.90 - 0.02 = 0.88.
    # 100 kW in: eta = 0.92, out = 92 kW. Inverse: 4e-7 y^2 + 0.88 y - 92e3 = 0 -> y = 100 kW.
    st = DriveStage(PWL, "input")
    assert st.forward(100e3, R)[0] == pytest.approx(92e3, rel=1e-15)
    assert st.inverse(92e3, R)[0] == pytest.approx(100e3, rel=1e-13)
    # below the first knot eta is 0.90, above the last 0.96
    assert st.inverse(18e3, R)[0] == pytest.approx(20e3, rel=1e-15)
    assert st.inverse(288e3, R)[0] == pytest.approx(300e3, rel=1e-15)


def test_output_basis_by_hand() -> None:
    # curve referred to the output: 100 kW out at 0.5 pu -> eta 0.92, in = 100e3 / 0.92.
    st = DriveStage(PWL, "output")
    p_in, eta = st.inverse(100e3, R)
    assert p_in == pytest.approx(100e3 / 0.92, rel=1e-15) and eta == pytest.approx(0.92)
    # forward closed form a P_in / (1 - s P_in) returns the output
    assert st.forward(p_in, R)[0] == pytest.approx(100e3, rel=1e-13)
    assert st.forward(20e3 / 0.90, R)[0] == pytest.approx(20e3, rel=1e-13)  # below the knots
    assert st.forward(300e3 / 0.96, R)[0] == pytest.approx(300e3, rel=1e-13)  # above


def test_power_axis_stage() -> None:
    m = PowerCsvSIEfficiency(((10e3, 0.9), (100e3, 0.95)))
    for basis in ("input", "output"):
        st = DriveStage(m, basis)
        for p in (5e3, 10e3, 40e3, 99e3, 150e3):
            q, _ = st.forward(p, 1.0)
            assert st.inverse(q, 1.0)[0] == pytest.approx(p, rel=1e-12)
    with pytest.raises(ValueError, match="extrapolation"):
        DriveStage(PowerCsvSIEfficiency(((1.0, 0.9), (2.0, 0.95)), extrapolate_above_max=True))


def test_ghimire_inverter_and_motor_chain() -> None:
    # D4.2 Fig. 9: inverter then induction motor, both curves referred to their output power.
    inv, mot = curve(INVERTER), curve(MOTOR)
    chain = DriveChain([DriveStage(inv, "output", label="inv"), DriveStage(mot, "output")])
    ratings = [500e3, 500e3]
    # hand value at 250 kW shaft: motor input 250e3 / eta_m(0.5); inverter input
    # P_m / eta_i(P_m / 500e3)
    p_m = 250e3 / float(np.interp(0.5, *zip(*mot.points)))
    p_e = p_m / float(np.interp(p_m / 500e3, *zip(*inv.points)))
    assert chain.electrical(250e3, ratings) == pytest.approx(p_e, rel=1e-15)
    shafts = np.linspace(0.0, 600e3, 241)
    elec = [chain.electrical(float(p), ratings) for p in shafts]
    assert np.all(np.diff(elec) > 0.0)
    for p, e in zip(shafts, elec, strict=True):
        sh, eta, loss = chain.shaft(e, ratings)
        assert sh == pytest.approx(p, rel=1e-12, abs=1e-9)
        assert loss >= 0.0 and 0.0 < eta <= 1.0
        assert loss == pytest.approx(e - sh, abs=1e-9)


def test_legacy_stage_keeps_the_wp2_arithmetic() -> None:
    chain = DriveChain([DriveStage(PWL, "input")])
    eta = PWL.eta(0.5)
    assert chain.legacy
    assert chain.shaft(100e3, [R]) == (eta * 100e3, eta, (1.0 - eta) * 100e3)


def test_non_positive_power_passes_through() -> None:
    chain = DriveChain([DriveStage(PWL, "output"), DriveStage(ConstantEfficiency(0.9))])
    assert chain.shaft(0.0, [R, R]) == (0.0, 1.0, 0.0)
    assert chain.shaft(-5.0, [R, R]) == (-5.0, 1.0, 0.0)
    assert chain.electrical(0.0, [R, R]) == 0.0 and chain.electrical(-1.0, [R, R]) == 0.0


@pytest.mark.parametrize(
    ("points", "basis"),
    [
        (((0.1, 1.0), (0.2, 0.1)), "input"),  # 0.1 pu out at 0.1, 0.02 at 0.2: decreasing
        (((0.1, 0.1), (0.2, 0.9)), "output"),  # a = -0.7 <= 0: input falls as output rises
        (((0.1, 0.9), (0.1, 0.95)), "input"),  # duplicate breakpoint
    ],
)
def test_non_monotone_stages_are_rejected(points, basis) -> None:
    with pytest.raises(ValueError, match="drive stage"):
        DriveStage(PiecewiseLinearEfficiency(points), basis)

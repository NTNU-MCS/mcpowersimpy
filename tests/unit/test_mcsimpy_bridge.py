"""mcsimpy bridge without mcsimpy: controller, power formula, output means (WP6 commit c).

A stub vessel (surge with linear damping, heading kept) stands in for the mcsimpy model.
"""

from __future__ import annotations

import math
import sys

import numpy as np
import pytest
from pydantic import ValidationError

from mcpowersimpy.loads.mcsimpy_bridge import (
    INSTALL_HINT,
    Controller,
    GunnerusMissionSpec,
    run_gunnerus_mission,
    shaft_power_w,
    wrap_pi,
)


class StubVessel:
    """m u_dot = X - d (u - u_c,surge); pose integrated with the new speed (forward Euler)."""

    M = 4.0e5
    D = 1.0e4

    def __init__(self, dt: float, method: str) -> None:
        self.dt = dt
        self.eta = np.zeros(3)
        self.nu = np.zeros(3)

    def set_nu(self, nu: np.ndarray) -> None:
        self.nu = np.array(nu, dtype=float)

    def get_eta(self) -> np.ndarray:
        return self.eta

    def get_nu(self) -> np.ndarray:
        return self.nu

    def integrate(self, uc: float, beta_c: float, tau: np.ndarray) -> None:
        u_r = self.nu[0] - uc * math.cos(beta_c - self.eta[2])
        self.nu = self.nu + self.dt * np.array([(tau[0] - self.D * u_r) / self.M, 0.0, 0.0])
        self.eta = self.eta + self.dt * np.array([self.nu[0], 0.0, 0.0])


def _spec(**kw) -> GunnerusMissionSpec:
    doc = {
        "segments": [
            {"speed": 0.0, "duration_s": 10},
            {"speed": 6.0, "duration_s": 200},
            {"ramp_to": 2.0, "duration_s": 40},
        ]
    }
    doc.update(kw)
    return GunnerusMissionSpec.model_validate(doc)


@pytest.mark.parametrize(
    ("a", "w"),
    [
        (0.1, 0.1),
        (-0.1, -0.1),
        (math.pi, math.pi),
        (-math.pi, math.pi),
        (3 * math.pi, math.pi),
        (2 * math.pi + 0.1, 0.1),
        (-3.5, -3.5 + 2 * math.pi),
    ],
)
def test_wrap_pi(a: float, w: float) -> None:
    assert wrap_pi(a) == pytest.approx(w, abs=1e-12)
    assert -math.pi < wrap_pi(a) <= math.pi


def test_pi_anti_windup() -> None:
    spec = _spec(speed_pi={"kp": 1.0e4, "ki": 1.0e3, "x_min_n": 0.0, "x_max_n": 5.0e3})
    c = Controller(spec)
    # e = 2 m/s: X_raw = 2e4 > X_max and the error drives it further: no integration
    for _ in range(10):
        x, _ = c.step(2.0, 0.0, 0.0, 0.0, 0.5)
        assert x == 5.0e3
    assert c.integral == 0.0
    # unsaturated: I += e h
    x, _ = c.step(0.3, 0.0, 0.0, 0.0, 0.5)
    assert x == pytest.approx(3.0e3) and c.integral == pytest.approx(0.15)
    # below X_min with a negative error: no integration
    x, _ = c.step(0.0, 1.0, 0.0, 0.0, 0.5)
    assert x == 0.0 and c.integral == pytest.approx(0.15)
    # saturated high but the error reduces it: integrates
    c.integral = 100.0
    x, _ = c.step(0.0, 0.1, 0.0, 0.0, 0.5)
    assert x == 5.0e3 and c.integral == pytest.approx(100.0 - 0.05)


def test_heading_pd() -> None:
    c = Controller(_spec(psi_ref_rad=3.0, heading_pd={"kp": 2.0, "kd": 10.0}))
    _, n, _ = c.output(0.0, 0.0, -3.0, 0.01)
    assert n == pytest.approx(2.0 * (6.0 - 2 * math.pi) - 10.0 * 0.01, rel=1e-14)


def test_power_formula() -> None:
    assert shaft_power_w(1000.0, 2.0, 0.5) == 4000.0
    assert shaft_power_w(1000.0, -0.3, 0.5) == 0.0
    assert shaft_power_w(0.0, 3.0, 0.6) == 0.0


def test_stub_run_power_relative_speed_and_means() -> None:
    fine = run_gunnerus_mission(_spec(output_dt_s=0.5), StubVessel)
    coarse = run_gunnerus_mission(_spec(output_dt_s=1.0), StubVessel)
    c = fine.columns
    # P = X max(u_r, 0) / eta_d per step; head current 0.5 m/s at psi 0: u_r = u + 0.5
    assert c["u_r_m_s"] == pytest.approx(c["u_m_s"] + 0.5, rel=1e-14, abs=1e-14)
    p = c["x_n"] * np.maximum(c["u_r_m_s"], 0.0) / 0.6
    assert c["p_shaft_w"] == pytest.approx(p, rel=1e-14)
    # output means of m = 2 steps
    pairs = 0.5 * (c["p_shaft_w"][:-1:2] + c["p_shaft_w"][1:-1:2])
    assert coarse.columns["p_shaft_w"][:-1] == pytest.approx(pairs, rel=1e-14)
    # trace energy (zero-order hold) equals the bridge energy
    for bt, dt in ((fine, 0.5), (coarse, 1.0)):
        e = math.fsum((bt.columns["p_shaft_w"][:-1] * dt).tolist())
        assert e == pytest.approx(bt.energy_j, rel=1e-12)
        assert bt.t_s[-1] == bt.t_end_s == 250.0
    assert coarse.columns["p_shaft_w_ps"] == pytest.approx(0.5 * coarse.columns["p_shaft_w"])
    # the speed loop follows the reference (stub plant)
    i = int(np.searchsorted(coarse.t_s, 205.0))
    assert coarse.columns["u_m_s"][i] == pytest.approx(6.0 * 1852 / 3600, rel=0.02)
    assert np.all(coarse.columns["x_n"] >= 0.0)
    assert coarse.source["mcsimpy"] == {"stub": True}


def test_current_direction_follows() -> None:
    bt = run_gunnerus_mission(_spec(current={"speed_m_s": 0.5, "direction_rad": 0.0}), StubVessel)
    c = bt.columns
    assert c["u_r_m_s"] == pytest.approx(c["u_m_s"] - 0.5, rel=1e-14, abs=1e-14)


@pytest.mark.parametrize(
    ("kw", "msg"),
    [
        ({"output_dt_s": 0.75}, "whole multiple"),
        ({"segments": [{"speed": 1.0, "duration_s": 10.5}]}, "multiple of output_dt_s"),
        ({"speed_pi": {"x_min_n": 5.0, "x_max_n": 1.0}}, "must exceed"),
        ({"propulsors": [{"name": "a", "share": 0.6}]}, "sum to 1"),
        ({"eta_d": 0.0}, "greater than 0"),
        ({"method": "RK45"}, "Input should be"),
    ],
)
def test_spec_rejects(kw: dict, msg: str) -> None:
    with pytest.raises(ValidationError, match=msg):
        _spec(**kw)


def test_missing_mcsimpy_message(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "mcsimpy", None)
    monkeypatch.setitem(sys.modules, "mcsimpy.simulator", None)
    with pytest.raises(ImportError, match="pip install git\\+https://github.com/NTNU-MCS"):
        run_gunnerus_mission(_spec())
    assert INSTALL_HINT.endswith("@55af1b3")

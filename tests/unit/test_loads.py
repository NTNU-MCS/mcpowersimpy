"""WP2 commit (c): propulsion drive efficiency of the loads (D4.2 Sec. 4.7.1) and the stochastic
hotel load (D4.2 Sec. 4.7.3). Hand calculations in the comments; synthetic parameters only."""

from __future__ import annotations

import math

import numpy as np
import pytest
import yaml
from plant_samples import ctx

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.contract import PortFlow, check_port_flows
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.registry import default_registry

REG = default_registry()


def load(type_name: str, bus: str = "DC1", **params):
    from plant_samples import buses

    return REG.get(type_name).cls(
        "l", {"terminal": bus}, params=params, port_kinds={"terminal": buses()[bus].kind}
    )


# -- drive efficiency ----------------------------------------------------------------------


def test_constant_drive_efficiency() -> None:
    u = load("ConstantPowerLoad", p_w=100e3, drive_efficiency={"type": "constant", "eta": 0.95})
    flows = {"terminal": PortFlow(100e3)}
    # P_useful = 0.95 * 100 kW; loss = drive loss = 5 kW; P_int = -P_useful.
    assert u.internal_power_w(flows, ctx()) == pytest.approx(-95e3)
    assert u.loss_w(flows, ctx()) == pytest.approx(5e3)
    out = u.commit(ctx(), flows, 1.0)
    assert out["P_shaft_W"] == pytest.approx(95e3)
    assert out["P_loss_drive_W"] == pytest.approx(5e3) == pytest.approx(out["P_loss_W"])
    assert out["P_unserved_W"] == 0.0


def test_pwl_drive_efficiency_on_the_drive_rating() -> None:
    eff = {"type": "pwl_1d", "points": [[0.25, 0.90], [1.0, 0.96]]}
    u = load("ConstantPowerLoad", p_w=100e3, drive_efficiency=eff, drive_rating_w=200e3)
    # 100 kW on 200 kW: 0.5 pu, eta = 0.90 + (0.25 / 0.75) * 0.06 = 0.92.
    assert u.drive_eta(100e3, None) == pytest.approx(0.92)
    flows = {"terminal": PortFlow(100e3)}
    assert u.loss_w(flows) == pytest.approx(8e3)
    assert check_port_flows(u, flows, 1e-6, ctx()) == []


def test_unserved_power_when_capped() -> None:
    u = load(
        "TimeSeriesLoad",
        bus="AC1",
        file="data/generic/load_profiles/lvac_step_profile.csv",
        drive_efficiency={"type": "constant", "eta": 0.9},
    )
    c = ctx(t_s=0.0)
    demand = u.demand_w(0.0)
    assert demand > 0.0
    out = u.commit(c, {"terminal": PortFlow(0.6 * demand)}, 1.0)
    assert out["P_unserved_W"] == pytest.approx(0.4 * demand)
    assert out["P_loss_W"] == pytest.approx(0.1 * 0.6 * demand)


def test_ideal_load_unchanged_without_drive() -> None:
    u = load("ConstantPowerLoad", p_w=50e3)
    assert "P_shaft_W" not in u.channels()
    flows = {"terminal": PortFlow(50e3)}
    assert u.loss_w(flows) == 0.0


# -- stochastic hotel load -----------------------------------------------------------------

HOTEL = {
    "phases": [{"start_s": 0.0, "p0_w": 200e3}, {"start_s": 600.0, "p0_w": 150e3}],
    "blocks": [{"p_w": 50e3, "intervals_s": [[100.0, 200.0], [300.0, 310.0]]}],
}


@pytest.mark.parametrize(
    ("t", "p"),
    [(-5.0, 200e3), (50.0, 200e3), (150.0, 250e3), (200.0, 200e3), (305.0, 250e3), (700.0, 150e3)],
)
def test_hotel_deterministic_parts(t: float, p: float) -> None:
    u = load("StochasticHotelLoad", bus="AC1", **HOTEL)
    assert u.demand_w(t) == pytest.approx(p)


def test_hotel_clip_and_noise_amplitude() -> None:
    u = load(
        "StochasticHotelLoad",
        bus="AC1",
        phases=[{"start_s": 0.0, "p0_w": 10e3}],
        noise=[{"amplitude_w": 1e3, "tau_s": 60.0}],
        p_min_w=9.5e3,
        p_max_w=10.5e3,
    )
    u.xi = np.array([-2.0])
    assert u.demand_w(0.0) == pytest.approx(9.5e3)  # 10 kW - 2 kW clipped at p_min
    u.xi = np.array([0.3])
    assert u.demand_w(0.0) == pytest.approx(10.3e3)


def test_ou_statistics_and_reproducibility() -> None:
    params = dict(
        phases=[{"start_s": 0.0, "p0_w": 0.0}], noise=[{"amplitude_w": 1.0, "tau_s": 10.0}], seed=7
    )
    u = load("StochasticHotelLoad", bus="AC1", **params)
    n = 100_000
    xs = np.empty(n)
    for i in range(n):
        xs[i] = u.xi[0]
        u.advance(1.0)
    rho = math.exp(-0.1)
    assert abs(xs.mean()) < 0.06  # effective sample size ~ n (1 - rho) / (1 + rho) = 5000
    assert xs.var() == pytest.approx(1.0, abs=0.1)
    assert np.corrcoef(xs[:-1], xs[1:])[0, 1] == pytest.approx(rho, abs=0.01)
    a = load("StochasticHotelLoad", bus="AC1", **params)
    b = load("StochasticHotelLoad", bus="AC1", **params)
    for _ in range(5):
        a.advance(1.0)
        b.advance(1.0)
    assert a.xi[0] == b.xi[0]
    b.seed_rng(8)
    assert b.xi[0] != a.xi[0]
    zero = load("StochasticHotelLoad", bus="AC1", **dict(params, noise_init="zero"))
    assert zero.xi[0] == 0.0


def test_hotel_in_a_run_follows_the_scenario_seed() -> None:
    def demand(seed: int) -> np.ndarray:
        doc = yaml.safe_load("""
schema_version: 1
meta: {name: hotel}
runtime: {dt_s: 10.0, steps: 50, seed: 1}
buses: [{name: AC, kind: AC, v_base_v: 690.0, s_base_va: 1.0e6, f_base_hz: 50.0}]
units:
- {name: src, type: PowerSource, bus: AC, mode: Vf}
- name: hotel
  type: StochasticHotelLoad
  bus: AC
  params:
    phases: [{start_s: 0.0, p0_w: 2.0e5}]
    noise: [{amplitude_w: 2.0e4, tau_s: 120.0}]
logging: {channels: ["unit.*"]}
""")
        doc["runtime"]["seed"] = seed
        out = run_scenario_v1(validate_scenario(doc))
        d = out.timeseries.column("unit.hotel.P_demand_W")
        assert np.allclose(out.timeseries.column("unit.hotel.terminal.P_W"), d)
        return d

    d1, d1b, d2 = demand(1), demand(1), demand(2)
    assert np.array_equal(d1, d1b) and not np.array_equal(d1, d2)
    assert np.all(d1 >= 0.0) and abs(d1.mean() - 2.0e5) < 3 * 2.0e4

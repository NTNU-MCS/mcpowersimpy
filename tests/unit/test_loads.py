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
        file="tests/fixtures/data/load_profiles/lvac_step_profile.csv",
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


# -- WP6: offline trace import (shaft power, torque and speed, step mean, coverage) ----------

TEST_DATA = {"lvac_step_profile.csv", "ship_mvdc_lvac_profile.csv"}  # synthetic test data
PROFILES = [
    ("synthetic_prop_hotel_profile.csv", ["p_prop_w"]),
    ("synthetic_prop_hotel_profile_6h.csv", ["p_prop_w", "p_hotel_w"]),
    ("lvac_step_profile.csv", ["p_w"]),
    ("ship_mvdc_lvac_profile.csv", ["p_prop_mvdc_w", "p_hotel_lvac_w"]),
]


def _v1_demand(path, cols, interp, hold_b, hold_a, t):
    """The pre-WP6 reader and demand rule (csv module, float(); copied from v1.0)."""
    import csv

    times, powers = [], []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            times.append(float(row["t_s"]))
            powers.append(sum(float(row[c]) for c in cols))
    order = np.argsort(times, kind="stable")
    ts, ps = np.asarray(times)[order], np.asarray(powers)[order]
    if len(ts) == 1:
        p = float(ps[0])
    elif interp == "linear":
        if (t < ts[0] and not hold_b) or (t > ts[-1] and not hold_a):
            p = 0.0
        else:
            p = float(np.interp(t, ts, ps, left=ps[0], right=ps[-1]))
    elif t < ts[0]:
        p = float(ps[0]) if hold_b else 0.0
    elif t > ts[-1]:
        p = float(ps[-1]) if hold_a else 0.0
    else:
        idx = int(np.searchsorted(ts, t, side="right") - 1)
        p = float(ps[max(0, min(idx, len(ps) - 1))])
    return max(0.0, p)


@pytest.mark.parametrize(("name", "cols"), PROFILES)
@pytest.mark.parametrize("interp", ["previous", "linear"])
@pytest.mark.parametrize("holds", [(True, True), (False, False)])
def test_default_import_is_the_v1_reader_bit_for_bit(name, cols, interp, holds) -> None:
    folder = "tests/fixtures/data" if name in TEST_DATA else "src/mcpowersimpy/share/data/generic"
    path = f"{folder}/load_profiles/{name}"
    u = load(
        "TimeSeriesLoad",
        file=path,
        p_cols=cols,
        interpolation=interp,
        hold_before_start=holds[0],
        hold_after_end=holds[1],
    )
    t_end = float(u.times_s[-1])
    for t in np.concatenate([[-5.0, 0.0, t_end, t_end + 3.0], np.linspace(-1, t_end + 1, 997)]):
        assert u.demand_w(float(t)) == _v1_demand(path, cols, interp, *holds, float(t))


def shaft_trace(tmp_path, rows, header="t_s,p_shaft_w"):
    p = tmp_path / "shaft.csv"
    p.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return str(p)


def test_shaft_power_through_the_drive(tmp_path) -> None:
    f = shaft_trace(tmp_path, ["0,100000", "10,200000", "20,0"])
    u = load(
        "TimeSeriesLoad",
        file=f,
        quantity="shaft_power",
        p_col="p_shaft_w",
        drive_efficiency={"type": "constant", "eta": 0.9},
    )
    c = ctx(t_s=5.0)
    # P_dem = 100 kW / 0.9; served in full: P_shaft = 100 kW exactly, loss = P_dem - 100 kW.
    p_dem = u.reference(c).p_w
    assert p_dem == pytest.approx(100e3 / 0.9, rel=1e-15)
    flows = {"terminal": PortFlow(p_dem)}
    out = u.commit(c, flows, 1.0)
    assert out["P_shaft_W"] == 100e3 and out["P_shaft_demand_W"] == 100e3
    assert out["P_shaft_unserved_W"] == 0.0 and out["P_unserved_W"] == 0.0
    assert out["P_loss_drive_W"] == pytest.approx(p_dem - 100e3, rel=1e-15)
    assert u.internal_power_w(flows, c) == -100e3
    assert check_port_flows(u, flows, 1e-6, c) == []
    # capped at half the demand (D4.2 Sec. 4.7.1): unserved electrical and shaft power
    out = u.commit(c, {"terminal": PortFlow(0.5 * p_dem)}, 1.0)
    assert out["P_unserved_W"] == pytest.approx(0.5 * p_dem, rel=1e-15)
    assert out["P_shaft_W"] == pytest.approx(50e3, rel=1e-15)
    assert out["P_shaft_unserved_W"] == pytest.approx(50e3, rel=1e-15)
    assert out["P_loss_W"] >= 0.0


def test_shaft_step_mean_and_forecast(tmp_path) -> None:
    f = shaft_trace(tmp_path, ["0,100000", "10,200000", "20,0"])
    u = load(
        "TimeSeriesLoad",
        file=f,
        quantity="shaft_power",
        p_col="p_shaft_w",
        resample="step_mean",
        drive_efficiency={"type": "constant", "eta": 1.0},
    )
    # mean over [5, 15] = 150 kW; over [15, 25] = (5*200 + 5*0)/10 = 100 kW
    assert u.reference(ctx(t_s=5.0, dt_s=10.0)).p_w == pytest.approx(150e3, rel=1e-15)
    assert u.forecast_p_w(np.array([5.0, 15.0])).tolist() == pytest.approx([150e3, 100e3])


def test_torque_and_speed_in_rpm(tmp_path) -> None:
    f = shaft_trace(tmp_path, ["0,1000,600", "10,-500,600", "20,0,0"], "t_s,tq,n")
    u = load(
        "TimeSeriesLoad",
        file=f,
        quantity="torque_speed",
        torque_col="tq",
        speed_col="n",
        speed_unit="rpm",
        drive_efficiency={"type": "constant", "eta": 1.0},
    )
    # 1000 N m at 600 r/min: 1000 * 20 pi = 62 831.85 W; -500 N m (regeneration) clipped to 0,
    # its energy 500 * 20 pi * 10 s reported.
    assert u.demand_w(1.0) == pytest.approx(1000.0 * 20.0 * math.pi, rel=1e-15)
    assert u.demand_w(12.0) == 0.0
    assert u.negative_clipped_j == pytest.approx(500.0 * 20.0 * math.pi * 10.0, rel=1e-15)


@pytest.mark.parametrize(
    ("params", "fragment"),
    [
        ({"quantity": "shaft_power", "p_col": "p_shaft_w"}, "needs a drive"),
        ({"quantity": "torque_speed", "torque_col": "a"}, "torque_col and speed_col"),
        ({"torque_col": "a", "speed_col": "b"}, "need quantity torque_speed"),
        (
            {
                "drive_efficiency": {"type": "constant", "eta": 0.9},
                "drive_chain": [{"efficiency": {"type": "constant", "eta": 0.9}}],
            },
            "not both",
        ),
        ({"t_start": "2026-01-01"}, "t_start needs"),
    ],
)
def test_trace_parameter_errors(tmp_path, params, fragment) -> None:
    from pydantic import ValidationError

    f = shaft_trace(tmp_path, ["0,1", "1,2"])
    with pytest.raises(ValidationError, match=fragment):
        load("TimeSeriesLoad", file=f, **params)


def test_coverage_check(tmp_path) -> None:
    f = shaft_trace(tmp_path, ["0,1", "10,2"], "t_s,p_w")
    u = load("TimeSeriesLoad", file=f, interpolation="linear", coverage="error")
    u.bind_run(1.0, 11)  # last point at 10 s: covered
    with pytest.raises(ValueError, match="exceeds the trace"):
        u.bind_run(1.0, 12)
    held = load("TimeSeriesLoad", file=f, resample="step_mean")  # held: covers [0, 20] s
    held.bind_run(1.0, 20)
    with pytest.warns(UserWarning, match="exceeds the trace"):
        held.bind_run(1.0, 21)
    load("TimeSeriesLoad", file=f, coverage="ignore").bind_run(1.0, 999)


def test_sidecar_sample_mismatch_warns(tmp_path) -> None:
    import json

    f = shaft_trace(tmp_path, ["0,1", "1,2"], "t_s,p_w")
    (tmp_path / "shaft.meta.json").write_text(
        json.dumps({"columns": {"p_w": {"sample": "zoh"}}}), encoding="utf-8"
    )
    with pytest.warns(UserWarning, match="zero-order-hold"):
        load("TimeSeriesLoad", file=f, p_col="p_w", interpolation="linear")

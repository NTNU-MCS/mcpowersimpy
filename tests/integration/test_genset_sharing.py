"""WP2 commit (c): genset L1 load sharing on one AC bus (droop, isochronous, mixed), two to three
units. Hand calculations with delta = (f_ref - f) / f_ref and D = p0 + k delta, k = P_n / d,
p0 = k (f_nl - f_ref) / f_ref (PowerSysSim and HES background notes)."""

from __future__ import annotations

from typing import Any

import pytest

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.solver import share_droop, share_mixed


def genset(name: str, rating_w: float, **params: Any) -> dict[str, Any]:
    p = {"s_rating_va": rating_w, "p_max_pu": rating_w / 1e6, "f_ref_hz": 50.0}
    p.update(params)
    return {"name": name, "type": "ACGeneratorSet", "bus": "AC", "mode": "droop", "params": p}


def run(units: list[dict[str, Any]], load_w: float) -> dict[str, float]:
    doc = {
        "schema_version": 1,
        "meta": {"name": "genset_sharing"},
        "runtime": {"dt_s": 1.0, "steps": 2},
        "buses": [
            {"name": "AC", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1.0e6, "f_base_hz": 50.0}
        ],
        "units": [
            *units,
            {"name": "load", "type": "ConstantPowerLoad", "bus": "AC", "params": {"p_w": load_w}},
        ],
        "logging": {"channels": ["unit.*"]},
    }
    out = run_scenario_v1(validate_scenario(doc))
    ts = out.timeseries
    res = {}
    for u in units:
        res[u["name"]] = -float(ts.column(f"unit.{u['name']}.ac.P_W")[-1])
        res[u["name"] + ".f"] = float(ts.column(f"unit.{u['name']}.f_hz")[-1])
    assert float(ts.column("system.max_abs_bus_residual_pu")[-1]) < 1e-6
    return res


def test_droop_equal_per_unit_sharing() -> None:
    # d = 4 %, f_nl = 52 Hz: p0 = k * 0.04 = P_n. 3e6 + 75e6 delta = 1.5e6 -> delta = -0.02.
    r = run(
        [
            genset("g1", 1e6, speed_droop_percent=4.0, f_no_load_hz=52.0),
            genset("g2", 2e6, speed_droop_percent=4.0, f_no_load_hz=52.0),
        ],
        1.5e6,
    )
    assert r["g1"] == pytest.approx(0.5e6) and r["g2"] == pytest.approx(1.0e6)
    assert r["g1.f"] == pytest.approx(51.0) and r["g2.f"] == pytest.approx(51.0)


def test_droop_unequal_droops() -> None:
    # f_nl = 51 Hz; g1: k = 25e6, p0 = 0.5e6; g2 (2 %): k = 100e6, p0 = 2e6.
    # 2.5e6 + 125e6 delta = 1.5e6 -> delta = -0.008, f = 50.4 Hz, D = 0.3 and 1.2 MW.
    r = run(
        [
            genset("g1", 1e6, speed_droop_percent=4.0, f_no_load_hz=51.0),
            genset("g2", 2e6, speed_droop_percent=2.0, f_no_load_hz=51.0),
        ],
        1.5e6,
    )
    assert r["g1"] == pytest.approx(0.3e6) and r["g2"] == pytest.approx(1.2e6)
    # Both droop lines give the same frequency: 51 - 0.04 * 0.3 * 50 = 51 - 0.02 * 0.6 * 50.
    assert r["g1.f"] == pytest.approx(50.4) and r["g2.f"] == pytest.approx(50.4)


def test_isochronous_equal_per_unit_sharing() -> None:
    r = run(
        [
            genset("g1", 1e6, governor="isochronous"),
            genset("g2", 2e6, governor="isochronous"),
            genset("g3", 1e6, governor="isochronous"),
        ],
        2.0e6,
    )
    assert (r["g1"], r["g2"], r["g3"]) == pytest.approx((0.5e6, 1.0e6, 0.5e6))
    assert r["g1.f"] == 50.0


def test_mixed_droop_holds_its_reference_power() -> None:
    # g1 droop: at f_ref it delivers p0 = 0.5 MW; the isochronous g2 takes the rest.
    units = [
        genset("g1", 1e6, speed_droop_percent=4.0, f_no_load_hz=51.0),
        genset("g2", 2e6, governor="isochronous"),
    ]
    r = run(units, 1.5e6)
    assert r["g1"] == pytest.approx(0.5e6) and r["g2"] == pytest.approx(1.0e6)
    assert r["g1.f"] == pytest.approx(50.0)
    # 2.6 MW: g2 saturates at 2 MW, g1 moves along its droop line to 0.6 MW, f = 49.8 Hz.
    r = run(units, 2.6e6)
    assert r["g2"] == pytest.approx(2.0e6) and r["g1"] == pytest.approx(0.6e6)
    assert r["g1.f"] == pytest.approx(50.0 * (1.0 - 0.1e6 / 25e6))


def test_droop_with_a_saturated_unit() -> None:
    r = run(
        [
            genset("g1", 1e6, speed_droop_percent=4.0, f_no_load_hz=52.0, p_max_pu=0.4),
            genset("g2", 2e6, speed_droop_percent=4.0, f_no_load_hz=52.0),
        ],
        1.5e6,
    )
    assert r["g1"] == pytest.approx(0.4e6) and r["g2"] == pytest.approx(1.1e6)


def test_share_mixed_is_continuous_and_matches_pure_rules() -> None:
    p0, k, lo, hi = [0.5e6, 0.0], [25e6, 2e6], [0.0, 0.0], [1e6, 2e6]
    prev = None
    for x in [i * 1e4 for i in range(0, 301)]:
        d = share_mixed(x, p0, k, lo, hi, [False, True])
        assert sum(d) == pytest.approx(x, abs=1e-6)
        if prev is not None:
            assert all(b >= a - 1e-6 for a, b in zip(prev, d, strict=True))
        prev = d
    # All isochronous: the same as the droop rule.
    assert share_droop(1.2e6, [0.0, 0.0], [1e6, 2e6], [0, 0], [1e6, 2e6]) == pytest.approx(
        [0.4e6, 0.8e6]
    )


def test_droop_mode_without_rating_is_rejected() -> None:
    with pytest.raises(Exception, match="droop"):
        run(
            [
                {
                    "name": "g1",
                    "type": "ACGeneratorSet",
                    "bus": "AC",
                    "mode": "droop",
                    "params": {"speed_droop_percent": 4.0},
                },
                genset("g2", 2e6, speed_droop_percent=4.0),
            ],
            1e6,
        )

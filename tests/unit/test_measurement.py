"""Measurement layer of the EEMS (WP5; D4.2 Sec. 3.2 latency, Sec. 3.3 noise): hand values."""

from __future__ import annotations

import math

import numpy as np
import pytest

from mcpowersimpy.config.schema import ObservationSpec
from mcpowersimpy.control.eems.measurement import Measurement, is_discrete

CHANNELS = ["k", "t_s", "unit.b.soc", "unit.b.dc.P_W", "unit.b.flag_limiting", "bus.LV.demand_w"]


def meas(seed: int = 1, dt: float = 1.0, **spec) -> Measurement:
    return Measurement(ObservationSpec.model_validate(spec), CHANNELS, dt, seed, lambda n: 1.0e6)


def test_pure_delay_of_three_steps() -> None:
    m = meas(latency=[{"channels": ["unit.b.dc.P_W"], "kind": "delay", "delay_s": 3.0}])
    out = []
    for k in range(8):
        m.update("unit.b.dc.P_W", float(k))
        out.append(m.measured("unit.b.dc.P_W", float(k)))
    assert out == [0.0, 0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 4.0]  # first sample held, then x_(k-3)


def test_first_order_lag_step_response() -> None:
    tau, dt = 5.0, 0.5
    m = meas(dt=dt, latency=[{"channels": ["bus.*.demand_w"], "kind": "lag", "tau_s": tau}])
    m.update("bus.LV.demand_w", 0.0)
    for k in range(1, 41):  # unit step at k = 1, held over each step (exact discretisation)
        m.update("bus.LV.demand_w", 1.0)
        assert m.measured("bus.LV.demand_w", 1.0) == pytest.approx(
            1.0 - math.exp(-k * dt / tau), abs=1e-12
        )


def test_noise_statistics_seed_and_independence() -> None:
    spec = {
        "noise": [
            {"channels": ["unit.b.dc.P_W"], "sigma_pu": 0.02},
            {"channels": ["unit.b.soc"], "sigma": 0.005},
        ]
    }
    m = meas(seed=7, **spec)
    n = 100_000
    e_p, e_s = np.empty(n), np.empty(n)
    for i in range(n):
        m.draw()
        e_p[i] = m.measured("unit.b.dc.P_W", 0.0)
        e_s[i] = m.measured("unit.b.soc", 0.5) - 0.5
    sigma = 0.02 * 1.0e6
    assert abs(e_p.mean()) < 3 * sigma / math.sqrt(n)
    assert e_p.std() == pytest.approx(sigma, rel=0.01)  # sampling error about 0.2 %
    assert e_s.std() == pytest.approx(0.005, rel=0.02)
    assert abs(np.corrcoef(e_p, e_s)[0, 1]) < 4 / math.sqrt(n)  # separate rule streams
    again = meas(seed=7, **spec)
    other = meas(seed=8, **spec)
    again.draw()
    other.draw()
    m2 = meas(seed=7, **spec)
    m2.draw()
    assert again.measured("unit.b.soc", 0.5) == m2.measured("unit.b.soc", 0.5)
    assert other.measured("unit.b.soc", 0.5) != m2.measured("unit.b.soc", 0.5)


def test_noise_after_delay_and_soc_clipped() -> None:
    m = meas(
        latency=[{"channels": ["unit.b.soc"], "kind": "delay", "delay_s": 1.0}],
        noise=[{"channels": ["unit.b.soc"], "sigma": 10.0}],
    )
    m.update("unit.b.soc", 0.2)
    m.update("unit.b.soc", 0.3)
    m.draw()
    v = m.measured("unit.b.soc", 0.3)
    assert v in (0.0, 1.0)  # a large noise sample is clipped to [0, 1]
    assert m.logged()["meas.unit.b.soc"] == v


def test_off_is_pass_through_and_errors() -> None:
    m = meas()
    assert not m.active and m.channels() == []
    assert m.measured("unit.b.soc", 0.123456789) == 0.123456789
    with pytest.raises(ValueError, match="no channel matches"):
        meas(noise=[{"channels": ["unit.x.*"], "sigma": 1.0}])
    with pytest.raises(ValueError, match="discrete signal"):
        meas(noise=[{"channels": ["unit.b.flag_*"], "sigma": 1.0}])
    with pytest.raises(ValueError, match="sigma_pu needs a power channel"):
        Measurement(
            ObservationSpec.model_validate(
                {"noise": [{"channels": ["unit.b.soc"], "sigma_pu": 0.1}]}
            ),
            CHANNELS,
            1.0,
            1,
            lambda n: None,
        )
    assert is_discrete("pms.state") and is_discrete("unit.g.lc_state")
    assert not is_discrete("unit.b.soc")

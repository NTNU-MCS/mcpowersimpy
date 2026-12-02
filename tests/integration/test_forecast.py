"""EEMS forecast (WP5; D4.2 Sec. 6.4 ``forecast(h)``): the perfect forecast equals the realised
demand of the run, including a timeline load switch-off; persistence and seeded errors."""

from __future__ import annotations

import copy
from collections.abc import Mapping

import numpy as np
from helpers import GENERIC_SCENARIOS

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control import supervisor_factory
from mcpowersimpy.control.eems import EemsStrategy, Forecast
from mcpowersimpy.core.engine import Engine

PATH = GENERIC_SCENARIOS / "systems" / "full_chain_bess.yaml"


def _run(monkeypatch, forecast: dict, at: float = 0.0):
    got: list[Forecast] = []

    class Look(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            if abs(t_s - at) < 1e-9:
                got.append(self.io.forecast(12.0 - at, step_s=0.1))
            return {}

    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Look", Look)
    doc = copy.deepcopy(load_document(PATH))
    doc["timeline"] = [
        *doc.get("timeline", []),
        {"at_s": 5.0, "action": "mode", "unit": "lvac_hotel_load", "mode": "off"},
    ]
    doc["supervisor"] = {"type": "Look", "forecast": forecast}
    out = Engine(validate_scenario(doc, base_dir=PATH.parent)).run()
    return got[0], out.timeseries


def test_perfect_forecast_equals_the_realised_demand(monkeypatch) -> None:
    fc, ts = _run(monkeypatch, {"kind": "perfect"})
    t = ts.column("t_s")
    assert len(fc.t_s) == 120
    np.testing.assert_allclose(fc.t_s, t, rtol=0, atol=1e-9)
    mvdc = ts.column("unit.mvdc_prop_load.terminal.P_W")
    lvac = ts.column("unit.lvac_hotel_load.terminal.P_W")
    np.testing.assert_array_equal(fc.by_unit["mvdc_prop_load"], mvdc)
    np.testing.assert_array_equal(fc.by_unit["lvac_hotel_load"], lvac)
    assert np.all(lvac[t >= 5.0 - 1e-9] == 0.0) and np.all(lvac[t < 5.0] > 0.0)
    np.testing.assert_array_equal(fc.demand_w["MVDC"], np.maximum(0.0, mvdc))
    np.testing.assert_array_equal(fc.demand_w["LVAC"], np.maximum(0.0, lvac))
    assert np.all(fc.demand_w["LVDC"] == 0.0)
    assert fc.co2_kg_per_kg["genset1"] > 0.0


def test_persistence_and_seeded_error(monkeypatch) -> None:
    fc, ts = _run(monkeypatch, {"kind": "persistence"}, at=3.0)
    k = int(round(3.0 / 0.1))
    assert np.all(fc.demand_w["MVDC"] == ts.column("unit.mvdc_prop_load.terminal.P_W")[k])
    assert fc.by_unit == {}
    a, _ = _run(monkeypatch, {"kind": "perfect", "sigma_pu": 0.05})
    b, _ = _run(monkeypatch, {"kind": "perfect", "sigma_pu": 0.05})
    exact, _ = _run(monkeypatch, {"kind": "perfect"})
    np.testing.assert_array_equal(a.demand_w["MVDC"], b.demand_w["MVDC"])  # seeded
    rel = a.demand_w["MVDC"] / exact.demand_w["MVDC"] - 1.0
    assert 0.02 < rel.std() < 0.08 and abs(rel.mean()) < 0.03
    none, _ = _run(monkeypatch, {"kind": "none"})
    assert none.demand_w == {} and len(none.t_s) == 120

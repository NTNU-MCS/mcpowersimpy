"""Convex fuel models for EEMS strategies (WP5): hull and quadratic fits of the plant's own fuel
mapping; the measured SFOC curve of the plant is unchanged."""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest
from helpers import FIXTURES

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.plant.producers.sfoc import fuel_rate_model, lower_hull

PATH = FIXTURES / "units" / "ac_genset.yaml"
SORENSEN = (
    "src/mcpowersimpy/share/data/generic/genset/sfoc_sorensen2017_hml400kw_variable_speed.csv"
)


def _engine(**params: Any) -> Engine:
    doc = copy.deepcopy(load_document(PATH))
    g = next(u for u in doc["units"] if u["name"] == "genset1")
    g["params"].update(params)
    return Engine(validate_scenario(doc, base_dir=PATH.parent))


def _sorensen() -> Any:
    eng = _engine(
        s_rating_va=400.0e3,
        i_ac_max_a=1.0e4,
        rs_pu=0.0,
        sfoc={
            "type": "power_csv",
            "file": SORENSEN,
            "power_col": "power_kw",
            "sfoc_col": "sfoc_g_per_kwh",
        },
    )
    return eng.net.units["genset1"]


def test_lower_hull_by_hand() -> None:
    pts = [(0.0, 0.0), (1.0, 2.0), (2.0, 1.0), (3.0, 3.0), (4.0, 5.0), (5.0, 7.0)]
    # (1, 2) lies above the chord; (3, 3) and (4, 5) lie on the chord from (2, 1) to (5, 7)
    # (slope 2) and are dropped.
    assert lower_hull(pts) == [(0.0, 0.0), (2.0, 1.0), (5.0, 7.0)]


def test_sorensen_hull_removes_both_local_minima() -> None:
    g = _sorensen()
    model = fuel_rate_model(g, "hull", n_grid=370)  # 1 kW grid from 30 kW (first data point)
    assert (model.p_min_w, model.p_max_w) == (30.0e3, 400.0e3)
    ps = np.linspace(30.0e3, 400.0e3, 371)
    plant_f = np.array([g.fuel_rate_at(p) for p in ps])
    hull_f = np.array([model.fuel_rate(p) for p in ps])
    assert np.all(hull_f <= plant_f * (1 + 1e-12))
    slopes = [s for s, _ in model.segments()]
    assert all(b >= a for a, b in zip(slopes, slopes[1:], strict=False))  # convex
    plant_sfoc = plant_f * 3.6e9 / ps
    hull_sfoc = hull_f * 3.6e9 / ps

    def interior_minima(y: np.ndarray) -> int:
        return int(np.sum((y[1:-1] < y[:-2] - 1e-9) & (y[1:-1] <= y[2:])))

    assert interior_minima(plant_sfoc) >= 2  # about 110 to 125 kW and 325 kW, as measured
    assert interior_minima(hull_sfoc) == 0
    # Hull vertices 30, 90 and 400 kW; the largest SFOC gap, 13.6 g/kWh, lies on the hump
    # between the two measured minima (docs/modules/sfoc_convex.md).
    assert model.p_w == (30.0e3, 90.0e3, 400.0e3)
    assert model.max_dev_g_per_kwh == pytest.approx(np.max(np.abs(hull_sfoc - plant_sfoc)))
    assert model.max_dev_g_per_kwh == pytest.approx(13.5627, abs=1e-4)
    p_worst = ps[int(np.argmax(np.abs(hull_sfoc - plant_sfoc)))]
    assert 150.0e3 <= p_worst <= 200.0e3
    # The plant keeps the measured curve.
    assert g._sfoc.sfoc_g_per_kwh(0.0, 325.0) == pytest.approx(200.9)
    assert g._sfoc.sfoc_g_per_kwh(0.0, 150.0) == pytest.approx(220.7)


def test_quadratic_fit() -> None:
    eng = _engine(sfoc={"type": "constant", "value": 200.0}, rs_pu=0.0)
    g = eng.net.units["genset1"]
    m = fuel_rate_model(g, "quadratic", p_min_w=100.0e3)
    a, b, c = m.coeffs
    assert 0.0 <= c < 1e-20  # F linear: c is zero to round-off (or the linear fallback)
    assert b == pytest.approx(200.0 / 3.6e9, rel=1e-9) and abs(a) < 1e-9
    assert m.max_dev_g_per_kwh < 1e-6
    s = _sorensen()
    q = fuel_rate_model(s, "quadratic")
    assert q.coeffs[2] >= 0.0 and q.max_dev_g_per_kwh > 0.0
    with pytest.raises(ValueError, match="hull model"):
        q.segments()


@pytest.mark.parametrize("basis", ["electrical", "mechanical"])
def test_fuel_rate_at_equals_the_plant(basis: str) -> None:
    params = {"fuel_power_basis": basis, "rs_pu": 0.01, "p_fixed_loss_w": 2.0e3}
    if basis == "mechanical":
        params["engine_rated_power_w"] = 1.05e6
    eng = _engine(**params)
    out = eng.run()
    g = eng.net.units["genset1"]
    r = out.timeseries[-1]
    p, q = -r["unit.genset1.ac.P_W"], -r["unit.genset1.ac.Q_var"]
    assert g.fuel_rate_at(p, q) == pytest.approx(r["unit.genset1.fuel_flow_kg_s"], rel=1e-14)


def test_eems_fuel_model(monkeypatch) -> None:
    from mcpowersimpy.control import supervisor_factory
    from mcpowersimpy.control.eems import EemsStrategy

    got: list[Any] = []

    class Look(EemsStrategy):
        def step(self, t_s: float) -> Mapping[str, float]:
            if t_s == 0.0:
                got.append(self.io.fuel_model("gen"))
                got.append(self.io.fuel_model("gen"))
                with pytest.raises(ValueError, match="not a genset"):
                    self.io.fuel_model("load")
            return {}

    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "Look", Look)
    doc = copy.deepcopy(load_document(PATH))
    doc["supervisor"] = {"type": "Look", "units": {"gen": "genset1", "load": "gen_load"}}
    Engine(validate_scenario(doc, base_dir=PATH.parent)).run()
    assert got[0] is got[1] and got[0].method == "hull"

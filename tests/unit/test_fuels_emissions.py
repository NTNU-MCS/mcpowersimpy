"""Fuel data, the MARPOL NOx limit helper and the genset NOx curve (WP5)."""

from __future__ import annotations

import copy

import pytest
from helpers import GENERIC_SCENARIOS

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.kpi.emissions import imo_nox_limit_g_per_kwh
from mcpowersimpy.kpi.fuels import fuel_table, get_fuel


def test_fuel_table_values_of_mepc_364_79() -> None:
    t = fuel_table()
    expected = {  # LCV MJ/kg, C_F t-CO2/t-fuel (MEPC.364(79), para. 2.2.1)
        "diesel": (42.7, 3.206),
        "lfo": (41.2, 3.151),
        "hfo": (40.2, 3.114),
        "lpg_propane": (46.3, 3.000),
        "lpg_butane": (45.7, 3.030),
        "ethane": (46.4, 2.927),
        "lng": (48.0, 2.750),
        "methanol": (19.9, 1.375),
        "ethanol": (26.8, 1.913),
        "hydrogen": (120.0, 0.0),
    }
    assert {k: (v.lhv_mj_per_kg, v.cf_co2) for k, v in t.items()} == expected
    with pytest.raises(ValueError, match="unknown fuel 'jet'"):
        get_fuel("jet")


def test_imo_nox_limits() -> None:
    assert imo_nox_limit_g_per_kwh(100.0, "II") == 14.4
    assert imo_nox_limit_g_per_kwh(500.0, "II") == pytest.approx(44.0 * 500.0**-0.23)
    assert imo_nox_limit_g_per_kwh(1500.0, "III") == pytest.approx(9.0 * 1500.0**-0.2)
    assert imo_nox_limit_g_per_kwh(2500.0, "I") == 9.8
    with pytest.raises(ValueError):
        imo_nox_limit_g_per_kwh(0.0)


def test_genset_nox_curve_channels_and_book() -> None:
    path = GENERIC_SCENARIOS / "units" / "ac_genset.yaml"
    doc = copy.deepcopy(load_document(path))
    g = next(u for u in doc["units"] if u["name"] == "genset1")
    g["params"]["nox"] = {"type": "constant", "value": 9.0}
    out = Engine(validate_scenario(doc, base_dir=path.parent)).run()
    ts = out.timeseries
    nox = ts.column("unit.genset1.nox_flow_kg_s")
    fuel = ts.column("unit.genset1.fuel_flow_kg_s")
    sfoc = ts.column("unit.genset1.sfoc_g_per_kwh")
    assert nox == pytest.approx(fuel * 9.0 / sfoc, rel=1e-12)  # same power basis
    book = out.summary["kpis"]["book"]
    assert book["emissions"]["nox"]["kg"] == pytest.approx(
        ts.column("unit.genset1.nox_kg")[-1], rel=1e-12
    )
    info = {u["name"]: u for u in out.summary["unit_info"]}["genset1"]["ratings"]["fuel"]
    assert info["nox"] is True
    plain = Engine(validate_scenario(load_document(path), base_dir=path.parent)).run()
    assert "unit.genset1.nox_kg" not in plain.timeseries.names
    assert "nox" not in plain.summary["kpis"]["book"]["emissions"]

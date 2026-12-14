"""Grid-forming chain of D4.2 Table 2 at L1 (WP4 commit b): the AFE forms MVAC (``Vf``), the
DAB holds MVDC from LVDC (``Vdc`` with ``regulated_port: mv``), the BESS converter holds LVDC
(``Vdc``); and an AFE in ``droop`` sharing an AC island with a genset.

Constant efficiencies (eta at the output port, reference-model convention), ideal source behind the BESS
converter. Hand calculations in the test docstrings.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine

ETA = 0.98
ETA_BESS = 0.97
TOL_W = 1.0e-3  # solver tolerance: 1e-9 pu on 1 MVA


def bus(name: str, kind: str, v: float) -> dict[str, Any]:
    b = {"name": name, "kind": kind, "v_base_v": v, "s_base_va": 1.0e6}
    if kind == "AC":
        b["f_base_hz"] = 50.0
    return b


def afe_unit(mode: str, **extra: Any) -> dict[str, Any]:
    return {
        "name": "afe",
        "type": "AFEMvacMvdcConverter",
        "ports": {"ac": "MVAC", "dc": "MVDC"},
        "mode": mode,
        "params": {"efficiency": {"type": "constant", "eta": ETA}, "p_min_pu": -1.0},
        **extra,
    }


def gfm_chain(steps: int = 3) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "meta": {"name": "gfm_chain"},
        "runtime": {"dt_s": 1.0, "steps": steps},
        "buses": [
            bus("ESS", "DC", 800.0),
            bus("LVDC", "DC", 800.0),
            bus("MVDC", "DC", 5000.0),
            bus("MVAC", "AC", 3300.0),
        ],
        "units": [
            {"name": "bess", "type": "PowerSource", "bus": "ESS", "mode": "Vdc"},
            {
                "name": "bess_conv",
                "type": "DcDcConverter",
                "ports": {"dc_in": "ESS", "dc_out": "LVDC"},
                "mode": "Vdc",
                "params": {"efficiency": {"type": "constant", "eta": ETA_BESS}},
            },
            {
                "name": "dab",
                "type": "DABMvdcLvdcConverter",
                "ports": {"mv": "MVDC", "lv": "LVDC"},
                "mode": "Vdc",
                "regulated_port": "mv",
                "params": {
                    "efficiency": {"type": "constant", "eta": ETA},
                    "p_min_pu": -1.0,
                    "k_l": 1.35,
                    "delta_max_rad": 1.2,
                },
            },
            afe_unit("Vf", f_ref_pu=1.0),
            {
                "name": "mv_load",
                "type": "ConstantPowerLoad",
                "bus": "MVAC",
                "params": {"p_w": 300e3},
            },
            {
                "name": "lv_load",
                "type": "ConstantPowerLoad",
                "bus": "LVDC",
                "params": {"p_w": 100e3},
            },
        ],
    }


def run(doc: dict[str, Any]) -> list[dict[str, float]]:
    out = Engine(validate_scenario(doc)).run()
    rows = list(out.timeseries)
    for r in rows:
        assert r["system.max_abs_bus_residual_pu"] < 1e-9
        assert r["system.unserved_power_w"] == 0.0
        assert r["solver.converged"] == 1.0
    assert out.summary["kpis"]["loss_problem_steps"] == 0
    return rows


def test_gfm_chain_balances_from_the_bess() -> None:
    """AFE delivers 300 kW into MVAC (Q3): draws 300 / 0.98 from MVDC. The DAB holds MVDC,
    delivering that at mv (reverse flow lv -> mv) and drawing it / 0.98 from LVDC. The BESS
    converter delivers that plus the 100 kW LVDC load and draws the sum / 0.97 from the ideal
    source."""
    rows = run(gfm_chain())
    mv = 300e3 / ETA
    lv_draw = mv / ETA
    lvdc = lv_draw + 100e3
    for r in rows:
        assert r["unit.afe.ac.P_W"] == pytest.approx(-300e3, abs=TOL_W)
        assert r["unit.afe.dc.P_W"] == pytest.approx(mv, abs=TOL_W)
        assert r["unit.dab.mv.P_W"] == pytest.approx(-mv, abs=TOL_W)
        assert r["unit.dab.lv.P_W"] == pytest.approx(lv_draw, abs=TOL_W)
        assert r["unit.bess_conv.dc_out.P_W"] == pytest.approx(-lvdc, abs=TOL_W)
        assert r["unit.bess.terminal.P_W"] == pytest.approx(-lvdc / ETA_BESS, abs=TOL_W)
        assert r["bus.MVAC.f_pu"] == 1.0 and r["bus.MVDC.v_pu"] == 1.0


def test_dab_port_choice_in_a_mode_event() -> None:
    """At 1 s an MVDC source starts (Vdc), the AFE and the MV load go off, the BESS converter
    goes to standby and the DAB switches to hold LVDC (mode event with ``port: lv``). Then the DAB
    delivers the 100 kW LVDC load and draws 100 / 0.98 kW from MVDC."""
    doc = gfm_chain(steps=3)
    doc["units"].append(
        {
            "name": "mv_src",
            "type": "PowerSource",
            "bus": "MVDC",
            "mode": "Vdc",
            "lifecycle": {"initial": "OFF"},
        }
    )
    doc["timeline"] = [
        {"at_s": 1.0, "action": "lifecycle", "unit": "mv_src", "command": "START"},
        {"at_s": 1.0, "action": "lifecycle", "unit": "mv_src", "command": "RUN"},
        {"at_s": 1.0, "action": "mode", "unit": "mv_load", "mode": "off"},
        {"at_s": 1.0, "action": "mode", "unit": "afe", "mode": "standby"},
        {"at_s": 1.0, "action": "mode", "unit": "bess_conv", "mode": "standby"},
        {"at_s": 1.0, "action": "mode", "unit": "dab", "mode": "Vdc", "port": "lv"},
    ]
    rows = run(doc)
    assert rows[0]["unit.dab.mv.P_W"] == pytest.approx(-300e3 / ETA, abs=TOL_W)
    for r in rows[1:]:
        assert r["unit.dab.lv.P_W"] == pytest.approx(-100e3, abs=TOL_W)
        assert r["unit.dab.mv.P_W"] == pytest.approx(100e3 / ETA, abs=TOL_W)
        assert r["unit.mv_src.terminal.P_W"] == pytest.approx(-100e3 / ETA, abs=TOL_W)
        assert r["unit.bess.terminal.P_W"] == 0.0


def test_schema_rejects_an_invalid_port_choice() -> None:
    doc = gfm_chain()
    doc["units"][2]["regulated_port"] = "dc"
    with pytest.raises(ValueError, match="not selectable"):
        validate_scenario(doc)
    doc = gfm_chain()
    doc["timeline"] = [{"at_s": 1.0, "action": "mode", "unit": "dab", "mode": "Vdc", "port": "x"}]
    with pytest.raises(ValueError, match="not selectable"):
        validate_scenario(doc)


def test_afe_droop_shares_an_ac_island_with_a_genset() -> None:
    """Genset (1 MVA, 4 % droop, f_nl = f_ref): k = 1e6 / 0.04 = 25e6 W/pu, p0 = 0. AFE droop
    k_w = 25e6, p0 = 0. Load 400 kW: equal shares of 200 kW; the AFE draws 200 / 0.98 kW from
    MVDC (held by an ideal source)."""
    doc = {
        "schema_version": 1,
        "meta": {"name": "afe_genset_droop"},
        "runtime": {"dt_s": 1.0, "steps": 2},
        "buses": [bus("MVDC", "DC", 5000.0), bus("MVAC", "AC", 3300.0)],
        "units": [
            {"name": "mv_src", "type": "PowerSource", "bus": "MVDC", "mode": "Vdc"},
            afe_unit("droop", droop={"k_w": 25.0e6, "p0_w": 0.0}),
            {
                "name": "gen",
                "type": "ACGeneratorSet",
                "bus": "MVAC",
                "mode": "droop",
                "params": {
                    "s_rating_va": 1.0e6,
                    "speed_droop_percent": 4.0,
                    "f_ref_hz": 50.0,
                    "f_no_load_hz": 50.0,
                    "p_max_pu": 1.0,
                    "sfoc": {"type": "constant", "value": 200.0},
                },
            },
            {"name": "load", "type": "ConstantPowerLoad", "bus": "MVAC", "params": {"p_w": 400e3}},
        ],
    }
    for r in run(doc):
        assert r["unit.afe.ac.P_W"] == pytest.approx(-200e3, abs=TOL_W)
        assert r["unit.gen.ac.P_W"] == pytest.approx(-200e3, abs=TOL_W)
        assert r["unit.afe.dc.P_W"] == pytest.approx(200e3 / ETA, abs=TOL_W)

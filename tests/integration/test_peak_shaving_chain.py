"""GensetPeakShaving (WP8) on the full SST chain of ``full_chain_bess`` (genset 1 MVA, transformer,
AFE, DAB holding LVDC, BESS converter as Vdc backup, inverter; constant efficiencies).

A 400 kW load step on MVDC from 20 s to 50 s lifts the genset above the start level 0.85; the
strategy holds the genset at the target 0.80 through the BESS converter (P mode at LVDC; the
surplus over the LVDC load flows back to MVDC through the DAB), then releases it when the step
ends, and the converter returns to its Vdc backup role. The loop gain per EEMS period is
1 - gain k with k about 1 / eta_chain, so the error falls by about 0.15 per second.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest
from helpers import FIXTURES

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import run_scenario_v1

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "system"))
from verification import verify_run  # noqa: E402

PATH = FIXTURES / "systems" / "full_chain_bess.yaml"


def _scenario():
    d = load_document(PATH)
    d["meta"]["name"] = "peak_shaving_chain"
    d["runtime"] = {"dt_s": 1.0, "steps": 80, "seed": 1}
    d["units"].append(
        {"name": "step_load", "type": "ConstantPowerLoad", "bus": "MVDC", "params": {"p_w": 0.0}}
    )
    d["timeline"] = [
        {"at_s": 20.0, "action": "reference", "unit": "step_load", "p_w": 400.0e3},
        {"at_s": 50.0, "action": "reference", "unit": "step_load", "p_w": 0.0},
    ]
    d["supervisor"] = {
        "type": "GensetPeakShaving",
        "config": {
            "groups": [
                {"name": "sst", "gensets": ["genset1"], "bess_converters": ["lvdc_ess_conv"]}
            ],
            "shaving": {"start_pu": 0.85, "target_pu": 0.80, "gain": 0.8},
            "recharge": {"enabled": False},
        },
    }
    return validate_scenario(d, base_dir=PATH.parent)


def test_genset_held_at_target_and_released() -> None:
    sc = _scenario()
    out = run_scenario_v1(sc)
    ts = out.timeseries
    t = np.asarray(ts.column("t_s"))
    p_g = -np.asarray(ts.column("unit.genset1.ac.P_W"))
    p_b = -np.asarray(ts.column("unit.lvdc_ess_conv.dc_out.P_W"))
    mode = np.asarray(ts.column("supervisor.sst.mode"))
    load = p_g / 1.0e6
    before, held, after = (t >= 10) & (t < 20), (t >= 30) & (t < 50), t >= 53
    assert load[before].max() < 0.85 and np.all(mode[before] == 0.0)
    assert load[(t >= 20) & (t < 22)].max() > 0.85  # the step before the strategy reacts
    assert load[held] == pytest.approx(0.80, abs=1e-6)
    # The strategy's loading is the last committed row over UnitObs.rating_w (s_rating_va 1 MVA).
    sup_load = np.asarray(ts.column("supervisor.sst.load_pu"))
    assert sup_load[1:] == pytest.approx(load[:-1], rel=1e-12)
    assert np.all(mode[held] == 1.0) and p_b[held].min() > 5.0e4  # about 77.5 kW
    assert np.all(mode[after] == 0.0)
    assert p_b[after] == pytest.approx(0.0, abs=1e-6)  # back to the Vdc backup role
    assert out.summary["kpis"]["eems"]["rejected"] == 0
    problems, report = verify_run(sc, out)
    assert problems == []
    assert abs(report["closure_rel"]) <= 1e-8

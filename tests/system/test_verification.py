"""``verification.verify_run``: efficiency only at non-zero through power, standby loss reported
separately, terminal energy closure by hand."""

from __future__ import annotations

import copy

import pytest
import yaml
from helpers import REPO_ROOT, TEMPLATES
from verification import verify_run

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import run_scenario_v1

UNIT = yaml.safe_load((TEMPLATES / "unit.yaml").read_text(encoding="utf-8"))


def _run(doc: dict):
    sc = validate_scenario(doc, base_dir=REPO_ROOT)
    return sc, run_scenario_v1(sc)


def test_standby_loss_is_reported_not_an_efficiency() -> None:
    """A converter with a0 = 1 kW at zero transfer: eta would be 0; verify_run treats the step
    as standby (energy reported) and checks efficiency only while power flows through."""
    doc = copy.deepcopy(UNIT)
    conv = next(u for u in doc["units"] if u["name"] == "dcdc")
    conv["params"]["efficiency"] = {"type": "quadratic_loss_pu", "a0_pu": 0.002, "rating_w": 5.0e5}
    doc["units"][-1]["params"]["p_w"] = 0.0  # no transfer until the reference step at 30 s
    sc, out = _run(doc)
    problems, rep = verify_run(sc, out)
    assert problems == []
    assert rep["standby_kwh"]["dcdc"] == 1000.0 * 30.0 / 3.6e6  # 30 s at a0 = 1 kW
    lo, hi = rep["stage_eta_range"]["dcdc"]
    assert 0.0 < lo <= hi <= 1.0


def test_closure_terms_by_hand() -> None:
    sc, out = _run(copy.deepcopy(UNIT))
    _, rep = verify_run(sc, out)
    ts = out.timeseries
    served = (ts.column("unit.hotel_load.terminal.P_W")).sum() / 3.6e6
    loss = (ts.column("unit.dcdc.dc_in.P_W") + ts.column("unit.dcdc.dc_out.P_W")).sum() / 3.6e6
    assert rep["e_load_kwh"] == served or abs(rep["e_load_kwh"] - served) <= 1e-12 * served
    assert abs(rep["e_conv_loss_kwh"] - loss) <= 1e-12 * loss
    assert abs(rep["closure_rel"]) <= 1e-9


def test_unserved_and_curtailed_are_checked_unless_declared() -> None:
    """The slack terms enter the closure but do not relax the zero checks: a 50 kW follower
    source on LVDC with a 20 kW load and a DC/DC converter that cannot feed back books 30 kW of
    curtailed power, a problem unless the caller declares it (``check_curtailed=False``)."""
    doc = copy.deepcopy(UNIT)
    doc["timeline"] = []
    doc["units"].append(
        {
            "name": "pv",
            "type": "PowerSource",
            "ports": {"terminal": "LVDC"},
            "mode": "P",
            "reference": {"p_w": -50.0e3},
            "params": {"p_max_pu": 1.0},
        }
    )
    sc, out = _run(doc)
    problems, rep = verify_run(sc, out)
    assert rep["e_curtailed_kwh"] == pytest.approx(30.0e3 * 60.0 / 3.6e6, rel=1e-9)
    assert any(p.startswith("curtailed energy") for p in problems)
    assert abs(rep["closure_rel"]) <= 1e-9  # closure holds with the slack booked
    problems, _ = verify_run(sc, out, check_curtailed=False)
    assert problems == []

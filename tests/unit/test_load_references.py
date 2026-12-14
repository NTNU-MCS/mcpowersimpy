"""ConstantPowerLoad follows ``reference`` events; loads whose demand comes from a profile reject
references in the scenario check (WP7 D6)."""

from __future__ import annotations

import copy
from pathlib import Path

import numpy as np
import pytest
import yaml
from plant_samples import make

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import run_scenario_v1

REPO = Path(__file__).resolve().parents[2]
DOC = yaml.safe_load(
    (REPO / "tests/fixtures/scenarios/units/dc_link_converter.yaml").read_text(encoding="utf-8")
)


def run(timeline: list[dict], **unit_over) -> dict[str, np.ndarray]:
    doc = copy.deepcopy(DOC)
    doc["timeline"] = timeline
    doc["units"][0].update(unit_over)
    out = run_scenario_v1(validate_scenario(doc, base_dir=REPO))
    ts = out.timeseries
    return {n.rsplit(".", 1)[-1]: ts.column(n) for n in ts.names if ".hotel_load." in n}


def test_reference_event_steps_the_demand() -> None:
    """p_w = 5 kW until the event at 0.1 s, then 20 kW (dt 0.1 s, 3 steps)."""
    cols = run([{"at_s": 0.1, "action": "reference", "unit": "hotel_load", "p_w": 20000.0}])
    assert cols["P_W"].tolist() == [5000.0, 20000.0, 20000.0]
    assert np.all(cols["P_unserved_W"] == 0.0)
    assert np.all(cols["P_loss_W"] == 0.0)


def test_unit_reference_is_the_initial_demand() -> None:
    cols = run([], reference={"p_w": 7000.0})
    assert cols["P_W"].tolist() == [7000.0] * 3


def test_without_references_the_load_keeps_p_w(tmp_path: Path) -> None:
    assert run([])["P_W"].tolist() == [5000.0] * 3


def test_negative_reference_is_a_scenario_error() -> None:
    doc = copy.deepcopy(DOC)
    doc["timeline"] = [{"at_s": 0.1, "action": "reference", "unit": "hotel_load", "p_w": -1.0}]
    with pytest.raises(ValueError, match="below the minimum 0.0 W of type ConstantPowerLoad"):
        validate_scenario(doc, base_dir=REPO)
    doc["timeline"] = []
    doc["units"][0]["reference"] = {"p_w": -1.0}
    with pytest.raises(ValueError, match="below the minimum"):
        validate_scenario(doc, base_dir=REPO)


@pytest.mark.parametrize(
    ("unit_type", "params"),
    [
        ("TimeSeriesLoad", {"file": "tests/fixtures/data/load_profiles/lvac_step_profile.csv"}),
        ("StochasticHotelLoad", {"phases": [{"start_s": 0.0, "p0_w": 5000.0}]}),
    ],
)
def test_profile_loads_reject_references(unit_type: str, params: dict) -> None:
    doc = copy.deepcopy(DOC)
    doc["units"][0].update(type=unit_type, params=params)
    validate_scenario(copy.deepcopy(doc), base_dir=REPO)  # valid without a reference
    doc["timeline"] = [{"at_s": 0.1, "action": "reference", "unit": "hotel_load", "p_w": 1.0}]
    with pytest.raises(ValueError, match=f"type {unit_type} ignores power references"):
        validate_scenario(doc, base_dir=REPO)


def test_runtime_reference_and_forecast(tmp_path: Path) -> None:
    load = make("ConstantPowerLoad", tmp_path)
    assert load.reference_setpoint.p_w == 50.0e3
    load.set_reference(10.0e3)
    assert load.capability(None)["terminal"].p_max_w == 10.0e3  # type: ignore[arg-type]
    # The EEMS forecast keeps p_w (deterministic part), documented.
    assert load.forecast_p_w(np.array([0.0, 1.0])).tolist() == [50.0e3, 50.0e3]
    with pytest.raises(ValueError, match=">= 0"):
        load.set_reference(-1.0)

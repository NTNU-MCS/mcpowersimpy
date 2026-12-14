"""Per-unit efficiency curves with their own rating (``rating_w``) and the per-unit quadratic loss
model ``quadratic_loss_pu`` (WP7 D3)."""

from __future__ import annotations

from pathlib import Path

import pytest
from plant_samples import buses, ctx, make

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.efficiency import (
    PiecewiseLinearEfficiency,
    QuadraticLossEfficiency,
    QuadraticLossPuEfficiency,
    build_efficiency_model,
)
from mcpowersimpy.plant.drive_chain import DriveStage

REPO = Path(__file__).resolve().parents[2]
INVERTER = (
    "src/mcpowersimpy/share/data/generic/lvdc_lvac_inverter/ghimire2022_inverter_eta_vs_load.csv"
)
PTS = [[0.05, 0.90], [0.5, 0.97], [1.0, 0.96]]


@pytest.fixture(scope="module")
def fc_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("eff_rating")


def test_pwl_rating_sets_the_per_unit_axis() -> None:
    m = build_efficiency_model({"type": "pwl_1d", "points": PTS, "rating_w": 2.0e6})
    assert isinstance(m, PiecewiseLinearEfficiency) and m.rating_w == 2.0e6
    # 1 MW on a 2 MW rating is 0.5 pu, whatever load_pu the unit passes.
    assert m.eta(0.123, output_power_w=1.0e6) == pytest.approx(0.97, abs=0.0)
    assert m.eta(0.0, output_power_w=1.5e6) == pytest.approx(0.965, rel=1e-15)
    with pytest.raises(ValueError, match="output_power_w"):
        m.eta(0.5)


def test_pwl_without_rating_is_unchanged() -> None:
    m = build_efficiency_model({"type": "pwl_1d", "points": PTS})
    assert m.rating_w is None
    assert m.eta(0.5, output_power_w=123.0) == 0.97
    assert m.meta() == {"type": "pwl_1d", "points": [tuple(p) for p in PTS]}


def test_five_percent_hold_is_kept_under_rescaling() -> None:
    """Ghimire curves start at 0.05 pu: below 5 % of rating_w eta stays at its 5 % value."""
    m = build_efficiency_model(
        {"type": "pwl_csv_1d", "file": INVERTER, "rating_w": 2.1e6}, REPO, []
    )
    eta5 = m.eta(0.0, output_power_w=0.05 * 2.1e6)
    assert eta5 == pytest.approx(0.903689, abs=0.0)
    for p in (0.0, 1.0e3, 0.01 * 2.1e6, 0.049 * 2.1e6):
        assert m.eta(0.0, output_power_w=p) == eta5
    assert m.eta(0.0, output_power_w=0.10 * 2.1e6) == pytest.approx(0.942603, abs=0.0)


def test_quadratic_loss_pu_equals_the_si_form() -> None:
    a0, a1, a2, s = 0.00492204, 0.0053169, 0.0596644, 2.1e6
    pu = QuadraticLossPuEfficiency(a0, a1, a2, s)
    si = QuadraticLossEfficiency(a0 * s, a1, a2 / s)
    for p in (0.0, 1.0e4, 0.5e6, -1.3e6, 2.1e6, 3.0e6):
        assert pu.loss_w(p, 0.0) == pytest.approx(si.loss_w(p, 0.0), rel=1e-13)
        if p != 0.0:
            op = {"output_power_w": abs(p)}
            assert pu.eta(0.0, **op) == pytest.approx(si.eta(0.0, **op), rel=1e-13)
    assert pu.loss_w(0.0, 0.0) == pytest.approx(a0 * s, rel=1e-15)  # standby loss


def test_quadratic_loss_pu_defaults_to_the_axis_bus_base(fc_dir: Path) -> None:
    """In a converter without rating_w the base is the axis bus S_base (dc_out: 1 MVA)."""
    a0, a1, a2 = 0.000428558, 0.00242875, 0.0838259
    pu = make(
        "DcDcConverter",
        fc_dir,
        efficiency={"type": "quadratic_loss_pu", "a0_pu": a0, "a1": a1, "a2_pu": a2},
    )
    si = make(
        "DcDcConverter",
        fc_dir,
        efficiency={"type": "quadratic_loss", "a0_w": a0 * 1e6, "a1": a1, "a2_per_w": a2 / 1e6},
    )
    pu.attach(buses())
    si.attach(buses())
    assert pu.standby_loss_w == pytest.approx(si.standby_loss_w, rel=1e-15)
    c = ctx()
    for p in (-4.0e5, -1.0e5, 0.0, 2.0e5):
        a = pu.transfer(c, "dc_out", PortFlow(p))["dc_in"].p_w
        b = si.transfer(c, "dc_out", PortFlow(p))["dc_in"].p_w
        assert a == pytest.approx(b, rel=1e-13)


def test_quadratic_loss_pu_rating_overrides_the_bus(fc_dir: Path) -> None:
    eff = {"type": "quadratic_loss_pu", "a0_pu": 0.001, "a1": 0.002, "a2_pu": 0.05}
    u = make("DcDcConverter", fc_dir, efficiency=dict(eff, rating_w=4.0e5))
    u.attach(buses())
    p = -2.0e5  # 0.5 pu of 400 kW at dc_out (power leaves the converter there)
    loss = 4.0e5 * (0.001 + 0.002 * 0.5 + 0.05 * 0.25)
    assert u.transfer(ctx(), "dc_out", PortFlow(p))["dc_in"].p_w == pytest.approx(-p + loss)


def test_drive_stage_rejects_a_curve_rating() -> None:
    m = build_efficiency_model({"type": "pwl_1d", "points": PTS, "rating_w": 1.0e6})
    with pytest.raises(ValueError, match="stage rating_w"):
        DriveStage(m, "output", None, "inv")


def test_rating_must_be_positive() -> None:
    with pytest.raises(ValueError, match="rating_w"):
        build_efficiency_model({"type": "pwl_1d", "points": PTS, "rating_w": 0.0})


@pytest.mark.parametrize(
    ("mode", "state", "expected"),
    [
        ("P", "RUN", 1000.0),  # RUN at zero transfer: standby loss a0 S_base
        ("standby", "RUN", 0.0),
        ("P", "OFF", 0.0),
        ("P", "READY", 0.0),
        ("P", "FAULT", 0.0),
    ],
)
def test_standby_loss_only_in_run(mode: str, state: str, expected: float) -> None:
    """a0 of quadratic_loss_pu is drawn only in RUN in an active mode (zero in mode standby and
    outside RUN). No converter type with a loss model has the passive mode (only AcTransformer)."""
    import copy

    import yaml

    from mcpowersimpy.config.schema import validate_scenario
    from mcpowersimpy.core.engine import run_scenario_v1

    doc = yaml.safe_load(
        (REPO / "tests/fixtures/scenarios/units/dc_link_converter.yaml").read_text(encoding="utf-8")
    )
    probe = {
        "name": "probe",
        "type": "DcDcConverter",
        "ports": {"dc_in": "MVDC", "dc_out": "LVDC"},
        "mode": mode,
        "lifecycle": {"initial": state},
        "params": {"p_max_pu": 0.5, "efficiency": {"type": "quadratic_loss_pu", "a0_pu": 0.001}},
    }
    doc["units"].append(copy.deepcopy(probe))
    ts = run_scenario_v1(validate_scenario(doc, base_dir=REPO)).timeseries
    assert ts.column("unit.probe.P_loss_W").tolist() == [expected] * 3
    assert ts.column("unit.probe.dc_in.P_W").tolist() == [expected] * 3

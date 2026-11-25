"""WP2 acceptance: generic efficiency data within +-0.3 % absolute at every supplied point with
the model of record, end to end through a converter unit; the tracked fit report is current;
generic life-model data equal the cited source values."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from plant_samples import ctx

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.efficiency import ETA_FIT_TOL
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.reporting.fit_report import fit_dataset, generic_datasets, render_markdown

ROOT = Path(__file__).resolve().parents[2]
REG = default_registry()
FITS = {d.name: fit_dataset(d, ROOT) for d in generic_datasets()}


def converter(eff: dict):
    return REG.get("DcDcConverter").cls(
        "c", {"dc_in": "DC2", "dc_out": "DC1"}, params={"efficiency": eff, "p_max_pu": 10.0})


@pytest.mark.parametrize("name", sorted(FITS))
def test_model_of_record_meets_the_target_through_a_unit(name: str) -> None:
    f = FITS[name]
    assert f.passes()
    if f.model_of_record == "quadratic":
        eff = {"type": "quadratic_loss", "a0_w": f.fit.a0, "a1": f.fit.a1, "a2_per_w": f.fit.a2}
    else:  # table: the (filtered) points as a pwl curve in pu of the 1 MVA bus base
        eff = {"type": "pwl_1d", "points": [[x / 1e6, e] for x, e in zip(f.x, f.eta,
                                                                       strict=True)]}
    unit = converter(eff)
    for x, e in zip(f.x, f.eta, strict=True):
        if x <= 0.0:
            continue
        p_in = unit.transfer(ctx(), "dc_out", PortFlow(-x))["dc_in"].p_w
        assert abs(x / p_in - e) <= ETA_FIT_TOL


@pytest.mark.parametrize("name", sorted(FITS))
def test_table_model_reproduces_the_points(name: str) -> None:
    f = FITS[name]
    assert f.table_max_abs_error <= 1e-12


def test_tracked_fit_report_is_current() -> None:
    title = "WP2 loss-fit report: generic efficiency data"
    expected = render_markdown(list(FITS.values()), title)
    text = (ROOT / "docs/verification/wp2_fit_report.md").read_text(encoding="utf-8")
    assert text.replace("\r\n", "\n") == expected


def test_wang2011_table3_values() -> None:
    # Wang et al. (2011), Table 3: B (Q_loss in %) = 31 630, 21 681, 12 934, 15 512 at C/2, 2C,
    # 6C, 10C; per unit = / 100.
    path = ROOT / "data/generic/battery/wang2011_lfp_life_model.csv"
    with path.open(encoding="utf-8") as fh:
        rows = [(float(r["c_rate"]), float(r["a_pu"])) for r in csv.DictReader(fh)]
    assert rows == [(0.5, 316.30), (2.0, 216.81), (6.0, 129.34), (10.0, 155.12)]

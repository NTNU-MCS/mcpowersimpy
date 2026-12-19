"""WP2 acceptance: generic efficiency data within +-0.3 % absolute at every supplied point with
the model of record, end to end through a converter unit; the tracked fit report is current;
generic life-model data equal the cited source values."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml
from plant_samples import ctx

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.efficiency import ETA_FIT_TOL
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.core.resources import data_root
from mcpowersimpy.reporting.fit_report import (
    GENERIC_NOTE,
    GENERIC_TITLE,
    fit_dataset,
    generic_datasets,
    render_markdown,
)

ROOT = Path(__file__).resolve().parents[2]
REG = default_registry()
SHARE = data_root("mcpowersimpy")  # root of the generic dataset paths
FITS = {d.name: fit_dataset(d, SHARE) for d in generic_datasets()}


def converter(eff: dict):
    return REG.get("DcDcConverter").cls(
        "c", {"dc_in": "DC2", "dc_out": "DC1"}, params={"efficiency": eff, "p_max_pu": 10.0}
    )


@pytest.mark.parametrize("name", sorted(FITS))
def test_model_of_record_meets_the_target_through_a_unit(name: str) -> None:
    f = FITS[name]
    assert f.passes()
    if f.model_of_record == "quadratic":
        eff = {"type": "quadratic_loss", "a0_w": f.fit.a0, "a1": f.fit.a1, "a2_per_w": f.fit.a2}
    else:  # table: the (filtered) points as a pwl curve in pu of the 1 MVA bus base
        eff = {"type": "pwl_1d", "points": [[x / 1e6, e] for x, e in zip(f.x, f.eta, strict=True)]}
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
    expected = render_markdown(list(FITS.values()), GENERIC_TITLE, note=GENERIC_NOTE)
    text = (ROOT / "docs/verification/fit_report.md").read_text(encoding="utf-8")
    assert text.replace("\r\n", "\n") == expected


def test_wang2011_table3_values() -> None:
    # Wang et al. (2011), Table 3: B (Q_loss in %) = 31 630, 21 681, 12 934, 15 512 at C/2, 2C,
    # 6C, 10C; per unit = / 100.
    path = ROOT / "src/mcpowersimpy/share/data/generic/battery/wang2011_lfp_life_model.csv"
    with path.open(encoding="utf-8") as fh:
        rows = [(float(r["c_rate"]), float(r["a_pu"])) for r in csv.DictReader(fh)]
    assert rows == [(0.5, 316.30), (2.0, 216.81), (6.0, 129.34), (10.0, 155.12)]


# -- fuel cell (WP3) -------------------------------------------------------------------------------

FC = ROOT / "src/mcpowersimpy/share/data/generic/fuel_cell"
FC_SCENARIOS = [
    ROOT / "tests/fixtures/scenarios/units/fuel_cell_pr.yaml",
    ROOT / "tests/fixtures/scenarios/units/fuel_cell_system_cr.yaml",
    ROOT / "tests/fixtures/scenarios/subsystems/fc_bess_lvdc_trip.yaml",
    ROOT / "tests/fixtures/scenarios/subsystems/fc_system_bess_trip.yaml",
]


def test_najjaran2025_fc_efficiency_vertices() -> None:
    """Vertices of the efficiency polyline (Najjaran and Skjetne 2025, Fig. 2; read from the
    vector paths of the same curve in OMAE2023-104731, Fig. 1; data/generic/SOURCES.md)."""
    with (FC / "najjaran2025_fc_eta_vs_load.csv").open(encoding="utf-8") as fh:
        rows = [(float(r["p_pu"]), float(r["eta"])) for r in csv.DictReader(fh)]
    p, eta = zip(*rows, strict=True)
    assert p[0] == 0.0 and p[-1] == 1.0 and all(b > a for a, b in zip(p, p[1:]))
    assert max(eta) == 0.61 and p[eta.index(0.61)] == 0.15  # peak about 0.61 near 15 %
    assert eta[-1] == 0.47  # about 0.47 at 100 %
    assert min(e for x, e in rows if x >= 0.1) == 0.47  # operating range 10 to 100 %


def test_fletcher2016_voltage_decay_rates() -> None:
    with (FC / "fc_voltage_decay_rates.csv").open(encoding="utf-8") as fh:
        rates = {r["parameter"]: float(r["value"]) for r in csv.DictReader(fh)}
    # Fletcher et al. (2016), Table 2, per cell; 4.8 kW stack (Table 1).
    assert rates["rate_low_uv_per_h"] == 10.17
    assert rates["rate_high_uv_per_h"] == 11.74
    assert rates["rate_transient_uv_per_kw"] == 0.0441
    assert rates["rate_start_stop_uv_per_cycle"] == 23.91
    assert rates["rate_transient_uv_per_pu"] == pytest.approx(0.0441 * 4.8, rel=1e-12)


@pytest.mark.parametrize("path", FC_SCENARIOS, ids=lambda p: p.stem)
def test_generic_fc_scenarios_use_the_recorded_values(path: Path) -> None:
    with (FC / "fc_voltage_decay_rates.csv").open(encoding="utf-8") as fh:
        rates = {r["parameter"]: float(r["value"]) for r in csv.DictReader(fh)}
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    fcs = [u for u in doc["units"] if u["type"] in ("FuelCell", "FuelCellSystem")]
    assert len(fcs) == 1
    p = fcs[0]["params"]
    # Reddy et al. (2024), Table III, eq. (31) and Sec. II-B; rating 100 kW (approval change 2).
    assert p["polarization"] == {
        "type": "linear",
        "e_oc_v": 900.0,
        "v_max_v": 800.0,
        "v_min_v": 430.0,
        "i_min_a": 20.0,
        "i_max_a": 280.0,
    }
    assert p["di_max_a_per_s"] == 0.1 * 280.0 and p["degradation"]["n_cells"] == 900
    # Najjaran and Skjetne (2025), Table 2 and Sec. 2.3.1. Stack rating 100 kW (approval change
    # 2): option B is rated at the LVDC output that the boost converter gives at 100 kW stack.
    p_rated = p["p_rated_w"]
    if fcs[0]["type"] == "FuelCellSystem":
        eff = p["system_efficiency"]["efficiency"]
        p_rated += eff["a0_w"] + eff["a1"] * p_rated + eff["a2_per_w"] * p_rated**2
    assert p_rated == pytest.approx(100.0e3, abs=1e-3)
    assert (p["p_min_pu"], p["ramp_p_pu_per_s"]) == (0.1, 0.1)
    assert p["lhv_kwh_per_kg"] == 33.33 and p["bop"] == {"type": "lumped"}
    assert p["fuel"]["file"] == "@generic/fuel_cell/najjaran2025_fc_eta_vs_load.csv"
    for key in ("low_uv_per_h", "high_uv_per_h", "transient_uv_per_pu", "start_stop_uv_per_cycle"):
        assert p["degradation"][f"rate_{key}"] == rates[f"rate_{key}"]


@pytest.mark.parametrize("path", FC_SCENARIOS[1:], ids=lambda p: p.stem)
def test_generic_fc_converter_is_the_ghimire_boost_fit_on_100_kw(path: Path) -> None:
    """Ghimire et al. (2022) boost (discharging) quadratic loss fit, a0 and a2 in pu of the rating,
    scaled to the 100 kW fuel-cell rating (curve of record for the FC converter, approval Q4)."""
    with (
        ROOT / "src/mcpowersimpy/share/data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv"
    ).open() as fh:
        fit = next(r for r in csv.DictReader(fh) if r["component"] == "boost_discharging")
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    effs = [u["params"]["efficiency"] for u in doc["units"] if u["type"] == "FcLvdcConv"]
    effs += [
        u["params"]["system_efficiency"]["efficiency"]
        for u in doc["units"]
        if u["type"] == "FuelCellSystem"
    ]
    assert len(effs) == 1
    s_rated = 100.0e3
    assert effs[0] == {
        "type": "quadratic_loss",
        "a0_w": pytest.approx(float(fit["a0_pu"]) * s_rated, rel=1e-12),
        "a1": float(fit["a1"]),
        "a2_per_w": pytest.approx(float(fit["a2_pu"]) / s_rated, rel=1e-12),
    }

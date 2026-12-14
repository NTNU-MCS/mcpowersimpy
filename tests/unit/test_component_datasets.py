"""WP2 commit (f): public component efficiency (Ghimire et al. 2022), MV DAB (Chen et al. 2023)
and LFP battery ECM (Tran et al. 2021) datasets: reproduction of the sources, processing,
conventions and cross-checks (src/mcpowersimpy/share/data/generic/SOURCES.md)."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import pytest
from plant_samples import ctx

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.storage.ecm_reference import load_tran2021, tran2021_cell
from mcpowersimpy.reporting.ghimire2022 import (
    LOAD_GRID_PCT,
    fit_component,
    load_battery_models,
    load_models,
)

ROOT = Path(__file__).resolve().parents[2]
G = ROOT / "src" / "mcpowersimpy" / "share" / "data" / "generic"
MODELS = {m.component: m for m in load_models(G / "efficiency" / "ghimire2022_table8_models.csv")}
# Table VIII: eta_P (peak) and eta_F (at 100 %) in %.
PAPER = {
    "generator": (94.34, 93.74),
    "motor": (95.65, 95.52),
    "buck_charging": (98.10, 91.94),
    "boost_discharging": (98.58, 92.07),
    "inverter": (96.20, 93.47),
    "diode_rectifier": (99.69, 97.83),
}


@pytest.mark.parametrize("name", sorted(PAPER))
def test_coefficients_reproduce_table_viii_eta_p_and_eta_f(name: str) -> None:
    m = MODELS[name]
    peak = float(m.eta_pct(np.linspace(0.0, 100.0, 10001)).max())
    assert peak == pytest.approx(PAPER[name][0], abs=0.05)
    assert float(m.eta_pct(100.0)) == pytest.approx(PAPER[name][1], abs=0.05)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


@pytest.mark.parametrize("name", sorted(PAPER))
def test_sampled_tables_and_fits_are_current(name: str) -> None:
    m = MODELS[name]
    rows = read_csv(G / m.group / f"ghimire2022_{name}_eta_vs_load.csv")
    assert [float(r["load_pu"]) for r in rows] == pytest.approx(list(LOAD_GRID_PCT / 100.0))
    assert [float(r["eta"]) for r in rows] == pytest.approx(
        list(m.eta_pct(LOAD_GRID_PCT) / 100), abs=1e-6
    )
    fit_row = next(
        r
        for r in read_csv(G / "efficiency" / "ghimire2022_quadratic_loss_fits.csv")
        if r["component"] == name
    )
    cf = fit_component(m)
    assert float(fit_row["a0_pu"]) == pytest.approx(cf.fit.a0, rel=1e-5, abs=1e-9)
    assert cf.passes and fit_row["passes_0p3pct"] == "yes"


def test_five_percent_convention_through_a_unit() -> None:
    """Below 5 % load the efficiency is held at its 5 % value (pwl end hold)."""
    m = MODELS["inverter"]
    eff = {
        "type": "pwl_csv_1d",
        "file": str(G / "lvdc_lvac_inverter" / "ghimire2022_inverter_eta_vs_load.csv"),
    }
    inv = (
        default_registry()
        .get("LvdcLvacInverter")
        .cls("i", {"dc": "DC1", "ac": "AC1"}, params={"efficiency": eff})
    )
    eta5 = float(m.eta_pct(5.0)) / 100.0
    for p in (0.01e6, 0.03e6, 0.05e6):
        assert inv.eta_axis(ctx(), -p) == pytest.approx(eta5, abs=1e-6)
    assert float(m.eta_pct(1.0)) < 100 * eta5 - 10.0  # the source model drops steeply below 5 %


def test_battery_efficiency_models() -> None:
    b = load_battery_models(G / "battery" / "ghimire2022_battery_efficiency_models.csv")
    assert b["charging"].eta_pct(0.0, 0.0) == pytest.approx(98.2006)  # eta_P charging 98.20
    assert b["discharging"].eta_pct(100.0, 0.5) == pytest.approx(99.42, abs=0.01)  # eta_P
    assert (b["charging"].crate_min, b["charging"].crate_max) == (0.1, 2.5)
    assert (b["discharging"].crate_min, b["discharging"].crate_max) == (0.5, 3.0)


def test_chen2023_dab_dataset() -> None:
    rows = read_csv(G / "converters" / "dab_chen2023_4kv1kv.csv")
    assert len(rows) == 20
    meas = [r for r in rows if r["point_type"] == "measured"]
    assert [float(r["power_kw"]) for r in meas] == [20, 40, 60, 80, 100]
    assert all(r["direction"] == "forward_mv_to_lv" for r in meas)
    assert max(float(r["eta"]) for r in meas) == pytest.approx(0.987, abs=0.001)  # "about 98.7 %"
    for r in rows:
        assert float(r["p_pu"]) == pytest.approx(float(r["power_kw"]) / 200.0)
        assert 0.9 < float(r["eta"]) < 1.0
        assert (float(r["power_kw"]) > 0) == (r["direction"] == "forward_mv_to_lv")


TRAN = load_tran2021(G / "battery" / "tran2021_lfp_ecm_coefficients.csv")


def test_tran2021_sample_and_units() -> None:
    # R0 = 10424.73 - 48.2181*100 - 114.74*25 - 1.40433*50 = 2664.2 micro-ohm (SOH %, degC, SOC %)
    c = tran2021_cell(TRAN, 100.0, 25.0, 50.0)
    assert c.r0_ohm == pytest.approx(2664.2e-6, abs=0.1e-6)
    assert c.r1_ohm == pytest.approx((13615.54 - 6808.89 - 2188.175 - 1855.42) * 1e-6, rel=1e-6)
    assert c.c1_f == pytest.approx(-11116.7 + 18045.76 + 5935.5475 + 2007.3555, rel=1e-6)
    assert c.extrapolated_soh and not c.clamped
    assert 10.0 < c.tau1_s < 100.0


def test_tran2021_clamp_and_trends() -> None:
    edge = tran2021_cell(TRAN, 65.0, 5.0, 10.0)
    assert tran2021_cell(TRAN, 50.0, -10.0, 0.0) == pytest.approx(edge) or (
        tran2021_cell(TRAN, 50.0, -10.0, 0.0).r0_ohm == edge.r0_ohm
    )
    assert tran2021_cell(TRAN, 50.0, -10.0, 0.0).clamped
    for soh in (65.0, 92.0):
        for t in (5.0, 25.0, 45.0):
            for soc in (10.0, 50.0, 90.0):
                c = tran2021_cell(TRAN, soh, t, soc)
                assert c.r0_ohm > 0 and c.r1_ohm > 0 and c.c1_f > 0
    # R0 and R1 rise as the cell ages and cools; C1 falls with ageing (Tran et al., Sec. 3.2).
    assert tran2021_cell(TRAN, 65, 25, 50).r0_ohm > tran2021_cell(TRAN, 92, 25, 50).r0_ohm
    assert tran2021_cell(TRAN, 92, 5, 50).r1_ohm > tran2021_cell(TRAN, 92, 45, 50).r1_ohm
    assert tran2021_cell(TRAN, 65, 25, 50).c1_f < tran2021_cell(TRAN, 92, 25, 50).c1_f


@pytest.mark.parametrize(
    ("mode", "soc", "crate"),
    [
        ("charging", 30, 1.0),
        ("charging", 50, 1.0),
        ("charging", 50, 2.0),
        ("discharging", 50, 0.5),
        ("discharging", 50, 1.0),
        ("discharging", 80, 1.0),
        ("discharging", 80, 2.0),
    ],
)
def test_tran_steady_state_efficiency_close_to_ghimire(mode: str, soc: float, crate: float) -> None:
    """Steady-state ECM efficiency of a 20 Ah, 3.3 V cell at SOH 100 %, 25 degC versus the
    Ghimire et al. battery model: within 1.1 % abs at 0.5 to 2 C (validation reference only)."""
    g = load_battery_models(G / "battery" / "ghimire2022_battery_efficiency_models.csv")
    c = tran2021_cell(TRAN, 100.0, 25.0, soc)
    drop = crate * 20.0 * (c.r0_ohm + c.r1_ohm)
    eta = (3.3 - drop) / 3.3 if mode == "discharging" else 3.3 / (3.3 + drop)
    assert abs(100 * eta - g[mode].eta_pct(soc, crate)) <= 1.1


def test_reverse_dab_table_model_in_a_unit() -> None:
    rows = [
        r
        for r in read_csv(G / "converters" / "dab_chen2023_4kv1kv.csv")
        if r["direction"] == "reverse_lv_to_mv"
    ]
    pts = sorted((abs(float(r["p_pu"])), float(r["eta"])) for r in rows)
    fwd = [
        (float(r["p_pu"]), float(r["eta"]))
        for r in read_csv(G / "converters" / "dab_chen2023_4kv1kv.csv")
        if r["direction"] == "forward_mv_to_lv"
    ]
    eff = {
        "type": "directional",
        "forward": {"type": "pwl_1d", "points": sorted(fwd)},
        "reverse": {"type": "pwl_1d", "points": [list(p) for p in pts]},
    }
    dab = (
        default_registry()
        .get("DABMvdcLvdcConverter")
        .cls("d", {"mv": "DC2", "lv": "DC1"}, params={"efficiency": eff, "p_min_pu": -1.0})
    )
    # Reverse 100 kW at the LV port: eta(0.1 pu on the 1 MVA bus) = first reverse point 0.9034.
    f = dab.transfer(ctx(), "lv", PortFlow(1.0e5))
    assert -f["mv"].p_w / 1.0e5 == pytest.approx(0.9034, abs=1e-6)


@pytest.mark.parametrize(
    ("name", "label"), [("forward", "forward_mv_to_lv"), ("reverse", "reverse_lv_to_mv")]
)
def test_chen2023_direction_files_match_the_source(name: str, label: str) -> None:
    """tools/gen_chen2023.py: per-direction files hold the source values, |p_pu| ascending."""
    src = sorted(
        (abs(float(r["p_pu"])), float(r["eta"]))
        for r in read_csv(G / "converters" / "dab_chen2023_4kv1kv.csv")
        if r["direction"] == label
    )
    rows = read_csv(G / "converters" / f"dab_chen2023_{name}_pu.csv")
    assert [(float(r["load_pu"]), float(r["eta"])) for r in rows] == src
    assert b"\r\n" not in (G / "converters" / f"dab_chen2023_{name}_pu.csv").read_bytes()

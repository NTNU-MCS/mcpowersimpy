"""WP2 commit (e): public genset SFOC datasets (data/generic/genset, SOURCES.md): values equal the
cited tables, digitised curves agree with independent check values, the files load as SFOC
curves, and the mechanical fuel basis uses the shaft power."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
from plant_samples import ctx

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.registry import default_registry

ROOT = Path(__file__).resolve().parents[2]
G = ROOT / "data" / "generic" / "genset"
REG = default_registry()


def table(name: str) -> dict[float, float]:
    with (G / name).open(encoding="utf-8") as f:
        return {float(r["power_kw"]): float(r["sfoc_g_per_kwh"]) for r in csv.DictReader(f)}


def test_zahedi_table_a1_values() -> None:
    assert table("sfoc_zahedi2014_300kw_fixed.csv") == {85: 242, 150: 224, 220: 204.3, 300: 206}
    assert table("sfoc_zahedi2014_300kw_variable.csv") == {85: 219, 150: 206.4, 220: 197,
                                                          300: 206}


@pytest.mark.parametrize(("mode", "sfoc_a1"), [("fixed", 206.0), ("variable", 206.0)])
def test_zahedi_table_a2_coefficients_at_300_kw(mode: str, sfoc_a1: float) -> None:
    # Table A.2 (electrical basis): fuel rate = c0 + a P + b P^2 [g/h], P in kWe.
    with (G / "fc_zahedi2014_300kw_quadratic_electrical.csv").open(encoding="utf-8") as f:
        row = next(r for r in csv.DictReader(f) if r["speed_mode"] == mode)
    c0, a, b = (float(row[k]) for k in ("c0_g_per_h", "a_g_per_kwh", "b_g_per_kwh_per_kw"))
    sfoc = (c0 + a * 300.0 + b * 300.0**2) / 300.0
    assert sfoc == pytest.approx(205.0, abs=1.0)  # 205.4 (fixed), 204.5 (variable)
    assert abs(sfoc - sfoc_a1) < 2.0  # close to Table A.1 at 300 kW (mechanical basis)


def test_perkins_4008tag1a_table() -> None:
    t = table("sfoc_perkins_4008tag1a.csv")
    assert t == {201.25: 217, 402.5: 207, 603.75: 201, 644: 203, 805: 206, 882: 210}
    # Data sheet: 195 l/h at prime (805 kWb gross): density 206 * 805 / 195 = 850 g/l.
    assert 206 * 805 / 195 == pytest.approx(850.4, abs=0.5)


@pytest.mark.parametrize(("name", "checks"), [
    ("sfoc_sorensen2017_hml400kw_fixed1500rpm.csv", {100: 232, 200: 222, 300: 208, 400: 200}),
    ("sfoc_sorensen2017_hml400kw_variable_speed.csv", {100: 220, 200: 220, 300: 205, 400: 200}),
])
def test_sorensen_digitisation_against_check_values(name: str, checks: dict) -> None:
    t = table(name)  # check values read independently by the maintainer
    for p, v in checks.items():
        assert abs(t[p] - v) <= 5.0, (p, t[p], v)
    assert min(t) == 30 and max(t) == 400


READ_TOL = 1.5  # g/kWh, reading uncertainty of the digitised curves
NEW_FILES = sorted(p.name for p in G.glob("sfoc_*.csv")
                   if p.name not in ("sfoc_curve_generic.csv", "sfoc_curve_perkins_approx.csv"))


def test_variable_speed_not_above_fixed_speed() -> None:
    fixed = table("sfoc_sorensen2017_hml400kw_fixed1500rpm.csv")
    var = table("sfoc_sorensen2017_hml400kw_variable_speed.csv")
    assert set(fixed) == set(var)
    assert all(var[p] <= fixed[p] + READ_TOL for p in fixed)


def minimum_violations(t: dict[float, float], tol: float) -> dict[float, float]:
    """Points that break a single minimum by more than ``tol``: rises before the global minimum
    and falls after it (value: size of the deviation)."""
    xs = sorted(t)
    ys = [t[x] for x in xs]
    k = ys.index(min(ys))
    out = {}
    for j in range(1, k + 1):
        if ys[j] > min(ys[:j]) + tol:
            out[xs[j]] = ys[j] - min(ys[:j])
    for j in range(k + 1, len(ys)):
        if ys[j] < max(ys[k:j]) - tol:
            out[xs[j]] = max(ys[k:j]) - ys[j]
    return out


@pytest.mark.parametrize("name", NEW_FILES)
def test_new_sfoc_files_positive_with_a_single_minimum(name: str) -> None:
    t = table(name)
    assert len(t) >= 4 and all(v > 0.0 for v in t.values()) and all(p > 0.0 for p in t)
    bad = minimum_violations(t, READ_TOL)
    if name == "sfoc_sorensen2017_hml400kw_variable_speed.csv":
        # Two shallow local minima of the measured variable-speed curve, visible in Fig. 7(b)
        # (SOURCES.md): bump after about 110 kW and the merge into the 50 Hz curve near 375 kW.
        assert set(bad) <= {150.0, 175.0, 375.0} and max(bad.values()) <= 3.0
    else:
        assert bad == {}


def genset(**params):
    p = {"s_rating_va": 500e3, "p_max_pu": 0.5, "rs_pu": 0.02, "p_fixed_loss_w": 5e3}
    p.update(params)
    return REG.get("ACGeneratorSet").cls("g", {"ac": "AC1"}, params=p)


def test_mechanical_basis_uses_shaft_power() -> None:
    sfoc = {"type": "power_csv", "file": str(G / "sfoc_sorensen2017_hml400kw_fixed1500rpm.csv")}
    c = ctx()
    flows = {"ac": PortFlow(-300e3)}
    out_el = genset(sfoc=sfoc, fuel_power_basis="electrical").commit(c, flows, 1.0)
    out_me = genset(sfoc=sfoc, fuel_power_basis="mechanical").commit(c, flows, 1.0)
    # P_mech = D + P_stator + P_fixed = 300 kW + 0.02 (300/500)^2 500 kW + 5 kW = 308.6 kW.
    p_mech = 300e3 + 0.02 * (300e3 / 500e3) ** 2 * 500e3 + 5e3
    t = table("sfoc_sorensen2017_hml400kw_fixed1500rpm.csv")
    sfoc_mech = t[300] + (p_mech / 1e3 - 300) * (t[325] - t[300]) / 25
    assert out_me["sfoc_g_per_kwh"] == pytest.approx(sfoc_mech)
    assert out_me["fuel_flow_kg_s"] == pytest.approx(sfoc_mech * p_mech / 1e3 / 3.6e6)
    assert out_el["sfoc_g_per_kwh"] == pytest.approx(t[300])
    p_int = genset(fuel_power_basis="p_internal").commit(c, flows, 1.0)["fuel_flow_kg_s"]
    assert genset(fuel_power_basis="mechanical").commit(c, flows, 1.0)["fuel_flow_kg_s"] == p_int


def test_mechanical_basis_per_unit_on_the_engine_rating() -> None:
    """Hand calculation: S_r = 500 kVA generator, 400 kW engine, D = 300 kW, r_s = 0.02 pu,
    P_fixed = 5 kW. P_mech = 300 + 0.02 (0.6)^2 500 + 5 = 308.6 kW.
    Engine base: load = 308.6 / 400 = 0.7715 pu, SFOC = 210 + (0.0215 / 0.25)(205 - 210)
    = 209.57 g/kWh; fuel = 209.57 * 308.6 / 3.6e6 kg/s. Without the engine rating the
    mechanical basis is rejected for a per-unit curve; the v0.1 name p_internal keeps the generator
    base: load = 308.6 / 500 = 0.6172 pu, SFOC = 220 + (0.1172 / 0.25)(210 - 220) = 215.312."""
    pts = {"type": "points", "points": [[0.25, 240.0], [0.5, 220.0], [0.75, 210.0], [1.0, 205.0]]}
    flows = {"ac": PortFlow(-300e3)}
    out = genset(sfoc=pts, fuel_power_basis="mechanical",
                 engine_rated_power_w=400e3).commit(ctx(), flows, 1.0)
    assert out["sfoc_g_per_kwh"] == pytest.approx(209.57)
    assert out["fuel_flow_kg_s"] == pytest.approx(209.57 * 308.6 / 3.6e6)
    with pytest.raises(ValueError, match="engine_rated_power_w"):
        genset(sfoc=pts, fuel_power_basis="mechanical")
    out = genset(sfoc=pts, fuel_power_basis="p_internal").commit(ctx(), flows, 1.0)
    assert out["sfoc_g_per_kwh"] == pytest.approx(215.312)
    # A curve on power in kW needs no rating with the mechanical basis.
    genset(sfoc={"type": "power_csv", "file": str(G / "sfoc_perkins_4008tag1a.csv")},
           fuel_power_basis="mechanical")
    # The electrical basis keeps the generator rating as its base.
    out = genset(sfoc=pts, fuel_power_basis="electrical",
                 engine_rated_power_w=400e3).commit(ctx(), flows, 1.0)
    assert out["sfoc_g_per_kwh"] == pytest.approx(220.0 + (0.1 / 0.25) * (210.0 - 220.0))


@pytest.mark.parametrize("name", sorted(p.name for p in G.glob("sfoc_*.csv")))
def test_every_sfoc_file_loads_as_a_curve(name: str) -> None:
    col = "power_kw" if "power_kw" in (G / name).read_text(encoding="utf-8").split("\n")[0] \
        else None
    spec = ({"type": "power_csv", "file": str(G / name)} if col else
            {"type": "load_pu_csv", "file": str(G / name)})
    out = genset(sfoc=spec).commit(ctx(), {"ac": PortFlow(-200e3)}, 1.0)
    assert 150.0 < out["sfoc_g_per_kwh"] < 400.0

"""Generator loss model ``generator_loss`` of ACGeneratorSet and its run-record fields (WP7 D2).

Hand values with the Ghimire et al. (2022) generator fit on the rating S_g:
P_gen = S_g (a0 + a1 x + a2 x^2), x = D / S_g.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
import yaml
from plant_samples import buses, ctx, make

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.contract import PortFlow, check_port_flows
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.lifecycle import Lifecycle, LifecycleState
from mcpowersimpy.plant.producers.sfoc import build_sfoc

REPO = Path(__file__).resolve().parents[2]
FITS = REPO / "src/mcpowersimpy/share/data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv"
SORENSEN = "src/mcpowersimpy/share/data/generic/genset/sfoc_sorensen2017_hml400kw_fixed1500rpm.csv"


def _ghimire_generator() -> dict[str, float]:
    for line in FITS.read_text(encoding="utf-8").splitlines()[1:]:
        f = line.split(",")
        if f[0] == "generator":
            return {"a0_pu": float(f[2]), "a1": float(f[3]), "a2_pu": float(f[4])}
    raise AssertionError("generator row missing")


GL = _ghimire_generator()
S_G = 1.0e6  # bus S_base of AC1 and the default generator rating in these tests


def genset(fc_dir: Path, **over):
    params = {"rs_pu": 0.0, "generator_loss": {"type": "quadratic_loss_pu", **GL}}
    params.update(over)
    return make("ACGeneratorSet", fc_dir, **params)


@pytest.fixture(scope="module")
def fc_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("gen_loss")


def hand_loss(d_w: float, s_g: float = S_G) -> float:
    x = d_w / s_g
    return s_g * (GL["a0_pu"] + GL["a1"] * x + GL["a2_pu"] * x * x)


@pytest.mark.parametrize("x", [0.05, 0.5, 1.0])
def test_generator_loss_hand_calculation(fc_dir: Path, x: float) -> None:
    g = genset(fc_dir)
    d = x * S_G
    flows = {"ac": PortFlow(-d)}
    out = g.commit(ctx(), flows, 1.0)
    assert out["P_gen_loss_W"] == pytest.approx(hand_loss(d), rel=1e-14)
    assert out["P_int_W"] == pytest.approx(d + hand_loss(d), rel=1e-14)
    assert out["P_loss_W"] == pytest.approx(hand_loss(d), rel=1e-9)
    assert out["P_stator_W"] == 0.0 and out["P_fixed_W"] == 0.0


def test_generator_efficiency_table_of_the_module_page() -> None:
    """eta = D / (D + P_gen) at 0.25 / 0.5 / 0.75 / 1.0 pu: 93.7 / 94.4 / 94.2 / 93.8 %."""
    for x, eta_pct in ((0.25, 93.7), (0.5, 94.4), (0.75, 94.2), (1.0, 93.8)):
        d = x * S_G
        assert 100.0 * d / (d + hand_loss(d)) == pytest.approx(eta_pct, abs=0.05)


def test_generator_rating_scales_the_fit(fc_dir: Path) -> None:
    g = genset(fc_dir, generator_loss={"type": "quadratic_loss_pu", **GL, "rating_w": 3.5e6})
    d = 2.0e6
    out = g.commit(ctx(), {"ac": PortFlow(-d)}, 1.0)
    assert out["P_gen_loss_W"] == pytest.approx(hand_loss(d, 3.5e6), rel=1e-14)
    # Default rating: s_rating_va.
    g2 = genset(fc_dir, s_rating_va=2.0e6)
    out2 = g2.commit(ctx(), {"ac": PortFlow(-d)}, 1.0)
    assert out2["P_gen_loss_W"] == pytest.approx(hand_loss(d, 2.0e6), rel=1e-14)


def test_standby_loss_while_running_and_none_when_off(fc_dir: Path) -> None:
    g = genset(fc_dir)
    out = g.commit(ctx(), {"ac": PortFlow(0.0)}, 1.0)
    assert out["P_gen_loss_W"] == pytest.approx(GL["a0_pu"] * S_G, rel=1e-14)
    off = genset(fc_dir)
    off.lifecycle = Lifecycle(LifecycleState.OFF)
    out = off.commit(ctx(), {"ac": PortFlow(0.0)}, 1.0)
    assert out["P_gen_loss_W"] == 0.0 and out["P_int_W"] == 0.0
    standby = genset(fc_dir, mode=None)
    standby.set_mode("standby")
    assert standby.commit(ctx(), {"ac": PortFlow(0.0)}, 1.0)["P_gen_loss_W"] == 0.0
    for state in (LifecycleState.READY, LifecycleState.FAULT):
        g = genset(fc_dir)
        g.lifecycle = Lifecycle(state)
        assert g.commit(ctx(), {"ac": PortFlow(0.0)}, 1.0)["P_gen_loss_W"] == 0.0


def test_mechanical_fuel_on_the_engine_rating(fc_dir: Path) -> None:
    """Fuel with the mechanical basis: x = P_int = D + P_gen, SFOC(x / P_eng) on the
    per-unit shape of the 400 kW curve (load_scale 1 / 400 kW)."""
    sfoc = {
        "type": "load_pu_csv",
        "file": SORENSEN,
        "load_col": "power_kw",
        "load_scale": 1.0 / 400.0,
    }
    g = genset(
        fc_dir, fuel_power_basis="mechanical", engine_rated_power_w=1.1e6, sfoc=sfoc, fuel="diesel"
    )
    d = 0.6e6
    out = g.commit(ctx(), {"ac": PortFlow(-d)}, 2.0)
    x = d + hand_loss(d)
    curve = build_sfoc(g.cfg.sfoc, [])
    expected = curve.sfoc_g_per_kwh(x / 1.1e6, x / 1000.0) * (x / 1000.0) / 3.6e6
    assert out["fuel_flow_kg_s"] == pytest.approx(expected, rel=1e-14)
    assert out["fuel_kg"] == pytest.approx(2.0 * expected, rel=1e-14)
    g.attach(buses())
    assert g.fuel_rate_at(d) == pytest.approx(expected, rel=1e-14)


def test_generator_loss_contract_sweep(fc_dir: Path) -> None:
    probe = genset(fc_dir)
    cap = probe.capability(ctx())["ac"]
    for k in range(9):
        p = cap.p_min_w + (cap.p_max_w - cap.p_min_w) * k / 8.0
        g = genset(fc_dir)
        flows = {"ac": PortFlow(p)}
        assert check_port_flows(g, flows, 1e-6, ctx()) == []
        out = g.commit(ctx(), flows, 1.0)
        assert set(out) == set(g.channels())
        assert all(math.isfinite(v) for v in out.values())
        assert out["P_loss_W"] >= 0.0


def test_one_loss_model_only(fc_dir: Path) -> None:
    with pytest.raises(ValueError, match="one loss model"):
        genset(fc_dir, rs_pu=0.01)
    with pytest.raises(ValueError, match="one loss model"):
        genset(fc_dir, p_fixed_loss_w=1000.0)
    with pytest.raises(ValueError):
        genset(fc_dir, generator_loss={"type": "quadratic_loss_pu", "a0_pu": -0.1})


def test_channels_only_with_the_model(fc_dir: Path) -> None:
    assert "P_gen_loss_W" in genset(fc_dir).channels()
    assert "P_gen_loss_W" not in make("ACGeneratorSet", fc_dir).channels()


@pytest.mark.parametrize(
    ("params", "model"),
    [
        ({"rs_pu": 0.0}, "none"),
        ({"rs_pu": 0.01}, "stator_fixed"),
        ({"rs_pu": 0.0, "p_fixed_loss_w": 500.0}, "stator_fixed"),
        ({"rs_pu": 0.0, "generator_loss": {"type": "quadratic_loss_pu", **GL}}, "generator_loss"),
    ],
)
def test_run_record_loss_model(fc_dir: Path, params: dict, model: str) -> None:
    g = make("ACGeneratorSet", fc_dir, **params)
    r = g.ratings(buses())
    assert r["loss_model"] == model
    assert r["fuel_power_basis"] == "p_out"
    assert ("generator_loss" in r) is (model == "generator_loss")
    if model == "generator_loss":
        assert r["generator_loss"]["rating_w"] == S_G


def test_run_record_and_report_show_the_genset_models(tmp_path: Path) -> None:
    import json

    from mcpowersimpy.io.writers import write_run
    from mcpowersimpy.reporting.report_run import generate_report

    doc = yaml.safe_load(
        (REPO / "tests/fixtures/scenarios/units/ac_genset.yaml").read_text(encoding="utf-8")
    )
    sc = validate_scenario(doc, base_dir=REPO)
    run_dir = tmp_path / "run"
    paths = write_run(run_dir, sc, run_scenario_v1(sc), None, "csv")
    rec = json.loads(paths["run"].read_text(encoding="utf-8"))
    gens = [u for u in rec["units"] if u["type"] == "ACGeneratorSet"]
    assert gens and all(u["ratings"]["loss_model"] == "stator_fixed" for u in gens)
    assert all(u["ratings"]["fuel_power_basis"] == "p_out" for u in gens)
    text = (generate_report(run_dir) / "kpi_report.md").read_text(encoding="utf-8")
    assert "Genset models (run record)" in text and "stator_fixed" in text

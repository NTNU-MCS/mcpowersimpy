"""WP6 acceptance: the committed mcsimpy Gunnerus trace imported and run (no mcsimpy needed).

``share/examples/gunnerus/mcsimpy_gunnerus_transit.yaml``: two propulsion loads, shaft power
trace, Ghimire et al. 2022 inverter and motor (output basis, 500 kW). Checks: shaft energy per
load equals the sidecar energy (1e-12); terminal power equals the inverse chain computed here
from the two CSV curves (1e-12); drive loss = terminal - shaft; no unserved power; bus balance
and loss closure every step. Capped supply: D4.2 Sec. 4.7.1 relations per load.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path

import numpy as np
import pytest
import yaml
from helpers import REPO_ROOT, run_clean_problems

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.io.traces import meta_path, sha256_file
from mcpowersimpy.loads.mcsimpy_bridge import GunnerusMissionSpec, load_bridge_spec

SCENARIO = REPO_ROOT / "src/mcpowersimpy/share/examples/gunnerus/mcsimpy_gunnerus_transit.yaml"
TRACE = REPO_ROOT / "src/mcpowersimpy/share/data/generic/load_profiles/mcsimpy_gunnerus_transit.csv"
SPEC = REPO_ROOT / "src/mcpowersimpy/share/examples/gunnerus/gunnerus_transit.mission.yaml"
MOTOR = REPO_ROOT / "src/mcpowersimpy/share/data/generic/drive/ghimire2022_motor_eta_vs_load.csv"
INVERTER = (
    REPO_ROOT
    / "src/mcpowersimpy/share/data/generic/lvdc_lvac_inverter/ghimire2022_inverter_eta_vs_load.csv"
)
RATING = 500e3
UNITS = [("prop_ps", "p_shaft_w_ps"), ("prop_sb", "p_shaft_w_sb")]


def _curve(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open(encoding="utf-8") as f:
        rows = [(float(r["load_pu"]), float(r["eta"])) for r in csv.DictReader(f)]
    return np.array([r[0] for r in rows]), np.array([r[1] for r in rows])


def _electrical(p_shaft: np.ndarray) -> np.ndarray:
    """Inverse chain by hand: motor input P / eta_m(P / r), inverter input P_m / eta_i(P_m / r)."""
    xm, em = _curve(MOTOR)
    xi, ei = _curve(INVERTER)
    p_m = np.where(p_shaft > 0.0, p_shaft / np.interp(p_shaft / RATING, xm, em), 0.0)
    return np.where(p_m > 0.0, p_m / np.interp(p_m / RATING, xi, ei), 0.0)


@pytest.fixture(scope="module")
def meta() -> dict:
    return json.loads(meta_path(TRACE).read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def run():
    return run_scenario_v1(load_scenario_v1(SCENARIO))


def test_committed_trace_and_sidecar(meta: dict) -> None:
    assert meta["data_sha256"] == sha256_file(TRACE)
    assert meta["t_span_s"] == [0.0, 2100.0] and meta["rows"] == 2101
    src = meta["source"]
    assert src["mcsimpy"]["commit"] == "55af1b363c33abe1bcbb6c35bcea39f108d3ce17"
    assert src["mcsimpy"]["config_sha256"].startswith("d1ccc0e44e8a3953")
    # the committed spec file is the generating spec
    assert GunnerusMissionSpec.model_validate(src["spec"]) == load_bridge_spec(SPEC)
    assert meta["energy_kwh"]["p_shaft_w"] * 3.6e6 == pytest.approx(
        src["bridge_energy_j"], rel=1e-12
    )
    assert meta["energy_kwh"]["p_shaft_w_ps"] + meta["energy_kwh"]["p_shaft_w_sb"] == (
        pytest.approx(meta["energy_kwh"]["p_shaft_w"], rel=1e-14)
    )


def test_run_is_clean(run) -> None:
    assert run_clean_problems(run) == []
    assert run.summary["steps"] == 2100


@pytest.mark.parametrize(("unit", "col"), UNITS)
def test_energy_round_trip(run, meta: dict, unit: str, col: str) -> None:
    ts = run.timeseries
    shaft = ts.column(f"unit.{unit}.P_shaft_W")
    term = ts.column(f"unit.{unit}.terminal.P_W")
    e_shaft = math.fsum(shaft.tolist()) / 3.6e6  # dt = 1 s
    assert e_shaft == pytest.approx(meta["energy_kwh"][col], rel=1e-12)
    assert term == pytest.approx(_electrical(shaft), rel=1e-12, abs=1e-9)
    e_term = math.fsum(_electrical(shaft).tolist()) / 3.6e6
    loss = ts.column(f"unit.{unit}.P_loss_drive_W")
    assert loss == pytest.approx(term - shaft, rel=1e-12, abs=1e-6)
    assert np.all(loss >= 0.0)
    assert np.all(ts.column(f"unit.{unit}.P_unserved_W") == 0.0)
    assert np.all(ts.column(f"unit.{unit}.P_shaft_unserved_W") == 0.0)
    book = run.summary["kpis"]["book"]["energy"]["loads"][unit]
    assert book["shaft_kwh"] == pytest.approx(meta["energy_kwh"][col], rel=1e-12)
    assert book["terminal_kwh"] == pytest.approx(e_term, rel=1e-12)
    assert book["terminal_kwh"] - book["shaft_kwh"] == pytest.approx(
        book["drive_loss_kwh"], rel=1e-9
    )


def test_capped_supply_d42_relations(tmp_path: Path) -> None:
    """Supply capped at 0.4 MW, starboard propulsor sheddable (``shed_priority`` 1): the
    network saturates its demand. P_unserved = P_dem - P_cons, P_shaft = chain(P_cons),
    P_shaft,unserved = P_shaft,dem - P_shaft (D4.2 Sec. 4.7.1)."""
    doc = yaml.safe_load(SCENARIO.read_text(encoding="utf-8"))
    doc["units"][0]["params"]["p_max_pu"] = 0.4
    doc["units"][2]["shed_priority"] = 1
    path = tmp_path / "capped.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    out = run_scenario_v1(load_scenario_v1(path))
    ts = out.timeseries
    total_unserved = 0.0
    for unit, _ in UNITS:
        p_dem = ts.column(f"unit.{unit}.P_demand_W")
        p_cons = ts.column(f"unit.{unit}.terminal.P_W")
        unserved = ts.column(f"unit.{unit}.P_unserved_W")
        shaft = ts.column(f"unit.{unit}.P_shaft_W")
        shaft_dem = ts.column(f"unit.{unit}.P_shaft_demand_W")
        shaft_uns = ts.column(f"unit.{unit}.P_shaft_unserved_W")
        assert unserved == pytest.approx(np.maximum(0.0, p_dem - p_cons), rel=1e-12, abs=1e-6)
        assert _electrical(shaft) == pytest.approx(p_cons, rel=1e-12, abs=1e-6)
        assert shaft_uns == pytest.approx(np.maximum(0.0, shaft_dem - shaft), rel=1e-12, abs=1e-6)
        assert np.all(shaft <= shaft_dem + 1e-6)
        if unit == "prop_ps":
            assert np.all(unserved == 0.0)  # not sheddable: served in full
        else:
            assert np.any(shaft_uns > 1e3)
        total_unserved += math.fsum(unserved.tolist())
    assert total_unserved > 0.0
    # shedding covers the deficit (solver residue only)
    assert out.summary["kpis"]["total_unserved_energy_kwh"] == pytest.approx(0.0, abs=1e-9)
    assert ts.column("unit.lvdc_source.terminal.P_W").min() >= -0.4e6 * (1 + 1e-12)

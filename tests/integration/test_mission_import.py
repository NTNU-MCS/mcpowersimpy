"""WP6 commit b: a generated mission trace imported by two propulsion loads in a run.

The example mission (``scenarios/generic/missions/najjaran_transit_example.yaml``) is written
with its sidecar and imported per propulsor (``quantity: shaft_power``, ``step_mean``,
``previous``) through a constant drive efficiency. The shaft energy of the run equals the
generator energy (sidecar and segment energies) to 1e-12; the terminal power is P_shaft / eta.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import yaml
from helpers import REPO_ROOT, run_clean_problems

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.io.traces import read_trace
from mcpowersimpy.loads.mission import load_mission_spec, write_mission

EXAMPLE = REPO_ROOT / "scenarios/generic/missions/najjaran_transit_example.yaml"
ETA = 0.95
DT = 1.0


def _load(name: str, col: str, trace: Path) -> dict:
    return {
        "name": name,
        "type": "TimeSeriesLoad",
        "ports": {"terminal": "LVDC"},
        "params": {
            "file": str(trace),
            "quantity": "shaft_power",
            "p_col": col,
            "resample": "step_mean",
            "coverage": "error",
            "drive_efficiency": {"type": "constant", "eta": ETA},
        },
    }


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("mission")
    trace = tmp / "mission.csv"
    meta = write_mission(load_mission_spec(EXAMPLE), trace)
    duration = round(meta["t_span_s"][1])
    doc = {
        "schema_version": 1,
        "meta": {"name": "mission_two_propulsors"},
        "runtime": {"dt_s": DT, "duration_s": float(duration)},
        "buses": [{"name": "LVDC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 2.0e6}],
        "units": [
            {"name": "src", "type": "PowerSource", "ports": {"terminal": "LVDC"}, "mode": "Vdc"},
            _load("prop_ps", "p_shaft_w_ps", trace),
            _load("prop_sb", "p_shaft_w_sb", trace),
        ],
        "logging": {"profile": "full"},
    }
    path = tmp / "scenario.yaml"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8")
    return run_scenario_v1(load_scenario_v1(path)), meta, trace


def test_run_is_clean(run) -> None:
    out, meta, _ = run
    assert run_clean_problems(out) == []
    assert out.summary["steps"] == round(meta["t_span_s"][1] / DT)


@pytest.mark.parametrize("unit", ["prop_ps", "prop_sb"])
def test_shaft_energy_equals_generator_energy(run, unit: str) -> None:
    out, meta, trace = run
    col = "p_shaft_w_" + unit.split("_")[1]
    ts = out.timeseries
    shaft = ts.column(f"unit.{unit}.P_shaft_W")
    term = ts.column(f"unit.{unit}.terminal.P_W")
    e_run = math.fsum((shaft * DT).tolist()) / 3.6e6
    assert e_run == pytest.approx(meta["energy_kwh"][col], rel=1e-12)
    seg_total = math.fsum(s["energy_j"] for s in meta["source"]["segments"]) / 3.6e6
    assert e_run == pytest.approx(0.5 * seg_total, rel=1e-12)
    # 1 s samples on the 1 s grid: the step means are the samples themselves
    tr = read_trace(trace, [col])
    assert np.array_equal(shaft, tr.columns[col][: len(shaft)])
    assert term == pytest.approx(shaft / ETA, rel=1e-15)
    book = out.summary["kpis"]["book"]["energy"]["loads"][unit]
    assert book["shaft_kwh"] == pytest.approx(e_run, rel=1e-12)
    assert book["terminal_kwh"] == pytest.approx(e_run / ETA, rel=1e-12)

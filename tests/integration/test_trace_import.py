"""WP6 commit (a): a shaft-power trace through the drive chain in a run (D4.2 Sec. 4.7.1, 6.5).

Two propulsors on one DC bus, each a ``TimeSeriesLoad`` with ``quantity: shaft_power`` and the
Ghimire et al. 2022 inverter and motor curves (output basis, D4.2 Fig. 9). Checks: shaft energy
equals the trace energy over the run window; electrical energy equals the inverse chain applied
by hand; drive loss = terminal - shaft; bus balance and loss closure every step."""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
import pytest
import yaml
from helpers import REPO_ROOT, run_clean_problems

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import run_scenario_v1

MOTOR = REPO_ROOT / "src/mcpowersimpy/share/data/generic/drive/ghimire2022_motor_eta_vs_load.csv"
INVERTER = (
    REPO_ROOT
    / "src/mcpowersimpy/share/data/generic/lvdc_lvac_inverter/ghimire2022_inverter_eta_vs_load.csv"
)
RATING = 500e3
DT = 1.0
STEPS = 600


def _curve(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with path.open(encoding="utf-8") as f:
        rows = [(float(r["load_pu"]), float(r["eta"])) for r in csv.DictReader(f)]
    return np.array([r[0] for r in rows]), np.array([r[1] for r in rows])


def _trace(tmp_path: Path) -> tuple[Path, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(60)
    t = np.concatenate([[0.0], np.sort(rng.uniform(0.0, STEPS * DT, 180))])
    p1 = rng.uniform(0.0, 450e3, len(t))
    p2 = 0.5 * p1 + 20e3
    path = tmp_path / "shaft_trace.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["t_s", "p_shaft_w_ps", "p_shaft_w_sb"])
        for row in zip(t, p1, p2, strict=True):
            w.writerow([repr(float(v)) for v in row])
    return path, t, np.vstack([p1, p2])


def _load(name: str, col: str, trace: Path) -> dict:
    stage = {"basis": "output", "rating_w": RATING}
    return {
        "name": name,
        "type": "TimeSeriesLoad",
        "ports": {"terminal": "LVDC"},
        "params": {
            "file": str(trace),
            "quantity": "shaft_power",
            "p_col": col,
            "resample": "step_mean",
            "drive_chain": [
                {
                    "label": "inverter",
                    "efficiency": {"type": "pwl_csv_1d", "file": str(INVERTER)},
                    **stage,
                },
                {
                    "label": "motor",
                    "efficiency": {"type": "pwl_csv_1d", "file": str(MOTOR)},
                    **stage,
                },
            ],
        },
    }


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("trace")
    trace, t, p = _trace(tmp)
    doc = {
        "schema_version": 1,
        "meta": {"name": "shaft_trace_two_propulsors"},
        "runtime": {"dt_s": DT, "duration_s": STEPS * DT},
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
    out = run_scenario_v1(load_scenario_v1(path))
    return out, t, p


def _trace_step_means(t: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Hand step means of a held trace over [k dt, (k+1) dt]: overlap-weighted samples."""
    ends = np.append(t[1:], math.inf)
    out = np.zeros(STEPS)
    for k in range(STEPS):
        a, b = k * DT, (k + 1) * DT
        ov = np.clip(np.minimum(ends, b) - np.maximum(t, a), 0.0, None)
        out[k] = math.fsum((ov * p).tolist()) / DT
    return out


def test_run_is_clean(run) -> None:
    out, _, _ = run
    assert run_clean_problems(out) == []
    assert out.summary["steps"] == STEPS


@pytest.mark.parametrize(("unit", "i"), [("prop_ps", 0), ("prop_sb", 1)])
def test_shaft_and_electrical_energy_through_the_chain(run, unit: str, i: int) -> None:
    out, t, p = run
    ts = out.timeseries
    shaft = ts.column(f"unit.{unit}.P_shaft_W")
    term = ts.column(f"unit.{unit}.terminal.P_W")
    means = _trace_step_means(t, p[i])
    # shaft: the trace's own step means, served in full
    assert shaft == pytest.approx(means, rel=1e-12, abs=1e-6)
    e_trace = math.fsum((means * DT).tolist())
    assert math.fsum((shaft * DT).tolist()) == pytest.approx(e_trace, rel=1e-12)
    # electrical by hand: motor input P / eta_m(P / r), inverter input P_m / eta_i(P_m / r)
    xm, em = _curve(MOTOR)
    xi, ei = _curve(INVERTER)
    p_m = means / np.interp(means / RATING, xm, em)
    p_e = np.where(means > 0.0, p_m / np.interp(p_m / RATING, xi, ei), 0.0)
    assert term == pytest.approx(p_e, rel=1e-12, abs=1e-6)
    loss = ts.column(f"unit.{unit}.P_loss_drive_W")
    assert loss == pytest.approx(term - shaft, rel=1e-12, abs=1e-6)
    assert np.all(loss >= -1e-9)
    assert np.all(ts.column(f"unit.{unit}.P_unserved_W") == 0.0)
    book = out.summary["kpis"]["book"]["energy"]["loads"][unit]
    assert book["shaft_kwh"] == pytest.approx(e_trace / 3.6e6, rel=1e-12)
    assert book["shaft_demand_kwh"] == pytest.approx(book["shaft_kwh"], rel=1e-15)
    assert book["terminal_kwh"] - book["shaft_kwh"] == pytest.approx(
        book["drive_loss_kwh"], rel=1e-9
    )

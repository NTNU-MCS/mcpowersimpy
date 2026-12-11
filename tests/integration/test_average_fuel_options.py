"""Strategic loading (C3 strategy) options of WP8 and the cycle machinery in the fast tier.

A 600 s window of the C3 example with the convex v0.1-type SFOC curve
(``sfoc_curve_perkins_approx.csv``, electrical per-unit basis in the strategy) selects and runs
one strategic-loading cycle (Miyazaki et al. 2016), so the cycle start, both phases and the DAB
support allocator run. Options: ``fuel_basis`` (``legacy`` default, ``plant`` = the genset's own
``fuel_rate_at``) and ``bound_candidates_to_sfoc_range`` (default false: unbounded).
"""

from __future__ import annotations

import copy

import numpy as np
import pytest
from helpers import EXAMPLES

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control.average_fuel_strategy import (
    _fuel_rate_eval,
    _fuel_rate_kg_h,
    _in_sfoc_range,
    _sfoc_argument,
)
from mcpowersimpy.core.engine import Engine, run_scenario_v1
from mcpowersimpy.verification.checks import verify_run

SST = EXAMPLES / "sst_vessel"


def _doc(**options) -> dict:
    d = load_document(SST / "sst_vessel_c3_bess_strategic_loading.yaml")
    d["runtime"] = {"dt_s": 1.0, "steps": 600, "seed": 1}
    g = next(u for u in d["units"] if u["name"] == "genset1")
    g["params"]["sfoc"] = {
        "type": "load_pu_csv",
        "file": "data/generic/genset/sfoc_curve_perkins_approx.csv",
        "load_col": "load_pu",
        "sfoc_col": "sfoc_g_per_kwh",
        "extrapolate_below_min": True,
        "extrapolate_above_max": False,
    }
    d["supervisor"]["config"].setdefault("average_fuel_strategy", {}).update(options)
    return d


@pytest.mark.parametrize(
    "options",
    [
        {},
        {"fuel_basis": "plant"},
        {"bound_candidates_to_sfoc_range": True},
        {"fuel_basis": "plant", "bound_candidates_to_sfoc_range": True},
    ],
    ids=["default", "plant", "bounded", "plant_bounded"],
)
def test_strategic_cycle_runs(options: dict) -> None:
    sc = validate_scenario(copy.deepcopy(_doc(**options)), base_dir=SST)
    out = run_scenario_v1(sc)
    ts = out.timeseries
    for ch in ("avg_fuel_cycle_started", "avg_fuel_cycle_completed", "avg_fuel_phase_high"):
        assert np.nanmax(np.asarray(ts.column(f"supervisor.{ch}"))) == 1.0, ch
    problems, _ = verify_run(sc, out)
    assert problems == []


def test_options_change_the_selection_and_the_default_is_legacy() -> None:
    fuel = {}
    for key, opts in (
        ("default", {}),
        ("legacy", {"fuel_basis": "legacy"}),
        ("plant", {"fuel_basis": "plant"}),
    ):
        out = run_scenario_v1(validate_scenario(copy.deepcopy(_doc(**opts)), base_dir=SST))
        fuel[key] = out.summary["kpis"]["book"]["fuel"]["total_kg"]
    assert fuel["default"] == fuel["legacy"]  # default unchanged
    assert fuel["plant"] != fuel["legacy"]
    with pytest.raises(ValueError, match="legacy or plant"):
        run_scenario_v1(validate_scenario(_doc(fuel_basis="other"), base_dir=SST))


def test_memo_plant_basis_and_range() -> None:
    eng = Engine(validate_scenario(_doc(), base_dir=SST))
    g = eng.net.units["genset1"]
    base = 1.0e6
    for basis in ("legacy", "plant"):
        for p in (0.05, 0.3, 0.8):
            first = _fuel_rate_kg_h(g, base, p, basis)
            assert first == _fuel_rate_eval(g, base, p, basis)  # memo returns the same value
            assert _fuel_rate_kg_h(g, base, p, basis) == first
    # plant basis: the genset's own mapping (kg/s -> kg/h)
    assert _fuel_rate_kg_h(g, base, 0.5, "plant") == pytest.approx(
        g.fuel_rate_at(5.0e5) * 3600.0, rel=1e-15
    )
    # Data range of the curve: 0.10 to 1.0 pu; legacy argument = P / s_rating.
    assert _sfoc_argument(g, base, 0.3, "legacy") == pytest.approx(0.3)
    assert not _in_sfoc_range(g, base, 0.05, "legacy") and _in_sfoc_range(g, base, 0.10, "legacy")
    # plant: the argument includes the generator loss (mechanical basis on the 1.1 MW engine)
    x = _sfoc_argument(g, base, 0.5, "plant")
    assert 0.5 / 1.1 < x < 0.6 / 1.1

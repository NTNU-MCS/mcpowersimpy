"""Energy closure of every generic scenario (WP8; ROADMAP WP8 row).

Every runnable scenario under ``scenarios/templates``, ``scenarios/examples`` and
``tests/fixtures/scenarios`` closes its energy balance on two bases
(``tests/system/verification.py``):

- terminal: sources and storage out, served load, conversion-stage losses and the balance slack,
  |closure| <= 1e-8 relative (target 1e-9);
- SoC basis: prime energy, served load, stored energy from the SoC (Q_nom SoH int OCV ds), the
  losses of the converters and the storage (with the battery charge-efficiency loss booked since
  WP8), the energy into the RC capacitors and the curtailed energy of the balance. Three terms are
  computed from the logged SoC and SoH: the quadrature of the start-of-step OCV booking (within
  its analytical bound), the capacity fade (stored energy changing with the SoH at constant SoC)
  and the difference between the true stored-energy change and the book's mean-SoH basis; after
  them the rest is <= 1e-8 relative.

Fast tier: runs of more than ``LONG`` steps are cut to ``WINDOW`` steps (events after the window
do not fire); slow tier: every scenario in full.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scenario_discovery import REPO_ROOT, all_scenarios
from verification import CLOSURE_TOL, verify_run

from mcpowersimpy.config.overlay import load_scenario_v1
from mcpowersimpy.core.engine import run_scenario_v1

LONG = 3600
WINDOW = 900
PATHS = sorted(Path(p).resolve() for p in all_scenarios())


def _id(p: Path) -> str:
    return p.relative_to(REPO_ROOT).with_suffix("").as_posix()


def _check(path: Path, window: bool) -> None:
    sc = load_scenario_v1(path)
    if window and sc.runtime.steps > LONG:
        rt = sc.runtime.model_copy(update={"steps": WINDOW, "duration_s": None})
        sc = sc.model_copy(update={"runtime": rt})
    _, rep = verify_run(sc, run_scenario_v1(sc), check_unserved=False, check_curtailed=False)
    assert abs(rep["closure_rel"]) <= CLOSURE_TOL, rep["closure_rel"]
    soc = rep["soc_basis"]
    assert abs(soc["rest_rel"]) <= CLOSURE_TOL, soc
    assert abs(soc["quadrature_kwh"]) <= soc["quadrature_bound_kwh"] * (1 + 1e-9) + 1e-12, soc


def test_every_generic_scenario_is_collected() -> None:
    names = {_id(p) for p in PATHS}
    assert len(PATHS) >= 48
    assert "scenarios/examples/scale_up/scale_up_eems" in names
    assert "tests/fixtures/scenarios/units/battery_envelope_thermal_soh" in names
    assert not any(p.name.endswith(".mission.yaml") for p in PATHS)


@pytest.mark.parametrize("path", PATHS, ids=_id)
def test_energy_closure_window(path: Path) -> None:
    _check(path, window=True)


@pytest.mark.slow
@pytest.mark.parametrize(
    "path", [p for p in PATHS if load_scenario_v1(p).runtime.steps > LONG], ids=_id
)
def test_energy_closure_full(path: Path) -> None:
    _check(path, window=False)

"""Energy closure of every generic scenario (D4.2 Ch. 8; ``docs/modules/verification.md``).

Every runnable scenario under ``share/templates``, ``share/examples`` and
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

Permutation invariance (WP8): every scenario with its units list reversed and permuted (fixed
seed) gives the same KPIs and event log bit for bit (300-step windows), since the network uses a
canonical unit order (name) for the balance, the commit and all sums.

Fast tier: runs of more than ``LONG`` steps are cut to ``WINDOW`` steps (events after the window
do not fire); slow tier: every scenario in full.
"""

from __future__ import annotations

import copy
import random
from pathlib import Path

import pytest
from scenario_discovery import REPO_ROOT, all_scenarios
from verification import CLOSURE_TOL, verify_run

from mcpowersimpy.config.overlay import load_document, load_scenario_v1
from mcpowersimpy.config.schema import validate_scenario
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
    # The closure residual is the integrated solver residual (WP8, item 8): net of it, round-off.
    assert abs(rep["closure_net_of_residual_rel"]) <= 1e-12, rep["closure_net_of_residual_rel"]
    soc = rep["soc_basis"]
    assert abs(soc["rest_rel"]) <= CLOSURE_TOL, soc
    assert abs(soc["quadrature_kwh"]) <= soc["quadrature_bound_kwh"] * (1 + 1e-9) + 1e-12, soc


def test_every_generic_scenario_is_collected() -> None:
    names = {_id(p) for p in PATHS}
    assert len(PATHS) >= 44
    assert "src/mcpowersimpy/share/examples/scale_up/scale_up_eems" in names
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


# -- permutation invariance (WP8) -----------------------------------------------------------------

PERM_WINDOW = 300
PERM_SEED = 20261210


def _flat(x: object, prefix: str = "") -> dict[str, object]:
    out: dict[str, object] = {}
    if isinstance(x, dict):
        for k, v in x.items():
            out.update(_flat(v, f"{prefix}{k}."))
    elif isinstance(x, list):
        for i, v in enumerate(x):
            out.update(_flat(v, f"{prefix[:-1]}[{i}]."))
    else:
        out[prefix[:-1]] = x
    return out


def _run_order(doc: dict, base_dir: Path, units: list) -> tuple[dict, list]:
    d = copy.deepcopy(doc)
    d["units"] = copy.deepcopy(units)
    steps = validate_scenario(copy.deepcopy(doc), base_dir=base_dir).runtime.steps
    d["runtime"] = {**d["runtime"], "steps": min(steps, PERM_WINDOW)}
    d["runtime"].pop("duration_s", None)
    d["timeline"] = [
        e for e in d.get("timeline", []) if e["at_s"] < PERM_WINDOW * d["runtime"]["dt_s"]
    ]
    out = run_scenario_v1(validate_scenario(d, base_dir=base_dir))
    return _flat(out.summary["kpis"]), out.summary["events"]


@pytest.mark.parametrize("path", PATHS, ids=_id)
def test_results_do_not_depend_on_the_units_order(path: Path) -> None:
    """Canonical unit order (WP8): the units list reversed and permuted (fixed seed) gives the
    same KPIs and event log bit for bit (300-step windows)."""
    doc = load_document(path)
    units = doc["units"]
    perm = list(units)
    random.Random(PERM_SEED).shuffle(perm)
    base, ev = _run_order(doc, path.parent, units)
    for other in (list(reversed(units)), perm):
        kpis, ev2 = _run_order(doc, path.parent, other)
        diff = sorted(k for k in set(base) | set(kpis) if base.get(k) != kpis.get(k))
        assert diff == [], diff[:10]
        assert ev2 == ev

"""Genset PMS (WP4 commit d): start/stop table (Thorat and Skjetne 2017) and online set
(Thorat, Skjetne and Osen 2021)."""

from __future__ import annotations

import copy
import itertools
import math
from pathlib import Path
from typing import Any

import pytest
import yaml

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control.pms.genset_pms import GensetGroup
from mcpowersimpy.core.engine import Engine

REPO = Path(__file__).resolve().parents[2]
SCEN = REPO / "tests/fixtures/scenarios/systems/conventional_ac_genset_pms.yaml"


def base_doc() -> dict[str, Any]:
    return yaml.safe_load(SCEN.read_text(encoding="utf-8"))


def group(doc: dict[str, Any]) -> GensetGroup:
    eng = Engine(validate_scenario(doc, base_dir=SCEN.parent))
    return eng.gensets[0]


def starts_stops(out: Any) -> list[tuple[float, str, str]]:
    return [
        (e["t_s"], e["unit"], e["command"])
        for e in out.summary["events"]
        if e.get("source", "").startswith("pms:gensets") and e.get("action") == "lifecycle"
    ]


# -- online set: exact enumeration against a brute force of the 2021 constraints ----------------


def brute(ratings: dict[str, float], load: float, gamma: float, n1: bool, n_min: int) -> set:
    """Least online capacity over all feasible sets (eqs. 4, 8, 10 to 13)."""
    best = None
    for k in range(1, len(ratings) + 1):
        for c in itertools.combinations(ratings, k):
            cap = sum(ratings[n] for n in c)
            ok = k >= n_min and gamma * cap >= load
            if n1:
                ok = ok and all(gamma * (cap - ratings[n]) >= load for n in c)
            if ok and (best is None or cap < best[0]):
                best = (cap, set(c))
    return set() if best is None else best[1]


@pytest.mark.parametrize("n1", [False, True])
@pytest.mark.parametrize("load_kw", [100.0, 700.0, 1300.0, 1900.0, 2600.0, 3400.0, 4100.0])
def test_online_set_enumeration_matches_brute_force(n1: bool, load_kw: float) -> None:
    """Ratings 0.5, 1, 1 and 2 MVA, gamma 0.8: the chosen set has the least capacity of all
    feasible sets (ties in capacity may pick another set of equal capacity)."""
    doc = base_doc()
    sizes = {"genset1": 0.5e6, "genset2": 1.0e6, "genset3": 1.0e6, "genset4": 2.0e6}
    for u in doc["units"]:
        if u["name"] in sizes:
            u["params"] = dict(copy.deepcopy(u["params"]), s_rating_va=sizes[u["name"]])
    doc["pms"]["gensets"][0].update(
        method="online_set",
        online_set={"gamma": 0.8, "redundancy": "n_minus_1" if n1 else "none"},
    )
    g = group(doc)
    load = load_kw * 1e3
    chosen = set(g.best_set(load, 0.0))
    expected = brute(sizes, load, 0.8, n1, 1)
    cap = lambda s: sum(sizes[n] for n in s)  # noqa: E731
    assert cap(chosen) == cap(expected)
    if chosen:
        assert g.feasible(tuple(chosen), load, 0.0)


def test_n_minus_1_selects_the_extra_genset() -> None:
    """Four 1 MVA gensets, gamma 1, load 1.5 MW: two gensets suffice; with N-1 three, because
    losing any one of two leaves 1 MW < 1.5 MW."""
    doc = base_doc()
    for red, n in (("none", 2), ("n_minus_1", 3)):
        doc["pms"]["gensets"][0].update(
            method="online_set", online_set={"gamma": 1.0, "redundancy": red}
        )
        assert len(group(doc).best_set(1.5e6, 0.0)) == n


# -- start/stop table -------------------------------------------------------------------------


def run(doc: dict[str, Any]) -> Any:
    return Engine(validate_scenario(doc, base_dir=SCEN.parent)).run()


def test_high_timer_resets_when_the_load_falls_back() -> None:
    """900 kW (p_avg 0.9 >= 0.8) for 8 s only (< tau_H = 10 s): no start; the timer resets, and
    a second period of 15 s from 120 s starts genset2 at 131 s (rows 120 to 130)."""
    doc = base_doc()
    doc["runtime"]["steps"] = 200
    doc["timeline"] = [
        {"at_s": 100.0, "action": "mode", "unit": "step1", "mode": "P"},
        {"at_s": 108.0, "action": "mode", "unit": "step1", "mode": "off"},
        {"at_s": 120.0, "action": "mode", "unit": "step1", "mode": "P"},
    ]
    out = run(doc)
    assert starts_stops(out)[0] == (131.0, "genset2", "START")


def test_high_high_starts_after_its_short_delay() -> None:
    """1 MW at n = 1 (p_avg 1.0 >= 0.95): High-High after 2 s -> START at 103 s."""
    doc = base_doc()
    doc["runtime"]["steps"] = 150
    doc["units"].append(
        {
            "name": "big",
            "type": "ConstantPowerLoad",
            "bus": "AC_MAIN",
            "mode": "off",
            "params": {"p_w": 600000.0},
        }
    )
    doc["timeline"] = [{"at_s": 100.0, "action": "mode", "unit": "big", "mode": "P"}]
    out = run(doc)
    assert starts_stops(out)[:2] == [(103.0, "genset2", "START"), (118.0, "genset2", "RUN")]


def test_schema_checks_of_genset_groups() -> None:
    doc = base_doc()
    doc["pms"]["gensets"][0]["table"][0].pop("tau_high")
    with pytest.raises(ValueError, match="give both p_high and tau_high"):
        validate_scenario(doc, base_dir=SCEN.parent)
    doc = base_doc()
    doc["pms"]["gensets"][0]["units"].append("nope")
    with pytest.raises(ValueError, match="unknown unit 'nope'"):
        validate_scenario(doc, base_dir=SCEN.parent)
    doc = base_doc()
    doc["pms"]["gensets"][0]["table"] = []
    with pytest.raises(ValueError, match="needs a table"):
        validate_scenario(doc, base_dir=SCEN.parent)


def test_rating_of_the_genset() -> None:
    g = group(base_doc())
    assert g.rating == {n: 1.0e6 for n in ("genset1", "genset2", "genset3", "genset4")}
    assert math.isclose(sum(g.rating.values()), 4.0e6)

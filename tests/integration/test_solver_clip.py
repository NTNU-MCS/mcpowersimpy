"""Transfer clip and dead islands of the L1 balance solver (WP4 commit a).

A follower with ports on two islands (transfer follower) whose reference draws from an island
that cannot deliver, or feeds an island that cannot absorb, is reduced by the solver (clipped)
instead of leaving unserved or curtailed power. Single-port followers keep the priority rules.
Every case checks Newton convergence, bus residuals < 1e-6 pu, loss closure, and the flows
against a hand calculation (tolerance of the clip: 0.1 * slack_tol_pu * S_base = 1e-3 W on
1 MVA).
"""

from __future__ import annotations

import pytest
from ideal_units import (
    AcDcEtaTwoPort,
    EtaTwoPort,
    IdealAcLoad,
    IdealAcSource,
    IdealLoad,
    IdealSource,
)

from mcpowersimpy.core.contract import BusState, PortFlow, PortKind, PortSpec
from mcpowersimpy.core.network import Network
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.solver import BalanceSolver, Solution

ACCEPT_PU = 1.0e-6
CLIP_TOL_W = 1.0e-3


class DcAcEtaTwoPort(EtaTwoPort):
    """Inverter-like two-port: DC port ``a``, AC port ``b`` (forms the AC bus in Vf)."""

    ports = (PortSpec("a", PortKind.DC), PortSpec("b", PortKind.AC))


def dc(name: str) -> BusState:
    return BusState(name, PortKind.DC, PUBase(s_base_va=1.0e6, v_base_v=800.0))


def ac(name: str) -> BusState:
    return BusState(name, PortKind.AC, PUBase(s_base_va=1.0e6, v_base_v=690.0), f_base_hz=50.0)


def solve(net: Network) -> Solution:
    net.check()
    sol = BalanceSolver(net).solve(0.0, 1.0)
    assert sol.converged
    assert sol.max_residual_pu < ACCEPT_PU, sol.bus_residual_pu
    assert sol.loss_problems == []
    return sol


def p(sol: Solution, unit: str, port: str) -> float:
    return sol.flows[unit][port].p_w


def loop(ref_w: PortFlow, ac_load_w: float = 20.0e3) -> Network:
    """Circulation loop LV -> inv (Vf, eta 0.97, 100 kW) -> AC -> rect (P, eta 0.95) -> LV.

    The rectifier draws from the AC island formed by the inverter and returns the power to LV;
    the LV source (Vdc) supplies the losses.
    """
    return Network(
        [dc("LV"), ac("AC")],
        [
            IdealSource("bess", {"dc": "LV"}, mode="Vdc", params={"p_absorb_max_w": 1e9}),
            DcAcEtaTwoPort(
                "inv", {"a": "LV", "b": "AC"}, mode="Vf", params={"eta": 0.97, "p_max_w": 100e3}
            ),
            AcDcEtaTwoPort(
                "rect", {"a": "AC", "b": "LV"}, mode="P", params={"eta": 0.95}, reference=ref_w
            ),
            IdealAcLoad("hotel", {"ac": "AC"}, params={"p_w": ac_load_w}),
        ],
    )


def ref(p_w: float) -> PortFlow:
    return PortFlow(p_w)


def test_loop_without_saturation_is_not_clipped() -> None:
    """Rectifier returns 50 kW to LV: draws 50 / 0.95 kW from AC; inverter delivers that plus
    the 20 kW hotel load; the source covers the inverter input minus the 50 kW returned."""
    sol = solve(loop(ref(-50.0e3)))
    draw = 50.0e3 / 0.95
    assert p(sol, "rect", "a") == pytest.approx(draw, rel=1e-9)
    assert p(sol, "inv", "b") == pytest.approx(-(draw + 20.0e3), rel=1e-9)
    assert p(sol, "bess", "dc") == pytest.approx(-((draw + 20.0e3) / 0.97 - 50.0e3), rel=1e-9)
    assert sol.clipped_unit_w == {}
    assert sol.unserved_w == 0.0 and sol.curtailed_w == 0.0


def test_loop_deficit_clips_the_transfer_follower() -> None:
    """Rectifier asked to return 150 kW (needs 157.9 kW from AC) but the inverter forms the AC
    bus with at most 100 kW, 20 kW of which feed the hotel load. The rectifier is clipped to
    an 80 kW draw, so it returns 76 kW; clipped 150 - 76 = 74 kW at its reference port. The
    hotel load is served in full (no shedding, no unserved power)."""
    sol = solve(loop(ref(-150.0e3)))
    assert p(sol, "inv", "b") == pytest.approx(-100.0e3, abs=CLIP_TOL_W)
    assert p(sol, "rect", "a") == pytest.approx(80.0e3, abs=CLIP_TOL_W)
    assert p(sol, "rect", "b") == pytest.approx(-76.0e3, abs=CLIP_TOL_W)
    assert p(sol, "hotel", "ac") == pytest.approx(20.0e3, rel=1e-12)
    assert sol.clipped_unit_w["rect"] == pytest.approx(74.0e3, abs=CLIP_TOL_W)
    assert p(sol, "bess", "dc") == pytest.approx(-(100.0e3 / 0.97 - 76.0e3), abs=CLIP_TOL_W)
    assert sol.unserved_w < CLIP_TOL_W and sol.curtailed_w < CLIP_TOL_W
    assert sol.shed_w == {}
    assert sol.limiting["rect"] and sol.limiting["inv"]


def surplus_chain(dab_ref_w: PortFlow) -> Network:
    """Genset-formed AC island (cannot absorb) with a 30 kW load; rectifier (Vdc, eta 0.97)
    regulates MV from AC in both directions; DAB (P, eta 0.98) pushes power from LV into MV;
    LV source (Vdc)."""
    return Network(
        [ac("AC"), dc("MV"), dc("LV")],
        [
            IdealAcSource("gen", {"ac": "AC"}, mode="Vf", params={"p_absorb_max_w": 0.0}),
            IdealAcLoad("load", {"ac": "AC"}, params={"p_w": 30.0e3}),
            AcDcEtaTwoPort("afe", {"a": "AC", "b": "MV"}, mode="Vdc", params={"eta": 0.97}),
            EtaTwoPort(
                "dab", {"a": "LV", "b": "MV"}, mode="P", params={"eta": 0.98}, reference=dab_ref_w
            ),
            IdealSource("bess", {"dc": "LV"}, mode="Vdc"),
        ],
    )


def test_surplus_clips_the_transfer_follower_not_curtailment() -> None:
    """The DAB pushes 80 kW into MV; the AFE would feed 77.6 kW into AC, but the AC island only
    takes 30 kW (the genset cannot absorb). Routing reduces the AFE to feed exactly 30 kW, so it
    absorbs 30 / 0.97 kW from MV; the DAB is clipped to that delivery and draws it / 0.98 from
    LV. Clipped 80 - 30 / 0.97 kW, no curtailment."""
    sol = solve(surplus_chain(ref(-80.0e3)))
    mv = 30.0e3 / 0.97
    assert p(sol, "gen", "ac") == pytest.approx(0.0, abs=CLIP_TOL_W)
    assert p(sol, "afe", "a") == pytest.approx(-30.0e3, abs=CLIP_TOL_W)
    assert p(sol, "dab", "b") == pytest.approx(-mv, abs=CLIP_TOL_W)
    assert p(sol, "bess", "dc") == pytest.approx(-mv / 0.98, abs=CLIP_TOL_W)
    assert sol.clipped_unit_w["dab"] == pytest.approx(80.0e3 - mv, abs=CLIP_TOL_W)
    assert sol.curtailed_w < CLIP_TOL_W and sol.unserved_w < CLIP_TOL_W
    assert sol.curtailed_unit_w == {}


def test_single_port_follower_keeps_the_priority_rule() -> None:
    """A single-port source pushing into a full bus is curtailed (KPI), not clipped."""
    net = Network(
        [dc("B")],
        [
            IdealSource("bat", {"dc": "B"}, mode="Vdc", params={"p_absorb_max_w": 10e3}),
            IdealSource("pv", {"dc": "B"}, params={"p_w": 50e3}, curtail_priority=1),
            IdealLoad("load", {"dc": "B"}, params={"p_w": 20e3}),
        ],
    )
    sol = solve(net)
    assert sol.clipped_unit_w == {}
    assert sol.curtailed_unit_w["pv"] == pytest.approx(20e3, rel=1e-6)


def test_dead_island_books_no_residue() -> None:
    """An island whose units are all off has zero slack (no unserved or curtailed power)."""
    net = Network(
        [dc("A"), dc("B")],
        [
            IdealSource("src", {"dc": "A"}, mode="Vdc"),
            IdealLoad("la", {"dc": "A"}, params={"p_w": 10e3}),
            IdealSource("idle", {"dc": "B"}, mode="off"),
            IdealLoad("lb", {"dc": "B"}, mode="off", params={"p_w": 5e3}),
        ],
    )
    sol = solve(net)
    res = sol.islands["B"]
    assert (res.demand_w, res.unserved_w, res.curtailed_w, res.saturated) == (0.0, 0.0, 0.0, False)
    assert sol.bus_residual_w["B"] == 0.0

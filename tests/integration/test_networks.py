"""Radial, tie and loop test networks on the L1 balance solver (WP1 acceptance).

Every case checks: Newton converged, every bus residual < 1e-6 pu, loss closure per unit
(sum of port powers >= 0, no NaN/Inf), and the flows against a hand calculation.
"""

from __future__ import annotations

import pytest
from ideal_units import (
    AcDcEtaTwoPort,
    AcEtaTwoPort,
    EtaTwoPort,
    IdealAcLoad,
    IdealAcSource,
    IdealLoad,
    IdealSource,
    QuadTwoPort,
)

from mcpowersimpy.core.contract import BusState, Droop, PortFlow, PortKind, unit_loss_w
from mcpowersimpy.core.network import Network, Tie, TopologyError
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.solver import BalanceSolver, Solution

ACCEPT_PU = 1.0e-6


def dc(name: str, s: float = 1.0e6, v: float = 750.0) -> BusState:
    return BusState(name, PortKind.DC, PUBase(s_base_va=s, v_base_v=v))


def ac(name: str, s: float = 1.0e6, v: float = 690.0) -> BusState:
    return BusState(name, PortKind.AC, PUBase(s_base_va=s, v_base_v=v), f_base_hz=50.0)


def solve(net: Network, t: float = 0.0) -> Solution:
    net.check()
    return BalanceSolver(net).solve(t, 1.0)


def assert_clean(sol: Solution) -> None:
    assert sol.converged
    assert sol.max_residual_pu < ACCEPT_PU, sol.bus_residual_pu
    assert sol.loss_problems == []


def p(sol: Solution, unit: str, port: str) -> float:
    return sol.flows[unit][port].p_w


# -- radial ----------------------------------------------------------------------------------


def test_radial_chain_with_converter_and_passive_cable() -> None:
    """MV --conv(eta 0.97, Vdc)--> LV --cable(100 W + 1e-7 P^2)--> LV2.

    Cable: P_b = -50 kW, loss = 100 + 1e-7 * (50e3)^2 = 350 W, so P_a = 50 350 W.
    LV demand = 100 000 + 50 350 = 150 350 W; MV draw = 150 350 / 0.97.
    """
    net = Network(
        [dc("MV"), dc("LV"), dc("LV2")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc"),
            EtaTwoPort("conv", {"a": "MV", "b": "LV"}, mode="Vdc", params={"eta": 0.97}),
            IdealLoad("load1", {"dc": "LV"}, params={"p_w": 100e3}),
            QuadTwoPort("cable", {"a": "LV", "b": "LV2"}, params={"a0_w": 100.0, "c_per_w": 1e-7}),
            IdealLoad("load2", {"dc": "LV2"}, params={"p_w": 50e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "cable", "a") == pytest.approx(50_350.0, rel=1e-9)
    assert unit_loss_w(sol.flows["cable"]) == pytest.approx(350.0, rel=1e-9)
    assert p(sol, "conv", "b") == pytest.approx(-150_350.0, rel=1e-9)
    assert p(sol, "conv", "a") == pytest.approx(150_350.0 / 0.97, rel=1e-9)
    assert p(sol, "src", "dc") == pytest.approx(-150_350.0 / 0.97, rel=1e-9)
    assert sol.islands["LV"].delivered_w == pytest.approx(150_350.0, rel=1e-9)
    assert sol.unserved_w == 0.0 and sol.curtailed_w == 0.0


def test_quadratic_balancing_converter() -> None:
    """Vdc converter with loss 200 W + 2e-7 P_b^2: P_b = -100 kW, P_a = 102 200 W."""
    net = Network(
        [dc("MV"), dc("LV")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc"),
            QuadTwoPort(
                "conv",
                {"a": "MV", "b": "LV"},
                mode="Vdc",
                params={"a0_w": 200.0, "c_per_w": 2e-7},
            ),
            IdealLoad("load", {"dc": "LV"}, params={"p_w": 100e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "conv", "a") == pytest.approx(102_200.0, rel=1e-9)
    assert p(sol, "src", "dc") == pytest.approx(-102_200.0, rel=1e-9)


def test_ac_island_with_passive_transformer_and_rectifier() -> None:
    """GEN --trafo(eta 0.99, passive)--> MVAC --AFE(eta 0.98, Vdc)--> MVDC.

    MVDC: 300 kW -> AFE draws 300e3 / 0.98 at MVAC. MVAC node: 200 kW + that, Q = 150 kvar.
    Transformer passes Q; generator delivers (200e3 + 300e3 / 0.98) / 0.99 and 150 kvar.
    """
    net = Network(
        [ac("GEN"), ac("MVAC", v=6600.0), dc("MVDC", v=1500.0)],
        [
            IdealAcSource("gen", {"ac": "GEN"}, v_ref_pu=1.02, f_ref_pu=1.0),
            AcEtaTwoPort("trafo", {"a": "GEN", "b": "MVAC"}, params={"eta": 0.99}),
            IdealAcLoad("acload", {"ac": "MVAC"}, params={"p_w": 200e3, "q_var": 150e3}),
            AcDcEtaTwoPort("afe", {"a": "MVAC", "b": "MVDC"}, params={"eta": 0.98}),
            IdealLoad("dcload", {"dc": "MVDC"}, params={"p_w": 300e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    p_mvac = 200e3 + 300e3 / 0.98
    assert p(sol, "afe", "a") == pytest.approx(300e3 / 0.98, rel=1e-9)
    assert p(sol, "trafo", "b") == pytest.approx(-p_mvac, rel=1e-9)
    assert p(sol, "gen", "ac") == pytest.approx(-p_mvac / 0.99, rel=1e-9)
    assert sol.flows["gen"]["ac"].q_var == pytest.approx(-150e3, rel=1e-9)
    assert sol.islands["GEN"].q_unbalanced_var == 0.0
    # Bus voltage at L1: both buses of the island at the generator setpoint.
    assert net.buses["GEN"].v_pu == net.buses["MVAC"].v_pu == pytest.approx(1.02)
    assert net.buses["MVDC"].v_pu == 1.0


# -- ties ------------------------------------------------------------------------------------


def _two_bus_net(closed: bool, priorities: bool = True) -> Network:
    kw1 = {"balance_priority": 1} if priorities else {}
    kw2 = {"balance_priority": 2} if priorities else {}
    return Network(
        [dc("B1"), dc("B2")],
        [
            IdealSource("s1", {"dc": "B1"}, mode="Vdc", params={"p_max_w": 120e3}, **kw1),
            IdealSource("s2", {"dc": "B2"}, mode="Vdc", **kw2),
            IdealLoad("l1", {"dc": "B1"}, params={"p_w": 100e3}),
            IdealLoad("l2", {"dc": "B2"}, params={"p_w": 80e3}),
        ],
        [Tie("T", "B1", "B2", closed=closed)],
    )


def test_tie_open_buses_balance_separately() -> None:
    sol = solve(_two_bus_net(closed=False))
    assert_clean(sol)
    assert p(sol, "s1", "dc") == pytest.approx(-100e3)
    assert p(sol, "s2", "dc") == pytest.approx(-80e3)
    assert sol.tie_flows_w["T"] == 0.0


def test_tie_closed_priority_sharing_and_tie_flow() -> None:
    """s1 (priority 1, 120 kW) is full; s2 carries 60 kW; tie carries 20 kW from B1 to B2."""
    sol = solve(_two_bus_net(closed=True))
    assert_clean(sol)
    assert p(sol, "s1", "dc") == pytest.approx(-120e3)
    assert p(sol, "s2", "dc") == pytest.approx(-60e3)
    assert sol.tie_flows_w["T"] == pytest.approx(20e3)
    assert sol.limiting["s1"] and not sol.limiting["s2"]


def test_tie_switched_mid_run() -> None:
    net = _two_bus_net(closed=False)
    solver = BalanceSolver(net)
    seq = [(False, -100e3, 0.0), (True, -120e3, 20e3), (False, -100e3, 0.0), (True, -120e3, 20e3)]
    for k, (closed, p_s1, tie) in enumerate(seq):
        net.set_tie("T", closed)
        net.check()
        sol = solver.solve(float(k), 1.0)
        assert_clean(sol)
        assert p(sol, "s1", "dc") == pytest.approx(p_s1)
        assert sol.tie_flows_w["T"] == pytest.approx(tie, abs=1e-3)


def test_closed_tie_with_two_unordered_balancing_units_is_rejected() -> None:
    net = _two_bus_net(closed=True, priorities=False)
    with pytest.raises(TopologyError, match="distinct balance_priority"):
        net.check()


def test_tie_loop_of_three_buses() -> None:
    """Three closed ties in a ring: spanning tree carries the flows; balance holds."""
    net = Network(
        [dc("A"), dc("B"), dc("C")],
        [
            IdealSource("s", {"dc": "A"}, mode="Vdc"),
            IdealLoad("lb", {"dc": "B"}, params={"p_w": 30e3}),
            IdealLoad("lc", {"dc": "C"}, params={"p_w": 50e3}),
        ],
        [Tie("AB", "A", "B"), Tie("BC", "B", "C"), Tie("CA", "C", "A")],
    )
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "s", "dc") == pytest.approx(-80e3)
    assert sum(abs(v) for v in sol.tie_flows_w.values()) == pytest.approx(80e3)


# -- loops and bidirectional flow ------------------------------------------------------------


def test_parallel_converters_between_two_buses() -> None:
    """conv1 (Vdc, eta 0.97) and conv2 (P = 30 kW, eta 0.95) feed LV 100 kW from MV."""
    net = Network(
        [dc("MV"), dc("LV")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc"),
            EtaTwoPort("conv1", {"a": "MV", "b": "LV"}, mode="Vdc", params={"eta": 0.97}),
            EtaTwoPort(
                "conv2", {"a": "MV", "b": "LV"}, params={"eta": 0.95}, reference=PortFlow(-30e3)
            ),
            IdealLoad("load", {"dc": "LV"}, params={"p_w": 100e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "conv1", "b") == pytest.approx(-70e3)
    assert p(sol, "src", "dc") == pytest.approx(-(70e3 / 0.97 + 30e3 / 0.95), rel=1e-9)


def test_circulation_loop_through_two_converters() -> None:
    """conv2 (P mode) returns 20 kW from LV to MV; conv1 (Vdc) must carry the circulation.

    conv2 draws 20e3 / 0.95 at LV; conv1 delivers 100e3 + 20e3 / 0.95 and draws that / 0.97;
    the source delivers the conv1 draw minus the 20 kW returned.
    """
    net = Network(
        [dc("MV"), dc("LV")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc"),
            EtaTwoPort("conv1", {"a": "MV", "b": "LV"}, mode="Vdc", params={"eta": 0.97}),
            EtaTwoPort(
                "conv2", {"a": "LV", "b": "MV"}, params={"eta": 0.95}, reference=PortFlow(-20e3)
            ),
            IdealLoad("load", {"dc": "LV"}, params={"p_w": 100e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    lv = 100e3 + 20e3 / 0.95
    assert p(sol, "conv2", "a") == pytest.approx(20e3 / 0.95, rel=1e-9)
    assert p(sol, "conv1", "b") == pytest.approx(-lv, rel=1e-9)
    assert p(sol, "src", "dc") == pytest.approx(-(lv / 0.97 - 20e3), rel=1e-9)


def test_reverse_flow_charges_a_storage_bus() -> None:
    """Battery-side bus regulated by a bidirectional Vdc converter that absorbs a P-mode inflow.

    ESS bus: P-mode charger pushes 40 kW (from LV) into the battery bus, the battery source
    absorbs up to 50 kW (Vdc balancing on ESS). LV source supplies 40e3 / 0.96.
    """
    net = Network(
        [dc("LV"), dc("ESS")],
        [
            IdealSource("lvsrc", {"dc": "LV"}, mode="Vdc"),
            EtaTwoPort(
                "chg", {"a": "LV", "b": "ESS"}, params={"eta": 0.96}, reference=PortFlow(-40e3)
            ),
            IdealSource("bat", {"dc": "ESS"}, mode="Vdc", params={"p_absorb_max_w": 50e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "bat", "dc") == pytest.approx(40e3)
    assert p(sol, "lvsrc", "dc") == pytest.approx(-40e3 / 0.96, rel=1e-9)


# -- droop -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("p0", "pmax2", "expected"),
    [
        ((0.0, 0.0), 1e9, (30e3, 60e3)),
        ((10e3, 0.0), 1e9, (10e3 + 80e3 / 3, 2 * 80e3 / 3)),
        ((0.0, 0.0), 40e3, (50e3, 40e3)),
    ],
)
def test_droop_sharing(p0: tuple, pmax2: float, expected: tuple) -> None:
    """D_i = p0_i + k_i * delta with k = (1e6, 2e6) W/pu; load 90 kW."""
    net = Network(
        [dc("B")],
        [
            IdealSource("s1", {"dc": "B"}, mode="droop", droop=Droop(1e6, p0[0])),
            IdealSource(
                "s2", {"dc": "B"}, mode="droop", droop=Droop(2e6, p0[1]), params={"p_max_w": pmax2}
            ),
            IdealLoad("l", {"dc": "B"}, params={"p_w": 90e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert -p(sol, "s1", "dc") == pytest.approx(expected[0], rel=1e-9)
    assert -p(sol, "s2", "dc") == pytest.approx(expected[1], rel=1e-9)


def test_droop_mixed_with_vdc_is_rejected() -> None:
    net = Network(
        [dc("B")],
        [
            IdealSource("s1", {"dc": "B"}, mode="droop", droop=Droop(1e6)),
            IdealSource("s2", {"dc": "B"}, mode="Vdc"),
        ],
    )
    with pytest.raises(TopologyError, match="mixed"):
        net.check()


def test_reactive_power_shared_in_proportion_to_active_power() -> None:
    net = Network(
        [ac("AC")],
        [
            IdealAcSource("g1", {"ac": "AC"}, mode="droop", droop=Droop(1e6)),
            IdealAcSource("g2", {"ac": "AC"}, mode="droop", droop=Droop(3e6)),
            IdealAcLoad("l", {"ac": "AC"}, params={"p_w": 400e3, "q_var": 100e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert sol.flows["g1"]["ac"].q_var == pytest.approx(-25e3)
    assert sol.flows["g2"]["ac"].q_var == pytest.approx(-75e3)


# -- saturation: shedding, unserved, curtailment ---------------------------------------------


def test_load_shedding_by_priority() -> None:
    """Source 100 kW; demand 150 kW: hotel (priority 2) shed fully, aux (priority 1) 10 kW."""
    net = Network(
        [dc("B")],
        [
            IdealSource("src", {"dc": "B"}, mode="Vdc", params={"p_max_w": 100e3}),
            IdealLoad("critical", {"dc": "B"}, params={"p_w": 90e3}),
            IdealLoad("hotel", {"dc": "B"}, params={"p_w": 40e3}, shed_priority=2),
            IdealLoad("aux", {"dc": "B"}, params={"p_w": 20e3}, shed_priority=1),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert sol.shed_w["hotel"] == pytest.approx(40e3, rel=1e-9)
    assert sol.shed_w["aux"] == pytest.approx(10e3, rel=1e-6)
    assert sol.unserved_w < 1e-2
    assert p(sol, "src", "dc") == pytest.approx(-100e3, rel=1e-9)
    assert sol.limiting["src"] and sol.limiting["aux"] and not sol.limiting["critical"]


def test_downstream_shedding_through_converter() -> None:
    """MV source 100 kW behind a Vdc converter (eta 0.95): LV receives 95 kW; shed 15 kW."""
    net = Network(
        [dc("MV"), dc("LV")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc", params={"p_max_w": 100e3}),
            EtaTwoPort("conv", {"a": "MV", "b": "LV"}, mode="Vdc", params={"eta": 0.95}),
            IdealLoad("critical", {"dc": "LV"}, params={"p_w": 60e3}),
            IdealLoad("hotel", {"dc": "LV"}, params={"p_w": 50e3}, shed_priority=1),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert sol.shed_w["hotel"] == pytest.approx(15e3, rel=1e-6)
    assert sol.unserved_w < 1e-2


def test_unserved_power_when_nothing_can_be_shed() -> None:
    net = Network(
        [dc("B")],
        [
            IdealSource("src", {"dc": "B"}, mode="Vdc", params={"p_max_w": 100e3}),
            IdealLoad("load", {"dc": "B"}, params={"p_w": 120e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert sol.islands["B"].unserved_w == pytest.approx(20e3)
    assert sol.islands["B"].saturated


def test_surplus_curtailment_by_priority() -> None:
    """PV pushes 50 kW, load 20 kW, battery absorbs 10 kW: curtail 20 kW."""
    net = Network(
        [dc("B")],
        [
            IdealSource("bat", {"dc": "B"}, mode="Vdc", params={"p_absorb_max_w": 10e3}),
            IdealSource("pv", {"dc": "B"}, params={"p_w": 50e3}, curtail_priority=1),
            IdealLoad("load", {"dc": "B"}, params={"p_w": 20e3}),
        ],
    )
    sol = solve(net)
    assert_clean(sol)
    assert sol.curtailed_unit_w["pv"] == pytest.approx(20e3, rel=1e-6)
    assert p(sol, "bat", "dc") == pytest.approx(10e3, rel=1e-9)
    assert sol.curtailed_w < 1e-2


def test_surplus_without_curtailable_source_is_recorded() -> None:
    net = Network(
        [dc("B")],
        [
            IdealSource("bat", {"dc": "B"}, mode="Vdc", params={"p_absorb_max_w": 10e3}),
            IdealSource("pv", {"dc": "B"}, params={"p_w": 50e3}),
        ],
    )
    sol = BalanceSolver(net).solve(0.0, 1.0)
    assert_clean(sol)
    assert sol.islands["B"].curtailed_w == pytest.approx(40e3)


def test_island_without_balancing_unit() -> None:
    net = Network([dc("B")], [IdealLoad("load", {"dc": "B"}, params={"p_w": 5e3})])
    with pytest.raises(TopologyError, match="no balancing unit"):
        net.check()
    sol = BalanceSolver(net).solve(0.0, 1.0)
    assert_clean(sol)
    assert sol.islands["B"].unserved_w == pytest.approx(5e3)


# -- lifecycle coupling ----------------------------------------------------------------------


def test_units_outside_run_contribute_zero_power() -> None:
    net = _two_bus_net(closed=False)
    net.units["l2"].lifecycle.command("TRIP", 0.0)
    sol = solve(net)
    assert_clean(sol)
    assert p(sol, "l2", "dc") == 0.0 and p(sol, "s2", "dc") == 0.0
    net.units["s1"].lifecycle.command("TRIP", 0.0)
    sol = BalanceSolver(net).solve(1.0, 1.0)
    assert_clean(sol)
    assert sol.islands["B1"].unserved_w == pytest.approx(100e3)


# -- validation ------------------------------------------------------------------------------


def test_passive_mesh_is_rejected() -> None:
    net = Network(
        [ac("GEN"), ac("MVAC")],
        [
            IdealAcSource("gen", {"ac": "GEN"}),
            AcEtaTwoPort("t1", {"a": "GEN", "b": "MVAC"}, params={"eta": 0.99}),
            AcEtaTwoPort("t2", {"a": "GEN", "b": "MVAC"}, params={"eta": 0.99}),
        ],
    )
    with pytest.raises(TopologyError, match="passive mesh"):
        net.check()


def test_passive_element_parallel_to_closed_tie_is_a_mesh() -> None:
    net = Network(
        [ac("A"), ac("B")],
        [IdealAcSource("gen", {"ac": "A"}), AcEtaTwoPort("t", {"a": "A", "b": "B"})],
        [Tie("T", "A", "B")],
    )
    with pytest.raises(TopologyError, match="passive mesh"):
        net.check()


def test_construction_errors() -> None:
    with pytest.raises(TopologyError, match="on DC bus"):
        Network([dc("B")], [IdealAcSource("g", {"ac": "B"})])
    with pytest.raises(TopologyError, match="unknown bus"):
        Network([dc("B")], [IdealLoad("l", {"dc": "X"})])
    with pytest.raises(TopologyError, match="different kind"):
        Network([dc("B"), ac("A")], [], [Tie("T", "A", "B")])
    with pytest.raises(TopologyError, match="duplicate unit"):
        Network([dc("B")], [IdealLoad("l", {"dc": "B"}), IdealLoad("l", {"dc": "B"})])


def test_passive_rectifier_joining_ac_and_dc_is_rejected() -> None:
    net = Network(
        [ac("A"), dc("D")],
        [
            IdealAcSource("g", {"ac": "A"}),
            AcDcEtaTwoPort("r", {"a": "A", "b": "D"}, mode="passive"),
        ],
    )
    with pytest.raises(TopologyError, match="joins AC and DC"):
        net.check()


# -- multi-step ------------------------------------------------------------------------------


def test_multi_step_warm_start_reuses_jacobian() -> None:
    net = Network(
        [dc("MV"), dc("LV")],
        [
            IdealSource("src", {"dc": "MV"}, mode="Vdc"),
            QuadTwoPort(
                "conv", {"a": "MV", "b": "LV"}, mode="Vdc", params={"a0_w": 200.0, "c_per_w": 2e-7}
            ),
            IdealLoad("load", {"dc": "LV"}),
        ],
    )
    solver = BalanceSolver(net)
    iters = []
    for k in range(50):
        p_load = 50e3 + 1e3 * k
        net.units["load"].params["p_w"] = p_load
        sol = solver.solve(float(k), 1.0)
        assert_clean(sol)
        assert p(sol, "src", "dc") == pytest.approx(-(p_load + 200.0 + 2e-7 * p_load**2))
        iters.append(sol.iterations)
    assert max(iters[1:]) <= 2

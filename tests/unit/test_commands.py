"""Commanded limits (core.contract) and the supervisor view (control.interface)."""

from __future__ import annotations

import math

import pytest
from ideal_units import EtaTwoPort, IdealLoad, IdealSource

from mcpowersimpy.control.interface import Commands, SupervisorView
from mcpowersimpy.core.contract import BusState, PortCapability, PortKind, StepContext
from mcpowersimpy.core.network import Network
from mcpowersimpy.core.per_unit import PUBase


def test_restrict_intersects_and_keeps_the_physical_range() -> None:
    cap = PortCapability(-100.0, 50.0)
    assert cap.restrict(-30.0).p_min_w == -30.0 and cap.restrict(-30.0).p_max_w == 50.0
    assert cap.restrict(p_max_w=10.0).p_max_w == 10.0
    # Window outside the physical range: the nearest physical bound.
    below = cap.restrict(-math.inf, -200.0)
    assert (below.p_min_w, below.p_max_w) == (-100.0, -100.0)
    above = cap.restrict(80.0, math.inf)
    assert (above.p_min_w, above.p_max_w) == (50.0, 50.0)


def _net() -> Network:
    buses = [BusState(n, PortKind.DC, PUBase(s_base_va=1.0e6, v_base_v=800.0)) for n in "AB"]
    units = [
        IdealSource("src", {"dc": "A"}, mode="Vdc"),
        EtaTwoPort("conv", {"a": "A", "b": "B"}, mode="Vdc", params={"eta": 0.9}),
        IdealLoad("load", {"dc": "B"}, params={"p_w": 120.0e3}),
        IdealLoad("idle", {"dc": "B"}, mode="off", params={"p_w": 5.0e3}),
    ]
    return Network(buses, units)


def test_set_limit_accumulates_and_clears() -> None:
    net = _net()
    conv = net.units["conv"]
    ctx = StepContext(0.0, 1.0, net.buses)
    conv.set_limit("b", p_min_w=-50.0e3)
    conv.set_limit("b", p_min_w=-80.0e3, p_max_w=10.0e3)  # intersection is kept
    assert conv.limits["b"] == (-50.0e3, 10.0e3)
    cap = conv.limited_capability(ctx)["b"]
    assert (cap.p_min_w, cap.p_max_w) == (-50.0e3, 10.0e3)
    with pytest.raises(ValueError):
        conv.set_limit("b", 1.0, 0.0)
    with pytest.raises(KeyError):
        conv.set_limit("x", 0.0, 1.0)
    conv.clear_limits()
    assert conv.limited_capability(ctx)["b"].p_min_w == -math.inf


def test_view_demand_roles_and_commands() -> None:
    net = _net()
    cmds = Commands()
    view = SupervisorView(net, StepContext(0.0, 1.0, net.buses), {"c": "conv"}, {"lv": "B"}, cmds)
    assert view.demand_w(view.bus("lv")) == 120.0e3  # the load in mode off does not count
    assert view.demand_w(None) == 0.0 and view.unit("missing") is None
    conv = view.unit("c")
    assert view.output_bus(conv) == "B" and view.input_bus(conv) == "A"
    view.limit_output(conv, 0.05)
    assert cmds.limits == {"conv": [("b", -50.0e3, math.inf)]}
    view.follow_output(conv, -0.02)  # draw 20 kW from B (reverse)
    assert cmds.references["conv"].p_w == 20.0e3
    with pytest.raises(ValueError):
        cmds.follow(conv, math.nan)

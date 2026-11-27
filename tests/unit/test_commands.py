"""Commanded limits (core.contract) and the supervisor view (control.interface)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from ideal_units import EtaTwoPort, IdealLoad, IdealSource
from plant_samples import ctx, make

from mcpowersimpy.control.interface import Commands, SupervisorView
from mcpowersimpy.core.contract import BusState, Mode, PortCapability, PortKind, StepContext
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
    # The ideal two-port has no mode I.
    with pytest.raises(ValueError, match="no mode I"):
        view.set_current(conv, 10.0)


# -- current reference of mode I (WP3 step a) -------------------------------------------------


def test_set_current_reference_initial_value_and_rejections(tmp_path: Path) -> None:
    hub = make("DcDcConverter", tmp_path, mode="I", i_set_a=40.0, control_port="dc_in")
    assert hub.current_setpoint == 40.0  # i_set_a is the initial value
    c = ctx()
    assert hub.reference(c).p_w == pytest.approx(40.0 * 5000.0)  # dc_in on DC2 (5 kV)
    hub.set_current_reference(-25.0)
    assert hub.mode is Mode.I and hub.reference(c).p_w == pytest.approx(-25.0 * 5000.0)
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError, match="finite"):
            hub.set_current_reference(bad)
    assert hub.current_setpoint == -25.0
    load = make("ConstantPowerLoad", tmp_path)
    with pytest.raises(ValueError, match="no mode I"):
        load.set_current_reference(1.0)


def test_fc_converter_current_reference_with_ramp(tmp_path: Path) -> None:
    conv = make("FcLvdcConv", tmp_path, mode="I", i_ramp_a_per_s=10.0)
    c = ctx()  # dt 1 s; dc_out on DC1 (800 V)
    assert conv.reference(c).p_w == 0.0  # i_set_a = 0 by default
    conv.set_current_reference(50.0)
    # Ramp: 0 + 10 A/s * 1 s = 10 A injected into LVDC.
    assert conv.reference(c).p_w == pytest.approx(-10.0 * 800.0)


def test_commands_current_reference_last_command_wins(tmp_path: Path) -> None:
    hub = make("DcDcConverter", tmp_path)
    cmds = Commands()
    assert not cmds
    cmds.follow_current(hub, 30.0)
    assert cmds and cmds.current_references == {"dcdcconverter": 30.0}
    cmds.follow(hub, 1.0e3)
    assert "dcdcconverter" not in cmds.current_references
    assert cmds.references["dcdcconverter"].p_w == 1.0e3
    cmds.follow_current(hub, 5.0)
    assert cmds.references == {} and cmds.current_references == {"dcdcconverter": 5.0}
    with pytest.raises(ValueError, match="non-finite"):
        cmds.follow_current(hub, math.inf)
    with pytest.raises(ValueError, match="no mode I"):
        cmds.follow_current(make("PowerSource", tmp_path), 1.0)

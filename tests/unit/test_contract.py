"""Unit contract: sign convention, loss closure, capability limits, modes and flags."""

from __future__ import annotations

import math

import pytest
from ideal_units import EtaTwoPort, IdealAcLoad, IdealLoad, IdealSource

from mcpowersimpy.core.contract import (
    BALANCING_MODES,
    BusState,
    Droop,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    StepContext,
    check_port_flows,
    port_channels,
    unit_loss_w,
)
from mcpowersimpy.core.lifecycle import Lifecycle, LifecycleState
from mcpowersimpy.core.per_unit import PUBase


def dc_bus(name: str, v: float = 750.0, s: float = 1.0e6) -> BusState:
    return BusState(name, PortKind.DC, PUBase(s_base_va=s, v_base_v=v))


def ac_bus(name: str, v: float = 690.0, s: float = 1.0e6, f: float = 50.0) -> BusState:
    return BusState(name, PortKind.AC, PUBase(s_base_va=s, v_base_v=v), f_base_hz=f)


def ctx_with(*buses: BusState) -> StepContext:
    return StepContext(t_s=0.0, dt_s=1.0, buses={b.name: b for b in buses})


# -- sign convention and loss closure --------------------------------------------------------


def test_load_port_power_is_positive_and_source_negative() -> None:
    ctx = ctx_with(dc_bus("B"))
    load = IdealLoad("load", {"dc": "B"}, params={"p_w": 50.0e3})
    src = IdealSource("src", {"dc": "B"}, params={"p_w": 50.0e3})
    assert load.reference(ctx).p_w == pytest.approx(50.0e3)
    assert src.reference(ctx).p_w == pytest.approx(-50.0e3)
    # Bus balance: sum of attached port powers = 0.
    flows = [load.reference(ctx).p_w, src.reference(ctx).p_w]
    assert math.fsum(flows) == pytest.approx(0.0, abs=1e-9)


def test_two_port_hand_calculation_forward() -> None:
    """eta = 0.95, 100 kW delivered at port b: P_a = 100e3 / 0.95, loss = P_a + P_b."""
    ctx = ctx_with(dc_bus("A"), dc_bus("B"))
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, params={"eta": 0.95})
    flows = conv.transfer(ctx, "b", PortFlow(-100.0e3))
    assert flows["b"].p_w == pytest.approx(-100.0e3)
    assert flows["a"].p_w == pytest.approx(105_263.157_894_7, rel=1e-12)
    assert unit_loss_w(flows) == pytest.approx(5_263.157_894_7, rel=1e-9)
    assert check_port_flows(conv, flows) == []


def test_two_port_hand_calculation_reverse() -> None:
    """eta = 0.95, 100 kW drawn at port b: P_a = -0.95 * 100e3, loss = 5 kW."""
    ctx = ctx_with(dc_bus("A"), dc_bus("B"))
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, params={"eta": 0.95})
    flows = conv.transfer(ctx, "b", PortFlow(100.0e3))
    assert flows["a"].p_w == pytest.approx(-95.0e3)
    assert unit_loss_w(flows) == pytest.approx(5.0e3)


@pytest.mark.parametrize("p", [-2.0e6, -1.0e3, -1.0, 0.0, 1.0, 1.0e3, 2.0e6])
@pytest.mark.parametrize("port", ["a", "b"])
def test_two_port_loss_non_negative_over_sweep(port: str, p: float) -> None:
    ctx = ctx_with(dc_bus("A"), dc_bus("B"))
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, params={"eta": 0.9})
    flows = conv.transfer(ctx, port, PortFlow(p))
    assert unit_loss_w(flows) >= 0.0
    assert check_port_flows(conv, flows) == []


# -- check_port_flows ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("flows", "fragment"),
    [
        ({"a": PortFlow(math.nan), "b": PortFlow(0.0)}, "non-finite"),
        ({"a": PortFlow(math.inf), "b": PortFlow(0.0)}, "non-finite"),
        ({"a": PortFlow(-10.0), "b": PortFlow(5.0)}, "negative loss"),
        ({"a": PortFlow(10.0, 1.0), "b": PortFlow(-9.0)}, "reactive power"),
        ({"a": PortFlow(10.0)}, "missing ports"),
        ({"a": PortFlow(10.0), "b": PortFlow(-9.0), "x": PortFlow(0.0)}, "unknown ports"),
    ],
)
def test_check_port_flows_reports_violations(flows: dict, fragment: str) -> None:
    conv = EtaTwoPort("c", {"a": "A", "b": "B"})
    problems = check_port_flows(conv, flows)
    assert any(fragment in p for p in problems), problems


def test_check_port_flows_tolerates_round_off() -> None:
    conv = EtaTwoPort("c", {"a": "A", "b": "B"})
    assert check_port_flows(conv, {"a": PortFlow(1.0), "b": PortFlow(-1.0 - 1e-9)}) == []


# -- capability and AC limits ---------------------------------------------------------------


def test_ac_current_and_apparent_power_hand_calculation() -> None:
    """P = 300 kW, Q = 400 kvar at 690 V: S = 500 kVA, I = 500e3 / (sqrt(3) * 690) = 418.37 A."""
    bus = ac_bus("AC1")
    flow = PortFlow(300.0e3, 400.0e3)
    assert flow.s_va == pytest.approx(500.0e3)
    assert bus.current_a(flow) == pytest.approx(418.369_5, rel=1e-6)
    bus.v_pu = 0.95
    assert bus.current_a(flow) == pytest.approx(418.369_5 / 0.95, rel=1e-6)


def test_dc_current_uses_held_bus_voltage() -> None:
    bus = dc_bus("D", v=750.0)
    bus.v_pu = 1.02
    assert bus.current_a(PortFlow(-153.0e3)) == pytest.approx(153.0e3 / 765.0)


def test_ac_capability_flags_s_and_i_limits() -> None:
    bus = ac_bus("AC1")
    load = IdealAcLoad(
        "l", {"ac": "AC1"}, params={"p_w": 300e3, "q_var": 400e3, "s_max_va": 450e3,
                                    "i_max_a": 400.0},
    )
    cap = load.capability(ctx_with(bus))["ac"]
    problems = cap.violations(PortFlow(300e3, 400e3), bus)
    assert any(p.startswith("S=") for p in problems)
    assert any(p.startswith("I=") for p in problems)
    assert cap.violations(PortFlow(300e3, 400e3), bus) == problems
    ok = PortCapability(0.0, 400e3, -400e3, 400e3, s_max_va=500e3, i_max_a=420.0)
    assert ok.violations(PortFlow(300e3, 400e3), bus) == []


def test_capability_p_and_q_range() -> None:
    bus = ac_bus("AC1")
    cap = PortCapability(-1e3, 1e3, -5e2, 5e2)
    assert cap.clip_p(2e3) == 1e3 and cap.clip_p(-2e3) == -1e3 and cap.clip_p(10.0) == 10.0
    assert cap.violations(PortFlow(2e3), bus)[0].startswith("P=")
    assert cap.violations(PortFlow(0.0, 6e2), bus)[0].startswith("Q=")


@pytest.mark.parametrize(
    "kwargs",
    [
        {"p_min_w": 1.0, "p_max_w": 0.0},
        {"p_min_w": 0.0, "p_max_w": 1.0, "q_min_var": 1.0, "q_max_var": 0.0},
        {"p_min_w": math.nan, "p_max_w": 1.0},
        {"p_min_w": 0.0, "p_max_w": 1.0, "s_max_va": -1.0},
    ],
)
def test_capability_rejects_invalid_ranges(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        PortCapability(**kwargs)


def test_bus_state_frequency_rules() -> None:
    with pytest.raises(ValueError):
        BusState("AC", PortKind.AC, PUBase(1e6, 690.0))
    with pytest.raises(ValueError):
        BusState("DC", PortKind.DC, PUBase(1e6, 750.0), f_base_hz=50.0)
    bus = ac_bus("AC", f=60.0)
    bus.f_pu = 0.99
    assert bus.f_hz == pytest.approx(59.4)
    assert dc_bus("D").f_hz is None


# -- construction, modes, lifecycle coupling, flags ------------------------------------------


def test_port_mapping_must_match_declared_ports() -> None:
    with pytest.raises(ValueError, match="do not match"):
        EtaTwoPort("c", {"a": "A"})


def test_unsupported_mode_is_rejected() -> None:
    with pytest.raises(ValueError, match="does not support"):
        IdealLoad("l", {"dc": "B"}, mode="Vdc")
    load = IdealLoad("l", {"dc": "B"})
    with pytest.raises(ValueError):
        load.set_mode("nonsense")


def test_balancing_requires_balancing_mode_and_run() -> None:
    src = IdealSource("s", {"dc": "B"}, mode=Mode.VDC)
    assert Mode.VDC in BALANCING_MODES
    assert src.is_balancing
    assert src.flags().gfm_role and not src.flags().gfl_role
    src.lifecycle.command("TRIP", t_s=1.0, code="OVERCURRENT")
    assert not src.is_balancing
    flags = src.flags()
    assert flags.fault and not flags.run and not flags.ready and not flags.gfm_role


def test_follower_flags_and_unit_not_running() -> None:
    src = IdealSource("s", {"dc": "B"}, lifecycle=Lifecycle(initial=LifecycleState.OFF))
    assert not src.is_running and not src.flags().ready
    assert not src.flags().gfl_role
    src.lifecycle.command("START", 0.0)
    src.lifecycle.command("RUN", 0.0)
    assert src.flags().gfl_role and src.flags().ready and src.flags().run


def test_voltage_setpoint_defaults_and_params() -> None:
    src = IdealSource("s", {"dc": "B"}, mode="Vdc", params={"v_ref_pu": 1.02})
    sp = src.voltage_setpoint()
    assert sp.v_ref_pu == pytest.approx(1.02) and sp.f_ref_pu is None
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, mode="Vdc")
    assert conv.regulated_port() == "b" and conv.voltage_setpoint().v_ref_pu == 1.0
    with pytest.raises(ValueError):
        IdealSource("s", {"dc": "B"}, params={"v_ref_pu": 0.0}).voltage_setpoint()


def test_reference_api() -> None:
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, params={"p_ref_w": -2.0e3})
    ctx = ctx_with(dc_bus("A"), dc_bus("B"))
    assert conv.ref_port() == "b" and conv.reference(ctx).p_w == -2.0e3
    conv.set_reference(-5.0e3)
    assert conv.reference(ctx) == PortFlow(-5.0e3)
    with pytest.raises(ValueError, match="finite"):
        conv.set_reference(math.nan)
    with pytest.raises(ValueError, match="DC port"):
        conv.set_reference(1.0, 1.0)


def test_priority_and_droop_fields_are_validated() -> None:
    u = IdealLoad("l", {"dc": "B"}, shed_priority=2)
    assert (u.shed_priority, u.curtail_priority, u.balance_priority, u.droop) == (2, 0, None, None)
    for kwargs in ({"shed_priority": -1}, {"curtail_priority": 1.5}, {"balance_priority": True}):
        with pytest.raises(ValueError):
            IdealLoad("l", {"dc": "B"}, **kwargs)
    assert Droop(k_w=1.0e6).p0_w == 0.0
    for k in (0.0, -1.0, math.inf):
        with pytest.raises(ValueError):
            Droop(k_w=k)


def test_ac_voltage_setpoint_has_frequency() -> None:
    load = IdealAcLoad("l", {"ac": "AC"}, params={"f_ref_pu": 1.01})
    assert load.voltage_setpoint().f_ref_pu == pytest.approx(1.01)


def test_channels_match_commit_metrics() -> None:
    ctx = ctx_with(dc_bus("A", s=2.0e6), dc_bus("B"), ac_bus("AC"))
    conv = EtaTwoPort("c", {"a": "A", "b": "B"}, params={"eta": 0.95})
    flows = conv.transfer(ctx, "b", PortFlow(-100.0e3))
    metrics = conv.commit(ctx, flows, 1.0)
    assert list(metrics) == conv.channels()
    assert metrics["a.p_pu"] == pytest.approx(flows["a"].p_w / 2.0e6)
    assert metrics["P_loss_W"] == pytest.approx(unit_loss_w(flows))
    assert all(math.isfinite(v) for v in metrics.values())
    ac = IdealAcLoad("l", {"ac": "AC"})
    assert port_channels(ac) == [
        "ac.P_W", "ac.p_pu", "ac.Q_var", "ac.q_pu", "P_int_W", "P_loss_W",
    ]
    assert metrics["P_int_W"] == 0.0


def test_internal_power_closes_source_loss_and_is_logged() -> None:
    """Lossless source delivering 40 kW: P_dc = -40 kW, P_int = +40 kW, P_loss = 0.
    Absorbing 10 kW (charging): P_dc = +10 kW, P_int = -10 kW."""
    ctx = ctx_with(dc_bus("B"))
    src = IdealSource("s", {"dc": "B"}, mode="Vdc", params={"p_absorb_max_w": 10e3})
    for p_dc in (-40e3, 10e3):
        flows = {"dc": PortFlow(p_dc)}
        assert src.internal_power_w(flows) == pytest.approx(-p_dc)
        assert src.loss_w(flows) == pytest.approx(0.0)
        assert check_port_flows(src, flows) == []
        m = src.commit(ctx, flows, 1.0)
        assert m["P_int_W"] == pytest.approx(-p_dc) and m["P_loss_W"] == pytest.approx(0.0)
    assert unit_loss_w({"dc": PortFlow(-40e3)}) == -40e3  # port sum alone does not close

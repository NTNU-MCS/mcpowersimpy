"""Current-reference command of mode I: timeline event and supervisor command (WP3 step a).

Network (DC, S_base 1 MVA):

    src (HV 1000 V, Vdc) -- conv (HV -> LV, eta 0.95, mode I or P) --+
                                    lvsrc (LV 800 V, Vdc) -----------+-- LV -- load 300 kW

Hand calculation: ``DcDcConverter`` with ``control_port: dc_in`` follows the current at dc_in,
positive from HV into the unit, so P_dc_in = I * 1000 V and P_dc_out = -0.95 * P_dc_in. The LV
source supplies the rest of the 300 kW load. ``FcLvdcConv`` follows i_lvdc, positive into LV,
so P_dc_out = -I * 800 V.
"""

from __future__ import annotations

from typing import Any

import pytest

from mcpowersimpy.config.schema import CurrentReferenceEvent, validate_scenario
from mcpowersimpy.control import supervisor_factory
from mcpowersimpy.control.eems.api import EemsStrategy
from mcpowersimpy.core.contract import Mode
from mcpowersimpy.core.engine import Engine

ETA = {"type": "constant", "eta": 0.95}


def doc(conv: dict[str, Any], steps: int = 4) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "meta": {"name": "current_reference"},
        "runtime": {"dt_s": 1.0, "steps": steps},
        "buses": [
            {"name": "HV", "kind": "DC", "v_base_v": 1000.0, "s_base_va": 1.0e6},
            {"name": "LV", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6},
        ],
        "units": [
            {"name": "src", "type": "PowerSource", "bus": "HV", "mode": "Vdc"},
            {"name": "conv", "ports": {"dc_in": "HV", "dc_out": "LV"}, **conv},
            {"name": "lvsrc", "type": "PowerSource", "bus": "LV", "mode": "Vdc"},
            {"name": "load", "type": "ConstantPowerLoad", "bus": "LV", "params": {"p_w": 300.0e3}},
        ],
    }


DCDC = {
    "type": "DcDcConverter",
    "mode": "I",
    "params": {"efficiency": ETA, "control_port": "dc_in", "i_set_a": 100.0},
}


def run(d: dict[str, Any]) -> tuple[Engine, list[dict[str, Any]]]:
    eng = Engine(validate_scenario(d))
    return eng, eng.run().timeseries


def assert_balanced(r: dict[str, Any]) -> None:
    assert max(abs(r[f"bus.{b}.p_residual_pu"]) for b in ("HV", "LV")) < 1e-9
    assert r["system.unserved_power_w"] == 0.0


def test_timeline_current_reference_steps_the_converter_current() -> None:
    d = doc(DCDC)
    d["timeline"] = [{"at_s": 2.0, "action": "current_reference", "unit": "conv", "i_a": 200.0}]
    sc = validate_scenario(d)
    assert isinstance(sc.timeline[0], CurrentReferenceEvent)
    eng, rows = run(d)
    p_in = [r["unit.conv.dc_in.P_W"] for r in rows]
    assert p_in == pytest.approx([100.0e3, 100.0e3, 200.0e3, 200.0e3])
    assert rows[3]["unit.conv.dc_out.P_W"] == pytest.approx(-190.0e3)
    assert rows[3]["unit.lvsrc.terminal.P_W"] == pytest.approx(-110.0e3)
    for r in rows:
        assert_balanced(r)
    assert eng.event_log == [
        {
            "t_s": 2.0,
            "action": "current_reference",
            "source": "timeline",
            "unit": "conv",
            "i_a": 200.0,
            "accepted": True,
        }
    ]


def test_current_reference_event_keeps_the_mode() -> None:
    conv = dict(DCDC, mode="P", reference={"p_w": 50.0e3})
    d = doc(conv)
    d["timeline"] = [
        {"at_s": 1.0, "action": "current_reference", "unit": "conv", "i_a": 200.0},
        {"at_s": 2.0, "action": "mode", "unit": "conv", "mode": "I"},
    ]
    _, rows = run(d)
    p_in = [r["unit.conv.dc_in.P_W"] for r in rows]
    # P mode until 2 s (the current reference waits), then I with the stored 200 A.
    assert p_in == pytest.approx([50.0e3, 50.0e3, 200.0e3, 200.0e3])


def test_fc_converter_follows_the_lvdc_current_reference() -> None:
    conv = {"type": "FcLvdcConv", "mode": "I", "params": {"efficiency": ETA}}
    d = doc(conv)
    d["timeline"] = [{"at_s": 1.0, "action": "current_reference", "unit": "conv", "i_a": 125.0}]
    _, rows = run(d)
    p_out = [r["unit.conv.dc_out.P_W"] for r in rows]
    assert p_out == pytest.approx([0.0, -100.0e3, -100.0e3, -100.0e3], abs=1e-6)
    assert rows[1]["unit.conv.I_out_A"] == pytest.approx(125.0)
    assert rows[1]["unit.conv.dc_in.P_W"] == pytest.approx(100.0e3 / 0.95)
    for r in rows:
        assert_balanced(r)


def _current_at(t_cmd: float, i_a: float) -> type[EemsStrategy]:
    """EEMS strategy issuing the current reference i_a to role ``hub`` at t_cmd."""

    class _Strategy(EemsStrategy):
        config_model = None

        def step(self, t_s: float) -> dict[str, float]:
            if round(t_s) == t_cmd:
                self.io.refs.i("hub", i_a)
            return {}

    return _Strategy


def test_supervisor_current_command_holds_and_is_restored(monkeypatch) -> None:
    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "TestSupervisor", _current_at(0, 150.0))
    d = doc(dict(DCDC, mode="P", reference={"p_w": 50.0e3}))
    d["supervisor"] = {"type": "TestSupervisor", "units": {"hub": "conv"}, "every_n_steps": 2}
    eng, rows = run(d)
    p_in = [r["unit.conv.dc_in.P_W"] for r in rows]
    # Command at k = 0 holds through k = 1; at k = 2 the configured P mode (50 kW) returns.
    assert p_in == pytest.approx([150.0e3, 150.0e3, 50.0e3, 50.0e3])
    conv = eng.net.units["conv"]
    assert conv.mode is Mode.P and conv.current_setpoint == 100.0  # i_set_a restored
    for r in rows:
        assert_balanced(r)


def test_supervisor_command_expiry_restores_the_timeline_state(monkeypatch) -> None:
    """Restore order: timeline 200 A (and mode I) at 1 s, supervisor 50 A for one run from 2 s;
    on expiry the timeline values return, not i_set_a or the configured P mode."""
    monkeypatch.setitem(supervisor_factory.SUPERVISORS, "TestSupervisor", _current_at(2, 50.0))
    d = doc(dict(DCDC, mode="P", reference={"p_w": 30.0e3}), steps=6)
    d["timeline"] = [
        {"at_s": 1.0, "action": "current_reference", "unit": "conv", "i_a": 200.0},
        {"at_s": 1.0, "action": "mode", "unit": "conv", "mode": "I"},
    ]
    d["supervisor"] = {"type": "TestSupervisor", "units": {"hub": "conv"}, "every_n_steps": 2}
    eng, rows = run(d)
    p_in = [r["unit.conv.dc_in.P_W"] for r in rows]
    # k0 configured P 30 kW; k1 timeline I 200 A; k2-k3 command 50 A (supervisor runs at k = 0,
    # 2, 4); k4 expiry: back to the timeline state, I at 200 A (not i_set_a = 100 A, not P).
    assert p_in == pytest.approx([30.0e3, 200.0e3, 50.0e3, 50.0e3, 200.0e3, 200.0e3])
    conv = eng.net.units["conv"]
    assert conv.mode is Mode.I and conv.current_setpoint == 200.0
    assert conv.reference_setpoint.p_w == 30.0e3  # power reference untouched
    for r in rows:
        assert_balanced(r)


def test_current_reference_rejected_for_types_without_mode_i() -> None:
    d = doc(DCDC)
    d["timeline"] = [{"at_s": 1.0, "action": "current_reference", "unit": "load", "i_a": 1.0}]
    with pytest.raises(ValueError, match="has no mode I for a current reference"):
        validate_scenario(d)

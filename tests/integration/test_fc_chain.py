"""Fuel-cell chains (WP3 step c): option A (FuelCell in Vdc + FcLvdcConv) against option B
(FuelCellSystem), minimum load in option A, stack-current limit at the published stack voltage,
no power into the stack.

Synthetic stack (``plant_samples.write_fuel_cell_tables``, no ramp): V = 300 - 0.3 i,
BoP = 2 kW + 20 W/A, P_net(i) = 280 i - 0.3 i^2 - 2000 W. Values are test values.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from plant_samples import samples, write_fuel_cell_tables

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine

QUAD = {"type": "quadratic_loss", "a0_w": 200.0, "a1": 0.02}
FARADAY = {"basis": "faraday", "n_cells": 400, "fuel_utilisation": 0.95}
REFS = [-10.0e3, -30.0e3, -45.0e3]  # LVDC references (W, port power of the delivering unit)


def stack(folder: Path, **over: Any) -> dict[str, Any]:
    params = write_fuel_cell_tables(folder)
    del params["di_max_a_per_s"], params["sfc_curve"]
    params["fuel"] = FARADAY
    params.update(over)
    return params


def buses() -> list[dict[str, Any]]:
    return [
        {"name": "STACK", "kind": "DC", "v_base_v": 300.0, "s_base_va": 1.0e5},
        {"name": "LVDC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e5},
    ]


def lvdc_units(load_w: float = 60.0e3) -> list[dict[str, Any]]:
    return [
        {"name": "grid", "type": "PowerSource", "bus": "LVDC", "mode": "Vdc"},
        {"name": "load", "type": "ConstantPowerLoad", "bus": "LVDC", "params": {"p_w": load_w}},
    ]


def option_a(fc_params: dict[str, Any], conv: dict[str, Any], refs: list[float]) -> dict:
    return {
        "schema_version": 1,
        "meta": {"name": "option_a"},
        "runtime": {"dt_s": 1.0, "steps": len(refs)},
        "buses": buses(),
        "units": [
            {
                "name": "stack",
                "type": "FuelCell",
                "bus": "STACK",
                "mode": "Vdc",
                "params": fc_params,
            },
            {
                "name": "conv",
                "type": "FcLvdcConv",
                "ports": {"dc_in": "STACK", "dc_out": "LVDC"},
                "mode": "P",
                "reference": {"p_w": refs[0]},
                "params": {"p_min_pu": 0.0, **conv},  # the stack cannot absorb (C6)
            },
            *lvdc_units(),
        ],
        "timeline": [
            {"at_s": float(k), "action": "reference", "unit": "conv", "p_w": p}
            for k, p in enumerate(refs)
            if k > 0
        ],
    }


def option_b(fcs_params: dict[str, Any], refs: list[float]) -> dict:
    return {
        "schema_version": 1,
        "meta": {"name": "option_b"},
        "runtime": {"dt_s": 1.0, "steps": len(refs)},
        "buses": buses(),
        "units": [
            {
                "name": "fcs",
                "type": "FuelCellSystem",
                "bus": "LVDC",
                "mode": "P",
                "reference": {"p_w": refs[0]},
                "params": fcs_params,
            },
            *lvdc_units(),
        ],
        "timeline": [
            {"at_s": float(k), "action": "reference", "unit": "fcs", "p_w": p}
            for k, p in enumerate(refs)
            if k > 0
        ],
    }


def run(doc: dict) -> list[dict[str, float]]:
    rows = Engine(validate_scenario(doc)).run().timeseries
    for r in rows:
        assert r["system.max_abs_bus_residual_pu"] < 1e-9
        assert r["system.unserved_power_w"] < 1e-6 and r["system.curtailed_power_w"] < 1e-6
    return rows


# -- option A against option B -------------------------------------------------------------------


def test_option_a_and_b_with_the_same_converter_model(tmp_path: Path) -> None:
    rows_a = run(option_a(stack(tmp_path), {"efficiency": QUAD}, REFS))
    fcs = stack(tmp_path, p_rated_w=50.0e3)
    fcs["system_efficiency"] = {"type": "converter", "efficiency": QUAD}
    rows_b = run(option_b(fcs, REFS))
    for a, b, ref in zip(rows_a, rows_b, REFS, strict=True):
        assert (
            a["unit.conv.dc_out.P_W"] == pytest.approx(ref) == pytest.approx(b["unit.fcs.dc.P_W"])
        )
        assert b["unit.fcs.I_fc_A"] == pytest.approx(a["unit.stack.I_fc_A"], rel=1e-9)
        assert b["unit.fcs.P_stack_W"] == pytest.approx(-a["unit.stack.dc.P_W"], rel=1e-9)
        # Loss of B = BoP + converter loss of A.
        loss_a = a["unit.stack.P_loss_W"] + a["unit.conv.P_loss_W"]
        assert b["unit.fcs.P_loss_W"] == pytest.approx(loss_a, rel=1e-9)
    assert rows_b[-1]["unit.fcs.m_h2_kg"] == pytest.approx(
        rows_a[-1]["unit.stack.m_h2_kg"], rel=1e-9
    )


def test_option_a_and_b_same_h2_and_decay_on_the_sfc_basis(tmp_path: Path) -> None:
    """Converter type: the SFC table and the degradation regimes refer to the stack net power
    (``fuel.power_ref`` default ``stack``) on the stack rating, so option B reproduces option A
    (hydrogen flow, voltage decay and k_eol)."""
    sfc = {
        "basis": "sfc",
        "file": str(tmp_path / "sfc.csv"),
        "eol_col": "SFC EoL [g/kWh]",
    }
    decay = {
        "type": "voltage_decay",
        "n_cells": 400,
        "rate_low_uv_per_h": 10.17,
        "rate_high_uv_per_h": 11.74,
        "rate_transient_uv_per_pu": 0.21168,
        "rate_start_stop_uv_per_cycle": 23.91,
        "p_low_pu": 0.25,
        "p_high_pu": 0.75,
    }
    # Option B rated 50 kW at LVDC: stack rating 50 kW + 200 W + 0.02 x 50 kW = 51.2 kW, the
    # rating of the option-A stack. Stack powers 10.4, 46.1, 30.8 kW cross both thresholds
    # (12.8 and 38.4 kW).
    refs = [-10.0e3, -45.0e3, -30.0e3, -45.0e3]

    def params(p_rated_w: float) -> dict[str, Any]:
        out = stack(tmp_path, fuel=sfc, degradation=decay, p_rated_w=p_rated_w)
        del out["lifetime_curve"]
        return out

    rows_a = run(option_a(params(51.2e3), {"efficiency": QUAD}, refs))
    fcs = params(50.0e3)
    fcs["system_efficiency"] = {"type": "converter", "efficiency": QUAD}
    rows_b = run(option_b(fcs, refs))
    for a, b in zip(rows_a, rows_b, strict=True):
        assert b["unit.fcs.mdot_h2_kg_s"] == pytest.approx(a["unit.stack.mdot_h2_kg_s"], rel=1e-9)
        assert b["unit.fcs.dv_v"] == pytest.approx(a["unit.stack.dv_v"], rel=1e-9)
        assert b["unit.fcs.k_eol"] == pytest.approx(a["unit.stack.k_eol"], rel=1e-12)
    assert rows_b[-1]["unit.fcs.m_h2_kg"] == pytest.approx(
        rows_a[-1]["unit.stack.m_h2_kg"], rel=1e-9
    )
    assert rows_a[-1]["unit.stack.dv_v"] > 0.0


def test_option_b_combined_map_sampled_from_option_a(tmp_path: Path) -> None:
    """Lumped BoP: eta_sys(p_out) = p_out / (p_out + loss(p_out)) sampled at 21 points; option B
    then needs the same stack current as option A within the interpolation error."""
    fc_params = stack(tmp_path)
    del fc_params["electrical_performance"]
    fc_params["polarization"] = {"type": "table", "file": str(tmp_path / "elec.csv")}
    rows_a = run(option_a(fc_params, {"efficiency": QUAD}, REFS))
    p_rated = 50.0e3
    x = np.linspace(0.0, 1.0, 21)
    p = x * p_rated
    eta = np.where(p > 0.0, p / (p + 200.0 + 0.02 * p), 0.0)
    eta[0] = eta[1]  # p_out = 0: the map value is not used (gross 0)
    lines = ["x,eta_bol"] + [f"{a:.6f},{b:.10f}" for a, b in zip(x, eta, strict=True)]
    (tmp_path / "map.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    fcs = dict(fc_params, p_rated_w=p_rated)
    fcs["system_efficiency"] = {"type": "combined_map", "file": str(tmp_path / "map.csv")}
    rows_b = run(option_b(fcs, REFS))
    for a, b in zip(rows_a, rows_b, strict=True):
        assert b["unit.fcs.dc.P_W"] == pytest.approx(a["unit.conv.dc_out.P_W"])
        assert b["unit.fcs.I_fc_A"] == pytest.approx(a["unit.stack.I_fc_A"], rel=1e-3)
    assert rows_b[-1]["unit.fcs.m_h2_kg"] == pytest.approx(
        rows_a[-1]["unit.stack.m_h2_kg"], rel=1e-3
    )


# -- minimum load, stack-current limit, reverse flow (option A) ----------------------------------


def battery_unit(folder: Path) -> dict[str, Any]:
    """BatteryPack sample on generic data (``samples`` also writes the synthetic FC tables)."""
    _, params = samples(folder)["BatteryPack"]
    return {
        "name": "bess",
        "type": "BatteryPack",
        "bus": "LVDC",
        "mode": "Vdc",
        "params": copy.deepcopy(params),
    }


def test_minimum_load_is_held_and_the_bess_absorbs_the_surplus(tmp_path: Path) -> None:
    fc_params = stack(tmp_path, p_min_pu=0.2)  # 0.2 * 55 kW = 11 kW
    conv = {"efficiency": {"type": "constant", "eta": 0.96}, "p_in_min_w": 11.0e3}
    doc = option_a(fc_params, conv, [-5.0e3, -5.0e3])
    doc["units"][2:] = [
        battery_unit(tmp_path / "samples"),
        {"name": "load", "type": "ConstantPowerLoad", "bus": "LVDC", "params": {"p_w": 3.0e3}},
    ]
    for r in run(doc):
        assert r["unit.conv.dc_in.P_W"] == pytest.approx(11.0e3, rel=1e-9)  # minimum, not 5.2 kW
        assert r["unit.conv.dc_out.P_W"] == pytest.approx(-10560.0, rel=1e-9)
        assert r["unit.bess.dc.P_W"] == pytest.approx(10560.0 - 3.0e3, rel=1e-9)  # charging
        assert r["unit.conv.flag_p_min_limit"] == 1.0
        assert r["unit.stack.dc.P_W"] == pytest.approx(-11.0e3, rel=1e-9)


def test_minimum_draw_takes_precedence_over_the_converter_ramp(tmp_path: Path) -> None:
    """First step from zero: the 0.05 pu/s ramp alone would allow 5 kW at LVDC, below the stack
    minimum of 11 kW; the converter holds the minimum (no curtailment on the stack bus), then
    ramps from there."""
    fc_params = stack(tmp_path, p_min_pu=0.2, ramp_p_pu_per_s=1.0)  # 0.2 * 55 kW = 11 kW
    conv = {"efficiency": {"type": "constant", "eta": 0.96}, "p_in_min_w": 11.0e3}
    conv["ramp_p_pu_per_s"] = 0.05  # 5 kW/s at LVDC (S_base 100 kVA)
    rows = run(option_a(fc_params, conv, [-30.0e3, -30.0e3, -30.0e3]))
    assert [r["unit.conv.dc_out.P_W"] for r in rows] == pytest.approx(
        [-10560.0, -15560.0, -20560.0]
    )
    assert rows[0]["unit.conv.dc_in.P_W"] == pytest.approx(11.0e3, rel=1e-9)
    assert rows[0]["unit.conv.flag_p_min_limit"] == 1.0


def test_build_warns_when_the_converter_minimum_is_below_the_fc_minimum(tmp_path: Path) -> None:
    doc = option_a(stack(tmp_path, p_min_pu=0.2), {"efficiency": QUAD}, [-20.0e3])
    with pytest.warns(UserWarning, match="below the minimum load 11000 W of 'stack'"):
        Engine(validate_scenario(doc))


def test_stack_current_limit_uses_the_published_stack_voltage(tmp_path: Path) -> None:
    conv = {"efficiency": {"type": "constant", "eta": 0.96}, "i_fc_max_a": 100.0}
    rows = run(option_a(stack(tmp_path), conv, [-38.4e3, -38.4e3]))
    # Step 0: stack bus at v_fc(0) = 300 V -> P_in <= 30 kW; i = (280 - 200) / 0.6 = 133.33 A,
    # v_fc = 260 V. Step 1: P_in <= 260 V * 100 A = 26 kW (the nominal 300 V would allow 30 kW).
    assert [r["unit.conv.dc_in.P_W"] for r in rows] == pytest.approx([30.0e3, 26.0e3])
    assert rows[0]["unit.stack.I_fc_A"] == pytest.approx(400.0 / 3.0, rel=1e-9)
    assert rows[1]["bus.STACK.v_pu"] == pytest.approx(260.0 / 300.0, rel=1e-9)
    assert rows[1]["unit.conv.flag_i_limit"] == 1.0


def test_no_power_flows_into_the_stack(tmp_path: Path) -> None:
    # Reverse request: draw 10 kW from LVDC towards the stack. With p_min_pu = 0 it is clipped to
    # zero; the converter only draws its standby loss a0 = 200 W from the stack.
    rows = run(option_a(stack(tmp_path), {"efficiency": QUAD}, [10.0e3, 10.0e3]))
    for r in rows:
        assert r["unit.conv.dc_out.P_W"] == pytest.approx(0.0, abs=1e-9)
        assert r["unit.conv.dc_in.P_W"] == pytest.approx(200.0, rel=1e-9)  # into the converter
        assert r["unit.stack.dc.P_W"] == pytest.approx(-200.0, rel=1e-9)  # the stack delivers
        assert r["unit.conv.flag_limiting"] == 1.0
    # Bidirectional window (p_min_pu = -1): the transfer clip of the network balance reduces the
    # reverse request until nothing flows into the stack (WP4). The converter then draws only
    # its own loss from LVDC: P_out = a0 / (1 - a1) = 200 / 0.98 W, P_in = 0; the remainder of
    # the 10 kW request is booked as clipped (not curtailed or unserved).
    doc = option_a(stack(tmp_path), {"efficiency": QUAD}, [10.0e3, 10.0e3])
    doc["units"][1]["params"]["p_min_pu"] = -1.0
    p_out = 200.0 / 0.98
    tol_w = 1.0e-4  # clip tolerance: 0.1 * slack_tol_pu (1e-8) * S_base (1e5 VA)
    for r in run(doc):
        assert r["unit.conv.dc_out.P_W"] == pytest.approx(p_out, abs=tol_w)
        assert abs(r["unit.conv.dc_in.P_W"]) < tol_w
        assert r["unit.stack.dc.P_W"] <= tol_w  # nothing into the stack
        assert r["unit.conv.P_clipped_W"] == pytest.approx(10.0e3 - p_out, abs=tol_w)
        assert r["unit.conv.flag_limiting"] == 1.0


# -- WP4: interlock on trip, start-up from OFF ----------------------------------------------------

TRIP_SCENARIO = (
    Path(__file__).resolve().parents[2]
    / "tests/fixtures/scenarios/subsystems/fc_bess_lvdc_trip.yaml"
)


def trip_doc() -> dict[str, Any]:
    import yaml

    return yaml.safe_load(TRIP_SCENARIO.read_text(encoding="utf-8"))


def run_rows(doc: dict[str, Any], base_dir: Path) -> tuple[Any, list[dict[str, float]]]:
    out = Engine(validate_scenario(doc, base_dir=base_dir)).run()
    return out, list(out.timeseries)


def test_fc_trip_stops_the_converter_with_one_event() -> None:
    """WP3 used two events at 120 s (stack TRIP, converter STOP). With the bus-loss interlock the
    stack TRIP alone stops the converter in the same step; every channel equals the two-event
    run exactly."""
    base = TRIP_SCENARIO.parent
    two = trip_doc()
    one = trip_doc()
    one["timeline"] = [ev for ev in one["timeline"] if ev.get("unit") != "fc_conv"]
    out2, rows2 = run_rows(two, base)
    out1, rows1 = run_rows(one, base)
    for r1, r2 in zip(rows1, rows2, strict=True):
        for key, v in r2.items():
            assert r1[key] == pytest.approx(v, rel=1e-12, abs=1e-12), key
    stop = [e for e in out1.summary["events"] if e.get("source") == "interlock:bus_loss"]
    assert [(e["t_s"], e["unit"], e["command"], e["accepted"]) for e in stop] == [
        (120.0, "fc_conv", "STOP", True)
    ]
    assert out1.summary["kpis"]["pms"]["bus_loss_commands"] == 1


def test_fc_chain_starts_from_off_with_the_minimum_ramping_in() -> None:
    """Stack START at 0 s (synthetic warm-up 10 s), RUN at 10 s (Vdc, no load); converter START at
    10 s (2 s), RUN at 12 s with reference 0. The converter minimum draw (10 kW at the stack) ramps
    in at the converter ramp of 0.08 pu/s x 100 kVA = 8 kW/s at LVDC:
      12 s: 8 kW at LVDC, stack side 8000 + a0 + a1 8000 + a2 8000^2 = 8115.93 W (not yet armed);
      13 s: least delivery that meets the minimum, stack side 10 kW (armed);
    at 40 s the 60 kW request ramps in. No unserved or curtailed power at any step."""
    doc = trip_doc()
    for u in doc["units"]:
        if u["name"] == "stack":
            u["lifecycle"] = {"initial": "OFF", "precharge_s": 10.0}
        if u["name"] == "fc_conv":
            u["lifecycle"] = {"initial": "OFF", "precharge_s": 2.0}
            u["reference"] = {"p_w": 0.0}
    doc["runtime"]["steps"] = 60
    doc["timeline"] = [
        {"at_s": 0.0, "action": "lifecycle", "unit": "stack", "command": "START"},
        {"at_s": 10.0, "action": "lifecycle", "unit": "stack", "command": "RUN"},
        {"at_s": 10.0, "action": "lifecycle", "unit": "fc_conv", "command": "START"},
        {"at_s": 12.0, "action": "lifecycle", "unit": "fc_conv", "command": "RUN"},
        {"at_s": 40.0, "action": "reference", "unit": "fc_conv", "p_w": -60000.0},
    ]
    out, rows = run_rows(doc, TRIP_SCENARIO.parent)
    kpis = out.summary["kpis"]
    assert kpis["total_unserved_energy_kwh"] == 0.0
    assert kpis["total_curtailed_energy_kwh"] < 1e-9
    assert kpis["pms"]["rejected_commands"] == 0
    conv_in = [r["unit.fc_conv.dc_in.P_W"] for r in rows]
    conv_out = [r["unit.fc_conv.dc_out.P_W"] for r in rows]
    assert conv_in[:12] == pytest.approx([0.0] * 12, abs=1e-9)
    loss_8k = 42.8558 + 0.00242875 * 8000.0 + 8.38259e-7 * 8000.0**2
    assert conv_out[12] == pytest.approx(-8000.0, abs=1e-6)
    assert conv_in[12] == pytest.approx(8000.0 + loss_8k, rel=1e-9)
    assert conv_in[13] == pytest.approx(10000.0, rel=1e-9)
    assert conv_in[14:40] == pytest.approx([10000.0] * 26, rel=1e-9)
    assert rows[13]["unit.fc_conv.flag_p_min_limit"] == 1.0
    # The stack follows its converter (Vdc) from its first RUN step.
    stack_out = [r["unit.stack.dc.P_W"] for r in rows]
    assert [a + b for a, b in zip(stack_out, conv_in, strict=True)] == pytest.approx(
        [0.0] * 60, abs=1e-6
    )
    assert conv_out[59] == pytest.approx(-60000.0, rel=1e-9)


def test_converter_ramp_above_the_stack_ramp_is_reported() -> None:
    doc = trip_doc()
    for u in doc["units"]:
        if u["name"] == "fc_conv":
            u["params"]["ramp_p_pu_per_s"] = 0.2  # 20 kW/s at LVDC > 10 kW/s stack ramp
    with pytest.warns(UserWarning, match="exceeds the power ramp"):
        Engine(validate_scenario(doc, base_dir=TRIP_SCENARIO.parent))

"""FuelCell in engine runs (WP3 step b): stack-bus voltage in Vdc, states and unit KPIs in the
run summary, the report by unit type, and a migrated v0.1 fuel cell.

Synthetic stack (``plant_samples.write_fuel_cell_tables``): V = 300 - 0.3 i, BoP = 2 kW + 20 W/A.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from plant_samples import write_fuel_cell_tables

from mcpowersimpy.config.migrate_v01 import migrate
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.io.writers import write_run

V_STACK_BASE = 300.0


def stack_params(folder: Path) -> dict[str, Any]:
    """Synthetic stack without the 50 A/s ramp of the sample (ramps: tests/unit)."""
    params = write_fuel_cell_tables(folder)
    del params["di_max_a_per_s"]
    return params


def chain_doc(fc_params: dict[str, Any], steps: int = 4) -> dict[str, Any]:
    """Option A: stack (Vdc on STACK) -> fc_conv (P on LVDC) -> LVDC (grid Vdc) -> load."""
    return {
        "schema_version": 1,
        "meta": {"name": "fc_chain"},
        "runtime": {"dt_s": 1.0, "steps": steps},
        "buses": [
            {"name": "STACK", "kind": "DC", "v_base_v": V_STACK_BASE, "s_base_va": 1.0e5},
            {"name": "LVDC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e5},
        ],
        "units": [
            {
                "name": "stack",
                "type": "FuelCell",
                "bus": "STACK",
                "mode": "Vdc",
                "params": fc_params,
            },
            {
                "name": "fc_conv",
                "type": "FcLvdcConv",
                "ports": {"dc_in": "STACK", "dc_out": "LVDC"},
                "mode": "P",
                "reference": {"p_w": -19.2e3},
                "params": {"efficiency": {"type": "constant", "eta": 0.96}, "p_min_pu": 0.0},
            },
            {"name": "grid", "type": "PowerSource", "bus": "LVDC", "mode": "Vdc"},
            {"name": "load", "type": "ConstantPowerLoad", "bus": "LVDC", "params": {"p_w": 50.0e3}},
        ],
        "timeline": [{"at_s": 2.0, "action": "reference", "unit": "fc_conv", "p_w": -38.4e3}],
    }


def test_stack_bus_voltage_follows_the_stack_in_vdc(tmp_path: Path) -> None:
    eng = Engine(validate_scenario(chain_doc(stack_params(tmp_path))))
    rows = eng.run().timeseries
    # The converter draws 19.2 / 0.96 = 20 kW, then 40 kW from the stack.
    p_net = [-r["unit.stack.dc.P_W"] for r in rows]
    assert p_net == pytest.approx([20.0e3, 20.0e3, 40.0e3, 40.0e3])
    # Stack-bus voltage = v_fc(i_prev) / V_base (one-step lag); i_init = 0 gives v_fc(0) = 300 V.
    v_bus = [r["bus.STACK.v_pu"] for r in rows]
    assert v_bus[0] == pytest.approx(300.0 / V_STACK_BASE)
    for k in range(1, len(rows)):
        assert v_bus[k] == pytest.approx(rows[k - 1]["unit.stack.V_fc_V"] / V_STACK_BASE, rel=1e-12)
        i_prev = rows[k - 1]["unit.stack.I_fc_A"]
        assert v_bus[k] == pytest.approx((300.0 - 0.3 * i_prev) / V_STACK_BASE, rel=1e-9)
    # The converter's stack-side current uses the published voltage (C4).
    assert rows[3]["unit.fc_conv.V_in_V"] == pytest.approx(rows[2]["unit.stack.V_fc_V"], rel=1e-12)
    for r in rows:
        assert max(abs(r[f"bus.{b}.p_residual_pu"]) for b in ("STACK", "LVDC")) < 1e-9
        assert r["system.unserved_power_w"] == 0.0


def test_report_counts_fuel_cell_output_by_type_and_h2(tmp_path: Path) -> None:
    pytest.importorskip("matplotlib")
    from mcpowersimpy.reporting.report_run import generate_report

    sc = validate_scenario(chain_doc(stack_params(tmp_path / "data")))
    out = Engine(sc).run()
    write_run(tmp_path / "run", sc, out, None, "csv")
    generate_report(tmp_path / "run")
    report = (tmp_path / "run" / "report" / "kpi_report.md").read_text(encoding="utf-8")
    rows = out.timeseries
    e_fc_kwh = sum(-r["unit.stack.dc.P_W"] for r in rows) * 1.0 / 3.6e6  # 120 kJ
    h2 = rows[-1]["unit.stack.m_h2_kg"]
    assert h2 > 0.0 and out.summary["kpis"]["units"]["stack"]["h2_kg"] == pytest.approx(h2)
    # Fuel-cell energy from the FuelCell type only: fc_conv (named fc_*) is not counted twice.
    line = next(x for x in report.splitlines() if x.startswith("| Fuel-cell electrical output"))
    assert float(line.split("|")[2]) == pytest.approx(e_fc_kwh, abs=1e-6)  # 6 decimals
    line = next(x for x in report.splitlines() if x.startswith("| Total hydrogen consumed"))
    assert float(line.split("|")[2]) == pytest.approx(h2, abs=1e-6)


def test_lifecycle_labels_and_unit_kpis_in_the_summary(tmp_path: Path) -> None:
    params = stack_params(tmp_path)
    doc = {
        "schema_version": 1,
        "meta": {"name": "fc_states"},
        "runtime": {"dt_s": 1.0, "steps": 8},
        "buses": [{"name": "LV", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e5}],
        "units": [
            {
                "name": "stack1",
                "type": "FuelCell",
                "bus": "LV",
                "mode": "P",
                "reference": {"p_w": -20.0e3},
                "lifecycle": {"initial": "OFF", "precharge_s": 2.0, "stopping_s": 1.0},
                "params": params,
            },
            {"name": "grid", "type": "PowerSource", "bus": "LV", "mode": "Vdc"},
            {"name": "load", "type": "ConstantPowerLoad", "bus": "LV", "params": {"p_w": 30e3}},
        ],
        "timeline": [
            {"at_s": 0.0, "action": "lifecycle", "unit": "stack1", "command": "START"},
            {"at_s": 3.0, "action": "lifecycle", "unit": "stack1", "command": "RUN"},
            {"at_s": 6.0, "action": "lifecycle", "unit": "stack1", "command": "STOP"},
        ],
    }
    out = Engine(validate_scenario(doc)).run()
    rows = out.timeseries
    assert [r["unit.stack1.fc_state"] for r in rows] == [2, 2, 1, 3, 3, 3, 4, 0]
    assert [-r["unit.stack1.dc.P_W"] for r in rows] == pytest.approx(
        [0, 0, 0, 20e3, 20e3, 20e3, 0, 0]
    )
    labels = [(e["from_label"], e["to_label"]) for e in out.summary["lifecycle_events"]]
    assert labels == [
        ("OFF", "START"),
        ("START", "STBY"),
        ("STBY", "RUN"),
        ("RUN", "SHDN"),
        ("SHDN", "OFF"),
    ]
    kpis = out.summary["kpis"]["units"]["stack1"]
    assert kpis["n_starts"] == 1.0 and kpis["h2_kg"] == pytest.approx(
        rows[-1]["unit.stack1.m_h2_kg"]
    )
    assert set(out.summary["kpis"]["units"]) == {"stack1"}  # no other unit reports unit KPIs


def test_migrated_v01_fuel_cell_still_validates_and_runs(tmp_path: Path) -> None:
    params = write_fuel_cell_tables(tmp_path)
    v01 = {
        "runtime": {"dt": 1.0, "steps": 3},
        "buses": [{"name": "LV", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e5}],
        "modules": [
            {
                "name": "fc",
                "type": "FuelCell",
                "bus": "LV",
                "params": {
                    **{k: v for k, v in params.items() if not isinstance(v, dict)},
                    **{k: {"type": "csv", **v} for k, v in params.items() if isinstance(v, dict)},
                },
            },
        ],
    }
    res = migrate(v01)
    unit = res.document["units"][0]
    assert unit["params"]["sfc_curve"] == params["sfc_curve"]  # "type: csv" dropped
    doc = res.document
    doc["units"].append({"name": "grid", "type": "PowerSource", "bus": "LV", "mode": "Vdc"})
    doc["units"].append(
        {"name": "load", "type": "ConstantPowerLoad", "bus": "LV", "params": {"p_w": 30e3}}
    )
    assert unit["mode"] == "Vdc"  # v0.1 sources balance their bus after migration
    doc["units"][0].update(mode="P", reference={"p_w": -10.0e3})
    rows = Engine(validate_scenario(doc)).run().timeseries
    # 50 A/s from 0 A: P_net(50 A) = 11.25 kW covers the 10 kW reference in the first step.
    assert [-r["unit.fc.dc.P_W"] for r in rows] == pytest.approx([10e3, 10e3, 10e3])
    assert rows[-1]["unit.fc.eta_net"] == pytest.approx(
        1000.0 / (33.33 * rows[-1]["unit.fc.sfc_g_per_kwh"])
    )

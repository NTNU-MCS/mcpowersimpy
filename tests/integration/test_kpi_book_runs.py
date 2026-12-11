"""KPI book on complete runs (WP5): replay from a run folder, consistency with the unit channels,
energy closure, fuels, shore CO2 and the battery nominal energy."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from helpers import FIXTURES, run_in_memory

from mcpowersimpy.config.overlay import load_document
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.io.writers import write_run
from mcpowersimpy.kpi.book import from_run

FULL_CHAIN = FIXTURES / "systems" / "full_chain_bess.yaml"
FC_TRIP = FIXTURES / "subsystems" / "fc_bess_lvdc_trip.yaml"


def _run_doc(path: Path, edit) -> Any:
    doc = copy.deepcopy(load_document(path))
    edit(doc)
    sc = validate_scenario(doc, base_dir=path.parent)
    return sc, Engine(sc).run()


def _close(a: Any, b: Any, path: str = "") -> list[str]:
    """Differences between two JSON-like trees (floats compared exactly)."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in set(a) | set(b):
            if k not in a or k not in b:
                out.append(f"{path}.{k} missing")
            else:
                out += _close(a[k], b[k], f"{path}.{k}")
        return out
    if isinstance(a, float) and isinstance(b, float) and math.isnan(a) and math.isnan(b):
        return []
    return [] if a == b else [f"{path}: {a!r} != {b!r}"]


def test_replay_from_a_full_csv_run_equals_the_engine_book(tmp_path: Path) -> None:
    def full_csv(doc: dict) -> None:
        doc["logging"] = {"profile": "full", "format": "csv"}

    sc, out = _run_doc(FC_TRIP, full_csv)
    write_run(tmp_path, sc, out, FC_TRIP)
    engine_book = json.loads((tmp_path / "run.json").read_text(encoding="utf-8"))["kpis"]["book"]
    replay = from_run(tmp_path)
    assert replay.pop("recomputed") == {
        "from": "run folder",
        "decimation": 1,
        "profile": "full",
        "exact": True,
    }
    assert _close(json.loads(json.dumps(replay)), engine_book) == []


def test_fuel_co2_and_h2_equal_the_unit_channels() -> None:
    _, out = run_in_memory(FULL_CHAIN)
    b, ts = out.summary["kpis"]["book"], out.timeseries
    assert b["fuel"]["units"]["genset1"]["kg"] == pytest.approx(
        ts.column("unit.genset1.fuel_kg")[-1], rel=1e-12
    )
    assert b["emissions"]["co2"]["kg"] == pytest.approx(
        ts.column("unit.genset1.co2_kg")[-1], rel=1e-12
    )
    _, fc = run_in_memory(FC_TRIP)
    kp = fc.summary["kpis"]
    (name,) = kp["book"]["h2"]["units"]
    assert kp["book"]["h2"]["units"][name]["kg"] == pytest.approx(
        kp["units"][name]["h2_kg"], rel=1e-12
    )
    assert kp["book"]["fuel_cells"][name]["h2_kg"] == kp["units"][name]["h2_kg"]


@pytest.mark.parametrize(
    "path",
    [FC_TRIP, FIXTURES / "subsystems" / "bess_charge.yaml"],
    ids=["discharge", "charge"],
)
def test_energy_closure(path: Path) -> None:
    """prime - served - dE_store = losses of converters and storage + energy into the battery
    RC capacitor (sum of the loss closures over all units; producer and consumer losses lie
    outside their terminals), to the bus residual. On charge the battery loss includes the
    charge-efficiency loss (1 - eta_c) OCV |i| (WP8), and dE_store on the OCV basis is the energy
    that reaches the SoC."""
    _, out = run_in_memory(path)
    b, ts = out.summary["kpis"]["book"], out.timeseries
    dt = out.summary["dt"]
    units = {u["name"]: u for u in out.summary["unit_info"]}
    inner = sum(
        e["kwh"]
        for n, e in b["losses"]["stages"].items()
        if units[n]["category"] in ("converter", "storage")
    )
    p_cap = sum(
        float(ts.column(f"unit.{n}.P_cap_W").sum()) * dt / 3.6e6
        for n, u in units.items()
        if u["category"] == "storage"
    )
    e = b["energy"]
    lhs = e["prime_kwh"] - e["load_served_kwh"] - e["storage_delta_ocv_kwh"]
    assert e["prime_kwh"] > 0.0
    assert all(v["throughput_kwh"] > 0.0 for v in b["storage"].values())
    assert lhs == pytest.approx(inner + p_cap, rel=1e-9, abs=1e-9)
    eta_c = sum(
        float(ts.column(f"unit.{n}.P_eta_c_W").sum()) * dt / 3.6e6
        for n, u in units.items()
        if u["category"] == "storage"
    )
    if path == FC_TRIP:
        assert eta_c == 0.0  # discharge only
    else:  # (1 - eta_c) of the OCV power on charge, inside the battery loss
        charge = -sum(
            float(ts.column(f"unit.{n}.P_ocv_W").sum()) * dt / 3.6e6
            for n, u in units.items()
            if u["category"] == "storage"
        )
        assert eta_c == pytest.approx(charge * (1.0 - 0.98) / 0.98, rel=1e-9)


def test_fuel_reference_shore_co2_and_battery_nominal_voltage() -> None:
    def edit(doc: dict) -> None:
        for u in doc["units"]:
            if u["type"] == "ACGeneratorSet":
                u["params"].pop("co2_kg_per_kg_fuel", None)
                u["params"]["fuel"] = "diesel"
            if u["type"] == "BatteryPack":
                u["params"]["v_nom_v"] = 768.0

    sc, out = _run_doc(FULL_CHAIN, edit)
    _, ref = run_in_memory(FULL_CHAIN)  # co2_kg_per_kg_fuel 3.206 given explicitly
    units = {u["name"]: u for u in out.summary["unit_info"]}
    fuel = units["genset1"]["ratings"]["fuel"]
    assert fuel["co2_kg_per_kg_fuel"] == 3.206 and fuel["co2_origin"] == "fuel table"
    assert fuel["lhv_mj_per_kg"] == 42.7 and fuel["emission_basis"] == "tank_to_wake"
    b, rb = out.summary["kpis"]["book"], ref.summary["kpis"]["book"]
    assert b["emissions"]["co2"]["kg"] == rb["emissions"]["co2"]["kg"]  # same factor
    assert b["fuel"]["by_fuel"] == {"diesel": rb["fuel"]["total_kg"]}
    assert b["fuel"]["energy_kwh"] == pytest.approx(rb["fuel"]["total_kg"] * 42.7 / 3.6)
    bat = units["battery_pack"]["ratings"]
    assert bat["e_nom_wh"] == 1250.0 * 768.0 and bat["e_nom_basis"] == "v_nom_v"
    assert b["storage"]["battery_pack"]["e_nom_kwh"] == 960.0


def test_co2_override_warns_and_shore_supply_counts() -> None:
    import warnings

    def edit(doc: dict) -> None:
        for u in doc["units"]:
            if u["type"] == "ACGeneratorSet":
                u["params"].update(fuel="diesel", co2_kg_per_kg_fuel=2.0, emission_basis="other")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        sc, out = _run_doc(FULL_CHAIN, edit)
    msgs = [str(w.message) for w in caught]
    assert any("overrides C_F 3.206 of fuel 'diesel'" in m for m in msgs), msgs
    fuel = {u["name"]: u for u in out.summary["unit_info"]}["genset1"]["ratings"]["fuel"]
    assert fuel["co2_origin"] == "override" and fuel["co2_kg_per_kg_fuel"] == 2.0
    b = out.summary["kpis"]["book"]
    assert b["emissions"]["co2"]["kg"] == pytest.approx(2.0 * b["fuel"]["total_kg"], rel=1e-12)
    with pytest.raises(ValueError, match="unknown fuel 'kerosene'"):
        _run_doc(
            FULL_CHAIN,
            lambda d: [
                u["params"].update(fuel="kerosene")
                for u in d["units"]
                if u["type"] == "ACGeneratorSet"
            ],
        )
    # Shore supply: a PowerSource with a CO2 factor per kWh delivered.
    doc = {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 10},
        "buses": [{"name": "DC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6}],
        "units": [
            {
                "name": "shore",
                "type": "PowerSource",
                "bus": "DC",
                "mode": "Vdc",
                "params": {"co2_g_per_kwh": 100.0},
            },
            {"name": "load", "type": "ConstantPowerLoad", "bus": "DC", "params": {"p_w": 36.0e3}},
        ],
    }
    shore = Engine(validate_scenario(doc)).run().summary["kpis"]["book"]
    assert shore["energy"]["prime_kwh"] == pytest.approx(0.1)  # 36 kW for 10 s
    assert shore["emissions"]["co2"]["shore_kg"] == pytest.approx(0.01)
    assert shore["emissions"]["co2"]["g_per_kwh_served"] == pytest.approx(100.0)


def test_switched_off_load_has_no_unserved_demand_and_fc_health_cost() -> None:
    """``load_step`` is off until 60 s: no unserved demand while off, so demand equals served
    energy without a shortfall. FC health used k_eol(first) - k_eol(last) > 0 (k_eol 1 at BoL)
    gives a positive degradation cost."""

    def prices(doc: dict) -> None:
        doc["kpi"] = {"prices": {"fc_cost": 1000.0, "fuel_per_kg": {"hydrogen": 6.0}}}

    _, out = _run_doc(FC_TRIP, prices)
    ts, b = out.timeseries, out.summary["kpis"]["book"]
    t = ts.column("t_s")
    assert (ts.column("unit.load_step.P_unserved_W")[t < 60.0] == 0.0).all()
    assert b["energy"]["load_demand_kwh"] == b["energy"]["load_served_kwh"]
    fc = b["fuel_cells"]["stack"]
    k = ts.column("unit.stack.k_eol")
    assert fc["k_eol_used"] == k[0] - k[-1] > 0.0
    assert b["costs"]["fc_degradation"] == pytest.approx(1000.0 * fc["k_eol_used"])
    assert b["costs"]["h2"] == pytest.approx(6.0 * b["h2"]["total_kg"])


def test_stored_energy_on_the_soc_basis() -> None:
    """dE_store = Q_nom mean(SoH) int_{soc_init}^{SoC_end} OCV(s) ds. Without charging it equals
    the energy at the OCV terminals (sum OCV i dt) to the time discretisation; with charging
    the OCV basis exceeds it by the charge-efficiency loss (1 - eta_c) of the battery model."""
    import numpy as np

    _, out = run_in_memory(FC_TRIP)
    b = out.summary["kpis"]["book"]
    bat = {u["name"]: u for u in out.summary["unit_info"]}["battery"]["ratings"]
    pts = np.array(bat["ocv_points"])
    s0, s1 = bat["soc_init"], b["storage"]["battery"]["soc_final"]
    grid = np.linspace(s0, s1, 20001)
    ocv = np.interp(grid, pts[:, 0], pts[:, 1])
    integral = float(np.sum(0.5 * (ocv[1:] + ocv[:-1]) * np.diff(grid)))
    soh = float(np.mean(out.timeseries.column("unit.battery.soh")))
    expected = bat["q_nom_ah"] * soh * integral / 1000.0
    e = b["energy"]
    assert e["storage_delta_kwh"] == pytest.approx(expected, rel=1e-9)
    assert e["prime_soc_corrected_kwh"] == e["prime_kwh"] - e["storage_delta_kwh"]
    assert (out.timeseries.column("unit.battery.I_b_A") >= 0.0).all()  # discharge only
    assert e["storage_delta_kwh"] == pytest.approx(e["storage_delta_ocv_kwh"], rel=1e-4)


def test_dead_bus_demand_is_not_served() -> None:
    """``sst_gfm_timeout``: the 20 kW hotel load keeps its flow on the dead LVDC bus from 61 s to
    120 s; the balance books it as unserved (WP4 hand value 0.32778 kWh), so it is not served."""
    _, out = run_in_memory(FIXTURES / "systems" / "sst_gfm_timeout.yaml")
    b, ts = out.summary["kpis"]["book"], out.timeseries
    flows = (
        sum(
            float(ts.column(f"unit.{u['name']}.{p}.P_W").sum())
            for u in out.summary["unit_info"]
            if u["category"] == "consumer"
            for p in u["ports"]
        )
        / 3600.0
        / 1000.0
    )
    unserved = out.summary["kpis"]["total_unserved_energy_kwh"]
    assert unserved == pytest.approx(0.32778, abs=1e-5)
    assert b["supply"]["unserved_kwh"] == pytest.approx(unserved, rel=1e-12)
    assert b["energy"]["load_served_kwh"] == pytest.approx(flows - unserved, rel=1e-12)
    assert b["energy"]["load_demand_kwh"] == pytest.approx(flows, rel=1e-12)
    assert b["supply"]["blackout"]["events"] >= 1  # a dead island (WP8: blackout vs saturation)
    assert b["supply"]["blackout"]["basis"] == "dead islands"
    assert b["supply"]["saturation"]["events"] == 0

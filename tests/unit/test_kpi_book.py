"""KPI book (WP5; D4.2 Ch. 8): hand calculations on six synthetic rows at dt = 1 s."""

from __future__ import annotations

import math

import pytest

from mcpowersimpy.kpi.book import KpiBook, KpiConfig

KWH = 3.6e6
UNITS = [
    {
        "name": "g",
        "type": "ACGeneratorSet",
        "category": "producer",
        "ports": {"ac": "AC"},
        "ratings": {
            "rating_port": "ac",
            "ramp_w_per_s": 100.0,
            "s_rating_va": 1000.0,
            "fuel": {"fuel": "diesel", "lhv_mj_per_kg": 42.7},
        },
    },
    {
        "name": "b",
        "type": "BatteryPack",
        "category": "storage",
        "ports": {"dc": "DC"},
        "ratings": {"q_nom_ah": 10.0, "i_1c_a": 10.0, "e_nom_wh": 8000.0, "e_nom_basis": "ocv_0.5"},
    },
    {
        "name": "c",
        "type": "DcDcConverter",
        "category": "converter",
        "ports": {"dc_in": "DC", "dc_out": "DC2"},
        "ratings": {},
    },
    {"name": "l", "type": "ConstantPowerLoad", "category": "consumer", "ports": {"t": "DC2"}},
]
BUSES = {
    "AC": {"kind": "AC", "s_base_va": 1000.0},
    "DC": {"kind": "DC", "s_base_va": 1000.0},
    "DC2": {"kind": "DC", "s_base_va": 1000.0},
}
SERIES = {
    "unit.g.ac.P_W": [-100.0, -200.0, -400.0, -400.0, 0.0, 0.0],
    "unit.g.P_int_W": [105.0, 210.0, 420.0, 420.0, 0.0, 0.0],
    "unit.g.P_loss_W": [5.0, 10.0, 20.0, 20.0, 0.0, 0.0],
    "unit.g.lc_state": [0.0, 3.0, 3.0, 3.0, 0.0, 3.0],
    "unit.g.fuel_flow_kg_s": [0.001] * 6,
    "unit.g.co2_flow_kg_s": [0.003] * 6,
    "unit.g.flag_current_limit": [0.0, 1.0, 1.0, 0.0, 0.0, 0.0],
    "unit.b.dc.P_W": [-8000.0, 8000.0, -16000.0, 0.0, 0.0, 0.0],
    "unit.b.I_b_A": [10.0, -10.0, 20.0, 0.0, 0.0, 0.0],
    "unit.b.P_loss_W": [10.0, 10.0, 40.0, 0.0, 0.0, 0.0],
    "unit.b.soc": [0.5, 0.6, 0.4, 0.4, 0.4, 0.4],
    "unit.b.soh": [1.0, 1.0, 0.9995, 0.9995, 0.999, 0.999],
    "unit.c.dc_in.P_W": [100.0] * 6,
    "unit.c.dc_out.P_W": [-98.0] * 6,
    "unit.c.P_loss_W": [2.0] * 6,
    "unit.l.t.P_W": [98.0] * 6,
    "unit.l.P_loss_W": [0.0] * 6,
    "bus.DC2.v_pu": [1.0, 1.02, 1.0, 1.0, 1.0, 0.995],
    "bus.DC.v_pu": [1.1] * 6,  # battery bus: follows the battery, not a DC link
    "bus.DC.unserved_w": [0.0, 5.0, 5.0, 0.0, 5.0, 0.0],
    "bus.DC.p_residual_pu": [0.0, 1e-9, -2e-9, 0.0, 0.0, 0.0],
    "system.unserved_power_w": [0.0, 5.0, 5.0, 0.0, 5.0, 0.0],
    "system.reserve_w": [500.0, 400.0, 300.0, 600.0, 700.0, 800.0],
    "pms.state": [0.0, 1.0, 1.0, 2.0, 2.0, 3.0],
}


def book(**cfg) -> dict:
    kb = KpiBook(UNITS, BUSES, KpiConfig(**cfg), 1.0, 6, list(SERIES))
    for k in range(6):
        kb.add({c: v[k] for c, v in SERIES.items()})
    events = [{"accepted": False, "source": "eems"}, {"accepted": True}, {"accepted": False}]
    return kb.result({}, {"alarms": 1, "timeouts": 0}, events)


def test_energy_fuel_losses() -> None:
    b = book()
    e = b["energy"]
    assert e["sources"]["g"] == {"out_kwh": 1100.0 / KWH, "in_kwh": 0.0}
    assert e["prime_kwh"] == 1100.0 / KWH
    # served = consumer flows (6 x 98 W s) - unserved power of the balance (15 W s)
    assert e["load_served_kwh"] == pytest.approx((6 * 98.0 - 15.0) / KWH, rel=1e-15)
    assert e["load_demand_kwh"] == pytest.approx(6 * 98.0 / KWH, rel=1e-15)
    f = b["fuel"]
    assert f["units"]["g"]["kg"] == pytest.approx(0.006, rel=1e-15)
    assert f["units"]["g"]["sfoc_mean_g_per_kwh"] == pytest.approx(1000 * 0.006 / (1100 / KWH))
    assert f["by_fuel"] == {"diesel": pytest.approx(0.006)}
    assert f["energy_kwh"] == pytest.approx(0.006 * 42.7 / 3.6)
    assert b["emissions"]["co2"]["kg"] == pytest.approx(0.018)
    stages = b["losses"]["stages"]
    assert stages["g"]["eta"] == pytest.approx(1100.0 / 1155.0)  # on the air-gap power
    assert stages["c"]["eta"] == pytest.approx(0.98)
    assert sum(s["share"] for s in stages.values()) == pytest.approx(1.0)
    assert b["losses"]["total_kwh"] == pytest.approx((55.0 + 60.0 + 12.0) / KWH)


def test_storage_efc_c_rate_soc() -> None:
    s = book()["storage"]["b"]
    assert s["throughput_ah"] == pytest.approx(40.0 / 3600.0)
    assert s["efc"] == pytest.approx(40.0 / 3600.0 / 20.0)  # Ah basis, 2 Q_nom per cycle
    assert s["throughput_kwh"] == pytest.approx(32000.0 / KWH)
    assert s["mean_abs_c_rate"] == pytest.approx(4.0 / 6.0)
    assert s["max_abs_c_rate"] == 2.0
    assert (s["soc_min"], s["soc_max"], s["soc_final"]) == (0.4, 0.6, 0.4)
    assert s["soc_dev_h"] == pytest.approx(0.5 / 3600.0)
    assert s["dsoh"] == pytest.approx(0.001)
    assert s["e_nom_kwh"] == 8.0 and s["e_nom_basis"] == "ocv_0.5"
    assert "aging" not in s
    w = {"alpha_cyc": 2.0, "alpha_rate": 0.5, "beta_v": 0.0, "beta_j": 0.0}
    aged = book(weights=w)["storage"]["b"]
    assert aged["aging"] == pytest.approx(2.0 * aged["efc"] + 0.5 * 4.0 / 6.0)


def test_supply_grid_compliance_gensets_pms_costs() -> None:
    b = book(reserve_target_w=350.0, prices={"fuel_per_kg": {"diesel": 1.0}, "bess_cost": 1000.0})
    sup = b["supply"]
    assert sup["unserved_kwh"] == pytest.approx(15.0 / KWH)
    assert sup["unserved_duration_s"] == 3.0
    assert sup["blackout"]["events"] == 2 and sup["blackout"]["max_duration_s"] == 2.0
    assert list(b["grid"]["dc"]) == ["DC2"]  # DC links only (no source or storage port)
    dc = b["grid"]["dc"]["DC2"]
    assert dc["max_abs_v_dev_pu"] == pytest.approx(0.02) and dc["time_outside_tol_s"] == 1.0
    assert b["grid"]["max_abs_residual_pu"] == 2e-9
    comp = b["compliance"]
    assert comp["limits"]["g"] == {"flag_current_limit_s": 2.0}
    # Ramp 100 W/s: 100 -> 200 W is twice the rate (both rows in RUN); 400 -> 0 is a stop.
    assert comp["ramp"]["g"] == {"events": 1, "time_s": 1.0, "max_ratio": 2.0}
    assert comp["reserve"] == {"min_w": 300.0, "target_w": 350.0, "below_target_s": 1.0}
    g = b["gensets"]["g"]
    assert (g["starts"], g["stops"]) == (2, 1)
    assert g["running_h"] == pytest.approx(4.0 / 3600.0)
    assert g["mean_load_pu"] == pytest.approx((200 + 400 + 400 + 0) / 4 / 1000)
    pms = b["pms"]
    assert pms["time_in_state_s"] == {
        "IDLE": 1.0,
        "STARTING": 2.0,
        "RUN": 2.0,
        "STOPPING": 1.0,
        "FAULT": 0.0,
    }
    assert pms["alarms"] == 1 and pms["rejected_by_source"] == {"eems": 1, "timeline": 1}
    c = b["costs"]
    assert c["fuel"] == pytest.approx(0.006)
    assert c["bess_degradation"] == pytest.approx(1000.0 * 0.001 / 0.2)
    assert c["total"] == pytest.approx(c["fuel"] + c["bess_degradation"])
    assert "costs" not in book()


def test_missing_channels_give_partial_sections() -> None:
    kb = KpiBook(UNITS, BUSES, KpiConfig(), 1.0, 2, ["unit.g.ac.P_W"])
    kb.add({"unit.g.ac.P_W": -10.0})
    kb.add({"unit.g.ac.P_W": -10.0})
    b = kb.result()
    assert b["energy"]["prime_kwh"] == 20.0 / KWH
    assert b["fuel"]["units"] == {} and b["storage"]["b"] == {
        "e_nom_kwh": 8.0,
        "e_nom_basis": "ocv_0.5",
    }
    assert b["grid"]["max_abs_residual_pu"] is None
    assert math.isclose(b["dt_s"], 1.0)

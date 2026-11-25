"""WP2 commit (b): battery envelope, thermal state, SoH law, OCV law and terminal-voltage window;
transformer tap, loss referral and reactive accounting (D4.2 Sec. 4.5 and 4.6, HES note).
Hand calculations in the comments; synthetic parameters only."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import yaml
from plant_samples import buses, ctx

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.contract import PortFlow, check_port_flows
from mcpowersimpy.core.engine import run_scenario_v1
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.storage.battery_pack import R_GAS, BatteryPack, SohWang2011, Thermal

REG = default_registry()
REPO = Path(__file__).resolve().parents[2]

BASE = {"q_nom_ah": 1000.0, "soc_min": 0.2, "soc_max": 0.8, "p_max_pu": 10.0,
        "p_min_pu": -10.0, "i_discharge_max_a": 1.0e5, "i_charge_max_a": 1.0e5,
        "c_discharge_max": 1.0, "c_charge_max": 0.8, "r0_ohm": 0.02}
SYNTH_A = [[0.0, 1.0], [10.0, 2.0]]  # synthetic A(r) table for the equation tests


def battery(**params) -> BatteryPack:
    p = dict(BASE, **params)
    return REG.get("BatteryPack").cls("b", {"dc": "DC1"}, params=p)


# -- battery ---------------------------------------------------------------------------------


def test_general_linear_ocv_law_and_per_unit_mirror() -> None:
    b = battery(v_min_v=600.0, v_max_v=800.0, soc_init=0.25)
    assert b.ocv_v(0.25) == pytest.approx(650.0)  # 600 + 200 * 0.25
    out = b.commit(ctx(), {"dc": PortFlow(0.0)}, 1.0)
    assert out["V_ocv_V"] == pytest.approx(650.0)
    assert out["v_ocv_pu"] == pytest.approx(650.0 / 800.0)  # DC1 V_base = 800 V


@pytest.mark.parametrize(("soc", "dis", "chg"), [(0.2, 0.9, 0.8), (0.5, 0.95, 0.72),
                                                 (0.8, 1.0, 0.64)])
def test_pwl_c_rate_envelope_matches_the_hes_coefficients(soc, dis, chg) -> None:
    d_plus, d_minus, s_min, s_max, r_max, r_min = 0.1, 0.2, 0.2, 0.8, 1.0, -0.8
    # HES note: rho- = a s + b (charge, negative), rho+ = c s + d (discharge).
    a = -d_minus / (s_max - s_min) * r_min
    b_ = (s_max - (1.0 - d_minus) * s_min) / (s_max - s_min) * r_min
    c = d_plus / (s_max - s_min) * r_max
    d = ((1.0 - d_plus) * s_max - s_min) / (s_max - s_min) * r_max
    bat = battery(soc_init=soc, c_rate_envelope={"delta_discharge": d_plus,
                                                  "delta_charge": d_minus})
    rho_dis, rho_chg = bat.c_rate_limits()
    assert rho_dis == pytest.approx(c * soc + d) == pytest.approx(dis)
    assert -rho_chg == pytest.approx(a * soc + b_) == pytest.approx(-chg)
    assert bat.current_limits() == pytest.approx((dis * 1000.0, chg * 1000.0))


def test_envelope_absent_is_flat() -> None:
    assert battery(soc_init=0.3).c_rate_limits() == (1.0, 0.8)


def test_c_rate_on_nominal_capacity_and_soc_with_soh() -> None:
    # D4.2 r = I / C_nom: at h = 0.5 the 1 C limit stays 1000 A.
    b = battery(soh_init=0.5, soc_init=0.5)
    assert b.current_limits()[0] == pytest.approx(1000.0)
    # ds = -i dt / (3600 h Q_nom): 100 A for 36 s at h = 0.5 -> 0.002.
    i = 100.0
    b.commit(ctx(dt_s=36.0), {"dc": PortFlow(-b.power_of_current(i))}, 36.0)
    assert b.soc == pytest.approx(0.5 - 100.0 * 36.0 / (3600.0 * 0.5 * 1000.0))


def test_terminal_voltage_window_limits_current() -> None:
    # v_th = 800 V (linear OCV 700..900 at s = 0.5, v_p = 0), r0 = 0.02 Ohm.
    b = battery(soc_init=0.5, v_term_min_v=790.0, v_term_max_v=810.0)
    assert b.current_limits() == pytest.approx((500.0, 500.0))  # (800-790)/0.02, (810-800)/0.02
    p_max = b.capability(ctx())["dc"].p_min_w
    assert p_max == pytest.approx(-b.power_of_current(500.0))
    out = b.commit(ctx(), {"dc": PortFlow(p_max)}, 1.0)
    assert out["flag_v_window_limit"] == 1.0 and out["V_b_V"] == pytest.approx(790.0)


def test_thermal_state_exact_step_and_steady_state() -> None:
    th = Thermal(c_th_j_per_k=2.0e5, r_th_k_per_w=0.01, t_amb_c=25.0)
    # T = T_amb + R p + (T0 - T_amb - R p) exp(-dt / (R C)), p = 1 kW, R C = 2000 s.
    t1 = BatteryPack.thermal_step(25.0, 1000.0, th, 500.0)
    assert t1 == pytest.approx(35.0 - 10.0 * math.exp(-0.25))
    t = 25.0
    for _ in range(4):  # four steps of 125 s equal one step of 500 s (exact discretisation)
        t = BatteryPack.thermal_step(t, 1000.0, th, 125.0)
    assert t == pytest.approx(t1)
    for _ in range(200):
        t = BatteryPack.thermal_step(t, 1000.0, th, 500.0)
    assert t == pytest.approx(35.0)
    # In the unit: first step loss r0 i^2 (v_p = 0).
    b = battery(soc_init=0.5, thermal={"c_th_j_per_k": 2.0e5, "r_th_k_per_w": 0.01,
                                       "t_amb_c": 25.0})
    i = 200.0
    out = b.commit(ctx(dt_s=10.0), {"dc": PortFlow(-b.power_of_current(i))}, 10.0)
    assert out["T_C"] == pytest.approx(25.0)
    assert b.temp_c == pytest.approx(BatteryPack.thermal_step(25.0, 0.02 * i * i, th, 10.0))


def test_temperature_derating() -> None:
    b = battery(soc_init=0.5, thermal={"c_th_j_per_k": 1e5, "r_th_k_per_w": 0.01,
                                       "t_init_c": 50.0, "derating": [[40.0, 1.0], [60.0, 0.5]]})
    assert b.derating() == pytest.approx(0.75)
    assert b.current_limits() == pytest.approx((750.0, 600.0))


def test_soh_law_closed_form_and_dt_independence() -> None:
    m = SohWang2011(type="wang2011", a_points=SYNTH_A)
    r, t_c = 1.0, 25.0
    b_ = 1.1 * math.exp((-31_700.0 + 370.3 * r) / (R_GAS * 298.15))  # A(1) = 1.1
    assert BatteryPack.wang_b(m, r, t_c) == pytest.approx(b_)
    # 10 000 s at 1 C: cell Ah = 1 * 2 Ah * 1e4 / 3600; loss = B Ah^z.
    ah = 2.0 * 1.0e4 / 3600.0
    for dt, n in ((10.0, 1000), (100.0, 100), (1.0e4, 1)):
        h = 1.0
        for _ in range(n):
            h, _ = BatteryPack.soh_step(h, r, t_c, m, dt)
        assert 1.0 - h == pytest.approx(b_ * ah**0.55, rel=1e-9)
    assert BatteryPack.soh_step(0.9, -0.5, t_c, m, 10.0) == (0.9, 0.0)  # no ageing on charge


def test_a_table_need_not_be_monotonic() -> None:
    # Shape of Wang et al. (2011) Table 3: A falls to 6 C and rises again at 10 C.
    m = SohWang2011(type="wang2011", a_points=[[0.5, 3.0], [2.0, 2.0], [6.0, 1.0], [10.0, 1.5]])
    t_c, k = 25.0, R_GAS * 298.15

    def a_of(r: float) -> float:
        return BatteryPack.wang_b(m, r, t_c) / math.exp((-31_700.0 + 370.3 * r) / k)

    assert a_of(4.0) == pytest.approx(1.5)   # between 2 C and 6 C
    assert a_of(8.0) == pytest.approx(1.25)  # between 6 C and 10 C, rising
    assert a_of(12.0) == pytest.approx(1.5) and a_of(0.1) == pytest.approx(3.0)  # held


def test_soh_in_the_unit_uses_the_thermal_state() -> None:
    soh = {"type": "wang2011", "a_points": SYNTH_A}
    th = {"c_th_j_per_k": 1.0e9, "r_th_k_per_w": 1.0, "t_init_c": 45.0}
    b = battery(soc_init=0.5, soh_model=soh, thermal=th)
    i = 500.0
    b.commit(ctx(dt_s=60.0), {"dc": PortFlow(-b.power_of_current(i))}, 60.0)
    m = SohWang2011(**soh)
    expected, dah = BatteryPack.soh_step(1.0, 0.5, 45.0, m, 60.0)
    assert b.soh == pytest.approx(expected)
    assert b.ah_cell == pytest.approx(dah) == pytest.approx(0.5 * 2.0 * 60.0 / 3600.0)


def test_battery_with_all_features_keeps_the_contract() -> None:
    feats = {"c_rate_envelope": {"delta_discharge": 0.1, "delta_charge": 0.2},
             "thermal": {"c_th_j_per_k": 1e6, "r_th_k_per_w": 0.01},
             "soh_model": {"type": "wang2011", "a_points": SYNTH_A},
             "v_term_min_v": 750.0, "v_term_max_v": 850.0, "soh_init": 0.9}
    probe = battery(soc_init=0.5, **feats)
    cap = probe.capability(ctx())["dc"]
    for p in np.linspace(cap.p_min_w, cap.p_max_w, 9):
        b = battery(soc_init=0.5, **feats)
        flows = {"dc": PortFlow(float(p))}
        assert check_port_flows(b, flows, 1e-6, ctx()) == []
        out = b.commit(ctx(), flows, 1.0)
        assert set(out) == set(b.channels())
        assert all(math.isfinite(v) for v in out.values())
        assert out["P_loss_W"] >= -1e-9


def test_soh_table_from_the_generic_data_file() -> None:
    f = str(REPO / "data/generic/battery/wang2011_lfp_life_model.csv")
    b = battery(soh_model={"type": "wang2011", "a_points_file": f})
    assert b.cfg.soh_model.a_points == [(0.5, 316.30), (2.0, 216.81), (6.0, 129.34),
                                        (10.0, 155.12)]
    assert any(p["kind"] == "battery_life_model" for p in b.provenance)
    with pytest.raises(ValueError, match="exactly one"):
        battery(soh_model={"type": "wang2011", "a_points": SYNTH_A, "a_points_file": f})


def test_battery_rejects_inconsistent_windows() -> None:
    with pytest.raises(ValueError):
        battery(v_term_min_v=850.0, v_term_max_v=800.0)
    with pytest.raises(ValueError):
        battery(soh_model={"type": "wang2011", "a_points": [[1.0, -1.0]]})


# -- transformer -----------------------------------------------------------------------------

TR_PORTS = {"primary": "AC1", "secondary": "AC2"}


def transformer(bus_map=None, **params):
    b = bus_map if bus_map is not None else buses()
    return REG.get("AcTransformer").cls("t", TR_PORTS, params=params,
                                       port_kinds={p: b[x].kind for p, x in TR_PORTS.items()})


@pytest.mark.parametrize("load", [0.25, 0.5, 0.75, 1.0])
def test_transformer_reproduces_p0_and_pk(load: float) -> None:
    # 1000 kVA, P0 = 1395 W, Pk = 9000 W at the 120 degC reference: r = 0.009 pu, k_cu = 1.
    tr = transformer(core_loss_w=1395.0, r_pu=0.009, winding_temp_c=120.0, r_ref_temp_c=120.0)
    f = tr.transfer(ctx(), "secondary", PortFlow(-load * 1e6))
    loss = 1395.0 + 9000.0 * load**2
    assert f["primary"].p_w == pytest.approx(load * 1e6 + loss)
    out = tr.commit(ctx(), f, 1.0)
    assert out["eta"] == pytest.approx(load * 1e6 / (load * 1e6 + loss))


def test_copper_temperature_reference_and_voltage_dependence() -> None:
    a = 0.00393
    tr = transformer(r_pu=0.01, winding_temp_c=120.0)  # default reference 75 degC (v0.1)
    assert tr.k_cu() == pytest.approx((1 + a * 100.0) / (1 + a * 55.0))
    b = buses()
    b["AC1"].v_pu, b["AC2"].v_pu = 1.05, 0.95
    tr = transformer(b, core_loss_w=1000.0, r_pu=0.01)
    c = ctx(bus_map=b)
    assert tr.core_loss_w(c) == pytest.approx(1000.0 * 1.05**2)
    # i_s = S / (v_s S_r) = 0.5 / 0.95 pu: P_cu = 0.01 (0.5 / 0.95)^2 1e6.
    assert tr.copper_loss_w(c, -5e5, 0.0) == pytest.approx(0.01 * (0.5 / 0.95) ** 2 * 1e6)
    f = tr.transfer(c, "secondary", PortFlow(-5e5))
    assert tr.transfer(c, "primary", f["primary"])["secondary"].p_w == pytest.approx(-5e5)


def test_tap_ratio_limits_and_secondary_voltage_estimate() -> None:
    tr = transformer(r_pu=0.009, x_pu=0.06, tap_step_pu=0.025, tap_min=-2, tap_max=2)
    tr.set_tap(3)  # clipped to +2
    assert tr.tap == 2.0
    f = tr.transfer(ctx(), "secondary", PortFlow(-5e5, -1e5))
    out = tr.commit(ctx(), f, 1.0)
    assert out["actual_ratio"] == pytest.approx(3300.0 / 690.0 * 1.05)
    assert out["v_ideal_secondary_pu"] == pytest.approx(1.05)
    # drop = 0.009 * 0.5 + 0.06 * 0.1 = 0.0105; v_est = 1.05 - 0.0105 / 1.05 = 1.04.
    assert out["v_secondary_est_pu"] == pytest.approx(1.04)
    with pytest.raises(ValueError):
        transformer(tap_index=3, tap_min=-2, tap_max=2)


def test_transformer_reactive_accounting() -> None:
    tr = transformer(r_pu=0.009, x_pu=0.06, b_m_pu=0.002, include_reactive=True)
    c = ctx()
    # i^2 = 0.5^2 + 0.1^2 = 0.26; Q_t = (0.06 * 0.26 + 0.002) 1e6 = 17 600 var.
    f = tr.transfer(c, "secondary", PortFlow(-5e5, -1e5))
    assert f["primary"].q_var == pytest.approx(1e5 + 17_600.0)
    back = tr.transfer(c, "primary", f["primary"])
    assert back["secondary"].p_w == pytest.approx(-5e5)
    assert back["secondary"].q_var == pytest.approx(-1e5)
    for p, q in ((-8e5, 2e5), (4e5, -1e5)):  # forward and reverse: loss >= 0
        fl = tr.transfer(c, "secondary", PortFlow(p, q))
        assert check_port_flows(tr, fl, 1e-6, c) == []


def test_tap_timeline_event(tmp_path: Path) -> None:
    doc = yaml.safe_load((REPO / "scenarios/generic/units/ac_transformer.yaml").read_text())
    doc["timeline"] = [{"at_s": 1.0, "action": "tap", "unit": "tr1", "tap_index": -1}]
    doc["logging"] = {"channels": ["unit.tr1.*"]}
    out = run_scenario_v1(validate_scenario(doc, base_dir=REPO))
    name = next(n for n in out.timeseries.names if n.endswith("tr1.tap_index"))
    col = out.timeseries.column(name)
    assert col[0] == 2.0 and col[-1] == -1.0
    doc["timeline"][0]["unit"] = "gen_source"
    with pytest.raises(ValueError, match="no tap changer"):
        validate_scenario(doc, base_dir=REPO)

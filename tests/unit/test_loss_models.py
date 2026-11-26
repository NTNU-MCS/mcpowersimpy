"""WP2 commit (a): loss models, fits, lag and overload helpers, and converter extensions
(D4.2 Sec. 4.2 to 4.3). Hand calculations in the comments; synthetic parameters only."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
from plant_samples import buses, ctx

from mcpowersimpy.core.contract import BusState, PortFlow, PortKind, check_port_flows
from mcpowersimpy.core.efficiency import ETA_FIT_TOL, fit_quadratic_loss
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.common import OverloadBudget, first_order_lag
from mcpowersimpy.plant.converters.dab_mvdc_lvdc_converter import phi, phi_inv

REG = default_registry()
Q = {"type": "quadratic_loss", "a0_w": 500.0, "a1": 0.01, "a2_per_w": 1.0e-8}


def unit(type_name: str, ports: dict[str, str], bus_map: dict | None = None, mode=None, **params):
    b = bus_map if bus_map is not None else buses()
    kinds = {p: b[bus].kind for p, bus in ports.items()}
    return REG.get(type_name).cls("u", ports, mode=mode, params=params, port_kinds=kinds)


def hub_buses() -> dict[str, BusState]:
    b = buses()
    b["ESS"] = BusState("ESS", PortKind.DC, PUBase(1.0e6, 750.0))
    return b


# -- quadratic loss (D4.2 loss fits) ----------------------------------------------------------


def test_quadratic_loss_both_directions_and_standby() -> None:
    u = unit("DcDcConverter", {"dc_in": "DC2", "dc_out": "DC1"}, efficiency=Q)
    c = ctx()
    # Forward: P_out = -200 kW, loss = 500 + 0.01*2e5 + 1e-8*4e10 = 2900 W.
    assert u.transfer(c, "dc_out", PortFlow(-2.0e5))["dc_in"].p_w == pytest.approx(202_900.0)
    # Reverse: 100 kW enter at dc_out, loss = 500 + 1000 + 100 = 1600 W, P_in = -98 400 W.
    assert u.transfer(c, "dc_out", PortFlow(1.0e5))["dc_in"].p_w == pytest.approx(-98_400.0)
    # Standby (D5): zero transfer draws a0 from the other port.
    assert u.transfer(c, "dc_out", PortFlow(0.0))["dc_in"].p_w == pytest.approx(500.0)
    assert u.standby_loss_w == pytest.approx(500.0)
    # Inverse from dc_in.
    assert u.transfer(c, "dc_in", PortFlow(202_900.0))["dc_out"].p_w == pytest.approx(-2.0e5)
    assert u.transfer(c, "dc_in", PortFlow(500.0))["dc_out"].p_w == pytest.approx(0.0, abs=1e-6)
    assert u.transfer(c, "dc_in", PortFlow(-98_400.0))["dc_out"].p_w == pytest.approx(1.0e5)


def test_dc_hub_d42_discharge_and_charge_cases() -> None:
    """D4.2 Sec. 4.3.1 with p_loss = c0 + c1 |i_b| + c2 i_b^2 at the battery-side current."""
    hub = unit(
        "DcDcConverter",
        {"dc_in": "ESS", "dc_out": "DC1"},
        hub_buses(),
        efficiency={
            "type": "quadratic_loss_current",
            "a0_w": 1000.0,
            "a1_w_per_a": 2.0,
            "a2_w_per_a2": 0.01,
        },
        efficiency_axis={"port": "dc_in", "quantity": "current"},
    )
    c = ctx(bus_map=hub_buses())
    # Discharge i_b = 400 A at 750 V: p_in = 300 kW, loss = 1000 + 800 + 1600 = 3400 W.
    f = hub.transfer(c, "dc_in", PortFlow(300_000.0))
    assert f["dc_out"].p_w == pytest.approx(-296_600.0)
    eta_hub = 296_600.0 / (296_600.0 + 3400.0)
    assert hub.commit(c, f, 1.0)["eta"] == pytest.approx(eta_hub)
    # Charge i_b = -400 A: p_out (battery) = 300 kW, p_in (LV) = p_out + loss = 303 400 W.
    f = hub.transfer(c, "dc_in", PortFlow(-300_000.0))
    assert f["dc_out"].p_w == pytest.approx(303_400.0)
    # Inverse from the LV side recovers the battery-side power.
    assert hub.transfer(c, "dc_out", PortFlow(303_400.0))["dc_in"].p_w == pytest.approx(-3.0e5)


def test_axis_quantity_must_match_the_curve() -> None:
    with pytest.raises(ValueError, match="current axis"):
        unit(
            "DcDcConverter",
            {"dc_in": "DC2", "dc_out": "DC1"},
            efficiency={"type": "quadratic_loss_current", "a0_w": 1.0},
        )
    with pytest.raises(ValueError, match="same axis quantity"):
        unit(
            "DcDcConverter",
            {"dc_in": "DC2", "dc_out": "DC1"},
            efficiency={
                "type": "directional",
                "forward": Q,
                "reverse": {"type": "quadratic_loss_current"},
            },
        )


# -- directional efficiency and the AFE -------------------------------------------------------


AFE_PORTS = {"ac": "AC2", "dc": "DC2"}
DIR = {
    "type": "directional",
    "forward": {"type": "constant", "eta": 0.98},
    "reverse": {"type": "constant", "eta": 0.96},
}


def test_afe_directional_q1_and_q3() -> None:
    afe = unit("AFEMvacMvdcConverter", AFE_PORTS, efficiency=DIR, p_min_pu=-0.5)
    c = ctx()
    # Q1: 490 kW to the DC bus, P_ac = 490e3 / 0.98 = 500 kW.
    assert afe.transfer(c, "dc", PortFlow(-490e3))["ac"].p_w == pytest.approx(500e3)
    # Q3: 480 kW from the DC bus, 0.96 * 480 kW = 460.8 kW to the AC bus.
    f = afe.transfer(c, "dc", PortFlow(480e3))
    assert f["ac"].p_w == pytest.approx(-460.8e3)
    assert afe.commit(c, f, 1.0)["eta"] == pytest.approx(0.96)
    cap = afe.capability(ctx())["dc"]
    assert cap.p_max_w == pytest.approx(0.5e6) and cap.p_min_w == pytest.approx(-1.0e6)


def test_afe_loss_referred_to_the_ac_side() -> None:
    """D4.2: p_loss = a0 + a1 |p_mvac| + a2 p_mvac^2, p_mvdc = p_mvac - p_loss."""
    q = {"type": "quadratic_loss", "a0_w": 2000.0, "a1": 0.005, "a2_per_w": 1.0e-8}
    afe = unit("AFEMvacMvdcConverter", AFE_PORTS, efficiency=q, efficiency_axis={"port": "ac"})
    c = ctx()
    # p_mvac = 500 kW: loss = 2000 + 2500 + 2500 = 7000 W, eta = 1 - 7000/5e5 = 0.986.
    f = afe.transfer(c, "ac", PortFlow(500e3))
    assert f["dc"].p_w == pytest.approx(-493e3)
    assert afe.commit(c, f, 1.0)["eta"] == pytest.approx(0.986)
    assert afe.transfer(ctx(), "dc", PortFlow(-493e3))["ac"].p_w == pytest.approx(500e3)


def test_afe_reverse_current_cap() -> None:
    # S_max = sqrt(3) * 3300 V * 50 A; Q = 0; DC input = S_max / 0.96 (reverse curve).
    afe = unit("AFEMvacMvdcConverter", AFE_PORTS, efficiency=DIR, p_min_pu=-1.0, i_ac_max_a=50.0)
    s_max = math.sqrt(3.0) * 3300.0 * 50.0
    assert afe.reverse_cap_pu(ctx()) == pytest.approx(s_max / 0.96 / 1e6, rel=1e-8)
    assert afe.capability(ctx())["dc"].p_max_w == pytest.approx(s_max / 0.96, rel=1e-8)


def test_afe_overload_budget_sequence() -> None:
    """150 % for 60 s per 600 s: 60 s at 1.5 pu, then limited to 1.0 pu, restored after 540 s."""
    afe = unit(
        "AFEMvacMvdcConverter",
        AFE_PORTS,
        efficiency={"type": "constant", "eta": 1.0},
        overload={"factor": 1.5, "t_on_s": 60.0, "t_period_s": 600.0},
    )
    for _ in range(60):
        c = ctx()
        cap = afe.capability(c)["dc"]
        assert cap.p_min_w == pytest.approx(-1.5e6)
        out = afe.commit(c, afe.transfer(c, "dc", PortFlow(cap.p_min_w)), 1.0)
    assert afe.overload.budget_s == pytest.approx(0.0)
    c = ctx()
    assert afe.capability(c)["dc"].p_min_w == pytest.approx(-1.0e6)
    out = afe.commit(c, afe.transfer(c, "dc", PortFlow(-1.0e6)), 1.0)
    assert out["flag_overload_limit"] == 1.0
    for _ in range(539):
        c = ctx()
        afe.commit(c, afe.transfer(c, "dc", PortFlow(-0.5e6)), 1.0)
    assert afe.overload.budget_s == pytest.approx(60.0)
    assert afe.capability(ctx())["dc"].p_min_w == pytest.approx(-1.5e6)


def test_afe_vdc_window_interlock_and_lag() -> None:
    b = buses()
    b["DC2"].v_pu = 1.10
    afe = unit("AFEMvacMvdcConverter", AFE_PORTS, b, interlock_vdc_window=True)
    cap = afe.capability(ctx(bus_map=b))["dc"]
    assert (cap.p_min_w, cap.p_max_w) == (0.0, 0.0)
    f = afe.transfer(ctx(bus_map=b), "dc", PortFlow(0.0))
    assert afe.commit(ctx(bus_map=b), f, 1.0)["flag_v_window_limit"] == 1.0
    lagged = unit("AFEMvacMvdcConverter", AFE_PORTS, tau_p_s=2.0)
    lagged.set_reference(-1.0e5)
    assert lagged.reference(ctx()).p_w == pytest.approx(-1.0e5 * (1.0 - math.exp(-0.5)))


# -- DAB ------------------------------------------------------------------------------------

DAB_PORTS = {"mv": "DC2", "lv": "DC1"}
DAB = {"p_min_pu": -0.5, "k_l": 1.35, "delta_max_rad": 1.2, "i_mv_max_a": 205.0}


def test_dab_d42_loss_fit_both_directions() -> None:
    q = {"type": "quadratic_loss", "a0_w": 1500.0, "a1": 0.004, "a2_per_w": 6.0e-9}
    dab = unit("DABMvdcLvdcConverter", DAB_PORTS, efficiency=q, **DAB)
    c = ctx()
    # Forward p_dab = 400 kW at LV: p_loss = 1500 + 1600 + 960 = 4060 W, P_mv = p_dab + loss.
    assert dab.transfer(c, "lv", PortFlow(-4.0e5))["mv"].p_w == pytest.approx(404_060.0)
    # Reverse p_dab = -300 kW (LV -> MV): loss = 1500 + 1200 + 540 = 3240 W at the LV-side power.
    assert dab.transfer(c, "lv", PortFlow(3.0e5))["mv"].p_w == pytest.approx(-296_760.0)


def test_dab_isop_module_current_limit() -> None:
    # 7 modules x 100 A on LV: 700 A * 800 V = 560 kW < phase-shift and static limits.
    dab = unit(
        "DABMvdcLvdcConverter", DAB_PORTS, n_modules=7, i_lv_module_max_a=100.0, p_max_pu=2.0, **DAB
    )
    assert dab.i_lv_max_a == pytest.approx(700.0)
    assert dab.forward_cap_pu(ctx()) == pytest.approx(0.56)
    assert dab.capability(ctx())["lv"].p_min_w == pytest.approx(-0.56e6)


def test_dab_phase_shift_lag() -> None:
    dab = unit("DABMvdcLvdcConverter", DAB_PORTS, tau_delta_s=1.0, **DAB)
    dab.set_reference(-0.5e6)
    d_star = phi_inv(0.5 / 1.35)
    delta = d_star * (1.0 - math.exp(-1.0))
    assert dab.reference(ctx()).p_w == pytest.approx(-1.35 * phi(delta) * 1e6)


def test_dab_voltage_window_interlock() -> None:
    b = buses()
    b["DC1"].v_pu = 0.9  # below 0.9375 (750 V of 800 V)
    dab = unit(
        "DABMvdcLvdcConverter",
        DAB_PORTS,
        b,
        interlock_voltage_windows=True,
        v_lv_min_pu=0.9375,
        v_lv_max_pu=1.0625,
        **DAB,
    )
    cap = dab.capability(ctx(bus_map=b))["lv"]
    assert (cap.p_min_w, cap.p_max_w) == (0.0, 0.0)


# -- inverter -------------------------------------------------------------------------------

INV_PORTS = {"dc": "DC1", "ac": "AC1"}


def test_inverter_rectifier_direction_and_reverse_cap() -> None:
    inv = unit(
        "LvdcLvacInverter",
        INV_PORTS,
        p_min_pu=-0.5,
        i_dc_max_a=300.0,
        efficiency={"type": "constant", "eta": 0.97},
    )
    c = ctx()
    assert inv.transfer(c, "ac", PortFlow(3.0e5))["dc"].p_w == pytest.approx(-0.97 * 3.0e5)
    # DC output 300 A * 800 V = 240 kW needs 240e3 / 0.97 W at the AC port.
    assert inv.reverse_cap_pu(c) == pytest.approx(240e3 / 0.97 / 1e6)
    assert inv.capability(c)["ac"].p_max_w == pytest.approx(240e3 / 0.97)


def test_table_2d_bilinear_eta_vs_power_and_dc_voltage(tmp_path: Path) -> None:
    rows = ["power_w,voltage_v,eta"]
    grid = {700.0: (0.90, 0.96, 0.97), 900.0: (0.92, 0.97, 0.975)}
    for v, etas in grid.items():
        for p, e in zip((1.0e4, 1.0e5, 2.0e5), etas, strict=True):
            rows.append(f"{p},{v},{e}")
    path = tmp_path / "eta2d.csv"
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    eff = {"type": "table_2d", "file": str(path), "voltage_port": "dc"}
    inv = unit("LvdcLvacInverter", INV_PORTS, efficiency=eff)
    c = ctx()  # V_dc = 800 V: midway between the two rows.
    assert inv.eta_axis(c, -1.0e5) == pytest.approx(0.5 * (0.96 + 0.97))
    e_mid = 0.5 * (0.5 * (0.96 + 0.97) + 0.5 * (0.97 + 0.975))  # P = 150 kW
    assert inv.eta_axis(c, -1.5e5) == pytest.approx(e_mid)
    b = buses()
    b["DC1"].v_pu = 1.2  # 960 V: held at the 900 V row
    assert inv.eta_axis(ctx(bus_map=b), -2.0e5) == pytest.approx(0.975)
    with pytest.raises(ValueError, match="voltage_port"):
        unit("LvdcLvacInverter", INV_PORTS, efficiency=dict(eff, voltage_port="mv"))


# -- DC/DC control port: CC mode, current limit, slew, lag ------------------------------------

HUB = {"control_port": "dc_in", "efficiency": {"type": "constant", "eta": 0.98}}


def test_dcdc_current_mode_slew_and_window_mapping() -> None:
    b = hub_buses()
    hub = unit(
        "DcDcConverter",
        {"dc_in": "ESS", "dc_out": "DC1"},
        b,
        mode="I",
        i_set_a=400.0,
        di_max_a_per_s=100.0,
        i_max_a=1000.0,
        **HUB,
    )
    c = ctx(bus_map=b)
    assert hub.ref_port() == "dc_in"
    assert hub.reference(c).p_w == pytest.approx(400.0 * 750.0)
    caps = hub.capability(c)
    assert caps["dc_in"].p_min_w == pytest.approx(-100.0 * 750.0)
    assert caps["dc_in"].p_max_w == pytest.approx(100.0 * 750.0)
    # Mapped to dc_out: discharge 75 kW gives -73.5 kW; charge 75 kW needs 75/0.98 kW.
    assert caps["dc_out"].p_min_w == pytest.approx(-0.98 * 75e3)
    assert caps["dc_out"].p_max_w == pytest.approx(75e3 / 0.98)
    f = hub.transfer(c, "dc_in", PortFlow(caps["dc_in"].p_max_w))
    out = hub.commit(c, f, 1.0)
    assert out["I_ctrl_A"] == pytest.approx(100.0)
    assert hub.capability(c)["dc_in"].p_max_w == pytest.approx(200.0 * 750.0)


def test_dcdc_current_limit_flag_and_lag() -> None:
    b = hub_buses()
    hub = unit(
        "DcDcConverter", {"dc_in": "ESS", "dc_out": "DC1"}, b, i_max_a=200.0, tau_i_s=2.0, **HUB
    )
    c = ctx(bus_map=b)
    hub.set_reference(300.0 * 750.0)  # CP at the battery side: i_b* = p_b* / v_b = 300 A
    assert hub.reference(c).p_w == pytest.approx(300.0 * 750.0 * (1.0 - math.exp(-0.5)))
    cap = hub.capability(c)["dc_in"]
    assert cap.p_max_w == pytest.approx(200.0 * 750.0)
    out = hub.commit(c, hub.transfer(c, "dc_in", PortFlow(cap.p_max_w)), 1.0)
    assert out["flag_i_limit"] == 1.0


# -- FC converter (WP2 part) ----------------------------------------------------------------


def test_fc_converter_option_a_loss_and_limits() -> None:
    q = {"type": "quadratic_loss", "a0_w": 300.0, "a1": 0.01, "a2_per_w": 5.0e-8}
    conv = unit(
        "FcLvdcConv",
        {"dc_in": "DC2", "dc_out": "DC1"},
        efficiency=q,
        i_max_a=200.0,
        i_fc_max_a=40.0,
    )
    c = ctx()
    # p_out = 100 kW: d0 + d1 p + d2 p^2 = 300 + 1000 + 500 = 1800 W.
    assert conv.transfer(c, "dc_out", PortFlow(-1.0e5))["dc_in"].p_w == pytest.approx(101_800.0)
    # LV current: 200 A * 800 V = 160 kW; stack: 40 A * 5000 V = 200 kW input -> output x with
    # x + 300 + 0.01 x + 5e-8 x^2 = 2e5, smaller than 160 kW? No: x ~ 196 kW, so 160 kW binds.
    cap = conv.capability(c)["dc_out"]
    assert cap.p_min_w == pytest.approx(-160e3)
    conv2 = unit("FcLvdcConv", {"dc_in": "DC2", "dc_out": "DC1"}, efficiency=q, i_fc_max_a=20.0)
    x = conv2.capability(c)["dc_out"].p_min_w  # 100 kW input
    assert -x + 300.0 + 0.01 * -x + 5e-8 * x * x == pytest.approx(1.0e5, rel=1e-9)


# -- fit ------------------------------------------------------------------------------------


@pytest.mark.parametrize("reference", ["output", "input"])
def test_fit_recovers_known_coefficients(reference: str) -> None:
    a0, a1, a2 = 1200.0, 0.006, 8.0e-9
    x = np.linspace(5e4, 1e6, 12)
    loss = a0 + a1 * x + a2 * x * x
    eta = x / (x + loss) if reference == "output" else 1.0 - loss / x
    fit = fit_quadratic_loss(x, eta, reference=reference)
    assert (fit.a0, fit.a1, fit.a2) == pytest.approx((a0, a1, a2), rel=1e-6)
    assert fit.max_abs_error < 1e-10 and fit.passes()


def test_fit_current_axis_and_non_negative_coefficients() -> None:
    v = 750.0
    i = np.array([50.0, 100.0, 200.0, 400.0, 800.0])
    loss = 500.0 + 1.5 * i + 0.02 * i * i
    eta = v * i / (v * i + loss)
    fit = fit_quadratic_loss(i, eta, quantity="current", voltage_v=v)
    assert (fit.a0, fit.a1, fit.a2) == pytest.approx((500.0, 1.5, 0.02), rel=1e-6)
    # Two points with equal efficiency: the exact fit is linear (a0 = a2 = 0, a1 = 0.0101..).
    fit = fit_quadratic_loss([1e5, 2e5], [0.99, 0.99])
    assert fit.a0 == pytest.approx(0.0, abs=1e-6) and fit.a2 == pytest.approx(0.0, abs=1e-15)
    assert fit.a1 == pytest.approx(1.0 / 0.99 - 1.0)
    # Efficiency rising with load would need a1 < 0: coefficients stay >= 0.
    fit = fit_quadratic_loss([1e5, 5e5, 1e6], [0.95, 0.97, 0.99])
    assert min(fit.a0, fit.a1, fit.a2) >= 0.0


def test_fit_error_report_against_the_tolerance() -> None:
    # A curve with a dip at mid load cannot be fitted by a quadratic loss within 0.3 %.
    fit = fit_quadratic_loss([1e5, 3e5, 5e5, 7e5, 1e6], [0.97, 0.93, 0.98, 0.93, 0.97])
    assert fit.max_abs_error == max(abs(e) for e in fit.errors)
    assert fit.max_abs_error > ETA_FIT_TOL and not fit.passes()


# -- helpers --------------------------------------------------------------------------------


def test_first_order_lag_exact_discretisation() -> None:
    assert first_order_lag(1.0, 3.0, 2.0, 0.5) == pytest.approx(3.0 - 2.0 * math.exp(-0.25))
    # Two half steps equal one full step (exact discretisation).
    half = first_order_lag(first_order_lag(1.0, 3.0, 2.0, 0.5), 3.0, 2.0, 0.5)
    assert half == pytest.approx(first_order_lag(1.0, 3.0, 2.0, 1.0))
    assert first_order_lag(1.0, 3.0, 0.0, 0.5) == 3.0
    assert first_order_lag(1.0, 3.0, 2.0, math.inf) == 3.0


def test_overload_budget() -> None:
    b = OverloadBudget(1.5, 60.0, 600.0)
    assert b.ratio() == 1.5
    for _ in range(30):
        b.update(1.4, 2.0)
    assert b.budget_s == 0.0 and b.ratio() == 1.0
    b.update(0.8, 270.0)  # recovery rate 60 / 540 per s: 30 s of budget
    assert b.budget_s == pytest.approx(30.0)
    assert b.ratio() == 1.0  # exhausted budget stays locked until fully restored
    b.update(0.8, 270.0)
    assert b.budget_s == pytest.approx(60.0) and b.ratio() == 1.5
    b.update(1.4, 20.0)  # partial use does not lock
    assert b.budget_s == pytest.approx(40.0) and b.ratio() == 1.5
    with pytest.raises(ValueError):
        OverloadBudget(1.5, 60.0, 60.0)


# -- contract properties over the new configurations ----------------------------------------

CONFIGS = [
    ("DcDcConverter", {"dc_in": "DC2", "dc_out": "DC1"}, "dc_out", {"efficiency": Q}),
    (
        "DcDcConverter",
        {"dc_in": "ESS", "dc_out": "DC1"},
        "dc_in",
        {
            "efficiency": {
                "type": "quadratic_loss_current",
                "a0_w": 800.0,
                "a1_w_per_a": 1.0,
                "a2_w_per_a2": 0.01,
            },
            "efficiency_axis": {"port": "dc_in", "quantity": "current"},
            "control_port": "dc_in",
            "i_max_a": 900.0,
        },
    ),
    (
        "AFEMvacMvdcConverter",
        AFE_PORTS,
        "dc",
        {
            "efficiency": {"type": "directional", "forward": Q, "reverse": dict(Q, a0_w=900.0)},
            "efficiency_axis": {"port": "ac"},
            "p_min_pu": -0.8,
        },
    ),
    ("DABMvdcLvdcConverter", DAB_PORTS, "lv", dict(DAB, efficiency=Q)),
    (
        "LvdcLvacInverter",
        INV_PORTS,
        "ac",
        {
            "efficiency": {
                "type": "directional",
                "forward": {"type": "constant", "eta": 0.97},
                "reverse": {"type": "constant", "eta": 0.95},
            },
            "p_min_pu": -0.6,
        },
    ),
    ("FcLvdcConv", {"dc_in": "DC2", "dc_out": "DC1"}, "dc_out", {"efficiency": Q}),
]


@pytest.mark.parametrize(
    ("type_name", "ports", "drive", "params"),
    CONFIGS,
    ids=[f"{c[0]}-{i}" for i, c in enumerate(CONFIGS)],
)
def test_new_configurations_keep_the_contract(type_name, ports, drive, params) -> None:
    b = hub_buses()
    c = ctx(bus_map=b)
    probe = unit(type_name, ports, b, **params)
    cap = probe.capability(c)[drive]
    other = next(p for p in ports if p != drive)
    for p in np.linspace(cap.p_min_w, cap.p_max_w, 11):
        u = unit(type_name, ports, b, **params)
        flows = u.transfer(c, drive, PortFlow(float(p)))
        assert check_port_flows(u, flows, 1e-6, c) == []
        back = u.transfer(c, other, flows[other])
        assert back[drive].p_w == pytest.approx(float(p), rel=1e-7, abs=1e-5)
        metrics = u.commit(c, flows, 1.0)
        assert all(math.isfinite(v) for v in metrics.values())
        assert metrics["P_loss_W"] >= -1e-6

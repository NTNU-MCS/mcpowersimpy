"""Hand calculations and limits of the v1 plant units (one block per unit)."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from plant_samples import buses, ctx, make

from mcpowersimpy.core.contract import Mode, PortFlow, PortKind
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.converters.dab_mvdc_lvdc_converter import phi, phi_inv

REG = default_registry()


@pytest.fixture(scope="module")
def fc_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("fc_units")


# -- PowerSource -----------------------------------------------------------------------------


def test_power_source_mode_by_bus() -> None:
    b = buses()
    cls = REG.get("PowerSource").cls
    ac = cls("g", {"terminal": "AC1"}, mode="Vf", port_kinds={"terminal": b["AC1"].kind})
    assert ac.mode is Mode.VF
    with pytest.raises(ValueError, match="needs a DC bus"):
        cls("g", {"terminal": "AC1"}, mode="Vdc", port_kinds={"terminal": PortKind.AC})
    with pytest.raises(ValueError, match="needs a AC bus"):
        cls("g", {"terminal": "DC1"}, mode="Vf", port_kinds={"terminal": PortKind.DC})
    flows = {"terminal": PortFlow(-3e5)}
    assert ac.internal_power_w(flows) == 3e5 and ac.loss_w(flows) == 0.0


# -- DcDcConverter ---------------------------------------------------------------------------


def test_dcdc_axis_at_input_hand_calculation(fc_dir: Path) -> None:
    """eta(x) linear from 0.90 at 0 to 0.98 at 1 pu, axis = power at dc_in (S_base 1 MVA).
    P_in = 0.5 MW -> eta = 0.94 -> P_out = -0.47 MW."""
    conv = make("DcDcConverter", fc_dir,
                efficiency={"type": "pwl_1d", "points": [[0.0, 0.90], [1.0, 0.98]]},
                efficiency_axis={"port": "dc_in"})
    flows = conv.transfer(ctx(), "dc_in", PortFlow(0.5e6))
    assert flows["dc_out"].p_w == pytest.approx(-0.47e6, rel=1e-12)
    # Reverse at the output side through the inverse: 0.47 MW delivered needs 0.5 MW in.
    back = conv.transfer(ctx(), "dc_out", PortFlow(-0.47e6))
    assert back["dc_in"].p_w == pytest.approx(0.5e6, rel=1e-9)


def test_dcdc_reverse_limit_and_axis_quantity(fc_dir: Path) -> None:
    conv = make("DcDcConverter", fc_dir, p_reverse_max_pu=0.0)
    cap = conv.capability(ctx())["dc_out"]
    assert (cap.p_min_w, cap.p_max_w) == (-0.5e6, 0.0)
    with pytest.raises(ValueError, match="power axis"):
        make("DcDcConverter", fc_dir, efficiency_axis={"quantity": "current"})


# -- AFE, DAB, inverter ----------------------------------------------------------------------


def test_afe_reactive_power_and_ramp(fc_dir: Path) -> None:
    afe = make("AFEMvacMvdcConverter", fc_dir, ramp_p_pu_per_s=0.2, q_ref_pu=0.1,
               ramp_q_pu_per_s=0.04)
    c = ctx(dt_s=1.0)
    cap = afe.capability(c)["dc"]
    assert cap.p_min_w == pytest.approx(-0.2e6)  # ramp from 0 at 0.2 pu/s
    flows = afe.transfer(c, "dc", PortFlow(-0.1e6))
    assert flows["ac"].q_var == pytest.approx(0.1e6)  # starts at q_ref without q_init_pu
    afe2 = make("AFEMvacMvdcConverter", fc_dir, q_ref_pu=0.1, q_init_pu=0.0,
                ramp_q_pu_per_s=0.04)
    assert afe2.transfer(c, "dc", PortFlow(-0.1e6))["ac"].q_var == pytest.approx(0.04e6)


def test_dab_phase_shift_law() -> None:
    for d in (-1.2, -0.3, 0.0, 0.4, 1.2):
        assert phi_inv(phi(d)) == pytest.approx(d, abs=1e-12)
    assert phi(math.pi / 2) == pytest.approx(math.pi / 4)


def test_dab_delta_ramp_window_hand_calculation(fc_dir: Path) -> None:
    """delta from 0 with 0.2 rad/s, dt 1 s: p_max = k_l phi(0.2) = 1.35 * 0.2 (1 - 0.2/pi)."""
    dab = make("DABMvdcLvdcConverter", fc_dir, ramp_delta_rad_per_s=0.2)
    cap = dab.capability(ctx())["lv"]
    p = 1.35 * 0.2 * (1.0 - 0.2 / math.pi)
    assert cap.p_min_w == pytest.approx(-p * 1e6, rel=1e-12)
    assert cap.p_max_w == pytest.approx(p * 1e6, rel=1e-12)


def test_inverter_grid_forming_droop_metrics(fc_dir: Path) -> None:
    inv = make("LvdcLvacInverter", fc_dir, mode="Vf", k_omega=10.0, k_v=0.1)
    c = ctx()
    flows = inv.transfer(c, "ac", PortFlow(-0.4e6, -0.2e6))
    out = inv.commit(c, flows, 1.0)
    assert out["f_cmd_hz"] == pytest.approx((2 * math.pi * 50 - 10 * 0.4) / (2 * math.pi))
    assert out["v_ac_cmd_pu"] == pytest.approx(1.0 - 0.1 * 0.2)
    assert flows["dc"].q_var == 0.0


# -- transformer ------------------------------------------------------------------------------


def test_transformer_loss_hand_calculation(fc_dir: Path) -> None:
    """600 kW at the secondary, S_r = 1 MVA, r = 0.00786 pu at 120 C:
    k_cu = (1 + 0.00393 * 100) / (1 + 0.00393 * 55); P_cu = k_cu r 0.36 S_r; P_core = 1395 W."""
    tr = make("AcTransformer", fc_dir)
    k = (1 + 0.00393 * 100) / (1 + 0.00393 * 55)
    flows = tr.transfer(ctx(), "secondary", PortFlow(-0.6e6))
    assert flows["primary"].p_w == pytest.approx(0.6e6 + 1395.0 + k * 0.00786 * 0.36e6,
                                                 rel=1e-12)


def test_transformer_reverse_flow_is_flagged_not_blocked(fc_dir: Path) -> None:
    tr = make("AcTransformer", fc_dir)
    c = ctx()
    flows = tr.transfer(c, "secondary", PortFlow(0.1e6))
    assert tr.loss_w(flows) >= 0.0
    cap = tr.capability(c)["secondary"]
    assert cap.violations(flows["secondary"], c.buses["AC2"])


# -- generator set ---------------------------------------------------------------------------


def test_generator_ramp_and_minimum_load_window(fc_dir: Path) -> None:
    gen = make("ACGeneratorSet", fc_dir, ramp_p_pu_per_s=0.5, p_init_pu=0.6, p_min_pu=0.3,
               enforce_p_min_when_running=True, s_rating_va=2.0e6)
    cap = gen.capability(ctx())["ac"]
    assert cap.p_min_w == pytest.approx(-1.1e6)  # 0.6 + 0.5
    assert cap.p_max_w == pytest.approx(-0.3e6)  # max(0.6 - 0.5, p_min 0.3)


def test_generator_reactive_reference_and_rating_cap(fc_dir: Path) -> None:
    gen = make("ACGeneratorSet", fc_dir, mode="P", q_ref_pu=0.6, s_rating_va=1.0e6)
    c = ctx()
    assert gen.reference(c).q_var == pytest.approx(-0.6e6)
    # S_r = 1 MVA and Q = 0.6 Mvar leave sqrt(1 - 0.36) = 0.8 MW.
    assert gen.capability(c)["ac"].p_min_w == pytest.approx(-0.8e6)


def test_generator_internal_power_needs_context(fc_dir: Path) -> None:
    gen = make("ACGeneratorSet", fc_dir)
    with pytest.raises(ValueError, match="step context"):
        gen.internal_power_w({"ac": PortFlow(-1e5)})


# -- battery ----------------------------------------------------------------------------------


def test_battery_current_and_loss_hand_calculation(fc_dir: Path) -> None:
    """OCV(0.5) = 800 V, v_p = 0, r0 = 0.02: p_b = 100 kW ->
    i = (800 - sqrt(800^2 - 4 * 0.02 * 1e5)) / 0.04, P_loss = r0 i^2."""
    bat = make("BatteryPack", fc_dir)
    i = (800.0 - math.sqrt(800.0**2 - 4 * 0.02 * 1e5)) / 0.04
    assert bat.current_of_power(1e5) == pytest.approx(i, rel=1e-12)
    flows = {"dc": PortFlow(-1e5)}
    assert bat.loss_w(flows) == pytest.approx(0.02 * i * i, rel=1e-9)
    assert bat.internal_power_w(flows) == pytest.approx(800.0 * i, rel=1e-12)


def test_battery_soc_gating_and_ramp(fc_dir: Path) -> None:
    bat = make("BatteryPack", fc_dir, soc_init=0.2)
    cap = bat.capability(ctx())["dc"]
    assert cap.p_min_w == pytest.approx(0.0, abs=1e-9)  # no discharge at soc_min
    assert cap.p_max_w > 0.0  # charging allowed
    slow = make("BatteryPack", fc_dir, di_max_a_per_s=10.0)
    cap = slow.capability(ctx())["dc"]
    assert -cap.p_min_w == pytest.approx(slow.power_of_current(10.0), rel=1e-12)


def test_battery_loss_stays_non_negative_when_current_reverses(fc_dir: Path) -> None:
    bat = make("BatteryPack", fc_dir, vp_init_v=5.0)  # polarized by discharge
    flows = {"dc": PortFlow(5e4)}  # now charging
    assert bat.loss_w(flows) >= 0.0


# -- fuel cell and its converter --------------------------------------------------------------


def test_fuel_cell_current_window(fc_dir: Path) -> None:
    fc = make("FuelCell", fc_dir)
    cap = fc.capability(ctx())["dc"]
    assert -cap.p_min_w == pytest.approx(fc.p_net(50.0), rel=1e-12)  # 50 A/s from 0 A
    flows = {"dc": PortFlow(cap.p_min_w)}
    assert fc.current_of_net_power(-cap.p_min_w, 1.0) == pytest.approx(50.0, rel=1e-9)
    assert fc.loss_w(flows, ctx()) == pytest.approx(fc.p_bop(50.0), rel=1e-9)


def test_fc_converter_current_mode_and_voltage_window(fc_dir: Path) -> None:
    conv = make("FcLvdcConv", fc_dir, mode="I", i_set_a=40.0, i_ramp_a_per_s=25.0)
    assert conv.reference(ctx()).p_w == pytest.approx(-800.0 * 25.0)
    cv = REG.get("FcLvdcConv").cls("c", {"dc_in": "DC2", "dc_out": "DC1"}, mode="Vdc",
                                    v_ref_pu=1.3, params={"v_max_pu": 1.1})
    assert cv.voltage_setpoint().v_ref_pu == 1.1


# -- time-series load -------------------------------------------------------------------------


def test_time_series_load_limits_and_validation(tmp_path: Path, fc_dir: Path) -> None:
    load = make("TimeSeriesLoad", fc_dir, p_max_w=400e3, p_bias_w=-350e3)
    assert load.demand_w(5.0) == pytest.approx(150e3)  # 500 kW - 350 kW
    assert load.demand_w(0.0) == 0.0  # 300 kW - 350 kW clipped at 0
    bad = tmp_path / "bad.csv"
    bad.write_text("t_s,p_w\n0,1\n0,2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="strictly increase"):
        make("TimeSeriesLoad", fc_dir, file=str(bad))

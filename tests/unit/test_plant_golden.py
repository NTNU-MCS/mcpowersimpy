"""Golden tests: plant units against the reference values of the reference model at fixed
operating points.

Each case drives the unit with the port power that the reference model produced when stepped
once with a setpoint, and compares flows and metrics. The reference values were captured from the
earlier implementation of the plant models (the reference model) before its removal and are
stored in ``reference/plant_golden.json``, keyed by the reference type name, bus, parameters (file
paths as base names), setpoint, dt, t and the converter buses.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from plant_samples import POWER_CSV, G, T, ctx, make, write_fuel_cell_tables

from mcpowersimpy.core.contract import PortFlow

REL = 1e-9
REFERENCE = json.loads(
    (Path(__file__).resolve().parent / "reference" / "plant_golden.json").read_text(
        encoding="utf-8"
    )
)["cases"]


def golden_key(cls_name, bus, params, setpoint, dt, t, in_bus, out_bus) -> str:
    def norm(v):
        if isinstance(v, dict):
            return {k: norm(x) for k, x in v.items()}
        if isinstance(v, str) and ("/" in v or "\\" in v):
            return Path(v).name
        return v

    return json.dumps(
        [cls_name, bus, norm(params), setpoint, dt, t, in_bus, out_bus], sort_keys=True
    )


def ref_step(
    cls_name: str,
    bus: str,
    params: dict,
    setpoint: float,
    dt: float = 1.0,
    t: float = 1.0,
    in_bus: str | None = None,
    out_bus: str | None = None,
):
    """Bus injections (W, positive into the bus) and metrics of the reference model (stored)."""
    case = REFERENCE[golden_key(cls_name, bus, params, setpoint, dt, t, in_bus, out_bus)]
    return case["injections_w"], case["metrics"], None


@pytest.fixture(scope="module")
def fc_dir(tmp_path_factory) -> Path:
    return tmp_path_factory.mktemp("fc_golden")


# -- loads and sources -----------------------------------------------------------------------


def test_constant_power_load(fc_dir: Path) -> None:
    inj, _, _ = ref_step("ConstantPowerLoad", "DC1", {"p_w": 50e3}, 0.0)
    assert make("ConstantPowerLoad", fc_dir).reference(ctx()).p_w == -inj["DC1"]


@pytest.mark.parametrize("interp", ["previous", "linear"])
@pytest.mark.parametrize("t", [0.0, 1.5, 3.0, 4.2, 100.0])
def test_time_series_load(interp: str, t: float, fc_dir: Path) -> None:
    params = {
        "file": f"{G}/load_profiles/synthetic_prop_hotel_profile_6h.csv",
        "p_col": "p_prop_w",
        "interpolation": interp,
        "t_offset_s": 0.5,
        "p_scale": 1.1,
    }
    inj, _, _ = ref_step("TimeSeriesLoad", "AC1", params, 0.0, t=t)
    v1 = make("TimeSeriesLoad", fc_dir, **params)
    assert v1.reference(ctx(t_s=t)).p_w == pytest.approx(-inj["AC1"], rel=REL)


@pytest.mark.parametrize("setpoint", [0.5, 1.0])
def test_power_source(setpoint: float, fc_dir: Path) -> None:
    inj, _, _ = ref_step("DispatchablePowerSource", "DC2", {"p_max_pu": 0.8}, setpoint)
    cap = make("PowerSource", fc_dir).capability(ctx())["terminal"]
    assert cap.clip_p(-setpoint * 1e6) == pytest.approx(-inj["DC2"], rel=REL)


# -- DC/DC converters -----------------------------------------------------------------------


def _current_csv(folder: Path) -> str:
    path = folder / "eff_vs_current.csv"
    path.write_text("current_a,eta\n0,0.90\n200,0.96\n800,0.975\n", encoding="utf-8")
    return str(path)


BESS_EFF = dict(POWER_CSV, file=f"{T}/bess_converter/eff_vs_power_generic.csv")


@pytest.mark.parametrize(
    ("ref_cls", "setpoint", "eff"),
    [
        ("DCLinkConverter", 0.3, {"type": "pwl_csv_1d", "file": f"{T}/efficiency/pwl_example.csv"}),
        ("BidirDCLinkConverter", 0.3, BESS_EFF),
        ("BidirDCLinkConverter", -0.2, BESS_EFF),
        (
            "BidirDCLinkConverter",
            0.25,
            {"type": "quadratic_loss", "a0_w": 500.0, "a1": 0.01, "a2_per_w": 1e-8},
        ),
    ],
)
def test_dcdc_converter(ref_cls, setpoint: float, eff: dict, fc_dir: Path) -> None:
    params = {"p_max_pu": 0.5, "efficiency": eff}
    inj, _, _ = ref_step(ref_cls, "DC1", params, setpoint, in_bus="DC2", out_bus="DC1")
    v1 = make("DcDcConverter", fc_dir, **params)
    flows = v1.transfer(ctx(), "dc_out", PortFlow(-inj["DC1"]))
    assert flows["dc_in"].p_w == pytest.approx(-inj["DC2"], rel=REL)


def test_dcdc_current_axis_matches_the_reference_output_current(
    tmp_path: Path, fc_dir: Path
) -> None:
    eff = {"type": "current_csv_si", "file": _current_csv(tmp_path)}
    inj, _, _ = ref_step(
        "BidirDCLinkConverter",
        "DC1",
        {"p_max_pu": 0.5, "efficiency": eff},
        0.3,
        in_bus="DC2",
        out_bus="DC1",
    )
    v1 = make(
        "DcDcConverter",
        fc_dir,
        efficiency=eff,
        efficiency_axis={"port": "dc_out", "quantity": "current"},
    )
    flows = v1.transfer(ctx(), "dc_out", PortFlow(-0.3e6))
    assert flows["dc_in"].p_w == pytest.approx(-inj["DC2"], rel=REL)


def test_fc_lvdc_conv_cp(fc_dir: Path) -> None:
    params = {"efficiency": {"type": "constant", "eta": 0.96}}
    inj, _, _ = ref_step("FcLvdcConv", "DC1", params, 0.02, in_bus="DC2", out_bus="DC1")
    v1 = make("FcLvdcConv", fc_dir, **params)
    flows = v1.transfer(ctx(), "dc_out", PortFlow(-inj["DC1"]))
    assert flows["dc_in"].p_w == pytest.approx(-inj["DC2"], rel=REL)


# -- SST converters --------------------------------------------------------------------------

AFE = {
    "efficiency": dict(POWER_CSV, file=f"{T}/afe/eff_vs_power.csv"),
    "i_ac_max_a": 200.0,
    "q_ref_pu": 0.05,
    "p_max_pu": 1.0,
}


@pytest.mark.parametrize("setpoint", [0.6, 1.0])
def test_afe(setpoint: float, fc_dir: Path) -> None:
    inj, m, _ = ref_step("AFEMvacMvdcConverter", "DC2", AFE, setpoint, in_bus="AC2", out_bus="DC2")
    v1 = make("AFEMvacMvdcConverter", fc_dir, **AFE)
    c = ctx()
    assert v1.current_cap_pu(c) == pytest.approx(m["p_cap_current_pu"], rel=REL)
    p_dc = v1.capability(c)["dc"].clip_p(-setpoint * 1e6)
    assert p_dc == pytest.approx(-inj["DC2"], rel=REL)
    flows = v1.transfer(c, "dc", PortFlow(p_dc))
    assert flows["ac"].p_w == pytest.approx(-inj["AC2"], rel=REL)
    out = v1.commit(c, flows, 1.0)
    assert out["I_ac_A"] == pytest.approx(m["i_ac_a"], rel=REL)
    assert flows["ac"].q_var == pytest.approx(m["q_in_var"], rel=REL)


DAB = {
    "efficiency": dict(POWER_CSV, file=f"{T}/dab/eff_vs_power_generic.csv"),
    "p_min_pu": -0.5,
    "k_l": 1.35,
    "delta_max_rad": 1.2,
    "i_mv_max_a": 205.0,
    "i_lv_max_a": 1300.0,
}


@pytest.mark.parametrize(
    ("setpoint", "extra"),
    [
        (0.4, {}),
        (-0.3, {}),
        (0.9, {}),
        (0.6, {"ramp_delta_rad_per_s": 0.2}),
        (0.5, {"ramp_p_pu_per_s": 0.1}),
    ],
)
def test_dab(setpoint: float, extra: dict, fc_dir: Path) -> None:
    params = dict(DAB, **extra)
    inj, m, _ = ref_step(
        "DABMvdcLvdcConverter", "DC1", params, setpoint, in_bus="DC2", out_bus="DC1"
    )
    v1 = make("DABMvdcLvdcConverter", fc_dir, **params)
    c = ctx()
    assert v1.forward_cap_pu(c) == pytest.approx(m["p_cap_forward_pu"], rel=REL)
    assert v1.reverse_cap_pu(c) == pytest.approx(m["p_cap_reverse_abs_pu"], rel=REL)
    p_lv = v1.capability(c)["lv"].clip_p(-setpoint * 1e6)
    assert p_lv == pytest.approx(-inj["DC1"], rel=REL)
    flows = v1.transfer(c, "lv", PortFlow(p_lv))
    assert flows["mv"].p_w == pytest.approx(-inj["DC2"], rel=REL)
    assert v1.commit(c, flows, 1.0)["delta_rad"] == pytest.approx(m["delta_rad"], rel=1e-7)


INV = {
    "efficiency": dict(POWER_CSV, file=f"{T}/lvdc_lvac_inverter/eff_vs_power_generic.csv"),
    "i_ac_max_a": 837.0,
    "i_dc_max_a": 1300.0,
    "q_ref_pu": 0.1,
}


@pytest.mark.parametrize("setpoint", [0.5, 1.0])
def test_inverter(setpoint: float, fc_dir: Path) -> None:
    inj, m, _ = ref_step("LvdcLvacInverter", "AC1", INV, setpoint, in_bus="DC1", out_bus="AC1")
    v1 = make("LvdcLvacInverter", fc_dir, **INV)
    c = ctx()
    assert v1.forward_cap_pu(c) == pytest.approx(m["p_cap_forward_pu"], rel=REL)
    p_ac = v1.capability(c)["ac"].clip_p(-setpoint * 1e6)
    assert p_ac == pytest.approx(-inj["AC1"], rel=REL)
    flows = v1.transfer(c, "ac", PortFlow(p_ac, v1.reference(c).q_var))
    assert flows["dc"].p_w == pytest.approx(-inj["DC1"], rel=REL)
    assert -flows["ac"].q_var == pytest.approx(m["q_ac_var"], rel=REL)


TR_REF = {
    "core_loss_w": 1395.0,
    "r_pu": 0.00786,
    "x_pu": 0.0593,
    "winding_temp_c": 120.0,
    "i_in_max_a": 1330.0,
    "i_out_max_a": 176.0,
}
TR_V1 = {
    "core_loss_w": 1395.0,
    "r_pu": 0.00786,
    "x_pu": 0.0593,
    "winding_temp_c": 120.0,
    "i_primary_max_a": 1330.0,
    "i_secondary_max_a": 176.0,
}


@pytest.mark.parametrize("setpoint", [0.0, 0.6, 0.95])
def test_transformer(setpoint: float, fc_dir: Path) -> None:
    inj, m, _ = ref_step("AcTransformer", "AC2", TR_REF, setpoint, in_bus="AC1", out_bus="AC2")
    v1 = make("AcTransformer", fc_dir, **TR_V1)
    c = ctx()
    flows = v1.transfer(c, "secondary", PortFlow(-inj["AC2"]))
    assert flows["primary"].p_w == pytest.approx(-inj["AC1"], rel=REL)
    back = v1.transfer(c, "primary", flows["primary"])
    assert back["secondary"].p_w == pytest.approx(-inj["AC2"], rel=1e-9, abs=1e-6)
    out = v1.commit(c, flows, 1.0)
    assert out["P_core_W"] == pytest.approx(m["p_core_w"], rel=REL)
    assert out["P_cu_W"] == pytest.approx(m["p_cu_w"], rel=REL, abs=1e-12)
    assert out["p_cap_forward_pu"] == pytest.approx(m["p_cap_forward_pu"], rel=REL)


# -- generator set, battery, fuel cell -------------------------------------------------------

GEN = {
    "p_max_pu": 1.2,
    "rs_pu": 0.01,
    "i_ac_max_a": 1400.0,
    "co2_kg_per_kg_fuel": 3.206,
    "p_fixed_loss_w": 800.0,
    "speed_droop_percent": 4.0,
    "voltage_droop_percent": 2.5,
    "ramp_p_pu_per_s": 0.5,
    "sfoc": {
        "type": "load_pu_csv",
        "file": f"{T}/genset/sfoc_curve_perkins_approx.csv",
        "extrapolate_below_min": True,
    },
}
GEN_REF = dict(GEN, sfoc=dict(GEN["sfoc"], type="csv"))


@pytest.mark.parametrize("setpoint", [0.3, 0.7, 1.1])
@pytest.mark.parametrize("basis", ["p_out"])
def test_generator_set(setpoint: float, basis: str, fc_dir: Path) -> None:
    inj, m, _ = ref_step("ACGeneratorSet", "AC1", dict(GEN_REF, fuel_power_basis=basis), setpoint)
    v1 = make("ACGeneratorSet", fc_dir, **dict(GEN, fuel_power_basis=basis))
    c = ctx()
    p = v1.capability(c)["ac"].clip_p(-setpoint * 1e6)  # ramp limit 0.5 pu/s from 0
    assert p == pytest.approx(-inj["AC1"], rel=REL)
    flows = {"ac": PortFlow(p, 0.0)}
    out = v1.commit(c, flows, 1.0)
    for v1_key, ref_key in [
        ("P_stator_W", "p_stator_loss_w"),
        ("P_int_W", "p_internal_w"),
        ("fuel_flow_kg_s", "fuel_flow_kg_s"),
        ("co2_kg", "co2_kg"),
        ("sfoc_g_per_kwh", "sfoc_g_per_kwh"),
        ("f_cmd_hz", "f_cmd_hz"),
        ("energy_out_kwh", "energy_out_kwh"),
    ]:
        assert out[v1_key] == pytest.approx(m[ref_key], rel=REL), v1_key


BAT = {
    "q_nom_ah": 1250.0,
    "ocv": {"type": "csv", "file": f"{G}/battery/ocv_linear.csv"},
    "p_max_pu": 0.6,
    "p_min_pu": -0.6,
    "soc_min": 0.2,
    "soc_max": 0.8,
    "i_discharge_max_a": 750.0,
    "i_charge_max_a": 750.0,
    "di_max_a_per_s": 5000.0,
    "c_discharge_max": 0.6,
    "c_charge_max": 0.6,
    "vp_init_v": 2.0,
    "i_init_a": 100.0,
}


@pytest.mark.parametrize("setpoint", [0.2, -0.15, 0.6])
def test_battery(setpoint: float, fc_dir: Path) -> None:
    inj, m, _ = ref_step("BatteryPack", "DC1", BAT, setpoint)
    v1 = make("BatteryPack", fc_dir, **BAT)
    c = ctx()
    p_b = -v1.capability(c)["dc"].clip_p(-setpoint * 1e6)
    flows = {"dc": PortFlow(-p_b)}
    out = v1.commit(c, flows, 1.0)
    assert out["I_b_A"] == pytest.approx(m["i_b_a"], rel=REL)
    assert out["soc"] == pytest.approx(m["soc"], rel=REL)
    assert out["vp_V"] == pytest.approx(m["vp_v"], rel=REL)
    assert out["P_r0_W"] == pytest.approx(m["p_r0_w"], rel=REL)
    # The reference model evaluated the terminal voltage with the updated v_p: its bus power differs from the
    # commanded power by i * (v_p,new - v_p,old); v1 delivers exactly the solved power.
    i = m["i_b_a"]
    assert inj["DC1"] - p_b == pytest.approx(-i * (m["vp_v"] - BAT["vp_init_v"]), rel=1e-6)
    # P_loss = ohmic + polarization + charge-efficiency loss (1 - eta_c) OCV |i| on charge (WP8).
    p_eta = (1.0 - BAT.get("eta_c", 0.98)) * out["V_ocv_V"] * max(0.0, -out["I_b_A"])
    assert out["P_eta_c_W"] == pytest.approx(p_eta, rel=1e-12, abs=1e-12)
    assert out["P_loss_W"] == pytest.approx(
        out["P_r0_W"] + out["P_rp_W"] + out["P_eta_c_W"], rel=1e-9
    )


def test_fuel_cell(fc_dir: Path) -> None:
    params = write_fuel_cell_tables(fc_dir)
    inj, m, _ = ref_step("FuelCell", "DC1", params, 0.03)
    v1 = make("FuelCell", fc_dir)
    c = ctx()
    flows = {"dc": PortFlow(-inj["DC1"])}
    out = v1.commit(c, flows, 1.0)
    assert out["I_fc_A"] == pytest.approx(m["i_fc_a"], rel=1e-7)
    assert out["P_gross_W"] == pytest.approx(m["p_gross_w"], rel=1e-7)
    assert out["damage"] == pytest.approx(m["damage"], rel=1e-7)
    assert out["sfc_g_per_kwh"] == pytest.approx(m["sfc_g_per_kwh"], rel=1e-7)
    assert math.isclose(out["P_int_W"], out["P_gross_W"], rel_tol=1e-12)
    # eta_net is a fraction since WP3 (D4.2: 1000 / (LHV SFC), LHV 33.33 kWh/kg); the reference model stored
    # 3000 / SFC in percent (43.64 in the reference file, kept as the reference record).
    assert m["eta_net"] == pytest.approx(3000.0 / m["sfc_g_per_kwh"], rel=1e-9)
    assert out["eta_net"] == pytest.approx(1000.0 / (33.33 * m["sfc_g_per_kwh"]), rel=1e-7)

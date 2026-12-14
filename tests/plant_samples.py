"""Sample configurations of every v1 plant unit type on ideal buses (imported as
``plant_samples``). Data: generic files (@generic), synthetic test data in tests/fixtures/data and synthetic fuel-cell tables written
at test time (not derived from any project data)."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from mcpowersimpy.core.contract import BusState, PortKind, StepContext, Unit
from mcpowersimpy.core.per_unit import PUBase
from mcpowersimpy.core.registry import default_registry

G = "src/mcpowersimpy/share/data/generic"
T = "tests/fixtures/data"  # synthetic test data (not shipped)
POWER_CSV = {
    "type": "power_csv_si",
    "power_col": "power_kw",
    "power_scale_to_w": 1000.0,
    "extrapolate_below_min": True,
}


def buses() -> dict[str, BusState]:
    return {
        "DC1": BusState("DC1", PortKind.DC, PUBase(1.0e6, 800.0)),
        "DC2": BusState("DC2", PortKind.DC, PUBase(1.0e6, 5000.0)),
        "AC1": BusState("AC1", PortKind.AC, PUBase(1.0e6, 690.0), f_base_hz=50.0),
        "AC2": BusState("AC2", PortKind.AC, PUBase(1.0e6, 3300.0), f_base_hz=50.0),
    }


def ctx(t_s: float = 1.0, dt_s: float = 1.0, bus_map: dict | None = None) -> StepContext:
    return StepContext(t_s, dt_s, bus_map if bus_map is not None else buses())


def write_fuel_cell_tables(folder: Path) -> dict[str, Any]:
    """Synthetic PEM stack: V = 300 - 0.3 i, BoP = 2 kW + 20 W/A, 0 to 300 A."""
    folder.mkdir(parents=True, exist_ok=True)
    rows = ["Stack current [A],Stack voltage [V],Gross power [kW],Net power [kW]"]
    for i in range(0, 301, 25):
        v = 300.0 - 0.3 * i
        gross = v * i / 1000.0
        rows.append(f"{i},{v},{gross},{gross - (2.0 + 0.02 * i)}")
    (folder / "elec.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    (folder / "sfc.csv").write_text(
        "Net Power Output [kW],SFC BoL [g/kWh],SFC EoL [g/kWh]\n"
        "0,80,90\n20,60,66\n40,58,64\n60,62,\n",
        encoding="utf-8",
    )
    (folder / "life.csv").write_text(
        "Load [%],Expected stack lifetime [h]\n0,30000\n50,25000\n100,15000\n", encoding="utf-8"
    )
    return {
        "p_max_w": 60.0e3,
        "p_rated_w": 55.0e3,
        "i_max_a": 300.0,
        "di_max_a_per_s": 50.0,
        "v_min_v": 150.0,
        "v_max_v": 320.0,
        "electrical_performance": {"file": str(folder / "elec.csv")},
        "sfc_curve": {"file": str(folder / "sfc.csv")},
        "lifetime_curve": {"file": str(folder / "life.csv")},
    }


def samples(fc_folder: Path) -> dict[str, tuple[dict[str, str], dict[str, Any]]]:
    """type -> (port to bus, params)."""
    return {
        "ConstantPowerLoad": ({"terminal": "DC1"}, {"p_w": 50.0e3}),
        "StochasticHotelLoad": (
            {"terminal": "AC1"},
            {
                "phases": [{"start_s": 0.0, "p0_w": 200.0e3}, {"start_s": 600.0, "p0_w": 150.0e3}],
                "noise": [{"amplitude_w": 10.0e3, "tau_s": 300.0}],
                "blocks": [{"p_w": 50.0e3, "intervals_s": [[100.0, 200.0]]}],
            },
        ),
        "TimeSeriesLoad": (
            {"terminal": "AC1"},
            {"file": f"{T}/load_profiles/lvac_step_profile.csv"},
        ),
        "PowerSource": ({"terminal": "DC2"}, {"p_max_pu": 0.8}),
        "DcDcConverter": (
            {"dc_in": "DC2", "dc_out": "DC1"},
            {
                "p_max_pu": 0.5,
                "efficiency": dict(POWER_CSV, file=f"{T}/bess_converter/eff_vs_power_generic.csv"),
            },
        ),
        "AFEMvacMvdcConverter": (
            {"ac": "AC2", "dc": "DC2"},
            {
                "efficiency": dict(POWER_CSV, file=f"{T}/afe/eff_vs_power.csv"),
                "i_ac_max_a": 200.0,
                "q_ref_pu": 0.05,
            },
        ),
        "DABMvdcLvdcConverter": (
            {"mv": "DC2", "lv": "DC1"},
            {
                "efficiency": dict(POWER_CSV, file=f"{T}/dab/eff_vs_power_generic.csv"),
                "p_min_pu": -0.5,
                "k_l": 1.35,
                "delta_max_rad": 1.2,
                "i_mv_max_a": 205.0,
                "i_lv_max_a": 1300.0,
            },
        ),
        "LvdcLvacInverter": (
            {"dc": "DC1", "ac": "AC1"},
            {
                "efficiency": dict(
                    POWER_CSV, file=f"{T}/lvdc_lvac_inverter/eff_vs_power_generic.csv"
                ),
                "i_ac_max_a": 837.0,
                "i_dc_max_a": 1300.0,
            },
        ),
        "AcTransformer": (
            {"primary": "AC1", "secondary": "AC2"},
            {
                "core_loss_w": 1395.0,
                "r_pu": 0.00786,
                "x_pu": 0.0593,
                "winding_temp_c": 120.0,
                "i_primary_max_a": 1330.0,
                "i_secondary_max_a": 176.0,
            },
        ),
        "ACGeneratorSet": (
            {"ac": "AC1"},
            {
                "p_max_pu": 1.2,
                "rs_pu": 0.01,
                "i_ac_max_a": 1400.0,
                "co2_kg_per_kg_fuel": 3.206,
                "sfoc": {
                    "type": "load_pu_csv",
                    "file": f"{T}/genset/sfoc_curve_perkins_approx.csv",
                    "extrapolate_below_min": True,
                },
            },
        ),
        "BatteryPack": (
            {"dc": "DC1"},
            {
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
            },
        ),
        "FuelCell": ({"dc": "DC1"}, write_fuel_cell_tables(fc_folder)),
        # Option B: the same stack behind a 96 % converter (P_net max 55 kW -> 52.8 kW out).
        "FuelCellSystem": (
            {"dc": "DC1"},
            {
                **write_fuel_cell_tables(fc_folder),
                "p_rated_w": 50.0e3,
                "system_efficiency": {
                    "type": "converter",
                    "efficiency": {"type": "constant", "eta": 0.96},
                },
            },
        ),
        "FcLvdcConv": (
            {"dc_in": "DC2", "dc_out": "DC1"},
            {"efficiency": {"type": "constant", "eta": 0.96}},
        ),
    }


def make(type_name: str, fc_folder: Path, mode: str | None = None, **overrides: Any) -> Unit:
    ports, params = samples(fc_folder)[type_name]
    params = copy.deepcopy(params)
    params.update(overrides)
    ut = default_registry().get(type_name)
    b = buses()
    kinds = {p: b[bus].kind for p, bus in ports.items()}
    return ut.cls(type_name.lower(), ports, mode=mode, params=params, port_kinds=kinds)

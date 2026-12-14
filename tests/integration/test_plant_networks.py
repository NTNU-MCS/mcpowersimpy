"""Real v1 plant units in an SST vessel type network (generic data), solved and committed over
several steps: bus balance < 1e-6 pu, loss closure per unit, states advance."""

from __future__ import annotations

import pytest
from plant_samples import POWER_CSV, G, T

from mcpowersimpy.config.build import build_network
from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.core.contract import StepContext
from mcpowersimpy.core.network import role
from mcpowersimpy.core.solver import BalanceSolver


def doc() -> dict:
    return {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 30},
        "buses": [
            {"name": "GEN_AC", "kind": "AC", "v_base_v": 440.0, "s_base_va": 1e6, "f_base_hz": 50},
            {"name": "MVAC", "kind": "AC", "v_base_v": 3300.0, "s_base_va": 1e6, "f_base_hz": 50},
            {"name": "MVDC", "kind": "DC", "v_base_v": 5000.0, "s_base_va": 1e6},
            {"name": "LVDC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1e6},
            {"name": "ESS_DC", "kind": "DC", "v_base_v": 800.0, "s_base_va": 1e6},
            {"name": "LVAC", "kind": "AC", "v_base_v": 690.0, "s_base_va": 1e6, "f_base_hz": 50},
        ],
        "units": [
            {
                "name": "genset",
                "type": "ACGeneratorSet",
                "bus": "GEN_AC",
                "mode": "Vf",
                "params": {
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
            },
            {
                "name": "tr",
                "type": "AcTransformer",
                "ports": {"primary": "GEN_AC", "secondary": "MVAC"},
                "params": {
                    "core_loss_w": 1395.0,
                    "r_pu": 0.00786,
                    "x_pu": 0.0593,
                    "winding_temp_c": 120.0,
                },
            },
            {
                "name": "afe",
                "type": "AFEMvacMvdcConverter",
                "ports": {"ac": "MVAC", "dc": "MVDC"},
                "mode": "Vdc",
                "params": {
                    "efficiency": dict(POWER_CSV, file=f"{T}/afe/eff_vs_power.csv"),
                    "i_ac_max_a": 200.0,
                },
            },
            {"name": "prop", "type": "ConstantPowerLoad", "bus": "MVDC", "params": {"p_w": 4e5}},
            {
                "name": "dab",
                "type": "DABMvdcLvdcConverter",
                "ports": {"mv": "MVDC", "lv": "LVDC"},
                "mode": "Vdc",
                "balance_priority": 1,
                "params": {
                    "p_max_pu": 0.2,
                    "p_min_pu": -0.5,
                    "k_l": 1.35,
                    "delta_max_rad": 1.2,
                    "efficiency": dict(POWER_CSV, file=f"{T}/dab/eff_vs_power_generic.csv"),
                },
            },
            {
                "name": "ess_conv",
                "type": "DcDcConverter",
                "ports": {"dc_in": "ESS_DC", "dc_out": "LVDC"},
                "mode": "Vdc",
                "balance_priority": 2,
                "params": {
                    "efficiency": dict(
                        POWER_CSV, file=f"{T}/bess_converter/eff_vs_power_generic.csv"
                    )
                },
            },
            {
                "name": "battery",
                "type": "BatteryPack",
                "bus": "ESS_DC",
                "mode": "Vdc",
                "params": {
                    "q_nom_ah": 1250.0,
                    "soc_min": 0.2,
                    "soc_max": 0.8,
                    "p_max_pu": 0.6,
                    "p_min_pu": -0.6,
                    "ocv": {"type": "csv", "file": f"{G}/battery/ocv_linear.csv"},
                },
            },
            {"name": "aux", "type": "ConstantPowerLoad", "bus": "LVDC", "params": {"p_w": 1e5}},
            {
                "name": "inv",
                "type": "LvdcLvacInverter",
                "ports": {"dc": "LVDC", "ac": "LVAC"},
                "mode": "Vf",
                "params": {
                    "efficiency": dict(
                        POWER_CSV, file=f"{T}/lvdc_lvac_inverter/eff_vs_power_generic.csv"
                    )
                },
            },
            {
                "name": "hotel",
                "type": "TimeSeriesLoad",
                "bus": "LVAC",
                "params": {"file": f"{T}/load_profiles/lvac_step_profile.csv", "p_scale": 0.5},
            },
        ],
    }


def test_sst_vessel_type_network_balances_over_steps() -> None:
    net = build_network(validate_scenario(doc()))
    solver = BalanceSolver(net)
    soc0 = net.units["battery"].soc
    fuel = []
    for k in range(10):
        t = float(k)
        sol = solver.solve(t, 1.0)
        assert sol.converged and sol.max_residual_pu < 1e-6, sol.bus_residual_pu
        assert sol.loss_problems == [] and sol.unserved_w == 0.0
        c = StepContext(t, 1.0, net.buses)
        for u in net.units.values():
            if role(u) != "off":
                m = u.commit(c, sol.flows[u.name], 1.0)
                assert m["P_loss_W"] >= -1e-6
        # DAB carries its 200 kW cap first; the storage path supplies the rest of LVDC.
        assert -sol.flows["dab"]["lv"].p_w == pytest.approx(2e5, rel=1e-9)
        assert sol.flows["ess_conv"]["dc_out"].p_w < 0.0
        fuel.append(net.units["genset"].fuel_kg)
    assert net.units["battery"].soc < soc0
    assert all(b > a for a, b in zip(fuel, fuel[1:], strict=False))
    # Buses of the AC islands are held at the setpoint of their balancing unit.
    assert net.buses["LVAC"].v_pu == 1.0 and net.buses["MVAC"].v_pu == 1.0

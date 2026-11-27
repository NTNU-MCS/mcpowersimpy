"""FuelCellSystem (option B, WP3 step c): hand calculations.

Synthetic stack (``plant_samples.write_fuel_cell_tables``): V = 300 - 0.3 i, BoP = 2 kW +
20 W/A, P_net(i) = 280 i - 0.3 i^2 - 2000 W. Linear stack (Reddy et al. 2024 Table III form):
E_oc 900 V, V_max 800 V, V_min 430 V, I_min 20 A, I_max 280 A. Values are test values.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest
from plant_samples import ctx, write_fuel_cell_tables

from mcpowersimpy.core.contract import PortFlow
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.producers.fuel_cell_system import FuelCellSystem

LHV_J = 33.33 * 3.6e6
LINEAR = {
    "type": "linear",
    "e_oc_v": 900.0,
    "v_max_v": 800.0,
    "v_min_v": 430.0,
    "i_min_a": 20.0,
    "i_max_a": 280.0,
}
K_OPT = 370.0 / 260.0


def p_net(i: float) -> float:
    return 280.0 * i - 0.3 * i * i - 2000.0


def v_lin(i: float) -> float:
    return 900.0 - 5.0 * i if i <= 20.0 else 800.0 - K_OPT * (i - 20.0)


def system(params: dict[str, Any], mode: str = "P") -> FuelCellSystem:
    cls = default_registry().get("FuelCellSystem").cls
    return cls("fcs", {"dc": "DC1"}, mode=mode, params=params)


def converter_params(folder: Path, eff: dict[str, Any], **over: Any) -> dict[str, Any]:
    params = write_fuel_cell_tables(folder)
    params.update(p_rated_w=50.0e3, system_efficiency={"type": "converter", "efficiency": eff})
    params.update(over)
    return params


def map_params(folder: Path, rows: list[str], **map_over: Any) -> dict[str, Any]:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "map.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    write_fuel_cell_tables(folder)
    return {
        "p_rated_w": 100.0e3,
        "polarization": LINEAR,
        "fuel": {"basis": "sfc", "file": str(folder / "sfc.csv")},
        "system_efficiency": {"type": "combined_map", "file": str(folder / "map.csv"), **map_over},
    }


def step(unit: FuelCellSystem, p_out: float, dt: float = 1.0) -> dict[str, float]:
    return unit.commit(ctx(dt_s=dt), {"dc": PortFlow(-p_out)}, dt)


# -- converter efficiency --------------------------------------------------------------------


def test_constant_converter_split_and_channels(tmp_path: Path) -> None:
    unit = system(converter_params(tmp_path, {"type": "constant", "eta": 0.96}))
    assert unit.p_port_of_i(50.0) == pytest.approx(0.96 * 11250.0)  # 10 800 W
    out = step(unit, 10800.0)
    assert out["I_fc_A"] == pytest.approx(50.0, rel=1e-9)
    assert out["P_gross_W"] == pytest.approx(285.0 * 50.0)  # 14 250 W
    assert out["P_stack_W"] == pytest.approx(11250.0, rel=1e-9)  # converter input
    # Loss = gross - p_out = BoP 3000 W + converter 450 W.
    assert out["P_loss_W"] == pytest.approx(3450.0, rel=1e-9)
    assert out["eta_sys"] == pytest.approx(10800.0 / 14250.0)  # 0.757895
    # Rating at the LVDC port: max p_out = 0.96 * 55 kW = 52.8 kW.
    assert unit.p_port_of_i(unit.stack.i_cap) == pytest.approx(52800.0, rel=1e-9)
    with pytest.raises(ValueError, match="52800 W of the stack and system efficiency model"):
        system(converter_params(tmp_path, {"type": "constant", "eta": 0.96}, p_rated_w=53e3))


def test_quadratic_loss_converter_and_standby(tmp_path: Path) -> None:
    eff = {"type": "quadratic_loss", "a0_w": 200.0, "a1": 0.02}
    unit = system(converter_params(tmp_path, eff))
    # p_out = 10 kW: p_in = 10000 + 200 + 200 = 10400 W; 0.3 i^2 - 280 i + 12400 = 0
    i = (280.0 - math.sqrt(280.0**2 - 4 * 0.3 * 12400.0)) / 0.6
    assert i == pytest.approx(46.6138, abs=1e-4)
    out = step(unit, 10.0e3)
    assert out["I_fc_A"] == pytest.approx(i, rel=1e-9)
    assert out["P_stack_W"] == pytest.approx(10400.0, rel=1e-9)
    # Standby: p_out = 0 needs p_in = a0 = 200 W from the stack.
    assert unit.p_in_of_out(0.0) == 200.0
    assert unit.p_port_of_i(unit.i_of_p_port(200.0, 0.0, 300.0)) == pytest.approx(200.0)


def test_cr_mode_and_h2_on_the_stack_net_power(tmp_path: Path) -> None:
    """Converter type: the SFC table refers to the stack net power by default (as option A)."""
    unit = system(converter_params(tmp_path, {"type": "constant", "eta": 0.96}, i_set_a=50.0), "I")
    assert unit.reference(ctx()).p_w == pytest.approx(-10800.0)
    out = step(unit, 10800.0)
    # P_ref = P_net = 10 800 / 0.96 = 11 250 W; BoL between 80 g/kWh (0 kW) and 60 (20 kW).
    sfc = 80.0 + (60.0 - 80.0) * 11.25 / 20.0  # 68.75 g/kWh
    assert out["sfc_g_per_kwh"] == pytest.approx(sfc, rel=1e-6)
    assert out["mdot_h2_kg_s"] * LHV_J * out["eta_net"] == pytest.approx(11250.0, rel=1e-12)


def fuel_on(folder: Path, power_ref: str) -> dict[str, Any]:
    return {
        "basis": "sfc",
        "file": str(folder / "sfc.csv"),
        "eol_col": "SFC EoL [g/kWh]",
        "power_ref": power_ref,
    }


def test_fuel_power_ref_output_with_a_converter(tmp_path: Path) -> None:
    params = converter_params(tmp_path, {"type": "constant", "eta": 0.96})
    del params["sfc_curve"]
    params["fuel"] = fuel_on(tmp_path, "output")
    out = step(system(params), 10800.0)
    sfc = 80.0 + (60.0 - 80.0) * 10.8 / 20.0  # P_ref = p_out = 10.8 kW: 69.2 g/kWh
    assert out["sfc_g_per_kwh"] == pytest.approx(sfc, rel=1e-6)
    assert out["mdot_h2_kg_s"] * LHV_J * out["eta_net"] == pytest.approx(10800.0, rel=1e-12)


def test_stack_reference_uses_the_stack_rating_as_per_unit_base(tmp_path: Path) -> None:
    """Per-unit table on the stack reference: base = stack power at the rated output
    (50 kW / 0.96 = 52 083.3 W)."""
    (tmp_path / "eta.csv").write_text("p_pu,eta\n0,0.5\n1,0.6\n", encoding="utf-8")
    params = converter_params(tmp_path, {"type": "constant", "eta": 0.96})
    del params["sfc_curve"]
    params["fuel"] = {
        "basis": "sfc",
        "file": str(tmp_path / "eta.csv"),
        "quantity": "eta",
        "power_col": "p_pu",
        "power_unit": "pu",
        "bol_col": "eta",
    }
    unit = system(params)
    assert unit.p_ref_base_w == pytest.approx(50.0e3 / 0.96, rel=1e-12)
    out = step(unit, 10800.0)  # P_ref = 11 250 W, x = 11 250 / 52 083.3 = 0.216
    assert out["eta_net"] == pytest.approx(0.5 + 0.1 * 0.216, rel=1e-6)


def test_combined_map_fuel_on_the_output_unless_stack(tmp_path: Path) -> None:
    rows = ["x,eta_bol", "0,0.90", "1.0,0.90"]
    for ref, p_ref in ((None, 9.0e3), ("stack", 10.0e3)):  # gross = 9 kW / 0.9 = 10 kW
        params = map_params(tmp_path, rows)
        if ref is not None:
            params["fuel"]["power_ref"] = ref
        out = step(system(params), 9.0e3)
        assert out["P_gross_W"] == pytest.approx(10.0e3, rel=1e-9)
        assert out["mdot_h2_kg_s"] * LHV_J * out["eta_net"] == pytest.approx(p_ref, rel=1e-12)


def test_converter_on_current_axis_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "i.csv").write_text("current_a,eta\n0,0.9\n100,0.95\n", encoding="utf-8")
    eff = {"type": "current_csv_si", "file": str(tmp_path / "i.csv")}
    with pytest.raises(ValueError, match="output power"):
        system(converter_params(tmp_path, eff))


# -- combined map --------------------------------------------------------------------------------


def test_combined_map_power_axis(tmp_path: Path) -> None:
    rows = ["x,eta_bol,eta_eol", "0,0.80,0.75", "0.1,0.90,0.85", "0.5,0.92,0.86", "1.0,0.90,0.84"]
    unit = system(map_params(tmp_path, rows, eol_col="eta_eol"))
    assert unit.p_bop(100.0) == 0.0  # lumped: BoP inside the map
    # p_out = 50 kW at x = 0.5: gross = 50000 / 0.92 = 54347.8 W = v(i) i on the ohmic segment
    gross = 50.0e3 / 0.92
    a, b = K_OPT, 800.0 + 20.0 * K_OPT
    i = (b - math.sqrt(b * b - 4 * a * gross)) / (2 * a)
    out = step(unit, 50.0e3)
    assert out["I_fc_A"] == pytest.approx(i, rel=1e-9)
    assert out["P_gross_W"] == pytest.approx(gross, rel=1e-9)
    assert out["eta_sys"] == pytest.approx(0.92, rel=1e-9)
    assert out["P_loss_W"] == pytest.approx(gross - 50.0e3, rel=1e-9)
    # k_eol = 0.5: eta = 0.5 * 0.92 + 0.5 * 0.86 = 0.89
    unit._k_map = 0.5
    assert unit.gross_of_out(50.0e3) == pytest.approx(50.0e3 / 0.89)


def test_combined_map_current_axis(tmp_path: Path) -> None:
    rows = ["i,eta", "0,0.85", "100,0.92", "280,0.90"]
    unit = system(map_params(tmp_path, rows, axis="i_fc_a", x_col="i", bol_col="eta"))
    # i = 100 A: v = 800 - k_opt 80 = 686.154 V, gross 68 615.4 W, p_out = 0.92 gross
    assert unit.p_port_of_i(100.0) == pytest.approx(0.92 * v_lin(100.0) * 100.0, rel=1e-12)
    assert unit.p_port_of_i(100.0) == pytest.approx(63126.2, abs=0.1)
    p = unit.p_port_of_i(150.0)
    assert unit.i_of_p_port(p, 0.0, 280.0) == pytest.approx(150.0, rel=1e-9)
    # A map whose p_out falls with the current is rejected.
    bad = ["i,eta", "0,0.9", "100,0.9", "280,0.1"]
    with pytest.raises(ValueError, match="not non-decreasing"):
        system(map_params(tmp_path / "bad", bad, axis="i_fc_a", x_col="i", bol_col="eta"))


def test_combined_map_needs_a_lumped_bop(tmp_path: Path) -> None:
    rows = ["x,eta_bol", "0,0.8", "1,0.9"]
    params = map_params(tmp_path, rows)
    with pytest.raises(ValueError, match="bop lumped"):
        system(dict(params, bop={"type": "polynomial", "coeffs_w": [1000.0]}))
    legacy = write_fuel_cell_tables(tmp_path)
    with pytest.raises(ValueError, match="bop lumped"):
        system(dict(legacy, system_efficiency=params["system_efficiency"]))

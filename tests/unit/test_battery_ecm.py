"""ECM parameter hook of BatteryPack (WP7 D5): constant default, linear cell law (Tran et al.
2021 form) scaled from cell to pack, clamping, temperature source, channels and the Ghimire et
al. (2022) steady-state efficiency cross-check through the pack."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from plant_samples import ctx

from mcpowersimpy.core.contract import PortFlow, check_port_flows
from mcpowersimpy.core.registry import default_registry
from mcpowersimpy.plant.storage.ecm import read_coefficients
from mcpowersimpy.plant.storage.ecm_reference import load_tran2021, tran2021_cell
from mcpowersimpy.reporting.ghimire2022 import load_battery_models

REPO = Path(__file__).resolve().parents[2]
TRAN_FILE = "src/mcpowersimpy/share/data/generic/battery/tran2021_lfp_ecm_coefficients.csv"
TRAN = load_tran2021(REPO / TRAN_FILE)
CLAMP = {"soh_pct": [65.0, 100.0], "t_c": [5.0, 45.0], "soc_pct": [10.0, 90.0]}
NS, NP = 242, 63  # 242 x 3.3 V = 798.6 V, 63 x 20 Ah = 1260 Ah
V_PACK = NS * 3.3
ECM = {
    "type": "linear_cell",
    "file": TRAN_FILE,
    "n_series": NS,
    "n_parallel": NP,
    "clamp": CLAMP,
}
BASE = {
    "q_nom_ah": NP * 20.0,
    "v_min_v": V_PACK,  # flat OCV for the steady-state checks
    "v_max_v": V_PACK,
    "p_max_pu": 10.0,
    "p_min_pu": -10.0,
    "i_discharge_max_a": 1.0e5,
    "i_charge_max_a": 1.0e5,
    "c_discharge_max": 5.0,
    "c_charge_max": 5.0,
}


def battery(**params):
    p = dict(BASE, **params)
    return default_registry().get("BatteryPack").cls("b", {"dc": "DC1"}, params=p)


def test_pack_values_at_the_v1_operating_point() -> None:
    """SOH 92 %, 25 degC, SOC 50 %: R_pack = R_cell n_s / n_p, C_pack = C_cell n_p / n_s."""
    cell = tran2021_cell(TRAN, 92.0, 25.0, 50.0)
    b = battery(ecm=ECM, soh_init=0.92, soc_init=0.5)
    e = b._ecm_now()
    assert e.r0_ohm == pytest.approx(cell.r0_ohm * NS / NP, rel=1e-13)
    assert e.rp_ohm == pytest.approx(cell.r1_ohm * NS / NP, rel=1e-13)
    assert e.tau_p_s == pytest.approx(cell.r1_ohm * cell.c1_f, rel=1e-13)
    assert not e.clamped
    # Hand value: R0_cell = 10424.73 - 48.2181*92 - 114.74*25 - 1.40433*50 micro-ohm.
    r0_cell = (10424.73 - 48.2181 * 92 - 114.74 * 25 - 1.40433 * 50) * 1e-6
    assert e.r0_ohm == pytest.approx(r0_cell * NS / NP, rel=1e-12)
    assert b.ratings({"DC1": ctx().buses["DC1"]})["ecm"]["n_series"] == NS


def test_inline_coefficients_equal_the_file() -> None:
    co = {k: list(v) for k, v in read_coefficients(REPO / TRAN_FILE).items()}
    inline = dict(ECM, file=None, coefficients=co)
    a = battery(ecm=ECM, soh_init=0.8, soc_init=0.3)._ecm_now()
    b = battery(ecm=inline, soh_init=0.8, soc_init=0.3)._ecm_now()
    assert a == b


def test_clamping_and_flag() -> None:
    low = battery(ecm=ECM, soc_init=0.05, soh_init=0.92)._ecm_now()
    edge = battery(ecm=ECM, soc_init=0.10, soh_init=0.92)._ecm_now()
    assert low.clamped and not edge.clamped
    assert (low.r0_ohm, low.rp_ohm, low.tau_p_s) == (edge.r0_ohm, edge.rp_ohm, edge.tau_p_s)


def test_temperature_source() -> None:
    """Thermal state, else the life model's temperature, else 25 degC."""
    th = {"c_th_j_per_k": 1e6, "r_th_k_per_w": 0.01, "t_init_c": 40.0}
    life = {"type": "wang2011", "a_points": [[0.0, 1.0]], "temperature_c": 10.0}
    assert battery(ecm=ECM, thermal=th).ecm_temperature_c() == 40.0
    assert battery(ecm=ECM, soh_model=life).ecm_temperature_c() == 10.0
    assert battery(ecm=ECM).ecm_temperature_c() == 25.0
    hot = battery(ecm=ECM, thermal=th, soh_init=0.92)._ecm_now()
    cell = tran2021_cell(TRAN, 92.0, 40.0, 50.0)
    assert hot.r0_ohm == pytest.approx(cell.r0_ohm * NS / NP, rel=1e-13)


def test_parameters_follow_the_state_each_step() -> None:
    b = battery(ecm=ECM, soh_init=0.92, soc_init=0.6)
    r_start = b._ecm_now().r0_ohm
    out = b.commit(ctx(), {"dc": PortFlow(4.0e5)}, 600.0)  # charge 400 kW for 10 min
    assert out["r0_ohm"] == r_start  # the step uses its start-of-step value
    assert b.soc > 0.6
    cell = tran2021_cell(TRAN, 92.0, 25.0, 100.0 * b.soc)
    assert b._ecm_now().r0_ohm == pytest.approx(cell.r0_ohm * NS / NP, rel=1e-13)


def test_constant_default_is_bit_identical() -> None:
    flows = {"dc": PortFlow(2.0e5)}
    runs = []
    for extra in ({}, {"ecm": {"type": "constant"}}):
        b = battery(r0_ohm=0.011, rp_ohm=0.007, tau_p_s=33.0, vp_init_v=1.5, **extra)
        outs = [b.commit(ctx(), flows, 1.0) for _ in range(3)]
        runs.append((b.channels(), outs))
    assert runs[0] == runs[1]
    assert "r0_ohm" not in runs[0][0] and "ecm_clamped" not in runs[0][0]


def test_law_replaces_the_constants() -> None:
    with pytest.raises(ValueError, match="give one, not both"):
        battery(ecm=ECM, r0_ohm=0.01)
    with pytest.raises(ValueError, match="exactly one"):
        battery(ecm=dict(ECM, coefficients={"R0": [1, 0, 0, 0]}))
    with pytest.raises(ValueError, match="non-positive"):
        bad = {"R0": [-1.0, 0, 0, 0], "R1": [1e-3, 0, 0, 0], "C1": [1e4, 0, 0, 0]}
        battery(ecm=dict(ECM, file=None, coefficients=bad))._ecm_now()


def test_contract_sweep_with_the_law() -> None:
    probe = battery(ecm=ECM, soh_init=0.92)
    cap = probe.capability(ctx())["dc"]
    for k in range(9):
        p = cap.p_min_w + (cap.p_max_w - cap.p_min_w) * k / 8.0
        b = battery(ecm=ECM, soh_init=0.92, vp_init_v=2.0)
        flows = {"dc": PortFlow(float(p))}
        assert check_port_flows(b, flows, 1e-6, ctx()) == []
        out = b.commit(ctx(), flows, 1.0)
        assert set(out) == set(b.channels())
        assert all(math.isfinite(v) for v in out.values())
        assert out["P_loss_W"] >= -1e-9
        assert out["ecm_clamped"] == 0.0


GHIMIRE = load_battery_models(
    REPO / "src/mcpowersimpy/share/data/generic/battery/ghimire2022_battery_efficiency_models.csv"
)
CASES = [
    ("charging", 30, 1.0),
    ("charging", 50, 0.5),
    ("charging", 50, 1.0),
    ("charging", 50, 2.0),
    ("charging", 80, 1.0),
    ("discharging", 30, 1.0),
    ("discharging", 50, 0.5),
    ("discharging", 50, 1.0),
    ("discharging", 50, 2.0),
    ("discharging", 80, 1.0),
]


@pytest.mark.parametrize(("soh", "band"), [(1.00, 1.6), (0.92, 1.8)])
@pytest.mark.parametrize(("mode", "soc", "crate"), CASES)
def test_pack_efficiency_against_ghimire(mode, soc, crate, soh, band) -> None:
    """Steady-state pack efficiency (v_p = r_p I) through the hook vs the Ghimire et al. model:
    within 1.6 % abs at SOH 100 % and 1.8 % at SOH 92 % (max 1.72 %, 2 C discharge), 0.5 to
    2 C, SoC 30 to 80 % (src/mcpowersimpy/share/data/generic/SOURCES.md, battery ECM cross-check)."""
    b = battery(ecm=ECM, soh_init=soh, soc_init=soc / 100.0)
    e = b._ecm_now()
    i = crate * NP * 20.0 * (1.0 if mode == "discharging" else -1.0)
    b.vp = e.rp_ohm * i
    p_b = b.power_of_current(i)  # terminal power, discharge positive
    eta = p_b / (V_PACK * i) if mode == "discharging" else V_PACK * i / p_b
    assert abs(100.0 * eta - GHIMIRE[mode].eta_pct(soc, crate)) <= band

"""WP4 generic scenarios: run checks and hand-calculated values."""

from __future__ import annotations

import numpy as np
import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory

SUBSYSTEMS = GENERIC_SCENARIOS / "subsystems"
CLIP_TOL_W = 1.0e-3  # 0.1 * slack_tol_pu (1e-8) * S_base (1 MVA)


def col(out, name: str) -> np.ndarray:
    return out.timeseries.column(name)


def test_circulation_loop_clips_the_dab_at_the_afe_limit() -> None:
    """DAB reference 1 MW into LVDC (20 to 29 s) exceeds the AFE limit of 0.8 MW at MVDC: the
    DAB is clipped to 0.98 * 0.8 MW = 784 kW (216 kW clipped); 400 kW passes unclipped."""
    _, out = run_in_memory(SUBSYSTEMS / "circulation_loop.yaml")
    assert run_clean_problems(out) == []
    kpis = out.summary["kpis"]
    assert kpis["total_unserved_energy_kwh"] == 0.0
    assert kpis["total_curtailed_energy_kwh"] < 1e-9
    lv = col(out, "unit.dab.lv.P_W")
    clipped = col(out, "unit.dab.P_clipped_W")
    afe = col(out, "unit.afe.dc.P_W")
    assert lv[10:20] == pytest.approx(-400.0e3, abs=CLIP_TOL_W)
    assert clipped[10:20] == pytest.approx(0.0, abs=CLIP_TOL_W)
    assert lv[20:30] == pytest.approx(-784.0e3, abs=CLIP_TOL_W)
    assert afe[20:30] == pytest.approx(-800.0e3, abs=CLIP_TOL_W)
    assert clipped[20:30] == pytest.approx(216.0e3, abs=CLIP_TOL_W)
    assert col(out, "unit.dab.flag_limiting")[20:30] == pytest.approx(1.0)
    assert lv[30:] == pytest.approx(-400.0e3, abs=CLIP_TOL_W)
    # Clipped energy: 216 kW for 10 s.
    assert kpis["total_clipped_energy_kwh"] == pytest.approx(216.0 * 10.0 / 3600.0, rel=1e-6)


# -- PMS sequences (WP4 commit c) -----------------------------------------------------------------

SYSTEMS = GENERIC_SCENARIOS / "systems"
SST_UNITS = ["battery", "bess_conv", "stack", "fc_conv", "dab", "afe"]


def entered(out, part: str) -> list[str]:
    return [
        e["step"] for e in out.summary["pms_events"] if e["cause"] == "enter" and e["part"] == part
    ]


def assert_all_off(out, units: list[str]) -> None:
    last = {}
    for e in out.summary["lifecycle_events"]:
        last[e["unit"]] = e["to"]
    for u in units:
        assert last.get(u, "OFF") in ("OFF", "FAULT"), (u, last.get(u))


@pytest.mark.parametrize(
    ("name", "start", "stop"),
    [
        (
            "sst_gfm_start_stop",
            ["PRECHECK", "BESS_ON", "FC_ARMED", "DAB_ON", "AFE_ON"],  # D4.2 Table 2 / Sec. 5.2.1
            ["STOP_RECEIVED", "AFE_OFF", "DAB_OFF", "FC_LEG_OFF", "LVDC_OFF"],
        ),
        (
            "sst_gfl_start_stop",
            ["PRECHECK", "BESS_ON", "FC_ARMED", "AFE_ON", "DAB_ON"],  # D4.2 Table 3
            ["STOP_RECEIVED", "DAB_FC_OFF", "LVDC_OFF", "AFE_OFF"],  # corrected (No. 17)
        ),
    ],
)
def test_sst_start_stop_follows_the_d42_order(name: str, start: list, stop: list) -> None:
    _, out = run_in_memory(SYSTEMS / f"{name}.yaml")
    assert run_clean_problems(out, residual_tol_pu=1e-6) == []
    assert entered(out, "start") == start
    assert entered(out, "stop") == stop
    states = [e["to"] for e in out.summary["pms_events"] if e["cause"] != "enter"]
    assert states == ["STARTING", "RUN", "STOPPING", "IDLE"]
    k = out.summary["kpis"]
    assert k["pms"]["rejected_commands"] == 0 and k["pms"]["alarms"] == 0
    assert k["total_unserved_energy_kwh"] == 0.0
    assert np.abs(col(out, "system.max_abs_bus_residual_pu")).max() < 1e-6
    # Loads served in RUN (MV load from the AFE in GFM, from the genset grid in GFL).
    state = col(out, "pms.state")
    assert (state[60:150] == 2.0).all()
    assert col(out, "unit.lv_load.terminal.P_W")[100] == pytest.approx(50e3)
    assert_all_off(out, SST_UNITS)


def test_gfm_roles_in_run() -> None:
    """GFM RUN (100 s): the AFE forms MVAC and delivers the 300 kW MV load; the DAB holds MVDC
    (reverse flow lv -> mv); the BESS converter holds LVDC; the FC converter delivers 60 kW."""
    _, out = run_in_memory(SYSTEMS / "sst_gfm_start_stop.yaml")
    assert col(out, "unit.afe.ac.P_W")[100] == pytest.approx(-300e3, rel=1e-9)
    assert col(out, "unit.dab.mv.P_W")[100] == pytest.approx(
        -300e3 / 0.98, rel=1e-6
    )  # AFE draw at MVDC
    assert col(out, "unit.fc_conv.dc_out.P_W")[100] == pytest.approx(-60e3, rel=1e-9)
    assert col(out, "bus.MVAC.f_pu")[100] == 1.0


def test_gfm_timeout_reaches_the_safe_state_then_fault() -> None:
    """DAB_ON (entered at 38 s) times out at 48 s; the stop sequence runs (safe state) and FAULT
    is latched at 62 s; every source, converter and storage unit ends OFF. The 20 kW hotel load on
    LVDC_A is not stopped by the PMS: from the step that removes the LVDC supply (LVDC_OFF, 61 s)
    to the end of the run (120 s) its demand is unserved:
    E = 20 kW x 59 s = 0.32778 kWh."""
    _, out = run_in_memory(SYSTEMS / "sst_gfm_timeout.yaml")
    assert run_clean_problems(out, residual_tol_pu=1e-6, check_unserved=False) == []
    ev = [
        (e["t_s"], e["to"], e["cause"]) for e in out.summary["pms_events"] if e["cause"] != "enter"
    ]
    assert ev == [
        (1.0, "STARTING", "start gfm"),
        (48.0, "STOPPING", "timeout DAB_ON"),
        (62.0, "FAULT", "stop complete"),
        (100.0, "IDLE", "reset"),
    ]
    assert out.summary["kpis"]["pms"]["timeouts"] == 1
    assert col(out, "pms.alarm")[80] == 1.0 and col(out, "pms.state")[80] == 4.0
    assert_all_off(out, SST_UNITS)  # sources, converters and storage (not the loads)
    assert col(out, "unit.afe.ac.P_W")[60:] == pytest.approx(0.0, abs=1e-9)
    unserved = col(out, "system.unserved_power_w")
    assert (unserved[:61] == 0.0).all()
    assert unserved[61:] == pytest.approx(20e3, rel=1e-12)
    kwh = out.summary["kpis"]["total_unserved_energy_kwh"]
    assert kwh == pytest.approx(20e3 * (120 - 61) / 3.6e6, rel=1e-12)
    assert out.summary["kpis"]["bus"]["LVDC_A"]["unserved_energy_kwh"] == pytest.approx(kwh)


def test_fc_chain_start_degrade_and_escalation() -> None:
    _, out = run_in_memory(SUBSYSTEMS / "fc_chain_start.yaml")
    assert run_clean_problems(out) == []
    causes = [(e["t_s"], e["cause"]) for e in out.summary["pms_events"]]
    assert (120.0, "degraded: trip stack") in causes and (140.0, "escalation stack") in causes
    conv = col(out, "unit.fc_conv.dc_out.P_W")
    assert conv[64] == pytest.approx(-60e3, rel=1e-9)  # ramp done
    assert conv[120:] == pytest.approx(0.0, abs=1e-9)  # stopped by the bus-loss interlock
    assert out.summary["kpis"]["pms"]["bus_loss_commands"] == 1
    assert out.summary["kpis"]["pms"]["final_state"] == "IDLE"  # reset at 170 s


# -- genset PMS (WP4 commit d) --------------------------------------------------------------------


def genset_events(out) -> list[tuple[float, str, str]]:
    return [
        (e["t_s"], e["unit"], e["command"])
        for e in out.summary["events"]
        if e.get("source", "").startswith("pms:gensets") and e.get("action") == "lifecycle"
    ]


GENSET_TABLE = [
    (111.0, "genset2", "START"),  # High: 0.90 from 100 s, tau_H 10 s
    (126.0, "genset2", "RUN"),  # engine start 10 s, synchronisation 5 s
    (503.0, "genset3", "START"),  # High-High: 0.95 from 500 s, tau_HH 2 s
    (518.0, "genset3", "RUN"),
    (711.0, "genset4", "START"),  # High: 0.80 from 700 s
    (726.0, "genset4", "RUN"),
    (966.0, "genset4", "STOP"),  # Low: 0.475 from 900 s, tau_L 60 s, offload 5 s
    (1366.0, "genset3", "STOP"),  # Low: 0.30 from 1300 s
    (1566.0, "genset2", "STOP"),  # Low: 0.20 from 1500 s
]
GENSET_ONLINE_SET = [
    (111.0, "genset2", "START"),
    (126.0, "genset2", "RUN"),
    (511.0, "genset3", "START"),  # start delay 10 s
    (526.0, "genset3", "RUN"),  # 700 s: 2.4 MW terminal output on the bound 0.8 x 3 MW, covered
    (1166.0, "genset3", "STOP"),  # 1.4 MW x 1.1 <= 1.6 MW from 1100 s, delay 60 s, offload 5 s
    (1566.0, "genset2", "STOP"),
]


@pytest.mark.parametrize(
    ("name", "expected", "count"),
    [
        ("conventional_ac_genset_pms", GENSET_TABLE, 3),
        ("conventional_ac_genset_pms_online_set", GENSET_ONLINE_SET, 2),
    ],
)
def test_genset_pms_starts_and_stops(name: str, expected: list, count: int) -> None:
    _, out = run_in_memory(SYSTEMS / f"{name}.yaml")
    assert run_clean_problems(out, residual_tol_pu=1e-6) == []
    assert genset_events(out) == expected
    assert out.summary["kpis"]["pms"]["gensets"]["main"] == {"starts": count, "stops": count}
    # Equal per-unit sharing (droop with equal gains, Thorat and Skjetne 2018 eq. 3) at 800 s.
    # Both methods compare the terminal output with the rating (not the air-gap power).
    p = [col(out, f"unit.genset{i}.ac.P_W")[800] for i in (1, 2, 3, 4)]
    assert p[0] == pytest.approx(p[1], rel=1e-9) and p[1] == pytest.approx(p[2], rel=1e-9)
    # The online capacity covers the load after every transition (no unserved power).
    assert out.summary["kpis"]["total_unserved_energy_kwh"] < 1e-9

"""Charging command through the BESS converter (control.charging; subsystems/bess_charge).

Hand calculation, first step: soc = 0.30, soc_ref = 0.80, k_charge = 1, p_charge_max_pu = 0.10
on S_ESS = 1 MVA:

    p_req = min(0.10, 1 * (0.80 - 0.30)) = 0.10 pu  ->  100 kW into the battery bus
    converter eta = 0.97 (efficiency axis at the LVDC port):  P_draw = 100 / 0.97 = 103.093 kW

The battery (balancing ESS_DC) absorbs exactly 100 kW; the DC link from MVDC supplies the
20 kW hotel load plus the draw.
"""

from __future__ import annotations

import pytest
from helpers import GENERIC_SCENARIOS, run_clean_problems, run_in_memory

SCENARIO = GENERIC_SCENARIOS / "subsystems" / "bess_charge.yaml"


def test_soc_charge_plan_first_step_hand_calculation() -> None:
    scenario, out = run_in_memory(SCENARIO)
    assert scenario.supervisor.type == "SocChargePlan"
    assert run_clean_problems(out) == []
    r = out.timeseries[0]
    draw = 100.0e3 / 0.97
    assert r["supervisor.bess_charge_draw_w"] == pytest.approx(draw, rel=1e-12)
    assert r["unit.lvdc_ess_conv.dc_out.P_W"] == pytest.approx(draw, rel=1e-12)
    assert r["unit.battery_pack.dc.P_W"] == pytest.approx(100.0e3, abs=1e-3)
    assert r["unit.sst_mvdc_lvdc.dc_out.P_W"] == pytest.approx(-(20.0e3 + draw), abs=1e-3)
    soc = [row["unit.battery_pack.soc"] for row in out.timeseries]
    assert all(b > a for a, b in zip(soc, soc[1:]))  # charging every step

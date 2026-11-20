"""Battery pack and DC/DC converter discharging into a DC bus (subsystems/bess_split)."""

from __future__ import annotations

from helpers import GENERIC_SCENARIOS, run_in_memory

SCENARIO = GENERIC_SCENARIOS / "subsystems" / "bess_split.yaml"


def test_bess_split_discharges_with_non_negative_losses() -> None:
    _, outputs = run_in_memory(SCENARIO)
    rows = outputs.timeseries
    assert len(rows) > 5

    soc = [float(r["unit.battery_pack.soc"]) for r in rows]
    assert soc[-1] < soc[0]  # discharging
    assert all(b <= a + 1e-12 for a, b in zip(soc, soc[1:]))  # monotonic

    loss_keys = [k for k in rows[0] if k.endswith(".p_loss_w")]
    assert loss_keys
    assert all(float(r[k]) >= -1e-6 for r in rows for k in loss_keys)

    # Both DC buses are balanced at the first step (later steps: see known issue in
    # test_subsystem_scenarios).
    assert abs(float(rows[0]["bus.ESS_DC.p_residual_pu"])) < 1e-5
    assert abs(float(rows[0]["bus.LVDC.p_residual_pu"])) < 1e-5

"""Battery pack and DC/DC converter discharging into a DC bus (subsystems/bess_split).

The DC link from MVDC is limited by its 40 kW source; the network balance reduces the DC link
delivery to what MVDC can supply and the BESS path carries the rest of the LVDC load (v0.1 left
an MVDC residual here).
"""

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

    loss_keys = [k for k in rows[0] if k.endswith(".P_loss_W")]
    assert loss_keys
    assert all(float(r[k]) >= -1e-6 for r in rows for k in loss_keys)

    for r in rows:
        for bus in ("MVDC", "LVDC", "ESS_DC"):
            assert abs(float(r[f"bus.{bus}.p_residual_pu"])) < 1e-9
        assert float(r["system.unserved_power_w"]) == 0.0
        # The source on MVDC is at its limit (0.02 pu of 2 MVA) and the DC link carries it.
        assert abs(float(r["unit.gen_mvdc.terminal.P_W"]) + 40_000.0) < 1e-3
        assert abs(float(r["unit.sst_mvdc_lvdc.dc_in.P_W"]) - 40_000.0) < 1e-3

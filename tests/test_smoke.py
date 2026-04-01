# from pathlib import Path
# import csv
# import json
# import subprocess
# import sys


# def test_cli_smoke(tmp_path: Path):
#     out_dir = tmp_path / "run"
#     scenario = Path("scenarios/smoke.yaml")

#     subprocess.check_call(
#         [sys.executable, "-m", "mcpowersimpy", str(scenario), "--out", str(out_dir)]
#     )

#     summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
#     assert summary["summary"]["scenario"] == "smoke"

#     ts_path = out_dir / "timeseries.csv"
#     assert ts_path.exists()

#     with ts_path.open("r", encoding="utf-8") as f:
#         rows = list(csv.DictReader(f))
#     assert len(rows) > 0

#     # residual should be ~0 because source == load in scenario
#     first = rows[0]
#     assert "setpoint.gen_mvdc.p_pu" in first
#     # converter metrics exist
#     assert "unit.sst_mvdc_lvdc.p_in_w" in first
#     assert "unit.sst_mvdc_lvdc.p_out_w" in first
#     assert "unit.sst_mvdc_lvdc.p_loss_w" in first

#     # load is served (residuals ~ 0 on both buses)
#     assert abs(float(first["bus.LVDC.p_residual_pu"])) < 1e-9
#     assert abs(float(first["bus.MVDC.p_residual_pu"])) < 1e-9

#     # losses are positive
#     assert float(first["unit.sst_mvdc_lvdc.p_loss_w"]) >= 0.0
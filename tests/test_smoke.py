from pathlib import Path
import csv
import json
import subprocess
import sys


def test_cli_smoke(tmp_path: Path):
    out_dir = tmp_path / "run"
    scenario = Path("scenarios/defaults.yaml")

    subprocess.check_call(
        [sys.executable, "-m", "mcpowersimpy", str(scenario), "--out", str(out_dir)]
    )

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["scenario"] == "defaults"

    ts_path = out_dir / "timeseries.csv"
    assert ts_path.exists()

    with ts_path.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 0

    # residual should be ~0 because source == load in scenario
    first = rows[0]
    assert "setpoint.gen1.p_pu" in first
    #assert abs(float(first["bus.LVDC.p_residual_w"])) < 1e-9
    assert abs(float(first["bus.LVDC.p_residual_pu"])) < 1e-12
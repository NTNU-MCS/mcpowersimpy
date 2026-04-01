from pathlib import Path
import csv
import subprocess
import sys


def test_bess_split_demo(tmp_path: Path):
    out_dir = tmp_path / "run"
    scenario = Path("scenarios/generic/bess_split_demo.yaml")

    subprocess.check_call([sys.executable, "-m", "mcpowersimpy", str(scenario), "--out", str(out_dir)])

    ts = out_dir / "timeseries.csv"
    with ts.open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 5

    soc0 = float(rows[0]["unit.battery_pack.soc"])
    socN = float(rows[-1]["unit.battery_pack.soc"])
    assert socN < soc0  # discharging

    # ESS and LVDC should be close to balanced
    assert abs(float(rows[0]["bus.ESS_DC.p_residual_pu"])) < 1e-5
    assert abs(float(rows[0]["bus.LVDC.p_residual_pu"])) < 1e-5
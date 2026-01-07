from pathlib import Path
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
    assert summary["run"]["scenario_name"] == "defaults"

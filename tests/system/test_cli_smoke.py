"""End-to-end CLI smoke test: run a scenario and check the exported artefacts."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from helpers import GENERIC_SCENARIOS

SCENARIO = GENERIC_SCENARIOS / "units" / "dc_link_converter.yaml"


def test_cli_smoke(tmp_path: Path) -> None:
    out_dir = tmp_path / "run"
    subprocess.check_call(
        [sys.executable, "-m", "mcpowersimpy", str(SCENARIO), "--out", str(out_dir)]
    )

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["summary"]["scenario"] == "dc_link_converter"

    with (out_dir / "timeseries.csv").open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) > 0

    first = rows[0]
    assert "setpoint.gen_mvdc.p_pu" in first
    for key in ("p_in_w", "p_out_w", "p_loss_w"):
        assert f"unit.sst_mvdc_lvdc.{key}" in first

    # Source equals load: both buses balanced, converter loss non-negative.
    assert abs(float(first["bus.LVDC.p_residual_pu"])) < 1e-9
    assert abs(float(first["bus.MVDC.p_residual_pu"])) < 1e-9
    assert float(first["unit.sst_mvdc_lvdc.p_loss_w"]) >= 0.0

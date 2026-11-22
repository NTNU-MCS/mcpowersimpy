"""End-to-end CLI smoke test: run a scenario and check the exported artefacts."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from helpers import GENERIC_SCENARIOS, LEGACY_GENERIC_SCENARIOS

SCENARIO = GENERIC_SCENARIOS / "units" / "dc_link_converter.yaml"


def _run(scenario: Path, out_dir: Path, *extra: str) -> tuple[dict, list[dict]]:
    subprocess.check_call(
        [sys.executable, "-m", "mcpowersimpy", str(scenario), "--out", str(out_dir), *extra]
    )
    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    with (out_dir / "timeseries.csv").open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return summary, rows


def test_cli_smoke(tmp_path: Path) -> None:
    summary, rows = _run(SCENARIO, tmp_path / "run")  # schema v1 file: v1 engine (auto)
    assert summary["summary"]["scenario"] == "dc_link_converter"
    assert summary["summary"]["engine"] == "v1"
    assert len(rows) > 0

    first = rows[0]
    for key in ("dc_in.P_W", "dc_out.P_W", "P_loss_W"):
        assert f"unit.sst_mvdc_lvdc.{key}" in first

    # Source equals load: both buses balanced, converter loss non-negative.
    assert abs(float(first["bus.LVDC.p_residual_pu"])) < 1e-9
    assert abs(float(first["bus.MVDC.p_residual_pu"])) < 1e-9
    assert float(first["unit.sst_mvdc_lvdc.P_loss_W"]) >= 0.0


def test_cli_smoke_v01_engine(tmp_path: Path) -> None:
    """The v0.1 engine on the v0.1 file (removed in WP1 step 7)."""
    legacy = LEGACY_GENERIC_SCENARIOS / "units" / "dc_link_converter.yaml"
    summary, rows = _run(legacy, tmp_path / "run", "--engine", "v0.1")
    assert summary["summary"]["scenario"] == "dc_link_converter"
    assert "setpoint.gen_mvdc.p_pu" in rows[0]
    assert float(rows[0]["unit.sst_mvdc_lvdc.p_loss_w"]) >= 0.0

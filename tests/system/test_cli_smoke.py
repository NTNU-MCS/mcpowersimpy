"""End-to-end CLI smoke test: run a scenario and check the exported artefacts."""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

from helpers import GENERIC_SCENARIOS

SCENARIO = GENERIC_SCENARIOS / "units" / "dc_link_converter.yaml"


def _cli(scenario: Path, out_dir: Path, *extra: str) -> None:
    subprocess.check_call(
        [sys.executable, "-m", "mcpowersimpy", str(scenario), "--out", str(out_dir), *extra]
    )


def test_cli_smoke(tmp_path: Path) -> None:
    import pandas as pd

    out_dir = tmp_path / "run"
    _cli(SCENARIO, out_dir)  # Parquet by default
    record = json.loads((out_dir / "run.json").read_text(encoding="utf-8"))
    assert record["scenario"]["name"] == "dc_link_converter"
    assert record["logging"]["file"] == "timeseries.parquet"
    df = pd.read_parquet(out_dir / "timeseries.parquet")
    assert len(df) == record["runtime"]["steps"]
    for key in ("dc_in.P_W", "dc_out.P_W", "P_loss_W"):
        assert f"unit.sst_mvdc_lvdc.{key}" in df.columns

    # Source equals load: both buses balanced, converter loss non-negative.
    assert abs(float(df["bus.LVDC.p_residual_pu"].iloc[0])) < 1e-9
    assert abs(float(df["bus.MVDC.p_residual_pu"].iloc[0])) < 1e-9
    assert float(df["unit.sst_mvdc_lvdc.P_loss_W"].min()) >= 0.0

    _cli(SCENARIO, tmp_path / "csv", "--format", "csv")
    with (tmp_path / "csv" / "timeseries.csv").open("r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == list(df.columns)


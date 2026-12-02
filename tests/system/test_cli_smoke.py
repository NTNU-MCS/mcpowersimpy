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


def test_cli_run_record_has_pms_events_and_bases(tmp_path: Path) -> None:
    """``run.json`` written by the command line holds the state-machine transitions
    (``pms_events``, package review WP4 W1) in the D4.2 Table 2 order and the bus bases."""
    from helpers import run_in_memory

    scenario = GENERIC_SCENARIOS / "systems" / "sst_gfm_start_stop.yaml"
    _cli(scenario, tmp_path / "run")
    record = json.loads((tmp_path / "run" / "run.json").read_text(encoding="utf-8"))
    _, out = run_in_memory(scenario)
    expected = json.loads(json.dumps(out.summary["pms_events"]))
    assert record["pms_events"] == expected and expected
    states = [e["to"] for e in record["pms_events"]]
    assert states[0] == "STARTING" and "RUN" in states
    assert states.index("RUN") < states.index("STOPPING") and states[-1] == "IDLE"
    doc = _document(scenario)
    seq = doc["pms"]["sequences"]["gfm"]
    for part in ("start", "stop"):  # steps entered in the scenario (D4.2 Table 2) order
        entered = [e["step"] for e in record["pms_events"] if e["cause"] == "enter"]
        entered = [n for n in entered if n in {s["name"] for s in seq[part]}]
        assert entered == [s["name"] for s in seq[part]]
    assert set(record["buses"]) == {b["name"] for b in doc["buses"]}
    for base in record["buses"].values():
        assert base["v_base_v"] > 0.0 and base["s_base_va"] > 0.0
        assert (base["f_base_hz"] is None) == (base["kind"] == "DC")


def _document(path: Path) -> dict:
    from mcpowersimpy.config.overlay import load_document

    return load_document(path)

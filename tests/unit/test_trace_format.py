"""Trace writer and sidecar (WP6 commit b; trace format v1, ``docs/modules/load_traces.md``)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest
from helpers import REPO_ROOT

from mcpowersimpy.cli import main
from mcpowersimpy.io.traces import meta_path, read_trace, sha256_file
from mcpowersimpy.loads.mission import MissionSpec, load_mission_spec, mission_trace, write_mission
from mcpowersimpy.loads.trace_format import PARQUET_META_KEY, write_trace

EXAMPLE = REPO_ROOT / "src/mcpowersimpy/share/templates/load_profile.mission.yaml"
INFO = {"quantity": "shaft_power", "unit": "W", "sample": "zoh"}


def _arrays() -> tuple[np.ndarray, dict[str, np.ndarray]]:
    rng = np.random.default_rng(7)
    t = np.cumsum(rng.uniform(0.1, 2.0, 50)) - 0.05
    return t, {"p_shaft_w": rng.uniform(0, 1e6, 50) / 3.0, "x": rng.normal(size=50)}


@pytest.mark.parametrize("suffix", [".csv", ".parquet"])
def test_round_trip_bit_for_bit(tmp_path: Path, suffix: str) -> None:
    t, cols = _arrays()
    info = {"p_shaft_w": INFO, "x": {"quantity": "other", "unit": "1", "sample": "point"}}
    path = tmp_path / f"tr{suffix}"
    meta = write_trace(path, t, cols, info, t_end_s=float(t[-1]) + 0.5)
    tr = read_trace(path, ["p_shaft_w", "x"])
    assert np.array_equal(tr.t_s, t)
    for k, v in cols.items():
        assert np.array_equal(tr.columns[k], v)
    assert tr.meta == meta
    assert meta["data_sha256"] == sha256_file(path)
    assert meta["data_file"] == path.name
    assert b"\r\n" not in meta_path(path).read_bytes()  # sidecar written with LF on all platforms
    assert meta["trace_version"] == 1
    assert meta["t_span_s"] == [float(t[0]), float(t[-1]) + 0.5]
    assert meta["dt_s"] is None
    assert set(meta["energy_kwh"]) == {"p_shaft_w"}
    e = math.fsum((cols["p_shaft_w"] * np.append(np.diff(t), 0.5)).tolist())
    assert meta["energy_kwh"]["p_shaft_w"] == pytest.approx(e / 3.6e6, rel=1e-15)
    if suffix == ".parquet":
        import pyarrow.parquet as pq

        emb = json.loads(pq.read_schema(path).metadata[PARQUET_META_KEY])
        assert emb == dict(meta, data_sha256=None)


def test_regular_dt_and_default_end(tmp_path: Path) -> None:
    t = np.arange(5) * 0.5
    meta = write_trace(tmp_path / "a.csv", t, {"p": np.ones(5)}, {"p": INFO})
    assert meta["dt_s"] == 0.5
    assert meta["t_span_s"] == [0.0, 2.0]
    assert meta["energy_kwh"]["p"] == pytest.approx(2.0 / 3.6e6, rel=1e-15)


@pytest.mark.parametrize(
    ("kwargs", "msg"),
    [
        ({"path": "a.txt"}, "unknown format"),
        ({"t_s": np.array([0.0, 0.0, 1.0])}, "strictly increasing"),
        ({"columns": {"p": np.array([0.0, np.nan, 1.0])}}, "not finite"),
        ({"columns": {"t_s": np.zeros(3)}}, "reserved"),
        ({"columns": {"q": np.zeros(3)}}, "lacks its info"),
        ({"info": {"p": {"quantity": "x", "unit": "W", "sample": "mean"}}}, "sample must"),
        ({"t_end_s": 1.0}, "before the last sample"),
        ({"columns": {"p": np.zeros(2)}}, "has"),
    ],
)
def test_writer_rejects(tmp_path: Path, kwargs: dict, msg: str) -> None:
    args = {
        "path": "a.csv",
        "t_s": np.array([0.0, 1.0, 2.0]),
        "columns": {"p": np.zeros(3)},
        "info": {"p": INFO},
    }
    args.update(kwargs)
    args["path"] = tmp_path / args["path"]
    t_end = args.pop("t_end_s", None)
    with pytest.raises(ValueError, match=msg):
        write_trace(args["path"], args["t_s"], args["columns"], args["info"], t_end_s=t_end)


def test_mission_regenerates_from_sidecar(tmp_path: Path) -> None:
    """The sidecar holds the full spec: the trace is rebuilt from it alone."""
    path = tmp_path / "m.parquet"
    meta = write_mission(load_mission_spec(EXAMPLE), path)
    again = mission_trace(MissionSpec.model_validate(meta["source"]["spec"]))
    tr = read_trace(path, list(again.columns))
    assert np.array_equal(tr.t_s, again.t_s)
    for k, v in again.columns.items():
        assert np.array_equal(tr.columns[k], v)
    assert meta["t_span_s"] == [0.0, again.t_end_s]
    total = math.fsum(s["energy_j"] for s in meta["source"]["segments"]) / 3.6e6
    assert meta["energy_kwh"]["p_shaft_w"] == pytest.approx(total, rel=1e-12)
    assert meta["columns"]["p_shaft_w_ps"] == INFO


def test_cli_trace_mission(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "sub" / "mission.csv"
    assert main(["trace", "mission", str(EXAMPLE), "--out", str(out)]) == 0
    assert out.is_file() and meta_path(out).is_file()
    assert "3091 rows" in capsys.readouterr().out

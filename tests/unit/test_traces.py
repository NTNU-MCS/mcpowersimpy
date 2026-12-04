"""WP6 commit (a): offline trace reading, time alignment and step means (``io/traces.py``).
Hand values in the comments; synthetic data only."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pytest

from mcpowersimpy.io.traces import Interpolant, meta_path, read_trace, zoh_energy_j


def write_csv(path: Path, header: str, rows: list[str]) -> Path:
    path.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
    return path


T3 = np.array([0.0, 10.0, 20.0])
P3 = np.array([100.0, 200.0, 300.0])


# -- point values and step means ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "hold_b", "hold_a", "a", "b", "mean"),
    [
        ("previous", True, True, 0.0, 10.0, 100.0),
        ("previous", True, True, 5.0, 15.0, 150.0),  # (5*100 + 5*200)/10
        ("previous", True, True, 15.0, 25.0, 250.0),  # (5*200 + 5*300)/10, last held
        ("previous", True, False, 15.0, 25.0, 100.0),  # (5*200 + 0)/10
        ("previous", True, True, -5.0, 5.0, 100.0),  # first held before
        ("previous", False, True, -5.0, 5.0, 50.0),  # (0 + 5*100)/10
        ("previous", True, True, 30.0, 40.0, 300.0),  # wholly after
        ("previous", True, True, -20.0, -10.0, 100.0),  # wholly before
        ("linear", True, True, 0.0, 10.0, 150.0),
        ("linear", True, True, 5.0, 15.0, 200.0),  # (5*175 + 5*225)/10
        ("linear", True, True, 15.0, 25.0, 287.5),  # (5*275 + 5*300)/10, last held
        ("linear", True, False, 15.0, 25.0, 137.5),  # (5*275 + 0)/10
    ],
)
def test_step_mean_hand_values(kind, hold_b, hold_a, a, b, mean) -> None:
    f = Interpolant(T3, P3, kind, hold_b, hold_a)
    assert f.mean(a, b) == pytest.approx(mean, rel=1e-15)


def test_window_over_full_middle_segments() -> None:
    t = np.array([0.0, 10.0, 20.0, 30.0])
    p = np.array([0.0, 100.0, 100.0, 0.0])
    # previous: (5*0 + 10*100 + 5*100)/20 = 75
    assert Interpolant(t, p, "previous").mean(5.0, 25.0) == pytest.approx(75.0, rel=1e-15)
    # linear: (5*75 + 10*100 + 5*75)/20 = 87.5
    assert Interpolant(t, p, "linear").mean(5.0, 25.0) == pytest.approx(87.5, rel=1e-15)


def test_mean_inside_a_held_segment_is_the_sample_itself() -> None:
    f = Interpolant(np.array([0.0, 0.3, 1.0]), np.array([0.1, 0.7, 0.2]), "previous")
    assert f.mean(0.4, 0.9) == 0.7  # exact, no division
    assert f.mean(0.5, 0.5) == f.at(0.5) == 0.7


def test_point_values_keep_the_v1_rule() -> None:
    f = Interpolant(T3, P3, "previous", hold_before=False, hold_after=False)
    assert [f.at(x) for x in (-1.0, 0.0, 9.999, 10.0, 20.0, 21.0)] == [0.0, 100, 100, 200, 300, 0]
    g = Interpolant(T3, P3, "linear")
    assert g.at(5.0) == 150.0 and g.at(-3.0) == 100.0 and g.at(25.0) == 300.0
    assert Interpolant(np.array([3.0]), np.array([7.0]), "linear", False, False).at(-9.0) == 7.0


def test_step_means_keep_the_trace_energy() -> None:
    rng = np.random.default_rng(6)
    t = np.cumsum(rng.uniform(0.05, 2.0, 400))
    t -= t[0]
    p = rng.uniform(0.0, 1e6, 400)
    f = Interpolant(t, p, "previous")
    dt = 0.7
    n = int(t[-1] // dt)
    e_steps = math.fsum(f.mean(k * dt, (k + 1) * dt) * dt for k in range(n))
    assert e_steps == pytest.approx(f.integral(0.0, n * dt), rel=1e-12)
    e_hand = math.fsum((p[:-1] * np.diff(t)).tolist())
    assert f.integral(0.0, float(t[-1])) == pytest.approx(e_hand, rel=1e-12)
    assert zoh_energy_j(t, p, 0.0) == pytest.approx(e_hand, rel=1e-15)


# -- reading ---------------------------------------------------------------------------------


def test_csv_and_parquet_read_the_same(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows = [f"{i * 0.5!r},{(i * 0.1) ** 3!r},{-i!r}" for i in range(50)]
    csv = write_csv(tmp_path / "x.csv", "t_s,p_w,q", rows)
    pq.write_table(
        pa.table(
            {
                "t_s": [i * 0.5 for i in range(50)],
                "p_w": [(i * 0.1) ** 3 for i in range(50)],
                "q": [float(-i) for i in range(50)],
            }
        ),
        tmp_path / "x.parquet",
    )
    a = read_trace(csv, ["p_w", "q"])
    b = read_trace(tmp_path / "x.parquet", ["p_w", "q"])
    assert np.array_equal(a.t_s, b.t_s)
    assert np.array_equal(a.columns["p_w"], b.columns["p_w"])
    assert np.array_equal(a.columns["q"], b.columns["q"])


def test_rows_are_sorted_and_time_scaled(tmp_path: Path) -> None:
    csv = write_csv(tmp_path / "x.csv", "t_min,p", ["2,20", "0,0", "1,10"])
    tr = read_trace(csv, ["p"], time_col="t_min", time_scale_to_s=60.0)
    assert tr.t_s.tolist() == [0.0, 60.0, 120.0] and tr.columns["p"].tolist() == [0, 10, 20]


def test_time_origin_first_sample(tmp_path: Path) -> None:
    csv = write_csv(tmp_path / "x.csv", "t_s,p", ["100.5,1", "101.5,2"])
    assert read_trace(csv, ["p"], time_origin="first_sample").t_s.tolist() == [0.0, 1.0]
    assert read_trace(csv, ["p"]).t_s.tolist() == [100.5, 101.5]


def test_iso8601_times(tmp_path: Path) -> None:
    csv = write_csv(
        tmp_path / "x.csv",
        "time,p",
        ["2026-01-01T00:00:10Z,2", "2026-01-01T01:00:05+01:00,1", "2026-01-01T00:01:00,3"],
    )
    tr = read_trace(csv, ["p"], time_col="time", time_format="iso8601")
    # 00:00:05Z (offset +01:00), 00:00:10Z, 00:01:00 (naive = UTC); origin the first sample
    assert tr.t_s.tolist() == [0.0, 5.0, 55.0] and tr.columns["p"].tolist() == [1, 2, 3]
    tr = read_trace(csv, ["p"], time_col="time", time_format="iso8601", t_start="2026-01-01")
    assert tr.t_s.tolist() == [5.0, 10.0, 60.0]


def test_parquet_timestamp_column(tmp_path: Path) -> None:
    import datetime as dtm

    import pyarrow as pa
    import pyarrow.parquet as pq

    t0 = dtm.datetime(2026, 1, 1, tzinfo=dtm.timezone.utc)
    ts = [t0 + dtm.timedelta(seconds=s) for s in (0.0, 0.5, 2.0)]
    pq.write_table(pa.table({"time": ts, "p": [1.0, 2.0, 3.0]}), tmp_path / "x.parquet")
    tr = read_trace(tmp_path / "x.parquet", ["p"], time_col="time", time_format="iso8601")
    assert tr.t_s.tolist() == [0.0, 0.5, 2.0]
    with pytest.raises(ValueError, match="timestamp"):
        read_trace(tmp_path / "x.parquet", ["p"], time_col="time")


@pytest.mark.parametrize(
    ("rows", "fragment"),
    [
        (["0,1", "0,2"], "strictly increase"),
        (["0,1", "1,nan"], "not finite at row 1"),
        (["0,1", "1,inf"], "not finite at row 1"),
        (["0,1", "1,"], "not finite at row 1"),
        ([], "no data rows"),
    ],
)
def test_bad_traces_are_rejected(tmp_path: Path, rows: list[str], fragment: str) -> None:
    csv = write_csv(tmp_path / "x.csv", "t_s,p", rows)
    with pytest.raises(ValueError, match=fragment):
        read_trace(csv, ["p"])


def test_missing_column_and_format(tmp_path: Path) -> None:
    csv = write_csv(tmp_path / "x.csv", "t_s,p", ["0,1"])
    with pytest.raises(ValueError, match=r"lacks \['q'\]"):
        read_trace(csv, ["q"])
    other = write_csv(tmp_path / "x.txt", "t_s,p", ["0,1"])
    with pytest.raises(ValueError, match="unknown format"):
        read_trace(other, ["p"])


def test_sidecar_is_attached(tmp_path: Path) -> None:
    csv = write_csv(tmp_path / "x.csv", "t_s,p", ["0,1", "1,2"])
    meta = {"trace_version": 1, "columns": {"p": {"quantity": "shaft_power", "sample": "zoh"}}}
    meta_path(csv).write_text(json.dumps(meta), encoding="utf-8")
    assert meta_path(csv).name == "x.meta.json"
    assert read_trace(csv, ["p"]).meta == meta

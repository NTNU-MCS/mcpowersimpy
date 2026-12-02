"""Time-series writers and readers (WP5 (a): package review S3 and S5)."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from mcpowersimpy.io.timeseries import TimeSeries
from mcpowersimpy.io.writers import (
    read_timeseries,
    read_timeseries_metadata,
    write_timeseries,
)


def _series(values: np.ndarray, names: list[str]) -> TimeSeries:
    ts = TimeSeries(names, len(values))
    for row in values:
        ts.append(dict(zip(names, row.tolist(), strict=True)))
    return ts


def _bits(a: np.ndarray) -> np.ndarray:
    """Bit patterns of the non-NaN entries (NaN compared separately)."""
    return a[~np.isnan(a)].view(np.int64)


def test_csv_round_trip_is_bit_identical(tmp_path: Path) -> None:
    rng = np.random.default_rng(5)
    names = ["k", "t_s", "a", "b", "c"]
    values = rng.standard_normal((400, 5)) * 10.0 ** rng.integers(-300, 300, (400, 5))
    values[:, 0] = np.arange(400)  # integer-looking column stays float64
    values[0, 2], values[1, 3], values[2, 4] = np.nan, np.inf, -np.inf
    values[3, 2], values[4, 2], values[5, 2] = 0.0, -0.0, 5e-324  # signed zero, subnormal
    values[6, 3] = 0.1 + 0.2  # needs all 17 digits
    path = write_timeseries(_series(values, names), tmp_path / "ts.csv", "csv")
    df = read_timeseries(path)
    assert list(df.columns) == names
    assert all(str(t) == "float64" for t in df.dtypes)
    back = df.to_numpy()
    np.testing.assert_array_equal(np.isnan(back), np.isnan(values))
    np.testing.assert_array_equal(_bits(back), _bits(values))


def test_parquet_metadata(tmp_path: Path) -> None:
    names = ["k", "t_s"]
    values = np.array([[0.0, 0.0], [1.0, 0.5]])
    meta = {"record_version": 2, "buses": {"B": {"kind": "DC", "v_base_v": 800.0}}}
    path = write_timeseries(_series(values, names), tmp_path / "ts.parquet", "parquet", meta)
    assert read_timeseries_metadata(path) == meta
    np.testing.assert_array_equal(read_timeseries(path).to_numpy(), values)
    plain = write_timeseries(_series(values, names), tmp_path / "plain.parquet", "parquet")
    assert read_timeseries_metadata(plain) is None
    csv = write_timeseries(_series(values, names), tmp_path / "ts.csv", "csv", meta)
    assert read_timeseries_metadata(csv) is None

"""Writers of v1 run outputs: time series (Parquet or CSV) and the run record (JSON).

Output folder of a run:

- ``timeseries.parquet`` (default) or ``timeseries.csv``: one column per channel (float64), one
  row per recorded step; CSV with full precision (17 significant digits), ``nan`` where a
  supervisor metric was not returned;
- ``run.json``: run record (``io.run_record``).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.io.run_record import build_run_record
from mcpowersimpy.io.timeseries import TimeSeries

FORMATS = ("parquet", "csv")


def write_timeseries(ts: TimeSeries, path: Path | str, fmt: str = "parquet") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    names = ts.names
    if fmt == "parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq

        table = pa.table({n: pa.array(ts.column(n), type=pa.float64()) for n in names})
        pq.write_table(table, path)
    elif fmt == "csv":
        data = np.column_stack([ts.column(n) for n in names]) if names else np.empty((0, 0))
        with path.open("w", encoding="utf-8", newline="\n") as f:
            f.write(",".join(names) + "\n")
            np.savetxt(f, data, delimiter=",", fmt="%.17g")
    else:
        raise ValueError(f"unknown time-series format '{fmt}' {list(FORMATS)}")
    return path


def read_timeseries(path: Path | str) -> Any:
    """Read a written time series into a pandas DataFrame."""
    import pandas as pd

    path = Path(path)
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    return pd.read_csv(path, float_precision="round_trip")


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if isinstance(obj, Path):
        return obj.as_posix()
    raise TypeError(f"not JSON serialisable: {type(obj).__name__}")


def _clean(obj: Any) -> Any:
    """Replace non-finite floats by None (strict JSON)."""
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def write_run(
    out_dir: Path | str,
    scenario: Any,
    outputs: Any,
    scenario_path: Path | str | None = None,
    fmt: str | None = None,
    wall_time_s: float | None = None,
) -> dict[str, Path]:
    """Write the time series and the run record of a v1 run; return the written paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = fmt or scenario.logging.format
    ts_path = write_timeseries(outputs.timeseries, out_dir / f"timeseries.{fmt}", fmt)
    record = build_run_record(
        scenario, outputs, scenario_path, wall_time_s, fmt, ts_path.name
    )
    run_path = out_dir / "run.json"
    run_path.write_text(
        json.dumps(_clean(record), indent=2, default=_json_default, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return {"timeseries": ts_path, "run": run_path}

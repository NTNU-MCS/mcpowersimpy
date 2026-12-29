"""Writers of v1 run outputs: time series (Parquet or CSV) and the run record (JSON).

Output folder of a run:

- ``timeseries.parquet`` (default) or ``timeseries.csv``: one column per channel (float64), one
  row per recorded step; CSV with full precision (17 significant digits), ``nan`` where a
  supervisor metric was not returned;
- ``run.json``: run record (``io.run_record``).

The Parquet file carries the schema metadata key ``mcpowersimpy`` (JSON): record version, dt,
decimation, the bus bases and the units (name, type, category), so the file is readable in pu or
SI on its own (D4.2 Sec. 3.4). Both formats are read back with ``read_timeseries`` (pyarrow;
correctly rounded, so a CSV value written with 17 significant digits round-trips exactly).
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


METADATA_KEY = b"mcpowersimpy"


def write_timeseries(
    ts: TimeSeries,
    path: Path | str,
    fmt: str = "parquet",
    metadata: dict[str, Any] | None = None,
) -> Path:
    """Write the time series; ``metadata`` (JSON-serializable) goes into the Parquet schema
    metadata under the key ``mcpowersimpy`` (ignored for CSV, whose metadata is ``run.json``)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    names = ts.names
    if fmt == "parquet":
        import pyarrow as pa
        import pyarrow.parquet as pq

        table = pa.table({n: pa.array(ts.column(n), type=pa.float64()) for n in names})
        if metadata is not None:
            meta = json.dumps(_clean(metadata), default=_json_default, allow_nan=False)
            table = table.replace_schema_metadata({METADATA_KEY: meta.encode("utf-8")})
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
    """Read a written time series into a pandas DataFrame with float64 columns.

    CSV is parsed by ``pyarrow.csv`` with every column typed float64 (``nan`` and empty fields
    become NaN, ``inf`` is kept); the parser is correctly rounded, so values written with 17
    significant digits are read back bit-identical (package review S5: no pandas
    ``float_precision``).
    """
    import pyarrow as pa

    path = Path(path)
    if path.suffix == ".parquet":
        import pyarrow.parquet as pq

        return pq.read_table(path).to_pandas()
    import pyarrow.csv as pacsv

    with path.open("r", encoding="utf-8") as f:
        header = f.readline().strip()
    names = header.split(",") if header else []
    table = pacsv.read_csv(
        path,
        convert_options=pacsv.ConvertOptions(
            column_types={n: pa.float64() for n in names},
            null_values=["", "nan", "NaN"],
            strings_can_be_null=False,
        ),
    )
    return table.to_pandas()


def read_timeseries_metadata(path: Path | str) -> dict[str, Any] | None:
    """The ``mcpowersimpy`` schema metadata of a Parquet time series (None if absent or CSV)."""
    path = Path(path)
    if path.suffix != ".parquet":
        return None
    import pyarrow.parquet as pq

    meta = pq.read_schema(path).metadata or {}
    raw = meta.get(METADATA_KEY)
    return json.loads(raw.decode("utf-8")) if raw is not None else None


def timeseries_metadata(record: dict[str, Any]) -> dict[str, Any]:
    """Subset of the run record stored with a Parquet time series."""
    return {
        "record_version": record["record_version"],
        "scenario": record["scenario"]["name"],
        "dt_s": record["runtime"]["dt_s"],
        "decimation": record["logging"].get("decimation", 1),
        "buses": record["buses"],
        "units": [
            {k: u[k] for k in ("name", "type", "category") if k in u} for u in record["units"]
        ],
    }


def _json_default(obj: Any) -> Any:
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if isinstance(obj, Path):
        return obj.as_posix()
    raise TypeError(f"not JSON serializable: {type(obj).__name__}")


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
    record = build_run_record(
        scenario, outputs, scenario_path, wall_time_s, fmt, f"timeseries.{fmt}"
    )
    ts_path = write_timeseries(
        outputs.timeseries, out_dir / f"timeseries.{fmt}", fmt, timeseries_metadata(record)
    )
    run_path = out_dir / "run.json"
    run_path.write_text(
        json.dumps(_clean(record), indent=2, default=_json_default, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return {"timeseries": ts_path, "run": run_path}

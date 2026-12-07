"""Trace writer: data file and sidecar, trace format version 1 (WP6; ``docs/modules/load_traces.md``).

``write_trace`` writes a time column ``t_s`` and float columns to CSV (shortest round-trip
decimal of every float, so a reader with correctly rounded parsing gets the same doubles) or
Parquet (float64; the sidecar is also stored in the schema metadata under
``mcpowersimpy.trace``), and the sidecar ``<stem>.meta.json``.

The trace spans [t_0, t_end]; the last sample is held up to ``t_end_s`` (default: the last
sample time). The sidecar records per power column (unit ``W``) the zero-order-hold energy

    E = sum_i p_i (t_{i+1} - t_i),  t_n = t_end,

and the SHA-256 of the data file.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.io.traces import TRACE_VERSION, meta_path, sha256_file, zoh_energy_j

_SAMPLE = ("zoh", "point")
PARQUET_META_KEY = b"mcpowersimpy.trace"


def _generator_default() -> dict[str, Any]:
    from mcpowersimpy import __version__

    return {"name": "mcpowersimpy", "version": __version__, "commit": None}


def _regular_dt(t: np.ndarray) -> float | None:
    if len(t) < 2:
        return None
    d = np.diff(t)
    if np.all(np.abs(d - d[0]) <= 1e-9 * abs(d[0])):
        return float(d[0])
    return None


def write_trace(
    path: Path | str,
    t_s: np.ndarray,
    columns: dict[str, np.ndarray],
    info: dict[str, dict[str, str]],
    *,
    t_end_s: float | None = None,
    source: dict[str, Any] | None = None,
    licence: str = "GPL-3.0-or-later",
    generator: dict[str, Any] | None = None,
    created_utc: str | None = None,
) -> dict[str, Any]:
    """Write ``path`` (``.csv`` or ``.parquet``) and its sidecar; return the sidecar dict.

    ``info`` gives per column ``{quantity, unit, sample}`` (``sample``: ``zoh`` or ``point``).
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in (".csv", ".parquet"):
        raise ValueError(f"trace '{path}': unknown format (expected .csv or .parquet)")
    t = np.asarray(t_s, dtype=float)
    if t.ndim != 1 or len(t) == 0:
        raise ValueError("trace needs a non-empty 1-D time vector")
    if not np.all(np.isfinite(t)) or (len(t) > 1 and np.any(np.diff(t) <= 0.0)):
        raise ValueError("trace times must be finite and strictly increasing")
    if "t_s" in columns:
        raise ValueError("column name 't_s' is reserved for the time column")
    cols: dict[str, np.ndarray] = {}
    for name, x in columns.items():
        a = np.asarray(x, dtype=float)
        if a.shape != t.shape:
            raise ValueError(f"column '{name}' has {a.shape}, time has {t.shape}")
        if not np.all(np.isfinite(a)):
            raise ValueError(f"column '{name}' is not finite")
        if name not in info:
            raise ValueError(f"column '{name}' lacks its info (quantity, unit, sample)")
        if info[name].get("sample") not in _SAMPLE:
            raise ValueError(f"column '{name}': sample must be one of {_SAMPLE}")
        cols[name] = a
    t_end = float(t[-1]) if t_end_s is None else float(t_end_s)
    if not math.isfinite(t_end) or t_end < t[-1]:
        raise ValueError(f"t_end_s {t_end} is before the last sample {t[-1]}")

    meta: dict[str, Any] = {
        "trace_version": TRACE_VERSION,
        "created_utc": created_utc
        or datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "generator": generator or _generator_default(),
        "data_file": path.name,
        "data_sha256": None,
        "time": {"column": "t_s", "unit": "s"},
        "columns": {n: dict(info[n]) for n in cols},
        "t_span_s": [float(t[0]), t_end],
        "dt_s": _regular_dt(t),
        "rows": len(t),
        "energy_kwh": {
            n: zoh_energy_j(t, a, t_end - float(t[-1])) / 3.6e6
            for n, a in cols.items()
            if info[n].get("unit") == "W"
        },
        "licence": licence,
        "source": source or {},
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    if suffix == ".csv":
        names = ["t_s", *cols]
        with path.open("w", encoding="utf-8", newline="\n") as f:
            f.write(",".join(names) + "\n")
            arrays = [t, *cols.values()]
            for i in range(len(t)):
                f.write(",".join(repr(float(a[i])) for a in arrays) + "\n")
    else:
        import pyarrow as pa
        import pyarrow.parquet as pq

        table = pa.table(
            {"t_s": pa.array(t, pa.float64())}
            | {n: pa.array(a, pa.float64()) for n, a in cols.items()}
        )
        embedded = dict(meta, data_sha256=None)
        table = table.replace_schema_metadata({PARQUET_META_KEY: json.dumps(embedded).encode()})
        pq.write_table(table, path)
    meta["data_sha256"] = sha256_file(path)
    # LF on every platform (as the CSV writer), so the sidecar bytes do not depend on the OS.
    meta_path(path).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    return meta

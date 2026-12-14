"""Offline load traces: reading, time alignment and resampling (WP6; D4.2 Sec. 4.7, 6.5).

A trace is a time-stamped table (CSV or Parquet) of a load quantity: electrical power, shaft
power, or shaft torque and speed (``docs/modules/load_traces.md``). This module has no
dependency on any external load model.

Time: ``time_format`` ``seconds`` (numeric column times ``time_scale_to_s``) or ``iso8601``
(ISO-8601 strings, naive times taken as UTC, or a Parquet timestamp column; seconds from
``t_start`` or the first sample). ``time_origin`` ``first_sample`` subtracts the first time.

Interpolant f(t) of samples (t_i, p_i), i = 0..n-1, t strictly increasing:

    previous (zero-order hold): f(t) = p_i for t_i <= t < t_{i+1}, f(t_{n-1}) = p_{n-1}
    linear:                     f(t) = p_i + (p_{i+1} - p_i)(t - t_i)/(t_{i+1} - t_i)

outside [t_0, t_{n-1}] f holds the end value (or is 0 when the hold flag is off); one sample is
a constant. Step mean over [a, b] (b > a):

    mean(a, b) = (1/(b - a)) int_a^b f(t) dt

evaluated exactly (segment by segment, no cumulative sums), so a trace held by ``previous``
and averaged over the simulation steps keeps its energy over the run window to rounding.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

import numpy as np

TRACE_VERSION = 1
Interpolation = Literal["previous", "linear"]


def meta_path(path: Path | str) -> Path:
    """Sidecar of a trace file: ``<stem>.meta.json`` next to it."""
    p = Path(path)
    return p.with_name(p.stem + ".meta.json")


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass(frozen=True)
class Trace:
    """Sorted sample times (s) and float columns of a trace file."""

    t_s: np.ndarray
    columns: dict[str, np.ndarray]
    path: Path | None = None
    meta: dict[str, Any] | None = field(default=None, compare=False)


def _parse_iso(value: str) -> datetime:
    s = value.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    d = datetime.fromisoformat(s)
    return d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d


def _iso_seconds(values: list[datetime], origin: datetime | None) -> np.ndarray:
    o = origin if origin is not None else min(values)
    return np.array([(v - o).total_seconds() for v in values], dtype=float)


def _read_table(path: Path, numeric: list[str], time_col: str, iso: bool) -> Any:
    import pyarrow as pa

    if path.suffix.lower() == ".parquet":
        import pyarrow.parquet as pq

        names = pq.read_schema(path).names
        missing = [c for c in [time_col, *numeric] if c not in names]
        if missing:
            raise ValueError(f"trace '{path}' lacks {missing}")
        return pq.read_table(path, columns=list(dict.fromkeys([time_col, *numeric])))
    if path.suffix.lower() != ".csv":
        raise ValueError(f"trace '{path}': unknown format (expected .csv or .parquet)")
    import pyarrow.csv as pacsv

    with path.open("r", encoding="utf-8") as f:
        header = f.readline().strip()
    names = [n.strip() for n in header.split(",")] if header else []
    missing = [c for c in [time_col, *numeric] if c not in names]
    if missing:
        raise ValueError(f"trace '{path}' lacks {missing}")
    types = {c: pa.float64() for c in numeric}
    types[time_col] = pa.string() if iso else pa.float64()
    return pacsv.read_csv(
        path,
        convert_options=pacsv.ConvertOptions(
            column_types=types,
            include_columns=list(dict.fromkeys([time_col, *numeric])),
            strings_can_be_null=False,
        ),
    )


def read_trace(
    path: Path | str,
    columns: list[str],
    *,
    time_col: str = "t_s",
    time_format: Literal["seconds", "iso8601"] = "seconds",
    time_scale_to_s: float = 1.0,
    time_origin: Literal["absolute", "first_sample"] = "absolute",
    t_start: str | None = None,
) -> Trace:
    """Read ``columns`` and the time column of a CSV or Parquet trace.

    Rows are sorted by time (stable); duplicate times and non-finite values are errors.
    The sidecar ``<stem>.meta.json`` is attached as ``meta`` when present.
    """
    path = Path(path)
    iso = time_format == "iso8601"
    table = _read_table(path, list(dict.fromkeys(columns)), time_col, iso)
    if table.num_rows == 0:
        raise ValueError(f"trace '{path}' has no data rows")
    tcol = table.column(time_col)
    import pyarrow as pa

    if iso:
        if pa.types.is_timestamp(tcol.type):
            ns = tcol.cast(pa.timestamp("ns", tz="UTC")).cast(pa.int64()).to_numpy()
            o = _parse_iso(t_start) if t_start is not None else None
            o_ns = int(o.timestamp() * 1e9) if o is not None else int(ns.min())
            t = (ns - o_ns).astype(float) / 1.0e9
        else:
            vals = [_parse_iso(str(v)) for v in tcol.to_pylist()]
            t = _iso_seconds(vals, _parse_iso(t_start) if t_start is not None else None)
    else:
        if pa.types.is_timestamp(tcol.type):
            raise ValueError(f"trace '{path}': time column is a timestamp; use iso8601")
        t = tcol.cast(pa.float64()).to_numpy(zero_copy_only=False) * time_scale_to_s
    data: dict[str, np.ndarray] = {}
    for c in dict.fromkeys(columns):
        x = table.column(c).cast(pa.float64()).to_numpy(zero_copy_only=False).astype(float)
        bad = np.flatnonzero(~np.isfinite(x))
        if bad.size:
            raise ValueError(f"trace '{path}': column '{c}' is not finite at row {int(bad[0])}")
        data[c] = x
    t = np.asarray(t, dtype=float)
    bad = np.flatnonzero(~np.isfinite(t))
    if bad.size:
        raise ValueError(f"trace '{path}': time is not finite at row {int(bad[0])}")
    order = np.argsort(t, kind="stable")
    t = t[order]
    data = {c: x[order] for c, x in data.items()}
    if len(t) > 1 and np.any(np.diff(t) <= 0.0):
        i = int(np.flatnonzero(np.diff(t) <= 0.0)[0])
        raise ValueError(f"trace '{path}': times must strictly increase (duplicate at {t[i]} s)")
    if time_origin == "first_sample" and not iso:
        t = t - t[0]
    mp = meta_path(path)
    meta = json.loads(mp.read_text(encoding="utf-8")) if mp.is_file() else None
    return Trace(t, data, path, meta)


class Interpolant:
    """Point values and exact step means of a sampled signal (module docstring)."""

    def __init__(
        self,
        t_s: np.ndarray,
        values: np.ndarray,
        kind: Interpolation = "previous",
        hold_before: bool = True,
        hold_after: bool = True,
    ) -> None:
        self.t = np.asarray(t_s, dtype=float)
        self.p = np.asarray(values, dtype=float)
        if self.t.shape != self.p.shape or self.t.ndim != 1 or len(self.t) == 0:
            raise ValueError("interpolant needs equal-length 1-D times and values")
        self.kind = kind
        self.hold_before = hold_before
        self.hold_after = hold_after
        n = len(self.t)
        self.before = float(self.p[0]) if hold_before else 0.0
        self.after = float(self.p[-1]) if hold_after else 0.0
        if n > 1:
            dt = np.diff(self.t)
            if kind == "linear":
                self.seg = 0.5 * (self.p[:-1] + self.p[1:]) * dt
            else:
                self.seg = self.p[:-1] * dt
        else:
            self.seg = np.zeros(0)

    def at(self, t: float) -> float:
        """Point value f(t) (the reference-model ``TimeSeriesLoad`` rule)."""
        ts, ps = self.t, self.p
        if len(ts) == 1:
            return float(ps[0])
        if self.kind == "linear":
            if (t < ts[0] and not self.hold_before) or (t > ts[-1] and not self.hold_after):
                return 0.0
            return float(np.interp(t, ts, ps, left=ps[0], right=ps[-1]))
        if t < ts[0]:
            return self.before
        if t > ts[-1]:
            return self.after
        idx = int(np.searchsorted(ts, t, side="right") - 1)
        return float(ps[max(0, min(idx, len(ps) - 1))])

    def _inner(self, i: int, a: float, b: float) -> float:
        """Integral over [a, b] inside segment i (t_i <= a <= b <= t_{i+1})."""
        if self.kind == "linear":
            ti, t1 = self.t[i], self.t[i + 1]
            pi, p1 = self.p[i], self.p[i + 1]
            s = (p1 - pi) / (t1 - ti)
            return float((b - a) * (pi + s * (0.5 * (a + b) - ti)))
        return float(self.p[i] * (b - a))

    def integral(self, a: float, b: float) -> float:
        """int_a^b f(t) dt for b >= a."""
        if b <= a:
            return 0.0
        ts = self.t
        n = len(ts)
        if n == 1:
            return float(self.p[0]) * (b - a)
        total = 0.0
        t0, tn = float(ts[0]), float(ts[-1])
        if a < t0:
            total += self.before * (min(b, t0) - a)
        if b > tn:
            total += self.after * (b - max(a, tn))
        lo, hi = max(a, t0), min(b, tn)
        if hi > lo:
            i = int(np.searchsorted(ts, lo, side="right") - 1)
            j = int(np.searchsorted(ts, hi, side="left") - 1)
            i = max(0, min(i, n - 2))
            j = max(0, min(j, n - 2))
            if i == j:
                total += self._inner(i, lo, hi)
            else:
                total += self._inner(i, lo, float(ts[i + 1]))
                if j > i + 1:
                    total += float(np.sum(self.seg[i + 1 : j]))
                total += self._inner(j, float(ts[j]), hi)
        return total

    def mean(self, a: float, b: float) -> float:
        """Mean of f over [a, b]; the point value at a when b <= a."""
        if b <= a:
            return self.at(a)
        ts = self.t
        if len(ts) == 1:
            return float(self.p[0])
        if a >= ts[-1]:
            return self.after
        if b <= ts[0]:
            return self.before
        if self.kind == "previous" and ts[0] <= a:
            # whole window inside one held segment: the sample itself (no rounding)
            i = int(np.searchsorted(ts, a, side="right") - 1)
            if b <= ts[i + 1]:
                return float(self.p[i])
        return self.integral(a, b) / (b - a)


def zoh_energy_j(t_s: np.ndarray, p_w: np.ndarray, last_dt_s: float) -> float:
    """Energy of zero-order-hold samples, the last held for ``last_dt_s`` (J)."""
    t = np.asarray(t_s, dtype=float)
    p = np.asarray(p_w, dtype=float)
    dt = np.append(np.diff(t), last_dt_s)
    return math.fsum((p * dt).tolist())

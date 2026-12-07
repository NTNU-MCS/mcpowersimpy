"""Time-series load from an offline trace (v1 contract; WP6 trace import, D4.2 Sec. 4.7, 6.5).

Port ``terminal`` (kind follows the bus). Follower (mode ``P``). The trace (CSV or Parquet,
``io/traces.py``) holds the load quantity ``q``:

    electrical:    q = P_e      (``p_col``, or the sum of ``p_cols``)
    shaft_power:   q = P_shaft  (``p_col`` / ``p_cols``)
    torque_speed:  q = P_shaft = tau omega per sample (``torque_col``, ``speed_col``; omega in
                   rad/s or r/min), negative values (regeneration) clipped to 0

Each column is scaled by ``power_scale_to_w``; time by ``time_scale_to_s`` (or ISO-8601), with
``time_origin`` and ``t_offset_s``. On step k (time t_k, step dt):

    q_k = max(0, clip(p_scale Q(t_k - t_offset_s) + p_bias_w, p_min_w, p_max_w))

with Q the interpolant (``previous`` = hold, or ``linear``) evaluated at the point
(``resample: point``, the v1.0 rule) or averaged over [t_k, t_k + dt] (``step_mean``, exact),
held or zero outside the trace. The electrical demand is P_dem = q_k for ``electrical`` and
P_dem = chain^-1(q_k) for shaft quantities (``plant/drive_chain.py``). The solver saturates it
(D4.2 p_prop,cons = sat(p_prop,dem, p_min, p_max), with time-varying caps from commanded limits
and shedding); P_unserved = max(0, P_dem - P_terminal). With a drive, P_useful = P_shaft(
P_terminal), P_int = -P_useful, P_loss = P_terminal - P_shaft (D4.2 drive loss); a shaft demand
served in full gives P_shaft = q_k exactly. ``docs/modules/time_series_load.md``,
``docs/modules/load_traces.md``.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortSpec,
    StepContext,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.core.resources import register_provenance
from mcpowersimpy.io.traces import Interpolant, meta_path, read_trace
from mcpowersimpy.plant.common import INF, DriveConsumer
from mcpowersimpy.plant.efficiency_config import DriveEfficiencySpec, DriveStageSpec

RPM_TO_RAD_S = 2.0 * math.pi / 60.0


class TimeSeriesLoadParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    file: DataFile
    time_col: str = "t_s"
    time_format: Literal["seconds", "iso8601"] = "seconds"
    time_origin: Literal["absolute", "first_sample"] = "absolute"
    t_start: str | None = None
    quantity: Literal["electrical", "shaft_power", "torque_speed"] = "electrical"
    p_col: str | None = None
    p_cols: list[str] | None = None
    torque_col: str | None = None
    speed_col: str | None = None
    speed_unit: Literal["rad_s", "rpm"] = "rad_s"
    interpolation: Literal["previous", "hold", "linear"] = "previous"
    resample: Literal["point", "step_mean"] = "point"
    coverage: Literal["warn", "error", "ignore"] = "warn"
    time_scale_to_s: float = Field(1.0, gt=0.0)
    power_scale_to_w: float = 1.0
    t_offset_s: float = 0.0
    p_scale: float = 1.0
    p_bias_w: float = 0.0
    hold_before_start: bool = True
    hold_after_end: bool = True
    p_min_w: float | None = None
    p_max_w: float | None = None
    drive_efficiency: DriveEfficiencySpec | None = None
    drive_chain: list[DriveStageSpec] | None = Field(None, min_length=1)
    drive_rating_w: float | None = Field(None, gt=0.0)

    @model_validator(mode="after")
    def _columns(self) -> TimeSeriesLoadParams:
        if self.quantity == "torque_speed":
            if self.torque_col is None or self.speed_col is None:
                raise ValueError("quantity torque_speed needs torque_col and speed_col")
            if self.p_col is not None or self.p_cols is not None:
                raise ValueError("quantity torque_speed takes torque_col and speed_col, not p_col")
        elif self.torque_col is not None or self.speed_col is not None:
            raise ValueError(
                f"torque_col and speed_col need quantity torque_speed ({self.quantity})"
            )
        if self.quantity != "electrical" and self.drive_efficiency is None and not self.drive_chain:
            raise ValueError(
                f"quantity {self.quantity} needs a drive (drive_efficiency or drive_chain; an "
                "ideal drive is {type: constant, eta: 1.0})"
            )
        if self.drive_efficiency is not None and self.drive_chain:
            raise ValueError("give drive_efficiency or drive_chain, not both")
        if self.time_format == "seconds" and self.t_start is not None:
            raise ValueError("t_start needs time_format iso8601")
        return self


@register_unit(TimeSeriesLoadParams)
class TimeSeriesLoad(DriveConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P
    accepts_reference = False  # demand from the profile; references are rejected
    kpi_channels = ("P_demand_W",)
    extra_channels = ("P_demand_W",)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = TimeSeriesLoadParams.model_validate(self.params)
        self.setup_drive(c.drive_efficiency, c.drive_rating_w, c.drive_chain)
        self.shaft = c.quantity != "electrical"
        shaft_ch = ("P_shaft_demand_W", "P_shaft_unserved_W") if self.shaft else ()
        self.extra_channels = ("P_demand_W", *shaft_ch, *self.drive_channels())  # type: ignore[misc]
        path = Path(c.file)
        kind = (
            "time_series_load_parquet"
            if path.suffix.lower() == ".parquet"
            else "time_series_load_csv"
        )
        register_provenance(self.provenance, path, kind=kind)
        mp = meta_path(path)
        if mp.is_file():
            register_provenance(self.provenance, mp, kind="trace_meta")
        if c.quantity == "torque_speed":
            cols = [c.torque_col, c.speed_col]
        else:
            cols = c.p_cols if c.p_cols is not None else [c.p_col or "p_w"]
        trace = read_trace(
            path,
            cols,  # type: ignore[arg-type]
            time_col=c.time_col,
            time_format=c.time_format,
            time_scale_to_s=c.time_scale_to_s,
            time_origin=c.time_origin,
            t_start=c.t_start,
        )
        if c.quantity == "torque_speed":
            w = trace.columns[c.speed_col]  # type: ignore[index]
            if c.speed_unit == "rpm":
                w = w * RPM_TO_RAD_S
            raw = trace.columns[c.torque_col] * w * c.power_scale_to_w  # type: ignore[index]
            self.negative_clipped_j = float(
                Interpolant(trace.t_s, np.maximum(-raw, 0.0), "previous").integral(
                    float(trace.t_s[0]), float(trace.t_s[-1])
                )
            )
            powers = np.maximum(raw, 0.0)
        else:
            total = 0.0
            for col in cols:
                total = total + trace.columns[col]  # type: ignore[index]
            powers = np.asarray(total, dtype=float) * c.power_scale_to_w
            self.negative_clipped_j = 0.0
        self.times_s = trace.t_s
        self.powers_w = powers
        self.trace_meta = trace.meta
        kind_i = "linear" if c.interpolation == "linear" else "previous"
        self._interp = Interpolant(
            self.times_s, self.powers_w, kind_i, c.hold_before_start, c.hold_after_end
        )
        self._check_sidecar(kind_i)
        self._step_cache: tuple[float, float, float, float] | None = None
        self._run_dt_s: float | None = None

    # -- trace evaluation -------------------------------------------------------------------------

    def _check_sidecar(self, kind: str) -> None:
        meta = self.trace_meta or {}
        cols = meta.get("columns", {}) if isinstance(meta, dict) else {}
        names = [self.cfg.p_col] if self.cfg.p_col else (self.cfg.p_cols or [])
        for n in names:
            sample = (cols.get(n) or {}).get("sample")
            if sample == "zoh" and kind == "linear":
                warnings.warn(
                    f"TimeSeriesLoad '{self.name}': column '{n}' is zero-order-hold samples "
                    "(sidecar) but is interpolated linearly",
                    stacklevel=2,
                )
            elif sample == "point" and kind == "previous" and self.cfg.resample == "step_mean":
                warnings.warn(
                    f"TimeSeriesLoad '{self.name}': column '{n}' is point samples (sidecar) but "
                    "is held (previous)",
                    stacklevel=2,
                )

    def quantity_w(self, t_s: float, dt_s: float | None = None) -> float:
        """Trace quantity q (W) at t_s, or its mean over [t_s, t_s + dt_s] with ``step_mean``."""
        c = self.cfg
        tq = t_s - c.t_offset_s
        if c.resample == "step_mean" and dt_s is not None and dt_s > 0.0:
            p = self._interp.mean(tq, tq + dt_s)
        else:
            p = self._interp.at(tq)
        p = c.p_scale * p + c.p_bias_w
        if c.p_min_w is not None:
            p = max(c.p_min_w, p)
        if c.p_max_w is not None:
            p = min(c.p_max_w, p)
        return max(0.0, p)

    def _demand(
        self, t_s: float, dt_s: float | None, ctx: StepContext | None
    ) -> tuple[float, float]:
        """(electrical demand, shaft demand or nan) at t_s."""
        q = self.quantity_w(t_s, dt_s)
        if not self.shaft:
            return q, math.nan
        return self.drive_electrical(q, ctx), q

    def demand_w(self, t_s: float, dt_s: float | None = None) -> float:
        """Electrical demand P_dem (W) at t_s (bus-referred; shaft quantities through the chain)."""
        return self._demand(t_s, dt_s, None)[0]

    def _step(self, ctx: StepContext) -> tuple[float, float]:
        sc = self._step_cache
        if sc is not None and sc[0] == ctx.t_s and sc[1] == ctx.dt_s:
            p_e, p_sh = sc[2], sc[3]
        else:
            p_e, p_sh = self._demand(ctx.t_s, ctx.dt_s, ctx)
            self._step_cache = (ctx.t_s, ctx.dt_s, p_e, p_sh)
        self.set_shaft_demand(p_e if self.shaft else None, p_sh if self.shaft else None)
        return p_e, p_sh

    def trace_window_s(self) -> tuple[float, float]:
        """Time span covered by the trace in run time: [t_0, t_{n-1}] shifted by ``t_offset_s``;
        held samples (``previous``) cover one more sample spacing after the last sample."""
        t0 = float(self.times_s[0]) + self.cfg.t_offset_s
        t1 = float(self.times_s[-1]) + self.cfg.t_offset_s
        if self.cfg.interpolation != "linear" and len(self.times_s) > 1:
            t1 += float(self.times_s[-1] - self.times_s[-2])
        return t0, t1

    def bind_run(self, dt_s: float, steps: int, buses=None) -> None:  # type: ignore[override]
        """Coverage check of the run horizon [0, steps dt] against the trace (``coverage``)."""
        super().bind_run(dt_s, steps, buses)
        self._run_dt_s = dt_s
        mode = self.cfg.coverage
        if mode == "ignore" or len(self.times_s) < 2:
            return
        horizon = steps * dt_s
        if self.cfg.resample == "point":
            horizon = (steps - 1) * dt_s  # the last point evaluated
        t0, t1 = self.trace_window_s()
        tol = 1e-9 * max(1.0, abs(horizon))
        if t0 > tol or horizon > t1 + tol:
            msg = (
                f"TimeSeriesLoad '{self.name}': run [0, {horizon}] s exceeds the trace "
                f"[{t0}, {t1}] s (values are held or zero outside)"
            )
            if mode == "error":
                raise ValueError(msg)
            warnings.warn(msg, stacklevel=2)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"terminal": PortCapability(0.0, self._step(ctx)[0], -INF, INF)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(self._step(ctx)[0])

    def forecast_p_w(self, t_s):  # type: ignore[override]
        """The trace itself (electrical demand at each time). With ``step_mean`` the mean is
        taken over the forecast grid spacing (the run step for a single time)."""
        t = np.asarray(t_s, dtype=float)
        step = None
        if self.cfg.resample == "step_mean":
            step = float(t[1] - t[0]) if len(t) > 1 else self._run_dt_s
        return np.array([self.demand_w(float(x), step) for x in t])

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        demand, p_sh_dem = self._step(ctx)
        metrics = self.drive_metrics(ctx, flows, demand)
        extra = {"P_demand_W": demand, **metrics}
        if self.shaft:
            on = self.is_running and self.mode not in (Mode.OFF, Mode.STANDBY)
            extra["P_shaft_demand_W"] = p_sh_dem
            extra["P_shaft_unserved_W"] = max(0.0, p_sh_dem - metrics["P_shaft_W"]) if on else 0.0
        return self.finish_metrics(ctx, flows, extra)

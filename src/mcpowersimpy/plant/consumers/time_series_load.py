"""Time-series active-power load (v1 contract).

Port ``terminal`` (kind follows the bus). Follower (mode ``P``) with reference

    P_demand(t) = max(0, clip(p_scale * P_csv(t - t_offset_s) + p_bias_w, p_min_w, p_max_w))

where P_csv is the CSV power (``p_col``, or the sum of ``p_cols``) times ``power_scale_to_w``
at CSV time times ``time_scale_to_s``, interpolated ``previous`` (zero-order hold) or
``linear``, held or zero outside the profile. P_terminal = P_demand unless shed; all of it is
useful power: P_int = -P_terminal, P_loss = 0. Equations unchanged from v0.1:
``docs/modules/time_series_load.md``.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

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
from mcpowersimpy.plant.common import INF, IdealConsumer


class TimeSeriesLoadParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    file: DataFile
    time_col: str = "t_s"
    p_col: str | None = None
    p_cols: list[str] | None = None
    interpolation: Literal["previous", "linear"] = "previous"
    time_scale_to_s: float = Field(1.0, gt=0.0)
    power_scale_to_w: float = 1.0
    t_offset_s: float = 0.0
    p_scale: float = 1.0
    p_bias_w: float = 0.0
    hold_before_start: bool = True
    hold_after_end: bool = True
    p_min_w: float | None = None
    p_max_w: float | None = None


@register_unit(TimeSeriesLoadParams)
class TimeSeriesLoad(IdealConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P
    kpi_channels = ("P_demand_W",)
    extra_channels = ("P_demand_W",)

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = TimeSeriesLoadParams.model_validate(self.params)
        cols = c.p_cols if c.p_cols is not None else [c.p_col or "p_w"]
        path = Path(c.file)
        register_provenance(self.provenance, path, kind="time_series_load_csv")
        times, powers = [], []
        with path.open("r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            names = reader.fieldnames or []
            missing = [col for col in [c.time_col, *cols] if col not in names]
            if missing:
                raise ValueError(f"TimeSeriesLoad '{self.name}': CSV '{path}' lacks {missing}")
            for row in reader:
                times.append(float(row[c.time_col]) * c.time_scale_to_s)
                powers.append(sum(float(row[col]) for col in cols) * c.power_scale_to_w)
        if not times:
            raise ValueError(f"TimeSeriesLoad '{self.name}': CSV '{path}' has no data rows")
        order = np.argsort(times, kind="stable")
        self.times_s = np.asarray(times, dtype=float)[order]
        self.powers_w = np.asarray(powers, dtype=float)[order]
        if len(self.times_s) > 1 and np.any(np.diff(self.times_s) <= 0.0):
            raise ValueError(f"TimeSeriesLoad '{self.name}': times must strictly increase")

    def demand_w(self, t_s: float) -> float:
        c = self.cfg
        ts, ps = self.times_s, self.powers_w
        tq = t_s - c.t_offset_s
        if len(ts) == 1:
            p = float(ps[0])
        elif c.interpolation == "linear":
            if (tq < ts[0] and not c.hold_before_start) or (tq > ts[-1] and not c.hold_after_end):
                p = 0.0
            else:
                p = float(np.interp(tq, ts, ps, left=ps[0], right=ps[-1]))
        elif tq < ts[0]:
            p = float(ps[0]) if c.hold_before_start else 0.0
        elif tq > ts[-1]:
            p = float(ps[-1]) if c.hold_after_end else 0.0
        else:
            idx = int(np.searchsorted(ts, tq, side="right") - 1)
            p = float(ps[max(0, min(idx, len(ps) - 1))])
        p = c.p_scale * p + c.p_bias_w
        if c.p_min_w is not None:
            p = max(c.p_min_w, p)
        if c.p_max_w is not None:
            p = min(c.p_max_w, p)
        return max(0.0, p)

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"terminal": PortCapability(0.0, self.demand_w(ctx.t_s), -INF, INF)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(self.demand_w(ctx.t_s))

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        return self.finish_metrics(ctx, flows, {"P_demand_W": self.demand_w(ctx.t_s)})

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

import numpy as np

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.resources import resolve_data_path, register_provenance


class TimeSeriesLoad(Unit):
    """
    Time-series active-power load.

    Sign convention:
      - positive p_w in the CSV means consumed load power
      - the module injects -p_w into the connected bus

    Supported interpolation:
      - previous: zero-order hold
      - linear: linear interpolation

    Supported CSV formats:
      1) Single power column:
         t_s,p_w

      2) Multiple power columns summed:
         t_s,p_prop_w,p_hotel_w,p_aux_w
    """

    def initialize(self, ctx: SimulationContext) -> None:
        file_path = str(self.params["file"])
        time_col = str(self.params.get("time_col", "t_s"))

        # Option A: one power column
        p_col = self.params.get("p_col", None)

        # Option B: multiple power columns summed
        p_cols = self.params.get("p_cols", None)

        if p_col is None and p_cols is None:
            p_col = "p_w"

        if isinstance(p_cols, str):
            p_cols = [p_cols]

        self.interpolation = str(self.params.get("interpolation", "previous")).lower()
        if self.interpolation not in ("previous", "linear"):
            raise ValueError(
                f"TimeSeriesLoad '{self.name}' has unsupported interpolation "
                f"'{self.interpolation}'. Use 'previous' or 'linear'."
            )

        self.time_scale_to_s = float(self.params.get("time_scale_to_s", 1.0))
        self.power_scale_to_w = float(self.params.get("power_scale_to_w", 1.0))

        self.t_offset_s = float(self.params.get("t_offset_s", 0.0))
        self.p_scale = float(self.params.get("p_scale", 1.0))
        self.p_bias_w = float(self.params.get("p_bias_w", 0.0))

        self.hold_before_start = bool(self.params.get("hold_before_start", True))
        self.hold_after_end = bool(self.params.get("hold_after_end", True))

        self.p_min_w = self.params.get("p_min_w", None)
        self.p_max_w = self.params.get("p_max_w", None)

        path = resolve_data_path(file_path, ctx.base_dir)
        register_provenance(ctx.provenance, path, kind="time_series_load_csv")

        times: list[float] = []
        powers: list[float] = []

        with path.open("r", newline="") as f:
            reader = csv.DictReader(f)

            if reader.fieldnames is None:
                raise ValueError(f"TimeSeriesLoad CSV '{path}' has no header")

            if time_col not in reader.fieldnames:
                raise ValueError(
                    f"TimeSeriesLoad CSV '{path}' is missing time column '{time_col}'"
                )

            if p_cols is not None:
                missing = [c for c in p_cols if c not in reader.fieldnames]
                if missing:
                    raise ValueError(
                        f"TimeSeriesLoad CSV '{path}' is missing power columns {missing}"
                    )
            else:
                if str(p_col) not in reader.fieldnames:
                    raise ValueError(
                        f"TimeSeriesLoad CSV '{path}' is missing power column '{p_col}'"
                    )

            for row in reader:
                t_s = float(row[time_col]) * self.time_scale_to_s

                if p_cols is not None:
                    p_w_raw = sum(float(row[c]) for c in p_cols)
                else:
                    p_w_raw = float(row[str(p_col)])

                p_w = p_w_raw * self.power_scale_to_w
                times.append(t_s)
                powers.append(p_w)

        if len(times) < 1:
            raise ValueError(f"TimeSeriesLoad CSV '{path}' has no data rows")

        # Sort by time
        pairs = sorted(zip(times, powers), key=lambda x: x[0])
        self.times_s = np.array([p[0] for p in pairs], dtype=float)
        self.powers_w = np.array([p[1] for p in pairs], dtype=float)

        # Check strictly increasing times after sorting
        if len(self.times_s) > 1 and np.any(np.diff(self.times_s) <= 0.0):
            raise ValueError(
                f"TimeSeriesLoad CSV '{path}' must have strictly increasing time values"
            )

        self.profile_path = str(path)
        self.profile_start_s = float(self.times_s[0])
        self.profile_end_s = float(self.times_s[-1])

    def _profile_power_w(self, t_s: float) -> float:
        # Apply offset so profile can be shifted in simulation time.
        tq = float(t_s) - self.t_offset_s

        if len(self.times_s) == 1:
            p_w = float(self.powers_w[0])
        elif self.interpolation == "linear":
            if tq < self.times_s[0] and not self.hold_before_start:
                p_w = 0.0
            elif tq > self.times_s[-1] and not self.hold_after_end:
                p_w = 0.0
            else:
                p_w = float(
                    np.interp(
                        tq,
                        self.times_s,
                        self.powers_w,
                        left=self.powers_w[0],
                        right=self.powers_w[-1],
                    )
                )
        else:
            # previous / zero-order hold
            if tq < self.times_s[0]:
                p_w = float(self.powers_w[0]) if self.hold_before_start else 0.0
            elif tq > self.times_s[-1]:
                p_w = float(self.powers_w[-1]) if self.hold_after_end else 0.0
            else:
                idx = int(np.searchsorted(self.times_s, tq, side="right") - 1)
                idx = max(0, min(idx, len(self.powers_w) - 1))
                p_w = float(self.powers_w[idx])

        p_w = self.p_scale * p_w + self.p_bias_w

        if self.p_min_w is not None:
            p_w = max(float(self.p_min_w), p_w)

        if self.p_max_w is not None:
            p_w = min(float(self.p_max_w), p_w)

        # A load should not become generation in this module.
        p_w = max(0.0, p_w)

        return p_w

    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        p_w = self._profile_power_w(t_s)

        metrics = {
            "p_w": p_w,
            "p_pu": ctx.buses[self.bus].base.p_to_pu(p_w),
            "profile_start_s": self.profile_start_s,
            "profile_end_s": self.profile_end_s,
            "interpolation_previous": 1.0 if self.interpolation == "previous" else 0.0,
            "interpolation_linear": 1.0 if self.interpolation == "linear" else 0.0,
        }

        return StepResult(
            injections=[BusInjection(bus=self.bus, p_w=-p_w)],
            metrics=metrics,
        )
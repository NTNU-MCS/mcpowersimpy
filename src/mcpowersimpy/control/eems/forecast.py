"""Demand forecast of the EEMS (WP5; D4.2 Sec. 6.4 ``forecast(h)``).

Grid: t_j = t + j step (rounded to 1 ns as the engine time base), j = 0 .. N - 1,
N = ceil(h / step).

- ``perfect``: each consumer's ``forecast_p_w(t_j)`` (``TimeSeriesLoad``: its profile;
  ``ConstantPowerLoad``: ``p_w``; ``StochasticHotelLoad``: base and block loads without the
  coloured noise), times its on/off state: the present state (running and not in mode ``off`` or
  ``standby``), then the timeline events on that consumer after t (``mode`` off/standby or
  ``lifecycle`` STOP/TRIP switch it off; another mode or START/RUN switch it on). A consumer
  without the hook holds its present reference. Reference events are not forecast.
- ``persistence``: the last observed bus demand held over the horizon.
- ``none``: empty forecast.

Bus demand = sum of the consumer forecasts at the bus (reference port), clipped at 0 (as
``control.interface.bus_demand_w``). With ``sigma_pu`` > 0 every bus value is multiplied by
(1 + sigma_pu e), e ~ N(0, 1) from ``numpy.random.default_rng([seed, crc32("eems.forecast")])``
(one generator per run, draws in bus order per call).
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np

from mcpowersimpy.config.schema import (
    ForecastSpec,
    LifecycleEvent,
    ModeEvent,
)
from mcpowersimpy.control.eems.api import Forecast
from mcpowersimpy.core.contract import Category, Mode, StepContext
from mcpowersimpy.core.network import Network

_OFF_MODES = ("off", "standby")


class Forecaster:
    def __init__(
        self,
        spec: ForecastSpec,
        net: Network,
        timeline: Sequence[Any],
        seed: int,
        prices: Callable[[], Mapping[str, float]],
        co2_kg_per_kg: Mapping[str, float],
    ) -> None:
        self.spec = spec
        self.net = net
        self.consumers = [u for u in net.units.values() if u.category is Category.CONSUMER]
        self.events: dict[str, list[tuple[float, bool]]] = {u.name: [] for u in self.consumers}
        for ev in timeline:
            if isinstance(ev, (ModeEvent, LifecycleEvent)) and ev.unit in self.events:
                if isinstance(ev, ModeEvent):
                    on = str(ev.mode).lower() not in _OFF_MODES
                else:
                    on = ev.command.value in ("START", "RUN")
                    if ev.command.value == "RESET":
                        continue
                self.events[ev.unit].append((float(ev.at_s), on))
        for evs in self.events.values():
            evs.sort(key=lambda e: e[0])
        self.rng = np.random.default_rng([seed, zlib.crc32(b"eems.forecast")])
        self._prices = prices
        self.co2 = dict(co2_kg_per_kg)

    def grid(self, t_s: float, h_s: float, step_s: float) -> np.ndarray:
        """Forecast times, rounded to 1 ns as the engine time base (``Timebase.t``), so a grid
        on the plant step gives the step times exactly."""
        n = max(1, int(math.ceil(h_s / step_s - 1e-9)))
        return np.array([round(t_s + j * step_s, 9) for j in range(n)])

    def _on_mask(self, unit: Any, t_s: float, grid: np.ndarray) -> np.ndarray:
        on = unit.is_running and unit.mode not in (Mode.OFF, Mode.STANDBY)
        mask = np.full(len(grid), 1.0 if on else 0.0)
        for at_s, state in self.events[unit.name]:
            if at_s > t_s:
                mask[grid >= at_s - 1e-9] = 1.0 if state else 0.0
        return mask

    def forecast(
        self, t_s: float, h_s: float, step_s: float, last_demand_w: Mapping[str, float]
    ) -> Forecast:
        kind = self.spec.kind
        grid = self.grid(t_s, h_s, step_s)
        prices = dict(self._prices())
        if kind == "none":
            return Forecast(kind, grid, {}, {}, prices, self.co2)
        demand: dict[str, np.ndarray] = {}
        by_unit: dict[str, np.ndarray] = {}
        if kind == "perfect":
            ctx = StepContext(t_s, step_s, self.net.buses)
            sums = {b: np.zeros(len(grid)) for b in self.net.buses}
            for u in self.consumers:
                f = u.forecast_p_w(grid)
                p = np.full(len(grid), u.reference(ctx).p_w) if f is None else np.asarray(f)
                p = p * self._on_mask(u, t_s, grid)
                by_unit[u.name] = p
                sums[u.port_buses[u.ref_port()]] += p
            demand = {b: np.maximum(0.0, v) for b, v in sums.items()}
        else:  # persistence
            demand = {b: np.full(len(grid), float(v)) for b, v in last_demand_w.items()}
        if self.spec.sigma_pu > 0.0:
            for b in sorted(demand):
                e = self.rng.standard_normal(len(grid))
                demand[b] = np.maximum(0.0, demand[b] * (1.0 + self.spec.sigma_pu * e))
        return Forecast(kind, grid, demand, by_unit, prices, self.co2)

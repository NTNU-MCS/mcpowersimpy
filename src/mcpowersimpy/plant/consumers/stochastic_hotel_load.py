"""Stochastic hotel and auxiliary load (v1 contract; D4.2 Sec. 4.7.3).

Port ``terminal`` (kind follows the bus). Follower (mode ``P``) with the demand

    P_hotel(t) = P_0(phase(t)) + sum_k A_k xi_k(t) + sum_m P_m chi_m(t),   clipped to [p_min_w, p_max_w]

- P_0(phase): phase-dependent base load, a step function of time (``phases``: start time and
  base load of each phase; the first phase holds before its start).
- xi_k: coloured noise (HVAC cycles and similar), Ornstein-Uhlenbeck processes with unit
  stationary variance and correlation time tau_k, exact discretisation over one step:

      xi_k[n+1] = xi_k[n] exp(-dt / tau_k) + sqrt(1 - exp(-2 dt / tau_k)) N(0, 1)

  so the autocorrelation of xi_k at lag dt is exp(-dt / tau_k) for any dt. xi_k[0] is 0
  (``noise_init: zero``) or drawn from the stationary distribution (``stationary``).
- chi_m in {0, 1}: scheduled block loads (cranes, winches) of magnitude P_m, on during the
  listed intervals [on_s, off_s).

The noise uses a NumPy generator seeded from the scenario seed and the unit name (``seed_rng``,
called by the engine), or from ``seed`` when the unit is used alone, so runs are reproducible.
The load is ideal (P_useful = P_terminal, loss 0); P_unserved = max(0, P_hotel - P_terminal).
``docs/modules/stochastic_hotel_load.md``.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Mapping
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortSpec,
    StepContext,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import INF, DriveConsumer


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Phase(_Strict):
    start_s: float
    p0_w: float = Field(ge=0.0)


class NoiseComponent(_Strict):
    amplitude_w: float = Field(ge=0.0)
    tau_s: float = Field(gt=0.0)


class BlockLoad(_Strict):
    p_w: float = Field(ge=0.0)
    intervals_s: list[tuple[float, float]] = Field(min_length=1)

    @model_validator(mode="after")
    def _intervals(self) -> BlockLoad:
        if any(off <= on for on, off in self.intervals_s):
            raise ValueError("block load intervals need off_s > on_s")
        return self


class StochasticHotelLoadParams(_Strict):
    phases: list[Phase] = Field(min_length=1)
    noise: list[NoiseComponent] = Field(default_factory=list)
    blocks: list[BlockLoad] = Field(default_factory=list)
    noise_init: Literal["zero", "stationary"] = "stationary"
    p_min_w: float = Field(0.0, ge=0.0)
    p_max_w: float | None = Field(None, gt=0.0)
    seed: int = 0

    @model_validator(mode="after")
    def _ordered(self) -> StochasticHotelLoadParams:
        starts = [p.start_s for p in self.phases]
        if any(b <= a for a, b in zip(starts, starts[1:], strict=False)):
            raise ValueError("phase start times must strictly increase")
        return self


@register_unit(StochasticHotelLoadParams)
class StochasticHotelLoad(DriveConsumer):
    category = Category.CONSUMER
    ports = (PortSpec("terminal", None),)
    modes = frozenset({Mode.P, Mode.OFF})
    default_mode = Mode.P
    accepts_reference = False  # demand from the profile; references are rejected
    kpi_channels = ("P_demand_W",)
    extra_channels = ("P_demand_W", "P_base_W", "P_noise_W", "P_block_W", "P_unserved_W")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = StochasticHotelLoadParams.model_validate(self.params)
        self.setup_drive(None, None)
        self._starts = np.array([p.start_s for p in c.phases])
        self._p0 = np.array([p.p0_w for p in c.phases])
        self._amp = np.array([n.amplitude_w for n in c.noise])
        self._tau = np.array([n.tau_s for n in c.noise])
        self.seed_rng(c.seed, own=True)

    def seed_rng(self, seed: int, own: bool = False) -> None:
        """Seed the noise generator from ``seed`` and the unit name; reset the noise state."""
        key = [int(seed) & 0xFFFFFFFF, zlib.crc32(self.name.encode("utf-8"))]
        if own:
            key.append(1)  # standalone use: distinct stream from the engine-seeded one
        self.rng = np.random.default_rng(key)
        n = len(self._amp)
        self.xi = (
            self.rng.standard_normal(n) if self.cfg.noise_init == "stationary" else np.zeros(n)
        )

    # -- demand --------------------------------------------------------------------------------

    def base_w(self, t_s: float) -> float:
        idx = int(np.searchsorted(self._starts, t_s, side="right")) - 1
        return float(self._p0[max(idx, 0)])

    def block_w(self, t_s: float) -> float:
        return math.fsum(
            b.p_w for b in self.cfg.blocks if any(on <= t_s < off for on, off in b.intervals_s)
        )

    def noise_w(self) -> float:
        return float(np.dot(self._amp, self.xi)) if self._amp.size else 0.0

    def demand_w(self, t_s: float) -> float:
        c = self.cfg
        p = max(c.p_min_w, self.base_w(t_s) + self.noise_w() + self.block_w(t_s))
        return min(p, c.p_max_w) if c.p_max_w is not None else p

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        return {"terminal": PortCapability(0.0, self.demand_w(ctx.t_s), -INF, INF)}

    def reference(self, ctx: StepContext) -> PortFlow:
        return PortFlow(self.demand_w(ctx.t_s))

    def forecast_p_w(self, t_s):  # type: ignore[override]
        """Deterministic part: base and block loads within [p_min_w, p_max_w], no noise."""
        c = self.cfg
        out = []
        for t in t_s:
            p = max(c.p_min_w, self.base_w(float(t)) + self.block_w(float(t)))
            out.append(min(p, c.p_max_w) if c.p_max_w is not None else p)
        return np.array(out)

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"terminal": flow}

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        t = ctx.t_s
        demand = self.demand_w(t)
        extra = {
            "P_demand_W": demand,
            "P_base_W": self.base_w(t),
            "P_noise_W": self.noise_w(),
            "P_block_W": self.block_w(t),
            **self.drive_metrics(ctx, flows, demand),
        }
        self.advance(dt_s)
        return self.finish_metrics(ctx, flows, extra)

    def advance(self, dt_s: float) -> None:
        """Advance the noise states by one step (exact OU discretisation)."""
        if self._tau.size:
            a = np.exp(-dt_s / self._tau)
            self.xi = a * self.xi + np.sqrt(1.0 - a * a) * self.rng.standard_normal(self._tau.size)

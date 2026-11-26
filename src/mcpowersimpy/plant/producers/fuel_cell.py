"""PEM fuel-cell stack with balance of plant (v1 contract; D4.2 Sec. 4.4, L1).

Port ``dc``. Fits from CSV data (least-squares quadratics in the stack current i):

    v_fc(i) = clip(a0 + a1 i + a2 i^2, v_min_v, v_max_v)
    P_bop(i) = max(0, b0 + b1 i + b2 i^2),  P_gross = v_fc i,  P_net = max(0, P_gross - P_bop)
    P_dc = -P_net,  P_int = P_gross,  P_loss = P_dc + P_int = min(P_bop, P_gross) >= 0

Given P_net, i is found on the current window [max(0, i_prev - di_max dt),
min(i_max_a, i_prev + di_max dt)] (P_net assumed non-decreasing in i). The step window of P_net
is [P_net(i_lo), min(P_net(i_hi), p_rated_w)]. Degradation and fuel (unchanged from v0.1):

    load = clip(P_net / p_max_w, 0, 1),  damage <- clip(damage + dt_h / t_life(load), 0, 1)
    k_eol = 1 - damage,  SFC = k_eol SFC_BoL(P_net) + (1 - k_eol) SFC_EoL(P_net),
    eta_net = 3000 / SFC

Change from v0.1: the current follows from the solved port power exactly (v0.1 used
i = P_ref / v_fc(i_prev), which left a bus residual); P_bop of the fit is clipped at 0.
The PR/CR modes and the OFF to TRIP state set of D4.2 are planned for WP3.
Modes ``P``, ``Vdc``, ``off``. ``docs/modules/fuel_cell.md``.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.contract import (
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    port_metrics,
)
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.core.resources import register_provenance
from mcpowersimpy.plant.common import PlantUnit, clamp, ramp_span, solve_increasing


class CsvRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    file: DataFile


class FuelCellParams(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_max_w: float = Field(gt=0.0)
    p_rated_w: float = Field(gt=0.0)
    i_max_a: float = Field(gt=0.0)
    di_max_a_per_s: float = Field(ge=0.0)
    v_min_v: float = Field(gt=0.0)
    v_max_v: float = Field(gt=0.0)
    electrical_performance: CsvRef
    sfc_curve: CsvRef
    lifetime_curve: CsvRef
    i_init_a: float = Field(0.0, ge=0.0)
    damage_init: float = Field(0.0, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _window(self) -> FuelCellParams:
        if self.v_min_v >= self.v_max_v:
            raise ValueError("v_min_v must be less than v_max_v")
        return self


def _poly2(x: list[float], y: list[float]) -> tuple[float, float, float]:
    xa = np.asarray(x, dtype=float)
    theta, *_ = np.linalg.lstsq(
        np.column_stack([np.ones_like(xa), xa, xa * xa]), np.asarray(y, dtype=float), rcond=None
    )
    return float(theta[0]), float(theta[1]), float(theta[2])


def _rows(path: str, provenance: list, kind: str) -> list[dict[str, str]]:
    p = Path(path)
    register_provenance(provenance, p, kind=kind)
    with p.open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


@register_unit(FuelCellParams)
class FuelCell(PlantUnit):
    category = Category.PRODUCER
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.VDC, Mode.OFF})
    default_mode = Mode.P
    kpi_channels = ("sfc_g_per_kwh", "damage")
    extra_channels = (
        "I_fc_A",
        "V_fc_V",
        "P_gross_W",
        "P_bop_W",
        "damage",
        "k_eol",
        "sfc_g_per_kwh",
        "eta_net",
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = FuelCellParams.model_validate(self.params)
        rows = _rows(c.electrical_performance.file, self.provenance, "fuelcell_electrical")
        i = [float(r["Stack current [A]"]) for r in rows]
        v = [float(r["Stack voltage [V]"]) for r in rows]
        bop = [(float(r["Gross power [kW]"]) - float(r["Net power [kW]"])) * 1e3 for r in rows]
        self._v = _poly2(i, v)
        self._bop = _poly2(i, bop)
        rows = _rows(c.sfc_curve.file, self.provenance, "fuelcell_sfc")
        self._sfc_p = [float(r["Net Power Output [kW]"]) * 1e3 for r in rows]
        self._sfc_bol = [float(r["SFC BoL [g/kWh]"]) for r in rows]
        eol: list[float] = []
        for r in rows:
            eol.append(float(r["SFC EoL [g/kWh]"]) if r["SFC EoL [g/kWh]"] else eol[-1])
        self._sfc_eol = eol
        rows = _rows(c.lifetime_curve.file, self.provenance, "fuelcell_lifetime")
        self._life_load = [float(r["Load [%]"]) / 100.0 for r in rows]
        self._life_h = [float(r["Expected stack lifetime [h]"]) for r in rows]
        self.i_fc = c.i_init_a
        self.damage = c.damage_init

    # -- stack model ---------------------------------------------------------------------------

    def v_fc(self, i: float) -> float:
        a0, a1, a2 = self._v
        return clamp(a0 + a1 * i + a2 * i * i, self.cfg.v_min_v, self.cfg.v_max_v)

    def p_bop(self, i: float) -> float:
        b0, b1, b2 = self._bop
        return max(0.0, b0 + b1 * i + b2 * i * i)

    def p_net(self, i: float) -> float:
        return max(0.0, self.v_fc(i) * i - self.p_bop(i))

    def current_window(self, dt_s: float) -> tuple[float, float]:
        d = ramp_span(self.cfg.di_max_a_per_s, dt_s)
        return max(0.0, self.i_fc - d), min(self.cfg.i_max_a, self.i_fc + d)

    def current_of_net_power(self, p_net: float, dt_s: float) -> float:
        lo, hi = self.current_window(dt_s)
        if hi < lo:
            return lo
        if p_net <= self.p_net(lo):
            return lo
        if p_net >= self.p_net(hi):
            return hi
        return solve_increasing(self.p_net, p_net, lo, hi, tol=1.0e-9 * max(1.0, p_net))

    # -- contract ------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        lo_i, hi_i = self.current_window(ctx.ramp_dt_s)
        hi = min(self.p_net(max(hi_i, lo_i)), self.cfg.p_rated_w)
        lo = min(self.p_net(lo_i), hi)
        return {"dc": PortCapability(-hi, -lo)}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"dc": flow}

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        dt = ctx.ramp_dt_s if ctx is not None else 0.0
        i = self.current_of_net_power(-flows["dc"].p_w, dt)
        return self.v_fc(i) * i

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        ports_before = port_metrics(self, flows, ctx)
        p_net = -flows["dc"].p_w
        i = self.current_of_net_power(p_net, ctx.ramp_dt_s)
        v = self.v_fc(i)
        load = clamp(p_net / self.cfg.p_max_w, 0.0, 1.0)
        t_life = float(np.interp(load, self._life_load, self._life_h))
        self.damage = clamp(self.damage + dt_s / 3600.0 / t_life, 0.0, 1.0)
        k_eol = 1.0 - self.damage
        sfc = k_eol * float(np.interp(p_net, self._sfc_p, self._sfc_bol)) + (1.0 - k_eol) * float(
            np.interp(p_net, self._sfc_p, self._sfc_eol)
        )
        self.i_fc = i
        extra = {
            "I_fc_A": i,
            "V_fc_V": v,
            "P_gross_W": v * i,
            "P_bop_W": self.p_bop(i),
            "damage": self.damage,
            "k_eol": k_eol,
            "sfc_g_per_kwh": sfc,
            "eta_net": 3000.0 / sfc if sfc > 0.0 else 0.0,
        }
        return self.finish_metrics(ctx, flows, extra, ports_before)

"""PEM fuel-cell stack model shared by ``FuelCell`` and ``FuelCellSystem`` (D4.2 Sec. 4.4, L1).

Stack current i (gross stack current through the cells, D4.2 i_fc), stack voltage and powers:

    v_fc(i) = clip(v_BoL(i), v_min_v, v_max_v) - dV,   dV = n_cells dV_cell (voltage decay)
    v_BoL(i) = a0 + a1 i + a2 i^2                             (polarization ``table``: quadratic fit)
    v_BoL(i) = E_oc - k_act i                     (i <= I_min)  (polarization ``linear``,
             = V_max - k_opt (i - I_min)          (i >  I_min)   Reddy et al. 2024 eqs. 27 to 29)
       k_act = (E_oc - V_max) / I_min,  k_opt = (V_max - V_min) / (I_max - I_min)
    P_bop(i) = max(0, b0 + b1 i + b2 i^2)   (``table`` fit of gross - net, ``polynomial``;
                                             ``lumped``: 0, BoP inside the net efficiency)
    P_gross = v_fc i,  P_net = max(0, P_gross - P_bop)
    i_bop = P_bop / v_fc,  i_net = i - i_bop                  (BoP current, deviation No. 13)

Usable current (F8): P_net(i) must be non-decreasing on [0, i_cap] for the root search. If the
model has a maximum below i_max, i_cap is set to the first maximum, with a warning; i_cap is
recomputed when the voltage decay has grown by 0.1 % of the reference voltage since the last
computation.

Fuel (``fuel.basis``; LHV in kWh/kg, default 33.33):

    sfc:      SFC(P, k) = k SFC_BoL(P) + (1 - k) SFC_EoL(P)   [g/kWh]   (table quantity sfc)
              eta(P, k) = k eta_BoL(P) + (1 - k) eta_EoL(P)            (table quantity eta;
              D4.2 lerp), SFC = 1000 / (LHV eta)
              EoL column absent: SFC_EoL = SFC_BoL / (1 - f), eta_EoL = (1 - f) eta_BoL with
              f = dv_eol_frac (0.1 if the degradation is not ``voltage_decay``): efficiency
              taken as proportional to the cell voltage at the end of life (assumption)
              m_dot = P_net SFC / 3.6e9 [kg/s],  eta_net = 1000 / (LHV SFC)
    faraday:  m_dot = n_cells i M_H2 / (2 F u_f)  (M_H2 = 2.01588e-3 kg/mol,
              F = 96485.33212 C/mol), eta_net = P_net / (m_dot LHV), SFC = 3.6e9 m_dot / P_net

Degradation (``degradation.type``):

    hours_at_load (D4.2, reference model): load = clip(P_net / p_max_w, 0, 1),
        damage <- clip(damage + dt_h / t_life(load), 0, 1) in RUN,  k_eol = 1 - damage
    voltage_decay (Fletcher et al. 2016 constant rates per cell; form ``linear``: Reddy et al.
        2024 eqs. 10 and 11), with p = P_net / p_rated_w in RUN:
        constant: dV_cell += r_low dt_h (p < p_low) + r_high dt_h (p > p_high)
        linear:   dV_cell += r_low dt_h (p_low - p) / p_low (p < p_low)
                           + r_high dt_h (p - p_high) / (1 - p_high) (p > p_high)
        always:   dV_cell += r_tr |p_k - p_(k-1)| + r_ss (per stop from RUN)
        k_eol = 1 - dV_cell / (f v_cell_ref),  v_cell_ref = v_BoL(i_rated) / n_cells by default
        with P_net,BoL(i_rated) = P_cap (BoL cell voltage at the rated point, not E_oc)
    none: k_eol = 1

``docs/modules/fuel_cell.md``.
"""

from __future__ import annotations

import csv
import math
import warnings
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.resources import register_provenance
from mcpowersimpy.plant.common import clamp, solve_increasing

FARADAY_C_PER_MOL = 96485.33212
M_H2_KG_PER_MOL = 2.01588e-3
J_PER_KWH = 3.6e6
# Relative tolerances: rating check against the model maximum, monotonicity of P_net(i).
RATING_RTOL = 1.0e-6
MONOTONE_RTOL = 1.0e-9


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class CsvRef(_M):
    file: DataFile


# -- polarization, BoP ---------------------------------------------------------------------------


class PolarizationTable(_M):
    type: Literal["table"]
    file: DataFile
    current_col: str = "Stack current [A]"
    voltage_col: str = "Stack voltage [V]"


class PolarizationLinear(_M):
    type: Literal["linear"]
    e_oc_v: float = Field(gt=0.0)
    v_max_v: float = Field(gt=0.0)
    v_min_v: float = Field(gt=0.0)
    i_min_a: float = Field(gt=0.0)
    i_max_a: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _order(self) -> PolarizationLinear:
        if not (self.e_oc_v > self.v_max_v > self.v_min_v):
            raise ValueError("linear polarization needs e_oc_v > v_max_v > v_min_v")
        if not self.i_max_a > self.i_min_a:
            raise ValueError("linear polarization needs i_max_a > i_min_a")
        return self


Polarization = Annotated[PolarizationTable | PolarizationLinear, Field(discriminator="type")]


class BopTable(_M):
    type: Literal["table"]
    file: DataFile
    current_col: str = "Stack current [A]"
    gross_col: str = "Gross power [kW]"
    net_col: str = "Net power [kW]"
    power_scale_to_w: float = Field(1000.0, gt=0.0)


class BopPolynomial(_M):
    type: Literal["polynomial"]
    coeffs_w: list[float] = Field(min_length=1, max_length=3)  # b0 [W], b1 [W/A], b2 [W/A^2]


class BopLumped(_M):
    type: Literal["lumped"]


Bop = Annotated[BopTable | BopPolynomial | BopLumped, Field(discriminator="type")]


# -- fuel ----------------------------------------------------------------------------------------


class FuelSfc(_M):
    basis: Literal["sfc"]
    file: DataFile
    quantity: Literal["sfc_g_per_kwh", "eta"] = "sfc_g_per_kwh"
    power_col: str = "Net Power Output [kW]"
    power_unit: Literal["kW", "W", "pu"] = "kW"
    bol_col: str = "SFC BoL [g/kWh]"
    eol_col: str | None = None
    # Power the table refers to in ``FuelCellSystem``: the stack net power (``stack``) or the
    # LVDC output (``output``); default by the system efficiency type (converter: stack,
    # combined_map: output). For ``FuelCell`` both are the stack net power.
    power_ref: Literal["stack", "output"] | None = None


class FuelFaraday(_M):
    basis: Literal["faraday"]
    n_cells: int = Field(gt=0)
    fuel_utilisation: float = Field(gt=0.0, le=1.0)


Fuel = Annotated[FuelSfc | FuelFaraday, Field(discriminator="basis")]


# -- degradation ---------------------------------------------------------------------------------


class DegHoursAtLoad(_M):
    type: Literal["hours_at_load"]
    file: DataFile
    load_col: str = "Load [%]"
    life_col: str = "Expected stack lifetime [h]"


class DegVoltageDecay(_M):
    type: Literal["voltage_decay"]
    n_cells: int = Field(gt=0)
    rate_low_uv_per_h: float = Field(ge=0.0)
    rate_high_uv_per_h: float = Field(ge=0.0)
    rate_transient_uv_per_pu: float = Field(ge=0.0)
    rate_start_stop_uv_per_cycle: float = Field(ge=0.0)
    p_low_pu: float = Field(0.1, gt=0.0, lt=1.0)
    p_high_pu: float = Field(0.9, gt=0.0, lt=1.0)
    dv_eol_frac: float = Field(0.1, gt=0.0, lt=1.0)
    v_cell_ref_v: float | None = Field(None, gt=0.0)
    form: Literal["constant", "linear"] = "constant"

    @model_validator(mode="after")
    def _thresholds(self) -> DegVoltageDecay:
        if self.p_low_pu >= self.p_high_pu:
            raise ValueError("p_low_pu must be less than p_high_pu")
        return self


class DegNone(_M):
    type: Literal["none"]


Degradation = Annotated[DegHoursAtLoad | DegVoltageDecay | DegNone, Field(discriminator="type")]


# -- stack parameters ----------------------------------------------------------------------------


class FcStackParams(_M):
    """Stack parameters shared by ``FuelCell`` and ``FuelCellSystem``.

    The reference-model set (``electrical_performance``, ``sfc_curve``, ``lifetime_curve``) stays valid and
    maps to polarization and BoP ``table``, fuel ``sfc`` and degradation ``hours_at_load``.
    """

    p_rated_w: float = Field(gt=0.0)
    p_max_w: float | None = Field(None, gt=0.0)
    rating_check: Literal["reject", "cap"] = "reject"
    lhv_kwh_per_kg: float = Field(33.33, gt=0.0)
    i_max_a: float | None = Field(None, gt=0.0)
    di_max_a_per_s: float = Field(1.0e12, ge=0.0)
    v_min_v: float | None = Field(None, gt=0.0)
    v_max_v: float | None = Field(None, gt=0.0)
    electrical_performance: CsvRef | None = None
    polarization: Polarization | None = None
    bop: Bop | None = None
    sfc_curve: CsvRef | None = None
    fuel: Fuel | None = None
    lifetime_curve: CsvRef | None = None
    degradation: Degradation | None = None
    p_min_pu: float | None = Field(None, ge=0.0, lt=1.0)
    i_min_a: float | None = Field(None, ge=0.0)
    ramp_p_pu_per_s: float | None = Field(None, ge=0.0)
    tau_ref_s: float = Field(0.0, ge=0.0)
    a_act_cm2: float | None = Field(None, gt=0.0)
    j_thr_a_cm2: float | None = Field(None, gt=0.0)
    i_set_a: float = Field(0.0, ge=0.0)
    i_init_a: float = Field(0.0, ge=0.0)
    damage_init: float = Field(0.0, ge=0.0, le=1.0)
    dv_cell_init_uv: float = Field(0.0, ge=0.0)

    @model_validator(mode="after")
    def _sources(self) -> FcStackParams:
        if (self.electrical_performance is None) == (self.polarization is None):
            raise ValueError("give exactly one of 'electrical_performance' or 'polarization'")
        if self.electrical_performance is not None and self.bop is not None:
            raise ValueError("'electrical_performance' defines the BoP; do not also give 'bop'")
        if (self.sfc_curve is None) == (self.fuel is None):
            raise ValueError("give exactly one of 'sfc_curve' or 'fuel'")
        if self.lifetime_curve is not None and self.degradation is not None:
            raise ValueError("give at most one of 'lifetime_curve' or 'degradation'")
        if self.i_max_a is None and not isinstance(self.polarization, PolarizationLinear):
            raise ValueError("i_max_a is required unless the polarization is 'linear'")
        if self.p_min_pu is not None and self.i_min_a is not None:
            raise ValueError("give at most one of 'p_min_pu' or 'i_min_a'")
        if (self.a_act_cm2 is None) != (self.j_thr_a_cm2 is None):
            raise ValueError("'a_act_cm2' and 'j_thr_a_cm2' are given together")
        if self.v_min_v is not None and self.v_max_v is not None and self.v_min_v >= self.v_max_v:
            raise ValueError("v_min_v must be less than v_max_v")
        return self


# -- helpers -------------------------------------------------------------------------------------


def poly2(x: list[float], y: list[float]) -> tuple[float, float, float]:
    """Least-squares quadratic y = c0 + c1 x + c2 x^2."""
    xa = np.asarray(x, dtype=float)
    theta, *_ = np.linalg.lstsq(
        np.column_stack([np.ones_like(xa), xa, xa * xa]), np.asarray(y, dtype=float), rcond=None
    )
    return float(theta[0]), float(theta[1]), float(theta[2])


def read_rows(path: str, provenance: list, kind: str) -> list[dict[str, str]]:
    p = Path(path)
    register_provenance(provenance, p, kind=kind)
    with p.open("r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def column(rows: list[dict[str, str]], name: str, path: str, fill: bool = False) -> list[float]:
    """Float column ``name``; ``fill`` carries the last value over empty cells (reference-model EoL)."""
    if not rows or name not in rows[0]:
        raise ValueError(f"column '{name}' not found in {path}")
    out: list[float] = []
    for r in rows:
        cell = (r[name] or "").strip()
        if cell == "" and fill and out:
            out.append(out[-1])
        else:
            out.append(float(cell))
    return out


def resolve(c: FcStackParams) -> tuple[Any, Any, Any, Any]:
    """(polarization, bop, fuel, degradation) with the reference-model references mapped."""
    if c.electrical_performance is not None:
        f = c.electrical_performance.file
        pol: Any = PolarizationTable(type="table", file=f)
        bop: Any = BopTable(type="table", file=f)
    else:
        pol, bop = c.polarization, c.bop if c.bop is not None else BopLumped(type="lumped")
    if c.sfc_curve is not None:
        fuel: Any = FuelSfc(basis="sfc", file=c.sfc_curve.file, eol_col="SFC EoL [g/kWh]")
    else:
        fuel = c.fuel
    if c.lifetime_curve is not None:
        deg: Any = DegHoursAtLoad(type="hours_at_load", file=c.lifetime_curve.file)
    else:
        deg = c.degradation if c.degradation is not None else DegNone(type="none")
    return pol, bop, fuel, deg


def decay_increments_uv(
    d: DegVoltageDecay, p_pu: float, dp_pu: float, dt_s: float, running: bool, stops: int
) -> dict[str, float]:
    """Per-cell voltage-decay increments of one step by regime (µV)."""
    dt_h = dt_s / 3600.0
    low = high = 0.0
    if running and p_pu < d.p_low_pu:
        w = 1.0 if d.form == "constant" else (d.p_low_pu - p_pu) / d.p_low_pu
        low = d.rate_low_uv_per_h * dt_h * w
    if running and p_pu > d.p_high_pu:
        w = 1.0 if d.form == "constant" else (p_pu - d.p_high_pu) / (1.0 - d.p_high_pu)
        high = d.rate_high_uv_per_h * dt_h * w
    return {
        "low": low,
        "high": high,
        "transient": d.rate_transient_uv_per_pu * abs(dp_pu),
        "start_stop": d.rate_start_stop_uv_per_cycle * stops,
    }


# -- stack model ---------------------------------------------------------------------------------


class FcStack:
    """Polarization, BoP, usable current, fuel and degradation data of one stack."""

    def __init__(self, c: FcStackParams, provenance: list) -> None:
        self.cfg = c
        pol, bop, fuel, deg = resolve(c)
        self.pol, self.bop_spec, self.fuel, self.deg = pol, bop, fuel, deg
        # Polarization.
        if isinstance(pol, PolarizationTable):
            rows = read_rows(pol.file, provenance, "fuelcell_electrical")
            self._v_quad = poly2(
                column(rows, pol.current_col, pol.file), column(rows, pol.voltage_col, pol.file)
            )
        else:
            self._v_quad = None
            self._k_act = (pol.e_oc_v - pol.v_max_v) / pol.i_min_a
            self._k_opt = (pol.v_max_v - pol.v_min_v) / (pol.i_max_a - pol.i_min_a)
        self._v_lo = c.v_min_v if c.v_min_v is not None else -math.inf
        self._v_hi = c.v_max_v if c.v_max_v is not None else math.inf
        # Balance of plant.
        if isinstance(bop, BopTable):
            rows = read_rows(bop.file, provenance, "fuelcell_bop")
            gross = column(rows, bop.gross_col, bop.file)
            net = column(rows, bop.net_col, bop.file)
            p_bop = [(g - n) * bop.power_scale_to_w for g, n in zip(gross, net, strict=True)]
            self._bop = poly2(column(rows, bop.current_col, bop.file), p_bop)
        elif isinstance(bop, BopPolynomial):
            b = list(bop.coeffs_w) + [0.0] * (3 - len(bop.coeffs_w))
            self._bop = (b[0], b[1], b[2])
        else:
            self._bop = (0.0, 0.0, 0.0)
        self.i_max = float(c.i_max_a if c.i_max_a is not None else pol.i_max_a)
        # Degradation state (per-cell voltage loss in V; hours-at-load damage).
        self.n_cells = deg.n_cells if isinstance(deg, DegVoltageDecay) else 0
        self.dv_cell_v = c.dv_cell_init_uv * 1.0e-6 if self.n_cells else 0.0
        self.damage = c.damage_init
        self.eol_frac = deg.dv_eol_frac if isinstance(deg, DegVoltageDecay) else 0.1
        # Fuel curves (read before the lifetime table: provenance order as in the reference model).
        if isinstance(fuel, FuelSfc):
            rows = read_rows(fuel.file, provenance, "fuelcell_sfc")
            p = column(rows, fuel.power_col, fuel.file)
            self._fuel_p_raw = p
            self._fuel_pu = fuel.power_unit == "pu"
            scale = {"kW": 1.0e3, "W": 1.0, "pu": c.p_rated_w}[fuel.power_unit]
            self._fuel_p = [x * scale for x in p]
            self._fuel_bol = column(rows, fuel.bol_col, fuel.file)
            if fuel.eol_col is not None:
                self._fuel_eol = column(rows, fuel.eol_col, fuel.file, fill=True)
            elif fuel.quantity == "sfc_g_per_kwh":
                self._fuel_eol = [x / (1.0 - self.eol_frac) for x in self._fuel_bol]
            else:
                self._fuel_eol = [x * (1.0 - self.eol_frac) for x in self._fuel_bol]
        if isinstance(deg, DegHoursAtLoad):
            rows = read_rows(deg.file, provenance, "fuelcell_lifetime")
            self._life_load = [x / 100.0 for x in column(rows, deg.load_col, deg.file)]
            self._life_h = column(rows, deg.life_col, deg.file)
        # Usable current (F8).
        self._dv_at_peak = math.nan
        self.i_cap = self.i_max
        self.p_net_max = 0.0
        self.peak_capped = False
        self.update_peak(warn=True)

    # -- electrical ------------------------------------------------------------------------------

    @property
    def dv_stack_v(self) -> float:
        return self.n_cells * self.dv_cell_v

    def v_bol(self, i: float) -> float:
        if self._v_quad is not None:
            a0, a1, a2 = self._v_quad
            v = a0 + a1 * i + a2 * i * i
        else:
            pol = self.pol
            if i <= pol.i_min_a:
                v = pol.e_oc_v - self._k_act * i
            else:
                v = pol.v_max_v - self._k_opt * (i - pol.i_min_a)
        return clamp(v, self._v_lo, self._v_hi)

    def v_fc(self, i: float) -> float:
        return max(0.0, self.v_bol(i) - self.dv_stack_v)

    def p_bop(self, i: float) -> float:
        b0, b1, b2 = self._bop
        return max(0.0, b0 + b1 * i + b2 * i * i)

    def p_net(self, i: float) -> float:
        return max(0.0, self.v_fc(i) * i - self.p_bop(i))

    def update_peak(self, warn: bool = False) -> None:
        """Usable current i_cap: i_max, or the first maximum of P_net below it (F8)."""
        grid = np.linspace(0.0, self.i_max, 2001)
        p = np.array([self.p_net(float(x)) for x in grid])
        tol = MONOTONE_RTOL * max(1.0, float(p.max()))
        drops = np.nonzero(np.diff(p) < -tol)[0]
        if drops.size == 0:
            self.i_cap, self.peak_capped = self.i_max, False
        else:
            k = int(drops[0])
            lo, hi = float(grid[max(k - 1, 0)]), float(grid[min(k + 1, grid.size - 1)])
            g = (math.sqrt(5.0) - 1.0) / 2.0
            for _ in range(80):  # golden-section search for the maximum on [lo, hi]
                a, b = hi - g * (hi - lo), lo + g * (hi - lo)
                if self.p_net(a) < self.p_net(b):
                    lo = a
                else:
                    hi = b
            self.i_cap = 0.5 * (lo + hi)
            if warn and not self.peak_capped:
                warnings.warn(
                    f"fuel cell: P_net(i) has a maximum of {self.p_net(self.i_cap):.6g} W at "
                    f"i = {self.i_cap:.6g} A below i_max = {self.i_max:.6g} A; the usable "
                    "current is capped there (F8)",
                    stacklevel=3,
                )
            self.peak_capped = True
        self.p_net_max = self.p_net(self.i_cap)
        self._dv_at_peak = self.dv_stack_v

    def maybe_update_peak(self, v_ref_v: float) -> None:
        """Recompute i_cap once the decay grew by 0.1 % of ``v_ref_v`` since the last time."""
        if abs(self.dv_stack_v - self._dv_at_peak) > 1.0e-3 * v_ref_v:
            self.update_peak()

    def current_of_net_power(self, p_net: float, lo: float, hi: float) -> float:
        """Stack current on [lo, hi] that delivers ``p_net`` (end values outside the range)."""
        if hi < lo:
            return lo
        if p_net <= self.p_net(lo):
            return lo
        if p_net >= self.p_net(hi):
            return hi
        return solve_increasing(self.p_net, p_net, lo, hi, tol=1.0e-9 * max(1.0, p_net))

    # -- fuel ------------------------------------------------------------------------------------

    def set_fuel_pu_base(self, base_w: float) -> None:
        """Per-unit base of an ``sfc`` table with ``power_unit: pu`` (default p_rated_w; the
        unit sets the base of its fuel reference power)."""
        if isinstance(self.fuel, FuelSfc) and self._fuel_pu:
            self._fuel_p = [x * base_w for x in self._fuel_p_raw]

    def fuel_state(self, p_net: float, i: float, k_eol: float) -> tuple[float, float, float]:
        """(m_dot_H2 [kg/s], SFC [g/kWh], eta_net [-]) at P_net and stack current i."""
        lhv = self.cfg.lhv_kwh_per_kg
        if isinstance(self.fuel, FuelFaraday):
            f = self.fuel
            mdot = f.n_cells * i * M_H2_KG_PER_MOL / (2.0 * FARADAY_C_PER_MOL * f.fuel_utilisation)
            if p_net <= 0.0 or mdot <= 0.0:
                return mdot, 0.0, 0.0
            return mdot, 3.6e9 * mdot / p_net, p_net / (mdot * lhv * J_PER_KWH)
        bol = float(np.interp(p_net, self._fuel_p, self._fuel_bol))
        eol = float(np.interp(p_net, self._fuel_p, self._fuel_eol))
        value = k_eol * bol + (1.0 - k_eol) * eol
        if self.fuel.quantity == "eta":
            eta = max(0.0, value)
            sfc = 1000.0 / (lhv * eta) if eta > 0.0 else 0.0
        else:
            sfc = max(0.0, value)
            eta = 1000.0 / (lhv * sfc) if sfc > 0.0 else 0.0
        mdot = p_net * sfc / 3.6e9 if p_net > 0.0 else 0.0
        return mdot, sfc, eta

    # -- degradation -----------------------------------------------------------------------------

    def t_life_h(self, load: float) -> float:
        return float(np.interp(load, self._life_load, self._life_h))

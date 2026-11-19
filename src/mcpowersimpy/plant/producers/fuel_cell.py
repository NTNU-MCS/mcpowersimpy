from __future__ import annotations

from dataclasses import dataclass
import csv
import math
import numpy as np
from typing import Dict, Any, List, Tuple

from mcpowersimpy.core.units import Unit, StepResult, BusInjection
from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.resources import resolve_data_path, register_provenance


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))

@dataclass
class Pwl1D:
    xs: list[float]
    ys: list[float]

    def __call__(self, x: float) -> float:
        return float(np.interp(
            x, self.xs, self.ys,
            left=self.ys[0],
            right=self.ys[-1],
        ))

@dataclass
class Poly2:
    a0: float
    a1: float
    a2: float

    def __call__(self, x: float) -> float:
        return self.a0 + self.a1*x + self.a2*x*x
    
def fit_poly2_ls(x: list[float], y: list[float]) -> Poly2:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)

    X = np.column_stack([
        np.ones_like(x),
        x,
        x * x,
    ])

    theta, *_ = np.linalg.lstsq(X, y, rcond=None)
    a0, a1, a2 = theta
    return Poly2(a0, a1, a2)

class FuelCell(Unit):
    """FuelCell model using empirical fits and degradation curves.

    The model implements a PEM fuel cell stack with the following governing
    equations (all quantities are in SI units unless otherwise noted):

    * **Stack voltage** (polynomial fit ``v_stack_fn``)::

          v_fc = v_stack_fn(i_fc)

    * **Electrical losses** (power‑loss‑on‑power fit ``pbop_fn``)::

          p_bop = pbop_fn(i_fc)

    * **Gross electrical power**::

          p_gross = v_fc * i_fc

    * **Net electrical power delivered to the bus** (clamped at zero)::

          p_net = max(0, p_gross - p_bop)

    * **Load fraction** used for degradation calculations::

          load = p_net / p_max_w   (clamped to [0, 1])

    * **Remaining stack life** from the lifetime curve ``lifetime_fn``::

          t_life = lifetime_fn(load)

    * **Damage accumulation** (damage ∈ [0, 1])::

          damage_dot = 1 / t_life   (per hour)
          damage += dt_h * damage_dot
          damage = clamp(damage, 0, 1)
          k_eol = 1 - damage

    * **Specific fuel consumption (SFC)** interpolated between BoL and EoL::

          sfc = k_eol * sfc_bol_fn(p_net) + (1 - k_eol) * sfc_eol_fn(p_net)

    * **Net efficiency** (reference 3000 g/kWh corresponds to 100 %):

          eta = 3000 / sfc

    * **Current reference and ramp limiting**::

          i_ref = clamp(i_ref, 0, i_max_a)
          di    = clamp(i_ref - i_fc, -di_max*dt_s, +di_max*dt_s)
          i_fc += di
    """

    def initialize(self, ctx: SimulationContext) -> None:
        # --- state ---
        self.i_fc = float(self.params.get("i_init_a", 0.0))
        self.damage = float(self.params.get("damage_init", 0.0))

        if not (0.0 <= self.damage <= 1.0):
            raise ValueError("damage_init must be in [0, 1]")

        # --- ratings ---
        try:
            self.p_max_w = float(self.params["p_max_w"])
            self.p_rated_w = float(self.params["p_rated_w"])
            self.i_max_a = float(self.params["i_max_a"])
            self.di_max = float(self.params["di_max_a_per_s"])
        except KeyError as e:
            raise ValueError(f"FuelCell missing required rating parameter: {e}")

        # --- voltage limits ---
        try:
            self.v_min_v = float(self.params["v_min_v"])
            self.v_max_v = float(self.params["v_max_v"])
        except KeyError as e:
            raise ValueError(f"FuelCell missing voltage limit: {e}")

        if self.v_min_v >= self.v_max_v:
            raise ValueError("v_min_v must be less than v_max_v")

        # --- electrical performance ---
        elec_cfg = self.params["electrical_performance"]
        p = resolve_data_path(elec_cfg["file"], ctx.base_dir)
        register_provenance(ctx.provenance, p, kind="fuelcell_electrical")

        I, V, Pg, Pn = [], [], [], []
        with p.open("r", encoding="utf-8") as f:
            r = csv.DictReader(f)
            for row in r:
                I.append(float(row["Stack current [A]"]))
                V.append(float(row["Stack voltage [V]"]))
                Pg.append(float(row["Gross power [kW]"]) * 1e3)
                Pn.append(float(row["Net power [kW]"]) * 1e3)

        pbop = [pg - pn for pg, pn in zip(Pg, Pn)]

        self.v_stack_fn = fit_poly2_ls(I, V)
        self.pbop_fn = fit_poly2_ls(I, pbop)

        # --- fuel consumption ---
        sfc_cfg = self.params["sfc_curve"]
        p = resolve_data_path(sfc_cfg["file"], ctx.base_dir)
        register_provenance(ctx.provenance, p, kind="fuelcell_sfc")

        Pnet, sfc_bol, sfc_eol = [], [], []
        with p.open("r", encoding="utf-8") as f:
            r = csv.DictReader(f)
            for row in r:
                Pnet.append(float(row["Net Power Output [kW]"]) * 1e3)
                sfc_bol.append(float(row["SFC BoL [g/kWh]"]))
                sfc_eol.append(
                    float(row["SFC EoL [g/kWh]"])
                    if row["SFC EoL [g/kWh]"] else sfc_eol[-1]
                )

        self.sfc_bol_fn = Pwl1D(Pnet, sfc_bol)
        self.sfc_eol_fn = Pwl1D(Pnet, sfc_eol)

        # --- lifetime ---
        life_cfg = self.params["lifetime_curve"]
        p = resolve_data_path(life_cfg["file"], ctx.base_dir)
        register_provenance(ctx.provenance, p, kind="fuelcell_lifetime")

        load, life = [], []
        with p.open("r", encoding="utf-8") as f:
            r = csv.DictReader(f)
            for row in r:
                load.append(float(row["Load [%]"]) / 100.0)
                life.append(float(row["Expected stack lifetime [h]"]))

        self.lifetime_fn = Pwl1D(load, life)

    # --------------------------------------------------
    def available_p_range_pu(self, ctx: SimulationContext):
        base = ctx.buses[self.bus].base
        return (0.0, self.p_rated_w / base.s_base_va)

    # --------------------------------------------------
    def step(self, t_s: float, dt_s: float, ctx: SimulationContext) -> StepResult:
        base = ctx.buses[self.bus].base
        dt_h = dt_s / 3600.0

        # # -------------------------
        # # PR / CR mode
        # # -------------------------
        # mode = ctx.modes.get(self.name, "PR")

        # if mode == "CR":
        #     i_ref = float(ctx.setpoints_si.get(self.name, 0.0))
        # else:
        p_pu = float(ctx.setpoints_pu.get(self.name, 0.0))
        p_w = base.p_from_pu(p_pu)
        v_guess = self.v_stack_fn(self.i_fc)
        i_ref = p_w / max(v_guess, 1e-6)

        # -------------------------
        # Current limits + ramp
        # -------------------------
        i_ref = _clamp(i_ref, 0.0, self.i_max_a)
        di = _clamp(i_ref - self.i_fc, -self.di_max*dt_s, +self.di_max*dt_s)
        self.i_fc += di

        # -------------------------
        # Electrical power (BoL)
        # -------------------------
        v_fc = _clamp(self.v_stack_fn(self.i_fc), self.v_min_v, self.v_max_v)
        p_gross = v_fc * self.i_fc
        p_bop = self.pbop_fn(self.i_fc)
        p_net = max(0.0, p_gross - p_bop)

        # -------------------------
        # Degradation update
        # -------------------------
        load = _clamp(p_net / self.p_max_w, 0.0, 1.0)
        t_life = self.lifetime_fn(load)

        self.damage += dt_h / t_life
        self.damage = _clamp(self.damage, 0.0, 1.0)
        k_eol = 1.0 - self.damage

        # -------------------------
        # Fuel consumption / efficiency
        # -------------------------
        sfc_bol = self.sfc_bol_fn(p_net)
        sfc_eol = self.sfc_eol_fn(p_net)

        sfc = k_eol*sfc_bol + (1.0 - k_eol)*sfc_eol
        eta = 3000.0 / sfc

        # -------------------------
        # Bus injection
        # -------------------------
        injections = [
            BusInjection(bus=self.bus, p_w=p_net)
        ]

        metrics = {
            "i_fc_a": self.i_fc,
            "v_fc_v": v_fc,
            "p_gross_w": p_gross,
            "p_bop_w": p_bop,
            "p_net_w": p_net,
            "p_net_pu": base.p_to_pu(p_net),
            "damage": self.damage,
            "k_eol": k_eol,
            "sfc_g_per_kwh": sfc,
            "eta_net": eta,
        }

        return StepResult(injections=injections, metrics=metrics)
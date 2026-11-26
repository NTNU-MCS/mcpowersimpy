"""Component efficiency models of Ghimire et al. (2022), Table VIII, and their processing into
generic data (``tools/gen_ghimire2022.py``; provenance in ``data/generic/SOURCES.md``).

Source models (efficiency in %, x = load in % of rated power, taken as output power):

    eta(x) = (p2 x^2 + p1 x + p0) / (q2 x^2 + q1 x + q0)          (rational form; the diode
                                                                   rectifier is linear: q = 1)
    battery: eta(x, y) = c0 + c_soc x + c_crate y + c_soc_crate x y + c_crate2 y^2
                         + c_soc_crate2 x y^2 + c_crate3 y^3      (x = SoC in %, y = C-rate)

Processing: each component model is sampled at 5 to 100 % in steps of 5 %; below 5 % the
efficiency is held at its 5 % value (convention of Najjaran and Skjetne 2025). The samples are
converted to output-referred losses and fitted with the quadratic loss model (non-negative
least squares, ``core.efficiency.fit_quadratic_loss``). The source assumes zero no-load loss;
a fitted a0 is an addition of this repository (standby loss of the D4.2 loss model).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from mcpowersimpy.core.efficiency import LossFit, fit_quadratic_loss

LOAD_GRID_PCT = np.arange(5.0, 100.0001, 5.0)
FINE_GRID_PCT = np.arange(5.0, 100.0001, 1.0)


@dataclass(frozen=True)
class RationalModel:
    component: str
    group: str
    p: tuple[float, float, float]
    q: tuple[float, float, float]

    def eta_pct(self, x_pct):
        x = np.asarray(x_pct, dtype=float)
        num = self.p[0] * x * x + self.p[1] * x + self.p[2]
        den = self.q[0] * x * x + self.q[1] * x + self.q[2]
        return num / den

    def eta_pct_held(self, x_pct):
        """Efficiency with the 5 % convention (held at its 5 % value below 5 % load)."""
        return self.eta_pct(np.maximum(np.asarray(x_pct, dtype=float), 5.0))


def load_models(path: Path) -> list[RationalModel]:
    with path.open(encoding="utf-8") as f:
        return [
            RationalModel(
                r["component"],
                r["group"],
                (float(r["p2"]), float(r["p1"]), float(r["p0"])),
                (float(r["q2"]), float(r["q1"]), float(r["q0"])),
            )
            for r in csv.DictReader(f)
        ]


@dataclass(frozen=True)
class ComponentFit:
    model: RationalModel
    fit: LossFit
    max_abs_error_fine: float  # on the 1 % grid, 5..100 %

    @property
    def passes(self) -> bool:
        return self.fit.passes() and self.max_abs_error_fine <= 0.003


def fit_component(m: RationalModel) -> ComponentFit:
    load = LOAD_GRID_PCT / 100.0
    eta = m.eta_pct(LOAD_GRID_PCT) / 100.0
    fit = fit_quadratic_loss(load, eta, quantity="power", reference="output")
    x = FINE_GRID_PCT / 100.0
    model = x / (x + fit.a0 + fit.a1 * x + fit.a2 * x * x)
    err = float(np.max(np.abs(model - m.eta_pct(FINE_GRID_PCT) / 100.0)))
    return ComponentFit(m, fit, err)


@dataclass(frozen=True)
class BatteryEfficiencyModel:
    mode: str
    c: tuple[float, ...]  # c0, c_soc, c_crate, c_soc_crate, c_crate2, c_soc_crate2, c_crate3
    crate_min: float
    crate_max: float

    def eta_pct(self, soc_pct: float, c_rate: float) -> float:
        x, y = soc_pct, c_rate
        c = self.c
        return (
            c[0]
            + c[1] * x
            + c[2] * y
            + c[3] * x * y
            + c[4] * y * y
            + c[5] * x * y * y
            + c[6] * y**3
        )


def load_battery_models(path: Path) -> dict[str, BatteryEfficiencyModel]:
    keys = ("c0", "c_soc", "c_crate", "c_soc_crate", "c_crate2", "c_soc_crate2", "c_crate3")
    with path.open(encoding="utf-8") as f:
        return {
            r["mode"]: BatteryEfficiencyModel(
                r["mode"],
                tuple(float(r[k]) for k in keys),
                float(r["crate_min"]),
                float(r["crate_max"]),
            )
            for r in csv.DictReader(f)
        }

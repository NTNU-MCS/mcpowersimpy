"""Specific fuel oil consumption (SFOC) curves of generator sets.

SFOC in g/kWh as a function of the load in pu of the rating (``constant``, ``points``,
``load_pu_csv``) or of the power in kW (``power_csv``); piecewise-linear interpolation with
optional linear extrapolation at either end, results clipped at 0. Fuel flow:

    m_dot_fuel [kg/s] = SFOC [g/kWh] * P_basis [kW] / 3.6e6
"""

from __future__ import annotations

import csv
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.resources import register_provenance


def _interp(
    x: float, xs: tuple[float, ...], ys: tuple[float, ...], below: bool, above: bool
) -> float:
    """Piecewise-linear interpolation on sorted ``xs`` (scalar; numpy.interp inside the range)."""
    if x < xs[0]:
        if below:
            return ys[0] + (x - xs[0]) * (ys[1] - ys[0]) / (xs[1] - xs[0])
        return ys[0]
    if x >= xs[-1]:
        if above and x > xs[-1]:
            return ys[-2] + (x - xs[-2]) * (ys[-1] - ys[-2]) / (xs[-1] - xs[-2])
        return ys[-1]
    j = bisect_right(xs, x) - 1
    dx = xs[j + 1] - xs[j]
    if dx <= 0.0:
        return ys[j + 1]
    return (ys[j + 1] - ys[j]) / dx * (x - xs[j]) + ys[j]


@dataclass(frozen=True)
class SfocCurve:
    """SFOC curve on load in pu (``axis='load_pu'``) or power in kW (``axis='power_kw'``)."""

    xs: tuple[float, ...]
    ys: tuple[float, ...]
    axis: str = "load_pu"
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False

    def sfoc_g_per_kwh(self, load_pu: float, power_kw: float) -> float:
        if len(self.xs) == 1:
            return max(0.0, self.ys[0])
        x = max(0.0, load_pu if self.axis == "load_pu" else power_kw)
        return max(
            0.0,
            _interp(x, self.xs, self.ys, self.extrapolate_below_min, self.extrapolate_above_max),
        )


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


SfocUnit = Literal["g/kWh", "kg/kWh"]


class ConstantSfocSpec(_S):
    type: Literal["constant"]
    value: float = Field(200.0, ge=0.0)
    unit: SfocUnit = "g/kWh"


class PointsSfocSpec(_S):
    type: Literal["points"]
    points: list[tuple[float, float]] = Field(min_length=2)
    unit: SfocUnit = "g/kWh"
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False


class LoadCsvSfocSpec(_S):
    type: Literal["load_pu_csv"]
    file: DataFile
    load_col: str = "load_pu"
    sfoc_col: str = "sfoc_g_per_kwh"
    load_scale: float = Field(1.0, gt=0.0)
    unit: SfocUnit = "g/kWh"
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False


class PowerCsvSfocSpec(_S):
    type: Literal["power_csv"]
    file: DataFile
    power_col: str = "power_kw"
    sfoc_col: str = "sfoc_g_per_kwh"
    power_scale_to_kw: float = Field(1.0, gt=0.0)
    unit: SfocUnit = "g/kWh"
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False


SfocSpec = Annotated[
    ConstantSfocSpec | PointsSfocSpec | LoadCsvSfocSpec | PowerCsvSfocSpec,
    Field(discriminator="type"),
]

# v0.1 type names, mapped to the v1 names (used by the v0.1 migration).
V01_SFOC_TYPES = {
    "constant": "constant",
    "points": "points",
    "pwl": "points",
    "pwl_load_pu": "points",
    "csv": "load_pu_csv",
    "csv_load_pu": "load_pu_csv",
    "load_pu_csv": "load_pu_csv",
    "csv_power": "power_csv",
    "power_csv": "power_csv",
    "power_kw_csv": "power_csv",
}


def _to_g(value: float, unit: str) -> float:
    return 1000.0 * value if unit == "kg/kWh" else value


def _csv_points(
    path: str,
    x_col: str,
    y_col: str,
    x_scale: float,
    unit: str,
    provenance: list[dict[str, Any]],
    kind: str,
) -> list[tuple[float, float]]:
    p = Path(path)
    register_provenance(provenance, p, kind=kind)
    pts: list[tuple[float, float]] = []
    with p.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if (
            reader.fieldnames is None
            or x_col not in reader.fieldnames
            or y_col not in reader.fieldnames
        ):
            raise ValueError(f"SFOC CSV '{p}' needs columns '{x_col}' and '{y_col}'")
        for row in reader:
            pts.append((float(row[x_col]) * x_scale, _to_g(float(row[y_col]), unit)))
    if len(pts) < 2:
        raise ValueError(f"SFOC CSV '{p}' must contain at least two rows")
    return sorted(pts)


def build_sfoc(spec: BaseModel | None, provenance: list[dict[str, Any]]) -> SfocCurve:
    """Build the SFOC curve of a validated spec; None gives 200 g/kWh (v0.1 default)."""
    if spec is None:
        return SfocCurve((0.0,), (200.0,))
    if isinstance(spec, ConstantSfocSpec):
        return SfocCurve((0.0,), (_to_g(spec.value, spec.unit),))
    if isinstance(spec, PointsSfocSpec):
        pts = sorted((x, _to_g(y, spec.unit)) for x, y in spec.points)
        axis = "load_pu"
    elif isinstance(spec, LoadCsvSfocSpec):
        pts = _csv_points(
            spec.file,
            spec.load_col,
            spec.sfoc_col,
            spec.load_scale,
            spec.unit,
            provenance,
            "sfoc_csv_load_pu",
        )
        axis = "load_pu"
    elif isinstance(spec, PowerCsvSfocSpec):
        pts = _csv_points(
            spec.file,
            spec.power_col,
            spec.sfoc_col,
            spec.power_scale_to_kw,
            spec.unit,
            provenance,
            "sfoc_csv_power_kw",
        )
        axis = "power_kw"
    else:  # pragma: no cover - guarded by the discriminated union
        raise TypeError(type(spec))
    return SfocCurve(
        tuple(p[0] for p in pts),
        tuple(p[1] for p in pts),
        axis,
        spec.extrapolate_below_min,
        spec.extrapolate_above_max,
    )


# -- convex fuel models for EEMS strategies (WP5) ------------------------------------------------


@dataclass(frozen=True)
class ConvexFuelModel:
    """Convex fuel-rate model F(P) of a genset, P the electrical output (W), F in kg/s.

    Convexity matters for the fuel rate F(P) = SFOC(P) P, not for SFOC(P): an EEMS that adds
    fuel rates of several gensets and minimises their sum needs F convex (an LP needs F piecewise
    linear and convex). The measured curve of the plant is kept; only strategies use this model.

    - ``hull``: lower convex envelope of the samples (P_j, F_j) of the plant mapping on the window
      [p_min_w, p_max_w] (monotone chain); exact at its vertices, below the plant curve
      elsewhere. ``segments()`` gives the LP form F >= s_i P + c_i.
    - ``quadratic``: least-squares fit F = a + b P + c P^2 with c >= 0 (smoothed, the quadratic
      fuel-rate form of Zahedi et al. 2014); with c < 0 unconstrained, the linear fit is used.

    ``max_dev_g_per_kwh``: largest |SFOC_model - SFOC_plant| over the samples with P > 0.
    """

    method: str
    p_w: tuple[float, ...]
    f_kg_s: tuple[float, ...]
    coeffs: tuple[float, float, float] | None
    p_min_w: float
    p_max_w: float
    max_dev_g_per_kwh: float

    def fuel_rate(self, p_w: float) -> float:
        p = min(max(p_w, self.p_min_w), self.p_max_w)
        if self.coeffs is not None:
            a, b, c = self.coeffs
            return a + b * p + c * p * p
        return _interp(p, self.p_w, self.f_kg_s, False, False)

    def sfoc_g_per_kwh(self, p_w: float) -> float:
        """Specific fuel consumption of the model (g/kWh) at p_w > 0."""
        return self.fuel_rate(p_w) * 3.6e9 / p_w

    def segments(self) -> list[tuple[float, float]]:
        """(slope kg/J, intercept kg/s) of the hull segments; F(P) = max over them on the
        window (``hull`` only)."""
        if self.coeffs is not None:
            raise ValueError("segments() is defined for the hull model")
        out = []
        for (p0, f0), (p1, f1) in zip(
            zip(self.p_w[:-1], self.f_kg_s[:-1], strict=True),
            zip(self.p_w[1:], self.f_kg_s[1:], strict=True),
            strict=True,
        ):
            s = (f1 - f0) / (p1 - p0)
            out.append((s, f0 - s * p0))
        return out


def lower_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Lower convex envelope of points sorted by x (Andrew's monotone chain)."""
    hull: list[tuple[float, float]] = []
    for p in sorted(points):
        while len(hull) >= 2:
            (x1, y1), (x2, y2) = hull[-2], hull[-1]
            # drop the middle point unless it lies strictly below the chord (convex turn)
            if (x2 - x1) * (p[1] - y1) - (y2 - y1) * (p[0] - x1) <= 0.0:
                hull.pop()
            else:
                break
        hull.append(p)
    return hull


def fuel_rate_model(
    genset: Any,
    method: Literal["hull", "quadratic"] = "hull",
    n_grid: int = 200,
    p_min_w: float | None = None,
    p_max_w: float | None = None,
) -> ConvexFuelModel:
    """Convex fuel model of an ``ACGeneratorSet`` from its own mapping ``fuel_rate_at`` on
    ``n_grid`` + 1 equidistant outputs over the window. Default window: from the larger of
    ``p_min_pu`` S and the first point of the SFOC data (an extrapolation below the data is not a
    measurement) to ``p_max_pu`` S, S the generator rating."""
    import numpy as np

    from mcpowersimpy.core.contract import StepContext

    if genset._buses is None:
        raise ValueError(f"genset '{genset.name}' is not attached to a network")
    c = genset.cfg
    s_r = genset.s_rating(StepContext(0.0, 1.0, genset._buses))
    curve = genset._sfoc
    lo = c.p_min_pu * s_r
    if len(curve.xs) > 1:
        if curve.axis == "power_kw":
            first = curve.xs[0] * 1000.0
        else:
            base = (
                c.engine_rated_power_w
                if c.fuel_power_basis == "mechanical" and c.engine_rated_power_w
                else s_r
            )
            first = curve.xs[0] * base
        lo = max(lo, first)
    lo = lo if p_min_w is None else p_min_w
    hi = c.p_max_pu * s_r if p_max_w is None else p_max_w
    if not hi > lo >= 0.0:
        raise ValueError(f"fuel model window [{lo}, {hi}] W is empty")
    ps = [lo + (hi - lo) * j / n_grid for j in range(n_grid + 1)]
    fs = [genset.fuel_rate_at(p) for p in ps]
    if method == "hull":
        hull = lower_hull(list(zip(ps, fs, strict=True)))
        model = ConvexFuelModel(
            "hull",
            tuple(p for p, _ in hull),
            tuple(f for _, f in hull),
            None,
            lo,
            hi,
            0.0,
        )
    elif method == "quadratic":
        x = np.asarray(ps)
        y = np.asarray(fs)
        coef = np.polyfit(x, y, 2)  # c, b, a
        cq, bq, aq = (float(v) for v in coef)
        if cq < 0.0:
            bq, aq = (float(v) for v in np.polyfit(x, y, 1))
            cq = 0.0
        model = ConvexFuelModel("quadratic", (), (), (aq, bq, cq), lo, hi, 0.0)
    else:
        raise ValueError(f"unknown fuel model method '{method}' (hull, quadratic)")
    dev = max(
        (
            abs(model.sfoc_g_per_kwh(p) - f * 3.6e9 / p)
            for p, f in zip(ps, fs, strict=True)
            if p > 0
        ),
        default=0.0,
    )
    return ConvexFuelModel(model.method, model.p_w, model.f_kg_s, model.coeffs, lo, hi, float(dev))

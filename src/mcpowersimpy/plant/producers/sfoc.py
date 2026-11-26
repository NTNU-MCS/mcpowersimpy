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

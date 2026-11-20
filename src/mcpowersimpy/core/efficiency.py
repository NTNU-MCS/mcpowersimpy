from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Tuple

import numpy as np

from mcpowersimpy.core.resources import register_provenance, resolve_data_path


def _clip_eta(val: float) -> float:
    return max(1e-6, min(float(val), 1.0))

class EfficiencyModel:
    """Interface for efficiency models."""

    def eta(self, p_out_pu: float, **op: Any) -> float:
        raise NotImplementedError

    def meta(self) -> Dict[str, Any]:
        return {"type": self.__class__.__name__}


@dataclass(frozen=True)
class ConstantEfficiency(EfficiencyModel):
    eta_const: float = 0.98

    def eta(self, p_out_pu: float, **op: Any) -> float:
        return _clip_eta(self.eta_const)

    def meta(self) -> Dict[str, Any]:
        return {"type": "constant", "eta": self.eta_const}


@dataclass(frozen=True)
class PiecewiseLinearEfficiency(EfficiencyModel):
    """
    Piecewise linear eta(load_pu) interpolation.
    points: tuple of (load_pu, eta)
    """
    points: Tuple[Tuple[float, float], ...]

    def eta(self, p_out_pu: float, **op: Any) -> float:
        x = float(max(0.0, p_out_pu))
        xp = np.array([p[0] for p in self.points], dtype=float)
        yp = np.array([p[1] for p in self.points], dtype=float)
        y = float(np.interp(x, xp, yp))  # clamp outside range
        return _clip_eta(y)

    def meta(self) -> Dict[str, Any]:
        return {"type": "pwl_1d", "points": list(self.points)}


@dataclass(frozen=True)
class CurrentCsvSIEfficiency(EfficiencyModel):
    """
    Efficiency curve eta(current_a), where current is given in SI units.
    Intended for supplier curves such as efficiency vs output current.
    """
    points: Tuple[Tuple[float, float], ...]
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_current_a" not in op:
            raise ValueError("CurrentCsvSIEfficiency requires output_current_a")

        x = abs(float(op["output_current_a"]))
        xp = np.array([p[0] for p in self.points], dtype=float)
        yp = np.array([p[1] for p in self.points], dtype=float)

        if len(xp) < 2:
            raise ValueError("current_csv_si efficiency requires >= 2 points")

        # below range
        if x < xp[0]:
            if self.extrapolate_below_min:
                x0, x1 = xp[0], xp[1]
                y0, y1 = yp[0], yp[1]
                y = y0 + (x - x0) * (y1 - y0) / (x1 - x0)
            else:
                y = yp[0]
            return _clip_eta(y)

        # above range
        if x > xp[-1]:
            if self.extrapolate_above_max:
                x0, x1 = xp[-2], xp[-1]
                y0, y1 = yp[-2], yp[-1]
                y = y0 + (x - x0) * (y1 - y0) / (x1 - x0)
            else:
                y = yp[-1]
            return _clip_eta(y)

        y = float(np.interp(x, xp, yp))
        return _clip_eta(y)

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "current_csv_si",
            "points": list(self.points),
            "extrapolate_below_min": self.extrapolate_below_min,
            "extrapolate_above_max": self.extrapolate_above_max,
        }


@dataclass(frozen=True)
class PowerCsvSIEfficiency(EfficiencyModel):
    """
    Efficiency curve eta(power), where power is given in SI units.
    By default the operating axis uses output_power_w supplied by the unit.
    """
    points_w: Tuple[Tuple[float, float], ...]
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op:
            raise ValueError("PowerCsvSIEfficiency requires output_power_w")

        x = abs(float(op["output_power_w"]))
        xp = np.array([p[0] for p in self.points_w], dtype=float)
        yp = np.array([p[1] for p in self.points_w], dtype=float)

        if len(xp) < 2:
            raise ValueError("power_csv_si efficiency requires >= 2 points")

        if x < xp[0]:
            if self.extrapolate_below_min:
                x0, x1 = xp[0], xp[1]
                y0, y1 = yp[0], yp[1]
                y = y0 + (x - x0) * (y1 - y0) / (x1 - x0)
            else:
                y = yp[0]
            return _clip_eta(y)

        if x > xp[-1]:
            if self.extrapolate_above_max:
                x0, x1 = xp[-2], xp[-1]
                y0, y1 = yp[-2], yp[-1]
                y = y0 + (x - x0) * (y1 - y0) / (x1 - x0)
            else:
                y = yp[-1]
            return _clip_eta(y)

        y = float(np.interp(x, xp, yp))
        return _clip_eta(y)

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "power_csv_si",
            "points_w": list(self.points_w),
            "extrapolate_below_min": self.extrapolate_below_min,
            "extrapolate_above_max": self.extrapolate_above_max,
        }


@dataclass(frozen=True)
class QuadraticLossEfficiency(EfficiencyModel):
    """
    Loss model fit p_loss = a0_w + a1*|P| + a2_per_w*P^2,
    with eta = P_out / (P_out + p_loss).

    Note: fixed losses (a0_w) only affect eta when power is non-zero.
    At zero transfer this simplified power-port model returns eta = 1.0.
    """
    a0_w: float = 0.0
    a1: float = 0.0
    a2_per_w: float = 0.0

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op:
            raise ValueError("QuadraticLossEfficiency requires output_power_w")

        p_out_w = abs(float(op["output_power_w"]))
        if p_out_w <= 1e-12:
            return 1.0

        p_loss_w = max(0.0, self.a0_w + self.a1 * p_out_w + self.a2_per_w * (p_out_w ** 2))
        eta = p_out_w / max(p_out_w + p_loss_w, 1e-12)
        return _clip_eta(eta)

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "quadratic_loss",
            "a0_w": self.a0_w,
            "a1": self.a1,
            "a2_per_w": self.a2_per_w,
        }

def build_efficiency_model(cfg: Dict[str, Any], base_dir: Path | None = None,provenance_list=None) -> EfficiencyModel:
    """
    Supported examples:
      {"type": "constant", "eta": 0.98}
      {"type": "pwl_1d", "points": [[0.0, 0.90], [0.5, 0.97], [1.0, 0.96]]}
      {"type": "current_csv_si", "file": "data/eff_vs_output_current.csv", "current_col": "current_a", "eta_col": "eta"}
    """
    if not cfg:
        return ConstantEfficiency(0.98)

    t = str(cfg.get("type", "constant")).lower()

    if t == "constant":
        return ConstantEfficiency(float(cfg.get("eta", 0.98)))

    if t in ("pwl_1d", "piecewise", "piecewise_linear"):
        pts = cfg.get("points", None)
        if not pts or len(pts) < 2:
            raise ValueError("pwl_1d efficiency requires >= 2 points")
        points = tuple(sorted(((float(a), float(b)) for a, b in pts), key=lambda p: p[0]))
        return PiecewiseLinearEfficiency(points=points)

    if t in ("pwl_csv_1d", "csv_1d"):
        if base_dir is None or provenance_list is None:
            raise ValueError("pwl_csv_1d requires base_dir and provenance_list")
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("pwl_csv_1d requires 'file'")
        return load_pwl_csv(
            file_path=str(file_path),
            base_dir=base_dir,
            provenance_list=provenance_list,
            x_col=str(cfg.get("x_col", "load_pu")),
            y_col=str(cfg.get("eta_col", "eta")),
        )

    if t in ("current_csv_si", "csv_current_si", "eff_vs_current_si"):
        if base_dir is None or provenance_list is None:
            raise ValueError("current_csv_si requires base_dir and provenance_list")
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("current_csv_si requires 'file'")
        return load_current_csv_si(
            file_path=str(file_path),
            base_dir=base_dir,
            provenance_list=provenance_list,
            current_col=str(cfg.get("current_col", "current_a")),
            eta_col=str(cfg.get("eta_col", "eta")),
            extrapolate_below_min=bool(cfg.get("extrapolate_below_min", False)),
            extrapolate_above_max=bool(cfg.get("extrapolate_above_max", False)),
        )

    if t in ("power_csv_si", "csv_power_si", "eff_vs_power_si"):
        if base_dir is None or provenance_list is None:
            raise ValueError("power_csv_si requires base_dir and provenance_list")
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("power_csv_si requires 'file'")
        return load_power_csv_si(
            file_path=str(file_path),
            base_dir=base_dir,
            provenance_list=provenance_list,
            power_col=str(cfg.get("power_col", "power_w")),
            eta_col=str(cfg.get("eta_col", "eta")),
            power_scale_to_w=float(cfg.get("power_scale_to_w", 1.0)),
            extrapolate_below_min=bool(cfg.get("extrapolate_below_min", False)),
            extrapolate_above_max=bool(cfg.get("extrapolate_above_max", False)),
        )

    if t in ("quadratic_loss", "loss_model_fit", "poly2_loss"):
        return QuadraticLossEfficiency(
            a0_w=float(cfg.get("a0_w", 0.0)),
            a1=float(cfg.get("a1", 0.0)),
            a2_per_w=float(cfg.get("a2_per_w", 0.0)),
        )
    raise ValueError(f"Unknown efficiency model type: {cfg.get('type')}")


def load_pwl_csv(file_path: str, base_dir: Path, provenance_list, x_col: str = "load_pu", y_col: str = "eta") -> PiecewiseLinearEfficiency:
    p = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, p, kind="efficiency_curve")

    xs, ys = [], []
    with p.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            x = float(row[x_col])
            y = float(row[y_col])
            if y > 1.0:
                y *= 0.01  # allow percent-style eta inputs
            xs.append(x)
            ys.append(y)

    points = tuple(sorted(zip(xs, ys), key=lambda t: t[0]))
    return PiecewiseLinearEfficiency(points=points)


def load_current_csv_si(file_path: str, base_dir: Path, provenance_list, current_col: str = "current_a", eta_col: str = "eta", 
                        extrapolate_below_min: bool = False, extrapolate_above_max: bool = False) -> CurrentCsvSIEfficiency:
    p = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, p, kind="efficiency_curve")

    xs, ys = [], []
    with p.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            x = float(row[current_col])
            y = float(row[eta_col])
            if y > 1.0:
                y *= 0.01  # allow percent-style eta inputs
            xs.append(x)
            ys.append(y)

    points = tuple(sorted(zip(xs, ys), key=lambda t: t[0]))
    return CurrentCsvSIEfficiency(
        points=points,
        extrapolate_below_min=extrapolate_below_min,
        extrapolate_above_max=extrapolate_above_max,
    )

def load_power_csv_si(
    file_path: str,
    base_dir: Path,
    provenance_list,
    power_col: str = "power_w",
    eta_col: str = "eta",
    power_scale_to_w: float = 1.0,
    extrapolate_below_min: bool = False,
    extrapolate_above_max: bool = False,
) -> PowerCsvSIEfficiency:
    p = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, p, kind="efficiency_curve")

    xs, ys = [], []
    with p.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            x = float(row[power_col]) * power_scale_to_w
            y = float(row[eta_col])
            if y > 1.0:
                y *= 0.01
            xs.append(x)
            ys.append(y)

    points = tuple(sorted(zip(xs, ys), key=lambda t: t[0]))
    return PowerCsvSIEfficiency(
        points_w=points,
        extrapolate_below_min=extrapolate_below_min,
        extrapolate_above_max=extrapolate_above_max,
    )
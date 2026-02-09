from __future__ import annotations
from dataclasses import dataclass
from typing import Dict, Any, List, Tuple

import numpy as np

from pathlib import Path
import csv
from mcpowersimpy.core.resources import resolve_data_path, register_provenance

class EfficiencyModel:
    """Interface for efficiency models."""
    def eta(self, p_out_pu: float) -> float:
        raise NotImplementedError

    def meta(self) -> Dict[str, Any]:
        return {"type": self.__class__.__name__}


@dataclass(frozen=True)
class ConstantEfficiency(EfficiencyModel):
    eta_const: float = 0.98

    def eta(self, p_out_pu: float) -> float:
        e = float(self.eta_const)
        return max(1e-6, min(e, 1.0))

    def meta(self) -> Dict[str, Any]:
        return {"type": "constant", "eta": self.eta_const}


@dataclass(frozen=True)
class PiecewiseLinearEfficiency(EfficiencyModel):
    """
    Piecewise linear eta(load_pu) interpolation.
    points: list of (load_pu, eta)
    """
    points: Tuple[Tuple[float, float], ...]

    def eta(self, p_out_pu: float) -> float:
        x = float(max(0.0, p_out_pu))
        xp = np.array([p[0] for p in self.points], dtype=float)
        yp = np.array([p[1] for p in self.points], dtype=float)

        # clamp outside range
        y = float(np.interp(x, xp, yp))
        return max(1e-6, min(y, 1.0))

    def meta(self) -> Dict[str, Any]:
        return {"type": "pwl_1d", "points": list(self.points)}


def build_efficiency_model(cfg: Dict[str, Any], base_dir: Path | None = None, provenance_list=None) -> EfficiencyModel:
    """
    cfg examples:
      {"type": "constant", "eta": 0.98}
      {"type": "pwl_1d", "points": [[0.0, 0.90], [0.5, 0.97], [1.0, 0.96]]}
    """
    if not cfg:
        return ConstantEfficiency(0.98)

    t = str(cfg.get("type", "constant")).lower()

    if t == "constant":
        return ConstantEfficiency(float(cfg.get("eta", 0.98)))

    if t in ("pwl_1d", "piecewise", "piecewise_linear"):
        pts = cfg.get("points", None)
        if not pts or len(pts) < 2:
            raise ValueError("pwl_1d efficiency requires >=2 points")
        points = tuple(sorted(((float(a), float(b)) for a, b in pts), key=lambda p: p[0]))
        return PiecewiseLinearEfficiency(points=points)

    if t in ("pwl_csv_1d", "csv_1d"):
        if base_dir is None or provenance_list is None:
            raise ValueError("pwl_csv_1d requires base_dir and provenance_list")
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("pwl_csv_1d requires 'file'")
        return load_pwl_csv(str(file_path), base_dir, provenance_list)

    raise ValueError(f"Unknown efficiency model type: {cfg.get('type')}")


def load_pwl_csv(file_path: str, base_dir: Path, provenance_list) -> "PiecewiseLinearEfficiency":
    p = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, p, kind="efficiency_curve")

    xs, ys = [], []
    with p.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            xs.append(float(row["load_pu"]))
            ys.append(float(row["eta"]))

    points = tuple(sorted(zip(xs, ys), key=lambda t: t[0]))
    return PiecewiseLinearEfficiency(points=points)


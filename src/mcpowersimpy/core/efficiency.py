"""Efficiency and loss models of converter stages.

Two families share one interface (``EfficiencyModel``):

- efficiency curves eta(x) (constant, PWL in pu, CSV vs power or current, 2-D table vs power
  and DC voltage). A two-port applies them at its axis port A (``plant.common``):
  P_B = -eta * P_A if P_A >= 0, P_B = -P_A / eta if P_A < 0.
- loss models (``is_loss_model``): the loss is given directly as a function of the axis-port
  quantity x (D4.2 Sec. 4.2 to 4.3), P_loss = a0 + a1 |x| + a2 x^2, and the two-port uses
  P_B = -P_A + P_loss(x) in both directions. The standby loss a0 is drawn at zero transfer.
  ``quadratic_loss_pu`` gives the coefficients in per unit of a rating S_r:
  P_loss = S_r (a0 + a1 |p| + a2 p^2), p = P / S_r.

Per-unit curves (``pwl_1d``, ``pwl_csv_1d``, ``quadratic_loss_pu``) refer to the axis bus S_base
unless they carry their own ``rating_w``; ``op['axis_s_base_va']`` carries the bus base.

``loss_w(p_axis_w, load_pu, **op)`` gives the loss of every model for a signed axis-port power
(positive when power enters the unit at A). ``op`` carries the operating point: axis power
``output_power_w`` (magnitude) and current ``output_current_a``, axis voltage, ``forward``
(flow from the unit's input port to its output port) and ``port_voltage_v`` (all port voltages).
``fit_quadratic_loss`` fits a0, a1, a2 >= 0 to efficiency points and reports the efficiency error
against the D4.2 target of +-0.3 % absolute.
"""

from __future__ import annotations

import csv
import itertools
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Sequence, Tuple

import numpy as np

from mcpowersimpy.core.resources import register_provenance, resolve_data_path

ETA_FIT_TOL = 0.003  # D4.2 Ch. 8: efficiencies at supplied points within +-0.3 % absolute


def _clip_eta(val: float) -> float:
    return max(1e-6, min(float(val), 1.0))


class EfficiencyModel:
    """Interface for efficiency models (curves eta(x) or loss models, see module docstring)."""

    is_loss_model: bool = False

    def eta(self, p_out_pu: float, **op: Any) -> float:
        raise NotImplementedError

    def loss_w(self, p_axis_w: float, load_pu: float, **op: Any) -> float:
        """Loss (W) at signed axis-port power ``p_axis_w`` (positive: power enters at A).

        Efficiency curves: (1 - eta) P_A when power enters at A, (1/eta - 1) |P_A| when it
        leaves at A (so that P_B = -eta P_A or -P_A / eta).
        """
        eta = self.eta(load_pu, **op)
        if p_axis_w >= 0.0:
            return (1.0 - eta) * p_axis_w
        return (1.0 / eta - 1.0) * -p_axis_w

    def meta(self) -> Dict[str, Any]:
        return {"type": self.__class__.__name__}


@dataclass(frozen=True)
class ConstantEfficiency(EfficiencyModel):
    eta_const: float = 0.98

    def eta(self, p_out_pu: float, **op: Any) -> float:
        return _clip_eta(self.eta_const)

    def meta(self) -> Dict[str, Any]:
        return {"type": "constant", "eta": self.eta_const}


def _cache_points(obj: Any, points: Sequence[Tuple[float, float]], xa: str, ya: str) -> None:
    """Store the x and y arrays of ``points`` on a frozen dataclass (read-only arrays)."""
    xp = np.array([p[0] for p in points], dtype=float)
    yp = np.array([p[1] for p in points], dtype=float)
    xp.flags.writeable = False
    yp.flags.writeable = False
    object.__setattr__(obj, xa, xp)
    object.__setattr__(obj, ya, yp)


@dataclass(frozen=True)
class PiecewiseLinearEfficiency(EfficiencyModel):
    """Piecewise linear eta(x), x the load in pu; end values held outside the points (so a curve
    that starts at 0.05 pu holds its 5 % value below 0.05 pu).

    ``points``: tuple of (load_pu, eta). ``rating_w`` (optional) is the curve's own per-unit
    base: x = |P| / rating_w with P = ``op['output_power_w']``. Without it x is the load in pu
    passed by the unit (axis bus S_base for a converter).
    """

    points: Tuple[Tuple[float, float], ...]
    rating_w: float | None = None
    _xp: np.ndarray = field(init=False, repr=False, compare=False)
    _yp: np.ndarray = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:  # interpolation arrays built once (WP7; same values)
        _cache_points(self, self.points, "_xp", "_yp")

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if self.rating_w is not None:
            if "output_power_w" not in op:
                raise ValueError("pwl efficiency with rating_w requires output_power_w")
            p_out_pu = abs(float(op["output_power_w"])) / self.rating_w
        x = float(max(0.0, p_out_pu))
        y = float(np.interp(x, self._xp, self._yp))  # clamp outside range
        return _clip_eta(y)

    def meta(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"type": "pwl_1d", "points": list(self.points)}
        if self.rating_w is not None:
            out["rating_w"] = self.rating_w
        return out


@dataclass(frozen=True)
class CurrentCsvSIEfficiency(EfficiencyModel):
    """
    Efficiency curve eta(current_a), where current is given in SI units.
    Intended for supplier curves such as efficiency vs output current.
    """

    points: Tuple[Tuple[float, float], ...]
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False
    _xp: np.ndarray = field(init=False, repr=False, compare=False)
    _yp: np.ndarray = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _cache_points(self, self.points, "_xp", "_yp")

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_current_a" not in op:
            raise ValueError("CurrentCsvSIEfficiency requires output_current_a")

        x = abs(float(op["output_current_a"]))
        xp, yp = self._xp, self._yp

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
    _xp: np.ndarray = field(init=False, repr=False, compare=False)
    _yp: np.ndarray = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        _cache_points(self, self.points_w, "_xp", "_yp")

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op:
            raise ValueError("PowerCsvSIEfficiency requires output_power_w")

        x = abs(float(op["output_power_w"]))
        xp, yp = self._xp, self._yp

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
    """Loss model P_loss = a0_w + a1 |P| + a2_per_w P^2 at the axis-port power P (D4.2 AFE,
    DAB and FC converter loss fits).

    The two-port applies the loss in both directions (P_B = -P_A + P_loss) and draws a0_w at zero
    transfer. ``eta`` (metrics and capability estimates) is P / (P + P_loss), 1 at P = 0.
    """

    a0_w: float = 0.0
    a1: float = 0.0
    a2_per_w: float = 0.0
    is_loss_model = True

    def _loss(self, x: float) -> float:
        return max(0.0, self.a0_w + self.a1 * x + self.a2_per_w * x * x)

    def loss_w(self, p_axis_w: float, load_pu: float, **op: Any) -> float:
        return self._loss(abs(float(p_axis_w)))

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op:
            raise ValueError("QuadraticLossEfficiency requires output_power_w")

        p_out_w = abs(float(op["output_power_w"]))
        if p_out_w <= 1e-12:
            return 1.0
        return _clip_eta(p_out_w / max(p_out_w + self._loss(p_out_w), 1e-12))

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "quadratic_loss",
            "a0_w": self.a0_w,
            "a1": self.a1,
            "a2_per_w": self.a2_per_w,
        }


def quadratic_loss_pu_w(
    a0_pu: float, a1: float, a2_pu: float, rating_w: float, p_w: float
) -> float:
    """P_loss = S_r (a0 + a1 |p| + a2 p^2), p = P / S_r: a per-unit quadratic loss fit on the
    rating S_r, in W (= a0 S_r + a1 |P| + a2 P^2 / S_r)."""
    x = abs(float(p_w)) / rating_w
    return max(0.0, rating_w * (a0_pu + a1 * x + a2_pu * x * x))


@dataclass(frozen=True)
class QuadraticLossPuEfficiency(EfficiencyModel):
    """Loss model P_loss = S_r (a0 + a1 |p| + a2 p^2), p = P / S_r, at the axis-port power P, with
    the coefficients in per unit of the rating S_r (``rating_w``; None: the axis bus S_base,
    ``op['axis_s_base_va']``). Same use as ``QuadraticLossEfficiency`` (equal to it with
    a0_w = a0 S_r, a2_per_w = a2 / S_r), for fits made on a rated power such as
    ``data/generic/efficiency/ghimire2022_quadratic_loss_fits.csv``."""

    a0_pu: float = 0.0
    a1: float = 0.0
    a2_pu: float = 0.0
    rating_w: float | None = None
    is_loss_model = True

    def _rating(self, op: Dict[str, Any]) -> float:
        if self.rating_w is not None:
            return self.rating_w
        s = op.get("axis_s_base_va")
        if s is None or not s > 0.0:
            raise ValueError("quadratic_loss_pu without rating_w requires axis_s_base_va")
        return float(s)

    def loss_w(self, p_axis_w: float, load_pu: float, **op: Any) -> float:
        return quadratic_loss_pu_w(self.a0_pu, self.a1, self.a2_pu, self._rating(op), p_axis_w)

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op:
            raise ValueError("QuadraticLossPuEfficiency requires output_power_w")
        p = abs(float(op["output_power_w"]))
        if p <= 1e-12:
            return 1.0
        return _clip_eta(p / max(p + self.loss_w(p, p_out_pu, **op), 1e-12))

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "quadratic_loss_pu",
            "a0_pu": self.a0_pu,
            "a1": self.a1,
            "a2_pu": self.a2_pu,
            "rating_w": self.rating_w,
        }


@dataclass(frozen=True)
class QuadraticLossCurrentEfficiency(EfficiencyModel):
    """Loss model P_loss = a0_w + a1_w_per_a |I| + a2_w_per_a2 I^2 at the axis-port current I
    (D4.2 DC hub: c0 + c1 |i_b| + c2 i_b^2 at the battery-side current)."""

    a0_w: float = 0.0
    a1_w_per_a: float = 0.0
    a2_w_per_a2: float = 0.0
    is_loss_model = True

    def _loss(self, i: float) -> float:
        return max(0.0, self.a0_w + self.a1_w_per_a * i + self.a2_w_per_a2 * i * i)

    def loss_w(self, p_axis_w: float, load_pu: float, **op: Any) -> float:
        if "output_current_a" not in op:
            raise ValueError("QuadraticLossCurrentEfficiency requires output_current_a")
        return self._loss(abs(float(op["output_current_a"])))

    def eta(self, p_out_pu: float, **op: Any) -> float:
        p = abs(float(op.get("output_power_w", 0.0)))
        if p <= 1e-12:
            return 1.0
        loss = self.loss_w(p, p_out_pu, **op)
        return _clip_eta(p / max(p + loss, 1e-12))

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "quadratic_loss_current",
            "a0_w": self.a0_w,
            "a1_w_per_a": self.a1_w_per_a,
            "a2_w_per_a2": self.a2_w_per_a2,
        }


@dataclass(frozen=True)
class DirectionalEfficiency(EfficiencyModel):
    """Separate models for forward flow (input port to output port) and reverse flow, selected
    by ``op['forward']`` (default forward). Example: AFE rectifier (Q1) and inverter (Q3)."""

    forward: EfficiencyModel
    reverse: EfficiencyModel

    @property
    def is_loss_model(self) -> bool:  # type: ignore[override]
        return self.forward.is_loss_model or self.reverse.is_loss_model

    def _pick(self, op: Dict[str, Any]) -> EfficiencyModel:
        return self.forward if op.get("forward", True) else self.reverse

    def eta(self, p_out_pu: float, **op: Any) -> float:
        return self._pick(op).eta(p_out_pu, **op)

    def loss_w(self, p_axis_w: float, load_pu: float, **op: Any) -> float:
        return self._pick(op).loss_w(p_axis_w, load_pu, **op)

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "directional",
            "forward": self.forward.meta(),
            "reverse": self.reverse.meta(),
        }


@dataclass(frozen=True)
class Table2DEfficiency(EfficiencyModel):
    """eta(P, V) on a full grid: power ``powers_w`` (axis-port power magnitude, W) and voltage
    ``voltages_v`` of port ``voltage_port`` (V); bilinear interpolation, end values held outside
    the grid. D4.2 inverter loss f_inv(p_lvac, V_lvdc)."""

    powers_w: Tuple[float, ...]
    voltages_v: Tuple[float, ...]
    etas: Tuple[Tuple[float, ...], ...]  # etas[j][i]: voltage j, power i
    voltage_port: str

    def eta(self, p_out_pu: float, **op: Any) -> float:
        if "output_power_w" not in op or "port_voltage_v" not in op:
            raise ValueError("Table2DEfficiency requires output_power_w and port_voltage_v")
        p = abs(float(op["output_power_w"]))
        v = float(op["port_voltage_v"][self.voltage_port])
        xp = np.asarray(self.powers_w, dtype=float)
        rows = [float(np.interp(p, xp, np.asarray(r, dtype=float))) for r in self.etas]
        return _clip_eta(float(np.interp(v, np.asarray(self.voltages_v, dtype=float), rows)))

    def meta(self) -> Dict[str, Any]:
        return {
            "type": "table_2d",
            "powers_w": list(self.powers_w),
            "voltages_v": list(self.voltages_v),
            "voltage_port": self.voltage_port,
        }


# -- quadratic loss fit -----------------------------------------------------------------------


@dataclass(frozen=True)
class LossFit:
    """Result of ``fit_quadratic_loss``: P_loss = a0 + a1 x + a2 x^2 (x in W or A) and the
    absolute efficiency error of the fitted model at every supplied point."""

    a0: float
    a1: float
    a2: float
    quantity: str
    reference: str
    errors: Tuple[float, ...]

    @property
    def max_abs_error(self) -> float:
        return max((abs(e) for e in self.errors), default=0.0)

    def passes(self, tol: float = ETA_FIT_TOL) -> bool:
        return self.max_abs_error <= tol


def _eta_from_loss(p: float, loss: float, reference: str) -> float:
    return p / (p + loss) if reference == "output" else (p - loss) / p


def fit_quadratic_loss(
    x: Sequence[float],
    eta: Sequence[float],
    *,
    quantity: str = "power",
    reference: str = "output",
    voltage_v: float | None = None,
) -> LossFit:
    """Fit P_loss = a0 + a1 x + a2 x^2 with a0, a1, a2 >= 0 to efficiency points (x_i, eta_i).

    ``quantity``: x is a power in W or a current in A (then P = voltage_v * x). ``reference``:
    the power of a point is the output power (eta = P / (P + P_loss), D4.2 DAB and DC hub) or the
    input power (eta = 1 - P_loss / P, D4.2 AFE). Points with x <= 0 are ignored.

    Weighted least squares in the loss domain with weights d eta / d P_loss (eta^2 / P for
    output, 1 / P for input), so the residuals are first-order efficiency errors. The
    non-negativity constraint (P_loss >= 0, monotone) is solved exactly by enumerating the
    active sets of the three coefficients. ``errors`` are the exact efficiency errors.
    """
    if quantity not in ("power", "current"):
        raise ValueError(f"quantity must be 'power' or 'current', got {quantity!r}")
    if reference not in ("output", "input"):
        raise ValueError(f"reference must be 'output' or 'input', got {reference!r}")
    if quantity == "current" and not (voltage_v is not None and voltage_v > 0.0):
        raise ValueError("a current fit needs a positive voltage_v")
    pts = [(float(a), float(b)) for a, b in zip(x, eta, strict=True) if float(a) > 0.0]
    if len(pts) < 1:
        raise ValueError("fit_quadratic_loss needs at least one point with x > 0")
    for _, e in pts:
        if not (0.0 < e <= 1.0):
            raise ValueError(f"efficiency {e} outside (0, 1]")
    xs = np.array([p[0] for p in pts])
    es = np.array([p[1] for p in pts])
    pw = xs * (voltage_v if quantity == "current" else 1.0)
    if reference == "output":
        loss = pw * (1.0 - es) / es
        w = es * es / pw
    else:
        loss = pw * (1.0 - es)
        w = 1.0 / pw
    basis = np.vstack([np.ones_like(xs), xs, xs * xs]).T * w[:, None]
    target = loss * w
    best: tuple[float, np.ndarray] = (float(np.sum(target**2)), np.zeros(3))
    for k in (1, 2, 3):
        for free in itertools.combinations(range(3), k):
            cols = list(free)
            sol, *_ = np.linalg.lstsq(basis[:, cols], target, rcond=None)
            if np.any(sol < 0.0):
                continue
            coef = np.zeros(3)
            coef[cols] = sol
            res = float(np.sum((basis @ coef - target) ** 2))
            if res < best[0] - 1e-18 * max(1.0, best[0]):
                best = (res, coef)
    a0, a1, a2 = (float(c) for c in best[1])
    errs = tuple(
        _eta_from_loss(p, a0 + a1 * xi + a2 * xi * xi, reference) - e
        for p, xi, e in zip(pw, xs, es, strict=True)
    )
    return LossFit(a0, a1, a2, quantity, reference, errs)


def _opt_rating(cfg: Dict[str, Any]) -> float | None:
    r = cfg.get("rating_w")
    if r is None:
        return None
    r = float(r)
    if not (r > 0.0 and math.isfinite(r)):
        raise ValueError(f"efficiency rating_w must be positive and finite, got {r}")
    return r


def build_efficiency_model(
    cfg: Dict[str, Any], base_dir: Path | None = None, provenance_list=None
) -> EfficiencyModel:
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
        return PiecewiseLinearEfficiency(points=points, rating_w=_opt_rating(cfg))

    if t in ("pwl_csv_1d", "csv_1d"):
        if base_dir is None or provenance_list is None:
            raise ValueError("pwl_csv_1d requires base_dir and provenance_list")
        file_path = cfg.get("file")
        if not file_path:
            raise ValueError("pwl_csv_1d requires 'file'")
        model = load_pwl_csv(
            file_path=str(file_path),
            base_dir=base_dir,
            provenance_list=provenance_list,
            x_col=str(cfg.get("x_col", "load_pu")),
            y_col=str(cfg.get("eta_col", "eta")),
        )
        rating = _opt_rating(cfg)
        return model if rating is None else PiecewiseLinearEfficiency(model.points, rating)

    if t == "quadratic_loss_pu":
        return QuadraticLossPuEfficiency(
            a0_pu=float(cfg.get("a0_pu", 0.0)),
            a1=float(cfg.get("a1", 0.0)),
            a2_pu=float(cfg.get("a2_pu", 0.0)),
            rating_w=_opt_rating(cfg),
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
    if t == "quadratic_loss_current":
        return QuadraticLossCurrentEfficiency(
            a0_w=float(cfg.get("a0_w", 0.0)),
            a1_w_per_a=float(cfg.get("a1_w_per_a", 0.0)),
            a2_w_per_a2=float(cfg.get("a2_w_per_a2", 0.0)),
        )
    if t == "directional":
        return DirectionalEfficiency(
            forward=build_efficiency_model(cfg["forward"], base_dir, provenance_list),
            reverse=build_efficiency_model(cfg["reverse"], base_dir, provenance_list),
        )
    if t == "table_2d":
        if base_dir is None or provenance_list is None:
            raise ValueError("table_2d requires base_dir and provenance_list")
        return load_table_2d(
            file_path=str(cfg["file"]),
            base_dir=base_dir,
            provenance_list=provenance_list,
            voltage_port=str(cfg["voltage_port"]),
            power_col=str(cfg.get("power_col", "power_w")),
            voltage_col=str(cfg.get("voltage_col", "voltage_v")),
            eta_col=str(cfg.get("eta_col", "eta")),
            power_scale_to_w=float(cfg.get("power_scale_to_w", 1.0)),
        )
    raise ValueError(f"Unknown efficiency model type: {cfg.get('type')}")


def load_table_2d(
    file_path: str,
    base_dir: Path,
    provenance_list,
    voltage_port: str,
    power_col: str = "power_w",
    voltage_col: str = "voltage_v",
    eta_col: str = "eta",
    power_scale_to_w: float = 1.0,
) -> Table2DEfficiency:
    """Load eta(P, V) in long format (one row per grid point); the grid must be complete."""
    p = resolve_data_path(file_path, base_dir)
    register_provenance(provenance_list, p, kind="efficiency_curve")
    grid: dict[tuple[float, float], float] = {}
    with p.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            pw = float(row[power_col]) * power_scale_to_w
            v = float(row[voltage_col])
            e = float(row[eta_col])
            if e > 1.0:
                e *= 0.01
            if not (math.isfinite(pw) and math.isfinite(v) and 0.0 < e <= 1.0):
                raise ValueError(f"{p}: invalid row {row}")
            if (pw, v) in grid:
                raise ValueError(f"{p}: duplicate grid point P={pw}, V={v}")
            grid[(pw, v)] = e
    powers = sorted({k[0] for k in grid})
    volts = sorted({k[1] for k in grid})
    if len(powers) < 2 or not volts:
        raise ValueError(f"{p}: table_2d needs >= 2 powers and >= 1 voltage")
    missing = [(a, b) for a in powers for b in volts if (a, b) not in grid]
    if missing:
        raise ValueError(f"{p}: incomplete grid, missing {missing[:3]}")
    etas = tuple(tuple(grid[(a, b)] for a in powers) for b in volts)
    return Table2DEfficiency(tuple(powers), tuple(volts), etas, voltage_port)


def load_pwl_csv(
    file_path: str, base_dir: Path, provenance_list, x_col: str = "load_pu", y_col: str = "eta"
) -> PiecewiseLinearEfficiency:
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


def load_current_csv_si(
    file_path: str,
    base_dir: Path,
    provenance_list,
    current_col: str = "current_a",
    eta_col: str = "eta",
    extrapolate_below_min: bool = False,
    extrapolate_above_max: bool = False,
) -> CurrentCsvSIEfficiency:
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

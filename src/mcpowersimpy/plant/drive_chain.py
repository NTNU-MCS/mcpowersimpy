"""Drive chain of a load: electrical (bus) power to shaft power and back (WP6; D4.2 Sec. 4.7.1).

A chain is a list of stages ordered from the bus to the shaft (for example inverter, then
motor; D4.2 Fig. 9). Stage j maps its input power P_j to its output power P_{j+1} with an
efficiency eta_j(y), y the power on the stage's ``basis`` axis:

    basis input:   P_{j+1} = eta_j(P_j) P_j            (explicit forward; the WP2 drive)
    basis output:  P_j     = P_{j+1} / eta_j(P_{j+1})  (explicit inverse; curves referred to
                                                        output power, e.g. Ghimire et al. 2022)

eta_j is constant or piecewise linear in y (``pwl_1d``, ``pwl_csv_1d`` in pu of the stage
rating, ``power_csv_si`` in W), clamped at its end values. On a segment eta(y) = a + s y, so
the implicit directions have exact closed forms (no iteration):

    basis input, inverse:   s y^2 + a y - P_out = 0  ->  y = 2 P_out / (a + sqrt(a^2 + 4 s P_out))
    basis output, forward:  P_out = (a + s P_out) P_in  ->  P_out = a P_in / (1 - s P_in)

The segment is found from the images of the breakpoints. The map must be strictly increasing
(checked at build, in pu, since the check does not depend on the rating). P(0) = 0: no standby
loss. The chain efficiency is the product of the stage efficiencies; the drive loss is
P_cons - P_shaft >= 0. ``docs/modules/load_traces.md``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

import numpy as np

from mcpowersimpy.core.efficiency import (
    ConstantEfficiency,
    EfficiencyModel,
    PiecewiseLinearEfficiency,
    PowerCsvSIEfficiency,
)

Basis = Literal["input", "output"]
_ETA_MIN = 1e-6


def _clip(v: float) -> float:
    return max(_ETA_MIN, min(float(v), 1.0))


@dataclass
class DriveStage:
    """One stage: efficiency model, basis, optional rating (W) and a label."""

    model: EfficiencyModel
    basis: Basis = "input"
    rating_w: float | None = None
    label: str = ""
    _cache: dict[float, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = field(
        default_factory=dict, repr=False
    )

    def __post_init__(self) -> None:
        m = self.model
        if isinstance(m, PowerCsvSIEfficiency) and (
            m.extrapolate_below_min or m.extrapolate_above_max
        ):
            raise ValueError(
                f"drive stage '{self.label}': power_csv_si with extrapolation is not supported "
                "in a drive chain (set extrapolate_below_min and extrapolate_above_max false)"
            )
        if not isinstance(m, (ConstantEfficiency, PiecewiseLinearEfficiency, PowerCsvSIEfficiency)):
            raise ValueError(f"drive stage '{self.label}': unsupported efficiency model {m}")
        if isinstance(m, PiecewiseLinearEfficiency) and m.rating_w is not None:
            raise ValueError(
                f"drive stage '{self.label}': give the rating as the stage rating_w (or the "
                "load's drive_rating_w), not as rating_w of the curve"
            )
        self._check_monotone()

    @property
    def needs_rating(self) -> bool:
        """A pu curve needs the stage rating; constant and SI-power curves do not."""
        return isinstance(self.model, PiecewiseLinearEfficiency)

    # -- efficiency on the basis axis ------------------------------------------------------------

    def eta_at(self, y_w: float, rating_w: float) -> float:
        """eta at basis power y (W), as the WP2 drive evaluates it."""
        op = {"output_power_w": y_w, "output_current_a": 0.0, "forward": True}
        return float(self.model.eta(y_w / rating_w, **op))

    def _knots(self, rating_w: float) -> tuple[np.ndarray, np.ndarray]:
        m = self.model
        if isinstance(m, ConstantEfficiency):
            return np.zeros(0), np.zeros(0)
        if isinstance(m, PiecewiseLinearEfficiency):
            pts = m.points
            x = np.array([max(0.0, p[0]) * rating_w for p in pts], dtype=float)
            e = np.array([_clip(p[1]) for p in pts], dtype=float)
        else:
            pts = m.points_w  # type: ignore[attr-defined]
            x = np.array([abs(p[0]) for p in pts], dtype=float)
            e = np.array([_clip(p[1]) for p in pts], dtype=float)
        order = np.argsort(x, kind="stable")
        return x[order], e[order]

    def _segments(self, rating_w: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Breakpoints y_k (W), segment coefficients a, s (len m+1: before, between, after) and
        the breakpoint images in the implicit direction."""
        hit = self._cache.get(rating_w)
        if hit is not None:
            return hit
        y, e = self._knots(rating_w)
        if len(y) == 0:
            eta = _clip(self.model.eta(0.0))  # type: ignore[union-attr]
            a = np.array([eta])
            s = np.array([0.0])
        else:
            a_list, s_list = [float(e[0])], [0.0]
            for k in range(1, len(y)):
                dy = y[k] - y[k - 1]
                if dy <= 0.0:
                    slope = 0.0
                    a_k = float(e[k])
                else:
                    slope = float((e[k] - e[k - 1]) / dy)
                    a_k = float(e[k - 1] - slope * y[k - 1])
                a_list.append(a_k)
                s_list.append(slope)
            a_list.append(float(e[-1]))
            s_list.append(0.0)
            a, s = np.array(a_list), np.array(s_list)
        if self.basis == "input":
            img = y * e  # output power at the knots
        else:
            img = y / e  # input power at the knots
        out = (y, a, s, img)
        self._cache[rating_w] = out
        return out

    def _check_monotone(self) -> None:
        y, a, s, img = self._segments(1.0)
        if len(y) == 0:
            return
        if np.any(np.diff(img) <= 0.0) or np.any(y[1:] <= y[:-1]):
            raise ValueError(f"drive stage '{self.label}': breakpoints are not strictly increasing")
        for k in range(1, len(y)):
            if self.basis == "input":
                # d(eta y)/dy = a + 2 s y > 0 at both segment ends
                if a[k] + 2 * s[k] * y[k - 1] <= 0.0 or a[k] + 2 * s[k] * y[k] <= 0.0:
                    raise ValueError(
                        f"drive stage '{self.label}': output power decreases with input power "
                        f"between {y[k - 1]} and {y[k]} pu"
                    )
            elif a[k] <= 0.0:
                # d(y / (a + s y))/dy = a / (a + s y)^2 > 0
                raise ValueError(
                    f"drive stage '{self.label}': input power decreases with output power "
                    f"between {y[k - 1]} and {y[k]} pu"
                )

    # -- maps -------------------------------------------------------------------------------------

    def forward(self, p_in: float, rating_w: float) -> tuple[float, float]:
        """(P_out, eta) of input power P_in >= 0."""
        if p_in <= 0.0:
            return p_in, 1.0
        if self.basis == "input":
            eta = self.eta_at(p_in, rating_w)
            return eta * p_in, eta
        y, a, s, img = self._segments(rating_w)
        k = int(np.searchsorted(img, p_in, side="right")) if len(y) else 0
        ak, sk = float(a[k]), float(s[k])
        p_out = ak * p_in / (1.0 - sk * p_in)
        return p_out, (p_out / p_in)

    def inverse(self, p_out: float, rating_w: float) -> tuple[float, float]:
        """(P_in, eta) giving output power P_out >= 0."""
        if p_out <= 0.0:
            return p_out, 1.0
        if self.basis == "output":
            eta = self.eta_at(p_out, rating_w)
            return p_out / eta, eta
        y, a, s, img = self._segments(rating_w)
        k = int(np.searchsorted(img, p_out, side="right")) if len(y) else 0
        ak, sk = float(a[k]), float(s[k])
        p_in = (
            p_out / ak if sk == 0.0 else 2.0 * p_out / (ak + math.sqrt(ak * ak + 4.0 * sk * p_out))
        )
        return p_in, (p_out / p_in)


@dataclass
class DriveChain:
    """Stages ordered bus to shaft. ``legacy``: one input-basis stage (the WP2 drive, whose
    channels keep their v1.0 arithmetic: eta P and (1 - eta) P)."""

    stages: list[DriveStage]

    @property
    def legacy(self) -> bool:
        return len(self.stages) == 1 and self.stages[0].basis == "input"

    def shaft(self, p_cons: float, ratings: list[float]) -> tuple[float, float, float]:
        """(P_shaft, eta, P_loss) of consumed electrical power P_cons."""
        if p_cons <= 0.0:
            return p_cons, 1.0, 0.0
        if self.legacy:
            eta = self.stages[0].eta_at(p_cons, ratings[0])
            return eta * p_cons, eta, (1.0 - eta) * p_cons
        p = p_cons
        eta = 1.0
        for st, r in zip(self.stages, ratings, strict=True):
            p, e = st.forward(p, r)
            eta *= e
        return p, eta, p_cons - p

    def electrical(self, p_shaft: float, ratings: list[float]) -> float:
        """Electrical power that delivers shaft power P_shaft (inverse chain)."""
        if p_shaft <= 0.0:
            return max(0.0, p_shaft)
        p = p_shaft
        for st, r in zip(reversed(self.stages), reversed(ratings), strict=True):
            p, _ = st.inverse(p, r)
        return p

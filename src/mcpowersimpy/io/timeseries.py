"""Columnar time series of a v1 run with declared channels and log profiles (WP1 decision D4).

Channels are declared before the run and stored in a preallocated float64 buffer of
ceil(steps / decimation) rows; a row is recorded at the steps with k mod decimation = 0. Every
recorded row has a value for every declared channel; a unit that does not return a declared
metric stops the run. The only channels added during the run are the supervisor metrics
(``supervisor.<name>``): the present supervisors return some metrics only in some branches
(declared supervisor channels are planned for v1.1); such a channel is NaN at the rows where it
was not returned.

Profiles (each contains the previous one; ``logging.channels`` adds channels matching
shell-style patterns, for example ``unit.genset1.*``):

- ``kpi``: ``k``, ``t_s``; port active powers ``unit.<u>.<port>.P_W``; ``P_loss_W``; the KPI
  channels of the unit (``Unit.kpi_channels``: fuel and CO2 flows and masses, SoC, ...);
  ``bus.<b>.{p_residual_pu, unserved_w, curtailed_w}``; ``system.*``; ``pms.*`` (state machine,
  WP4); ``solver.converged``.
- ``standard`` (default): + per-unit mirrors ``p_pu``, ``Q_var``, ``q_pu``; ``P_int_W``; all
  other unit metrics, including ``flag_limiting``, ``P_shed_W``, ``P_curtailed_W``,
  ``P_clipped_W``;
  ``bus.<b>.{v_pu, f_pu}``; ``tie.*``; ``supervisor.*``.
- ``full``: + ``bus.<b>.p_residual_w`` (the residual in W), ``solver.iterations``.
"""

from __future__ import annotations

import fnmatch
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any

import numpy as np

PROFILES = ("kpi", "standard", "full")
_RANK = {p: i for i, p in enumerate(PROFILES)}

_UNIT_KPI_SUFFIXES = (".P_W",)
_UNIT_KPI_NAMES = frozenset({"P_loss_W", "lc_state"})
_BUS_TIER = {
    "p_residual_pu": "kpi",
    "unserved_w": "kpi",
    "curtailed_w": "kpi",
    "dead": "kpi",
    "v_pu": "standard",
    "f_pu": "standard",
    "p_residual_w": "full",
}
_SOLVER_TIER = {"converged": "kpi", "iterations": "full"}


def channel_tier(name: str, unit_kpi: Mapping[str, frozenset[str]] | None = None) -> str:
    """Lowest profile that contains channel ``name`` (``unit_kpi``: KPI channels per unit)."""
    if name in ("k", "t_s"):
        return "kpi"
    group, _, rest = name.partition(".")
    if group == "unit":
        unit, _, metric = rest.partition(".")
        if metric in _UNIT_KPI_NAMES or metric.endswith(_UNIT_KPI_SUFFIXES):
            return "kpi"
        if unit_kpi is not None and metric in unit_kpi.get(unit, frozenset()):
            return "kpi"
        return "standard"
    if group == "bus":
        return _BUS_TIER.get(rest.rpartition(".")[2], "standard")
    if group in ("system", "pms"):
        return "kpi"
    if group == "solver":
        return _SOLVER_TIER.get(rest, "full")
    return "standard"  # tie.*, supervisor.*


def select_channels(
    names: Iterable[str],
    profile: str = "standard",
    patterns: Sequence[str] = (),
    unit_kpi: Mapping[str, frozenset[str]] | None = None,
) -> list[str]:
    """Channels of ``names`` in ``profile`` or matching one of ``patterns`` (order kept)."""
    if profile not in _RANK:
        raise ValueError(f"unknown log profile '{profile}' {list(PROFILES)}")
    rank = _RANK[profile]
    return [
        n
        for n in names
        if _RANK[channel_tier(n, unit_kpi)] <= rank
        or any(fnmatch.fnmatchcase(n, p) for p in patterns)
    ]


class TimeSeries:
    """Preallocated float64 columns; row access returns dicts (for tests and small runs)."""

    def __init__(
        self,
        channels: Sequence[str],
        capacity: int,
        late: Callable[[str], bool] | None = None,
    ) -> None:
        """``late``: accepts channel names that may first appear during the run."""
        if len(set(channels)) != len(channels):
            raise ValueError("duplicate channel names")
        self.channels: list[str] = list(channels)
        self.index = {c: i for i, c in enumerate(self.channels)}
        self.capacity = int(capacity)
        self._data = np.full((self.capacity, len(self.channels)), math.nan)
        self._late: dict[str, np.ndarray] = {}
        self._late_ok = late
        self.n = 0

    # -- recording ----------------------------------------------------------------------------

    def append(self, row: Mapping[str, float], late: Mapping[str, float] | None = None) -> None:
        """Record one row. Every declared channel must be in ``row``; ``late`` holds values of
        channels that may first appear during the run (kept if the ``late`` filter accepts
        them, NaN at the rows where they are missing)."""
        if self.n >= self.capacity:
            raise IndexError("time series capacity exceeded")
        buf = self._data[self.n]
        try:
            buf[:] = [row[c] for c in self.channels]
        except KeyError as exc:
            raise KeyError(f"declared channel {exc.args[0]!r} missing at row {self.n}") from None
        if late and self._late_ok is not None:
            for key, value in late.items():
                if key in self.index:
                    buf[self.index[key]] = value
                    continue
                col = self._late.get(key)
                if col is None:
                    if not self._late_ok(key):
                        continue
                    col = self._late[key] = np.full(self.capacity, math.nan)
                col[self.n] = value
        self.n += 1

    # -- access -------------------------------------------------------------------------------

    @property
    def names(self) -> list[str]:
        """All channels: declared ones in order, then the late ones sorted."""
        return self.channels + sorted(self._late)

    def column(self, name: str) -> np.ndarray:
        """Values of one channel over the recorded rows (a view)."""
        i = self.index.get(name)
        if i is not None:
            return self._data[: self.n, i]
        if name in self._late:
            return self._late[name][: self.n]
        raise KeyError(name)

    def __contains__(self, name: object) -> bool:
        return name in self.index or name in self._late

    def __len__(self) -> int:
        return self.n

    def row(self, k: int) -> dict[str, float]:
        if k < 0:
            k += self.n
        if not 0 <= k < self.n:
            raise IndexError(k)
        out = dict(zip(self.channels, self._data[k].tolist(), strict=True))
        for name in sorted(self._late):
            v = float(self._late[name][k])
            if not math.isnan(v):
                out[name] = v
        return out

    def __getitem__(self, key: int | slice) -> Any:
        if isinstance(key, slice):
            return [self.row(k) for k in range(*key.indices(self.n))]
        return self.row(key)

    def __iter__(self) -> Iterator[dict[str, float]]:
        for k in range(self.n):
            yield self.row(k)

    def columns(self) -> dict[str, np.ndarray]:
        return {name: self.column(name) for name in self.names}

    def to_frame(self) -> Any:
        import pandas as pd

        return pd.DataFrame(self.columns())

    @property
    def nbytes(self) -> int:
        return int(self._data.nbytes + sum(c.nbytes for c in self._late.values()))

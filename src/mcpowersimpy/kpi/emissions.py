"""Emission helpers (WP5).

``imo_nox_limit_g_per_kwh(n_rpm, tier)``: NOx emission limit of MARPOL Annex VI,
regulation 13, for a marine diesel engine of rated speed n (rpm), in g/kWh (cycle-weighted):

| Tier | n < 130 | 130 <= n < 2000 | n >= 2000 |
|---|---|---|---|
| I | 17.0 | 45 n^-0.2 | 9.8 |
| II | 14.4 | 44 n^-0.23 | 7.7 |
| III | 3.4 | 9 n^-0.2 | 2.0 |

It is a documented bound for checks and illustrations, not an engine model: NOx in a run comes
only from a genset ``nox`` curve (g/kWh on the SFOC basis), for example from an engine map such as
those used by Wu, Thorat and Skjetne (2018); no generic NOx map is shipped.
"""

from __future__ import annotations

from typing import Literal

_TIERS = {
    "I": (17.0, 45.0, -0.2, 9.8),
    "II": (14.4, 44.0, -0.23, 7.7),
    "III": (3.4, 9.0, -0.2, 2.0),
}


def imo_nox_limit_g_per_kwh(n_rpm: float, tier: Literal["I", "II", "III"] = "II") -> float:
    if n_rpm <= 0.0:
        raise ValueError("rated engine speed must be positive")
    low, a, b, high = _TIERS[tier]
    if n_rpm < 130.0:
        return low
    if n_rpm >= 2000.0:
        return high
    return a * n_rpm**b

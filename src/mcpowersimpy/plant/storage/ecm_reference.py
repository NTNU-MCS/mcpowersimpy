"""Reference battery cell data: Thevenin ECM parameters of Tran et al. (2021) for LFP cells.

    X = b0 + b1 SOH + b2 T + b3 SOC,   X in {R0, R1 [micro-ohm], C1 [F]}

with SOH in %, T in degC and SOC in % (Tran et al. 2021, Eq. (3) and Table 2; units from the
nomenclature and Figs. 5 to 7). Cells: 20 Ah (nominal), 3.3 V LFP pouch cells. Fitted from
HPPC tests of cells at SOH 92 %, 78.5 % and 65 %, at 5 to 45 degC and SOC 10 to 90 %; the
inputs are clamped to T 5..45 degC, SOC 10..90 % and SOH 65..100 % (SOH above 92 % is an
extrapolation). Cell values; a pack of n_s cells in series and n_p strings in parallel has
R = R_cell n_s / n_p and C = C_cell n_p / n_s. The data are a reference for the battery ECM
(``data/generic/SOURCES.md``); ``BatteryPack`` takes constant r0, rp, tau_p.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

T_RANGE_C = (5.0, 45.0)
SOC_RANGE_PCT = (10.0, 90.0)
SOH_RANGE_PCT = (65.0, 100.0)
SOH_FITTED_MAX_PCT = 92.0


@dataclass(frozen=True)
class CellEcm:
    r0_ohm: float
    r1_ohm: float
    c1_f: float
    clamped: bool
    extrapolated_soh: bool

    @property
    def tau1_s(self) -> float:
        return self.r1_ohm * self.c1_f


def load_tran2021(path: Path) -> dict[str, tuple[float, float, float, float]]:
    with path.open(encoding="utf-8") as f:
        return {
            r["parameter"]: (
                float(r["b0"]),
                float(r["b1_per_soh_pct"]),
                float(r["b2_per_degc"]),
                float(r["b3_per_soc_pct"]),
            )
            for r in csv.DictReader(f)
        }


def _clamp(x: float, lo_hi: tuple[float, float]) -> float:
    return min(max(x, lo_hi[0]), lo_hi[1])


def tran2021_cell(
    coeffs: dict[str, tuple[float, float, float, float]], soh_pct: float, t_c: float, soc_pct: float
) -> CellEcm:
    """Cell R0, R1 (ohm) and C1 (F) at SOH, temperature and SOC, inputs clamped to the range."""
    s, t, q = (
        _clamp(soh_pct, SOH_RANGE_PCT),
        _clamp(t_c, T_RANGE_C),
        _clamp(soc_pct, SOC_RANGE_PCT),
    )
    val = {k: b[0] + b[1] * s + b[2] * t + b[3] * q for k, b in coeffs.items()}
    return CellEcm(
        val["R0"] * 1e-6,
        val["R1"] * 1e-6,
        val["C1"],
        clamped=(s, t, q) != (soh_pct, t_c, soc_pct),
        extrapolated_soh=s > SOH_FITTED_MAX_PCT,
    )

"""ECM parameters of ``BatteryPack``: R0, R1 (= r_p) and C1 as functions of SOH, T and SOC.

``ecm: {type: constant}`` (default) keeps the constant parameters ``r0_ohm``, ``rp_ohm``,
``tau_p_s`` of the pack, the constant-resistance first-order model of D4.2 Sec. 4.5 (as in
N. P. Reddy, R. Skjetne, O. S. Os, D. Papageorgiou, IEEE JESTIE 5 (2024) 149-166).
``ecm: {type: linear_cell}`` evaluates a cell law linear in each input,

    X_cell = b0 + b1 SOH + b2 T + b3 SOC,   X in {R0, R1, C1},  SOH and SOC in %, T in degC

(the form of M.-K. Tran et al., J. Energy Storage 43 (2021) 103252, Eq. (3)), with the inputs
clamped to the ``clamp`` ranges (the range of the fitted data), and scales it from cell to pack
with n_s cells in series and n_p strings in parallel:

    R0 = R0_cell n_s / n_p,   r_p = R1_cell n_s / n_p,   C1 = C1_cell n_p / n_s,
    tau_p = r_p C1 = R1_cell C1_cell

The coefficients come from a CSV file (columns ``parameter``, ``unit``, ``b0``,
``b1_per_soh_pct``, ``b2_per_degc``, ``b3_per_soc_pct``; units ``ohm``, ``milli_ohm``,
``micro_ohm``, ``farad``), for example ``data/generic/battery/tran2021_lfp_ecm_coefficients.csv``,
or inline (``coefficients``, ohm and F). A law that gives a non-positive value inside the clamp
ranges is rejected at the first evaluation (error).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.resources import register_provenance

PARAMETERS = ("R0", "R1", "C1")
UNIT_SCALE = {"ohm": 1.0, "milli_ohm": 1e-3, "micro_ohm": 1e-6, "farad": 1.0}
CSV_COLUMNS = ("b0", "b1_per_soh_pct", "b2_per_degc", "b3_per_soc_pct")

Range = tuple[float, float]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class EcmClamp(_Strict):
    """Input ranges of the law (None: no clamp of that input)."""

    soh_pct: Range | None = None
    t_c: Range | None = None
    soc_pct: Range | None = None

    @model_validator(mode="after")
    def _ordered(self) -> EcmClamp:
        for name in ("soh_pct", "t_c", "soc_pct"):
            r = getattr(self, name)
            if r is not None and r[0] > r[1]:
                raise ValueError(f"clamp {name}: lower bound above upper bound")
        return self


class EcmConstantSpec(_Strict):
    type: Literal["constant"]


class EcmLinearCellSpec(_Strict):
    type: Literal["linear_cell"]
    file: DataFile | None = None
    # Inline coefficients (b0, b1, b2, b3) per parameter, R in ohm and C in F.
    coefficients: dict[Literal["R0", "R1", "C1"], tuple[float, float, float, float]] | None = None
    n_series: int = Field(ge=1)
    n_parallel: int = Field(ge=1)
    clamp: EcmClamp = EcmClamp()

    @model_validator(mode="after")
    def _source(self) -> EcmLinearCellSpec:
        if (self.file is None) == (self.coefficients is None):
            raise ValueError("ecm linear_cell: give exactly one of file or coefficients")
        if self.coefficients is not None and set(self.coefficients) != set(PARAMETERS):
            raise ValueError(f"ecm linear_cell: coefficients need {list(PARAMETERS)}")
        return self


EcmSpec = Annotated[EcmConstantSpec | EcmLinearCellSpec, Field(discriminator="type")]


@dataclass(frozen=True)
class EcmValues:
    """Pack ECM parameters at one operating point; ``clamped``: an input was clamped."""

    r0_ohm: float
    rp_ohm: float
    tau_p_s: float
    clamped: bool = False


class EcmParameters:
    """Interface: ``at(soh, t_c, soc)`` with SOH and SOC in pu and T in degC."""

    kind = "constant"

    def at(self, soh: float, t_c: float, soc: float) -> EcmValues:
        raise NotImplementedError


@dataclass(frozen=True)
class ConstantEcm(EcmParameters):
    values: EcmValues

    def at(self, soh: float, t_c: float, soc: float) -> EcmValues:
        return self.values


def _clamp(x: float, r: Range | None) -> float:
    return x if r is None else min(max(x, r[0]), r[1])


@dataclass(frozen=True)
class LinearCellEcm(EcmParameters):
    """Cell law X = b0 + b1 SOH% + b2 T + b3 SOC% (SI), clamped, scaled to the pack."""

    coefficients: dict[str, tuple[float, float, float, float]]
    n_series: int
    n_parallel: int
    clamp: EcmClamp
    kind = "linear_cell"

    def cell(self, soh_pct: float, t_c: float, soc_pct: float) -> tuple[dict[str, float], bool]:
        c = self.clamp
        s, t, q = _clamp(soh_pct, c.soh_pct), _clamp(t_c, c.t_c), _clamp(soc_pct, c.soc_pct)
        val = {k: b[0] + b[1] * s + b[2] * t + b[3] * q for k, b in self.coefficients.items()}
        bad = {k: v for k, v in val.items() if not v > 0.0}
        if bad:
            raise ValueError(
                f"ecm linear_cell: non-positive {bad} at SOH {s} %, T {t} degC, SOC {q} % "
                "(clamp the inputs to the range of the data)"
            )
        return val, (s, t, q) != (soh_pct, t_c, soc_pct)

    def at(self, soh: float, t_c: float, soc: float) -> EcmValues:
        val, clamped = self.cell(100.0 * soh, t_c, 100.0 * soc)
        k = self.n_series / self.n_parallel
        rp = val["R1"] * k
        return EcmValues(val["R0"] * k, rp, rp * (val["C1"] / k), clamped)


def read_coefficients(path: Path) -> dict[str, tuple[float, float, float, float]]:
    """Coefficients in SI (ohm, F) from a CSV with the columns of the module docstring."""
    out: dict[str, tuple[float, float, float, float]] = {}
    with path.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            unit = row["unit"].strip()
            if unit not in UNIT_SCALE:
                raise ValueError(f"{path}: unknown unit '{unit}' (known: {sorted(UNIT_SCALE)})")
            k = UNIT_SCALE[unit]
            b = tuple(float(row[col]) * k for col in CSV_COLUMNS)
            out[row["parameter"].strip()] = b  # type: ignore[assignment]
    if set(out) != set(PARAMETERS):
        raise ValueError(f"{path}: need rows {list(PARAMETERS)}, got {sorted(out)}")
    return out


def build_ecm(
    spec: EcmConstantSpec | EcmLinearCellSpec | None,
    constant: EcmValues,
    provenance: list,
) -> EcmParameters:
    """ECM model of a validated spec; None or ``constant``: the pack's constant parameters."""
    if spec is None or isinstance(spec, EcmConstantSpec):
        return ConstantEcm(constant)
    if spec.file is not None:
        path = Path(spec.file)
        register_provenance(provenance, path, kind="battery_ecm_parameters")
        coeffs = read_coefficients(path)
    else:
        coeffs = dict(spec.coefficients or {})
    return LinearCellEcm(coeffs, spec.n_series, spec.n_parallel, spec.clamp)

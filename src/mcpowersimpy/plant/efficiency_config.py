"""Strict efficiency-curve configuration for converter ``Params`` models.

Each model mirrors one curve type of ``core.efficiency`` (equations there). The x axis of a curve
is a power (``constant`` takes none) or a current (``current_csv_si``); ``CURVE_QUANTITY`` states
which, so a unit can check that its configured axis quantity matches the curve.

| type | x axis | data |
|---|---|---|
| constant | none | eta |
| pwl_1d | load in pu of the axis bus S_base | points [[x, eta], ...] |
| pwl_csv_1d | load in pu | CSV columns x_col, eta_col |
| power_csv_si | power in W (after power_scale_to_w) | CSV columns power_col, eta_col |
| current_csv_si | current in A | CSV columns current_col, eta_col |
| quadratic_loss | power in W | P_loss = a0_w + a1 P + a2_per_w P^2 |
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.efficiency import EfficiencyModel, build_efficiency_model


class _Eff(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ConstantEff(_Eff):
    type: Literal["constant"]
    eta: float = Field(0.98, gt=0.0, le=1.0)


class PwlEff(_Eff):
    type: Literal["pwl_1d"]
    points: list[tuple[float, Annotated[float, Field(gt=0.0, le=1.0)]]] = Field(min_length=2)


class PwlCsvEff(_Eff):
    type: Literal["pwl_csv_1d"]
    file: DataFile
    x_col: str = "load_pu"
    eta_col: str = "eta"


class CurrentCsvEff(_Eff):
    type: Literal["current_csv_si"]
    file: DataFile
    current_col: str = "current_a"
    eta_col: str = "eta"
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False


class PowerCsvEff(_Eff):
    type: Literal["power_csv_si"]
    file: DataFile
    power_col: str = "power_w"
    eta_col: str = "eta"
    power_scale_to_w: float = Field(1.0, gt=0.0)
    extrapolate_below_min: bool = False
    extrapolate_above_max: bool = False


class QuadraticLossEff(_Eff):
    type: Literal["quadratic_loss"]
    a0_w: float = Field(0.0, ge=0.0)
    a1: float = Field(0.0, ge=0.0)
    a2_per_w: float = Field(0.0, ge=0.0)


EfficiencySpec = Annotated[
    ConstantEff | PwlEff | PwlCsvEff | CurrentCsvEff | PowerCsvEff | QuadraticLossEff,
    Field(discriminator="type"),
]

# Physical quantity of the curve's x axis (None: no axis).
CURVE_QUANTITY: dict[str, str | None] = {
    "constant": None,
    "pwl_1d": "power",
    "pwl_csv_1d": "power",
    "power_csv_si": "power",
    "current_csv_si": "current",
    "quadratic_loss": "power",
}

# v0.1 aliases accepted by core.efficiency.build_efficiency_model, mapped to canonical names
# (used by the v0.1 migration).
V01_ALIASES: dict[str, str] = {
    "piecewise": "pwl_1d",
    "piecewise_linear": "pwl_1d",
    "csv_1d": "pwl_csv_1d",
    "csv_current_si": "current_csv_si",
    "eff_vs_current_si": "current_csv_si",
    "csv_power_si": "power_csv_si",
    "eff_vs_power_si": "power_csv_si",
    "loss_model_fit": "quadratic_loss",
    "poly2_loss": "quadratic_loss",
}


def build_efficiency(
    spec: dict[str, Any] | BaseModel | None,
    provenance: list[dict[str, Any]],
    default_eta: float,
) -> EfficiencyModel:
    """Build the efficiency model of a validated spec (absolute file paths); None: constant."""
    if spec is None:
        spec = {"type": "constant", "eta": default_eta}
    cfg = spec.model_dump() if isinstance(spec, BaseModel) else dict(spec)
    return build_efficiency_model(cfg, base_dir=Path("."), provenance_list=provenance)

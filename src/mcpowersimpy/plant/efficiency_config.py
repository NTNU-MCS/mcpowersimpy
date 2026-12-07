"""Strict efficiency-curve configuration for converter ``Params`` models.

Each model mirrors one curve type of ``core.efficiency`` (equations there). The x axis of a curve
is a power (``constant`` takes none) or a current (``current_csv_si``); ``CURVE_QUANTITY`` states
which, so a unit can check that its configured axis quantity matches the curve.

| type | x axis | data |
|---|---|---|
| constant | none | eta |
| pwl_1d | load in pu of rating_w (default axis bus S_base) | points [[x, eta], ...] |
| pwl_csv_1d | load in pu of rating_w (default axis bus S_base) | CSV columns x_col, eta_col |
| power_csv_si | power in W (after power_scale_to_w) | CSV columns power_col, eta_col |
| current_csv_si | current in A | CSV columns current_col, eta_col |
| quadratic_loss | power in W | loss model P_loss = a0_w + a1 P + a2_per_w P^2 |
| quadratic_loss_pu | power in pu of rating_w (default axis bus S_base) | loss model P_loss = S_r (a0_pu + a1 p + a2_pu p^2) |
| quadratic_loss_current | current in A | loss model P_loss = a0_w + a1_w_per_a I + a2_w_per_a2 I^2 |
| table_2d | power in W and voltage of ``voltage_port`` | CSV columns power_col, voltage_col, eta_col |
| directional | as its parts (both must agree) | ``forward`` and ``reverse`` specs |
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    # Per-unit base of x (W); None: the axis bus S_base. End values held outside the points.
    rating_w: float | None = Field(None, gt=0.0)


class PwlCsvEff(_Eff):
    type: Literal["pwl_csv_1d"]
    file: DataFile
    x_col: str = "load_pu"
    eta_col: str = "eta"
    rating_w: float | None = Field(None, gt=0.0)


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


class QuadraticLossPuEff(_Eff):
    """P_loss = S_r (a0_pu + a1 |p| + a2_pu p^2), p = P / S_r; S_r = ``rating_w`` (None: the
    axis bus S_base of a converter, the generator rating of ``ACGeneratorSet.generator_loss``)."""

    type: Literal["quadratic_loss_pu"]
    a0_pu: float = Field(0.0, ge=0.0)
    a1: float = Field(0.0, ge=0.0)
    a2_pu: float = Field(0.0, ge=0.0)
    rating_w: float | None = Field(None, gt=0.0)


class QuadraticLossCurrentEff(_Eff):
    type: Literal["quadratic_loss_current"]
    a0_w: float = Field(0.0, ge=0.0)
    a1_w_per_a: float = Field(0.0, ge=0.0)
    a2_w_per_a2: float = Field(0.0, ge=0.0)


class Table2DEff(_Eff):
    type: Literal["table_2d"]
    file: DataFile
    voltage_port: str
    power_col: str = "power_w"
    voltage_col: str = "voltage_v"
    eta_col: str = "eta"
    power_scale_to_w: float = Field(1.0, gt=0.0)


SingleEfficiencySpec = Annotated[
    ConstantEff
    | PwlEff
    | PwlCsvEff
    | CurrentCsvEff
    | PowerCsvEff
    | QuadraticLossEff
    | QuadraticLossPuEff
    | QuadraticLossCurrentEff
    | Table2DEff,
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
    "quadratic_loss_pu": "power",
    "quadratic_loss_current": "current",
    "table_2d": "power",
}


class DirectionalEff(_Eff):
    """Forward (input port to output port) and reverse specs; their axis quantities agree."""

    type: Literal["directional"]
    forward: SingleEfficiencySpec
    reverse: SingleEfficiencySpec

    @model_validator(mode="after")
    def _same_axis(self) -> DirectionalEff:
        q = {CURVE_QUANTITY[s.type] for s in (self.forward, self.reverse)} - {None}
        if len(q) > 1:
            raise ValueError("forward and reverse efficiency specs need the same axis quantity")
        return self


EfficiencySpec = Annotated[
    ConstantEff
    | PwlEff
    | PwlCsvEff
    | CurrentCsvEff
    | PowerCsvEff
    | QuadraticLossEff
    | QuadraticLossPuEff
    | QuadraticLossCurrentEff
    | Table2DEff
    | DirectionalEff,
    Field(discriminator="type"),
]


# Drive efficiency of a load (D4.2: constant, piecewise curve or lookup map vs load).
DriveEfficiencySpec = Annotated[
    ConstantEff | PwlEff | PwlCsvEff | PowerCsvEff,
    Field(discriminator="type"),
]


class DriveStageSpec(_Eff):
    """One stage of a load's drive chain, ordered bus to shaft (WP6; ``plant/drive_chain.py``).

    ``basis`` names the power the curve is referred to: ``input`` (the stage's electrical
    input, as the WP2 drive) or ``output`` (its output, e.g. motor curves vs shaft power).
    ``rating_w`` is the base of a pu curve (default: the load's ``drive_rating_w``, else the
    bus S_base)."""

    efficiency: DriveEfficiencySpec
    basis: Literal["input", "output"] = "input"
    rating_w: float | None = Field(None, gt=0.0)
    label: str | None = None


def curve_quantity(spec: object) -> str | None:
    """Axis quantity ('power', 'current') of a spec, None for constant or no spec."""
    kind = getattr(spec, "type", None)
    if kind == "directional":
        q = {curve_quantity(spec.forward), curve_quantity(spec.reverse)} - {None}  # type: ignore[attr-defined]
        return q.pop() if q else None
    return CURVE_QUANTITY.get(kind) if kind else None


def voltage_ports(spec: object) -> set[str]:
    """Ports whose voltage a spec reads (``table_2d``)."""
    kind = getattr(spec, "type", None)
    if kind == "directional":
        return voltage_ports(spec.forward) | voltage_ports(spec.reverse)  # type: ignore[attr-defined]
    if kind == "table_2d":
        return {spec.voltage_port}  # type: ignore[attr-defined]
    return set()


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

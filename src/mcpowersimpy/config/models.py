from pathlib import Path
from typing import Any, Dict, List, Optional, Literal

from pydantic import BaseModel, Field, PrivateAttr


class BusVoltageOwner(BaseModel):
    """
    Functional bus-voltage/frequency ownership.

    This is not yet a dynamic voltage controller. It declares which unit is
    responsible for maintaining a bus voltage/frequency in the current
    operation case.
    """

    unit: str
    variable: Literal[
        "dc_voltage",
        "ac_voltage",
        "frequency",
        "ac_voltage_frequency",
        "voltage_frequency",
    ] = "dc_voltage"

    v_ref_pu: float = Field(1.0, gt=0.0)
    f_ref_hz: Optional[float] = None
    nominal_v: Optional[float] = None

    enabled: bool = True

    # For V1, the controlled bus is kept stiff at the reference.
    # Later, dynamic bus voltage models can set this to false.
    enforce_stiff: bool = True

    # Optional note for documentation/logging.
    note: Optional[str] = None


class ControlConfig(BaseModel):
    operation_case: str = "unspecified"

    # Example:
    # bus_voltage_owners:
    #   LVDC:
    #     unit: lvdc_ess_conv
    #     variable: dc_voltage
    #     v_ref_pu: 1.0
    bus_voltage_owners: Dict[str, BusVoltageOwner] = Field(default_factory=dict)

    # If true, invalid owner/unit/bus names raise an error.
    strict_voltage_ownership: bool = True


class Meta(BaseModel):
    name: str = "unnamed_scenario"
    description: str = ""


class Runtime(BaseModel):
    dt: float = Field(0.1, gt=0)
    steps: int = Field(100, gt=0)
    seed: int = 1
    dispatch_max_iter: int = Field(8, ge=1)
    # Ignore tiny numerical residuals when computing unserved/surplus KPIs
    residual_tol_w: float = Field(10.0, ge=0.0)

class BusSpec(BaseModel):
    name: str
    kind: str = "DC" 

    # SI (for export / sanity)
    nominal_v: float = 750.0

    # Per-unit bases (core uses these)
    s_base_va: float = 1_000_000.0   # 1 MVA default
    v_base_v: float = 750.0

class ModuleSpec(BaseModel):
    name: str
    type: str                   # e.g., ConstantPowerLoad
    category: str = ""        # power_consumers / power_converters / power_producers
    bus: str = ""             # for single-bus units (loads/gens)
    in_bus: Optional[str] = None   # for converters
    out_bus: Optional[str] = None  # for converters
    params: Dict[str, Any] = Field(default_factory=dict)

class Scenario(BaseModel):
    meta: Meta = Field(default_factory=Meta)
    runtime: Runtime = Field(default_factory=Runtime)
    buses: List[BusSpec] = Field(default_factory=list)
    modules: List[ModuleSpec] = Field(default_factory=list)
    control: ControlConfig = Field(default_factory=ControlConfig)

    # PMS/EEMS supervisory configuration.
    # Kept flexible for V1: rule-based and future optimized controllers
    supervisor: Dict[str, Any] = Field(default_factory=dict)

    _base_dir: Path = PrivateAttr(default=Path("."))
    

    @property
    def base_dir(self) -> Path:
        return self._base_dir
from pydantic import BaseModel, Field
from typing import Dict, Any, List, Optional
from pathlib import Path
from pydantic import PrivateAttr



class Meta(BaseModel):
    name: str = "unnamed_scenario"
    description: str = ""


class Runtime(BaseModel):
    dt: float = Field(0.1, gt=0)
    steps: int = Field(100, gt=0)
    seed: int = 1
    dispatch_max_iter: int = Field(8, ge=1)


class BusSpec(BaseModel):
    name: str
    kind: str = "DC"          # Step 3 still supports only "DC"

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
    params: Dict[str, Any] = {}

class Scenario(BaseModel):
    meta: Meta = Meta()
    runtime: Runtime = Runtime()
    buses: List[BusSpec] = []
    modules: List[ModuleSpec] = []
    _base_dir: Path = PrivateAttr(default=Path("."))

    @property
    def base_dir(self) -> Path:
        return self._base_dir
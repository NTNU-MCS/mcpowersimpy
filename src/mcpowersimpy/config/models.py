from pydantic import BaseModel, Field


class Meta(BaseModel):
    name: str = "unnamed_scenario"
    description: str = ""


class Runtime(BaseModel):
    dt: float = Field(0.1, gt=0)
    steps: int = Field(100, gt=0)
    seed: int = 1


class Scenario(BaseModel):
    meta: Meta = Meta()
    runtime: Runtime = Runtime()

    # Next steps (not now):
    # buses: list[BusSpec]
    # modules: list[ModuleSpec]
    # control: ControlSpec

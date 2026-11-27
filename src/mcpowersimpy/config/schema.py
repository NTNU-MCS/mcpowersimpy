"""Scenario schema v1 (strict; WP1 plan Section 3.5).

Every model rejects unknown keys and non-finite numbers. Unit parameters are validated against
the ``Params`` model of the unit type in the registry, which is passed in the validation context
(``{"registry": ..., "base_dir": ...}``; default: ``core.registry.default_registry()`` and
``.``).

Cross-checks: unique names; known unit types; ports match the type and attach to existing buses
of the same kind; supported modes; droop law exactly for ``droop`` mode; ties between distinct
buses of one kind; timeline references; supervisor references; data files exist. The one
balancing set per island check needs the topology and runs in ``config.build.build_network``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    model_validator,
)

from mcpowersimpy.core.contract import Mode, PortKind
from mcpowersimpy.core.lifecycle import TIMED, LifecycleCommand, LifecycleState
from mcpowersimpy.core.registry import UnitRegistry, default_registry
from mcpowersimpy.core.resources import resolve_data_path

NonNegInt = Annotated[int, Field(strict=True, ge=0)]
PosInt = Annotated[int, Field(strict=True, ge=1)]
Name = Annotated[str, Field(min_length=1)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def _context(info: ValidationInfo) -> dict[str, Any]:
    return info.context if isinstance(info.context, dict) else {}


def registry_from(info: ValidationInfo) -> UnitRegistry:
    reg = _context(info).get("registry")
    return reg if isinstance(reg, UnitRegistry) else default_registry()


def _check_data_file(value: str, info: ValidationInfo) -> str:
    base = Path(_context(info).get("base_dir", "."))
    try:
        return str(resolve_data_path(value, base))
    except FileNotFoundError as exc:
        raise ValueError(str(exc)) from None


# Data file path in a unit Params model: must exist; resolved against the scenario folder, then
# the repository root. The validated value is the absolute path.
DataFile = Annotated[str, AfterValidator(_check_data_file)]


class Meta(Strict):
    name: Name = "unnamed_scenario"
    description: str = ""
    operation_case: str = ""


class SolverSpec(Strict):
    tol_pu: float = Field(1.0e-9, gt=0.0)
    max_iter: PosInt = 30
    slack_tol_pu: float = Field(1.0e-8, gt=0.0)


class Runtime(Strict):
    dt_s: float = Field(gt=0.0)
    steps: PosInt
    seed: int = 1
    fidelity: Literal["L1"] = "L1"
    # steady_state: step 0 is solved without ramp limits, so units start at the operating point
    # of the first step (D4.2 initialization); "none" (default) starts from the initial states.
    initialization: Literal["none", "steady_state"] = "none"
    solver: SolverSpec = Field(default_factory=SolverSpec)

    @property
    def duration_s(self) -> float:
        return self.dt_s * self.steps


class BusSpec(Strict):
    name: Name
    kind: PortKind
    v_base_v: float = Field(gt=0.0)
    s_base_va: float = Field(gt=0.0)
    f_base_hz: float | None = Field(None, gt=0.0)

    @model_validator(mode="after")
    def _frequency(self) -> BusSpec:
        if self.kind is PortKind.AC and self.f_base_hz is None:
            raise ValueError(f"AC bus '{self.name}' needs f_base_hz")
        if self.kind is PortKind.DC and self.f_base_hz is not None:
            raise ValueError(f"DC bus '{self.name}' must not define f_base_hz")
        return self


class TieSpec(Strict):
    name: Name
    bus_a: Name
    bus_b: Name
    closed: bool = True


class DroopSpec(Strict):
    k_w: float = Field(gt=0.0)
    p0_w: float = 0.0


class ReferenceSpec(Strict):
    p_w: float = 0.0
    q_var: float = 0.0


class LifecycleSpec(Strict):
    initial: LifecycleState = LifecycleState.RUN
    precharge_s: float = Field(0.0, ge=0.0)
    stopping_s: float = Field(0.0, ge=0.0)

    @model_validator(mode="after")
    def _not_timed(self) -> LifecycleSpec:
        if self.initial in TIMED:
            raise ValueError(f"initial lifecycle state must not be {self.initial.value}")
        return self


class UnitSpec(Strict):
    name: Name
    type: Name
    bus: Name | None = None
    ports: dict[str, Name] | None = None
    mode: str | None = None
    lifecycle: LifecycleSpec = Field(default_factory=LifecycleSpec)
    balance_priority: NonNegInt | None = None
    droop: DroopSpec | None = None
    shed_priority: NonNegInt = 0
    curtail_priority: NonNegInt = 0
    v_ref_pu: float = Field(1.0, gt=0.0)
    f_ref_pu: float = Field(1.0, gt=0.0)
    reference: ReferenceSpec | None = None
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _against_type(self, info: ValidationInfo) -> UnitSpec:
        reg = registry_from(info)
        try:
            ut = reg.get(self.type)
        except KeyError as exc:
            raise ValueError(f"unit '{self.name}': {exc.args[0]}") from None
        declared = [p.name for p in ut.ports]
        if (self.bus is None) == (self.ports is None):
            raise ValueError(f"unit '{self.name}': give exactly one of 'bus' or 'ports'")
        if self.bus is not None:
            if len(declared) != 1:
                raise ValueError(
                    f"unit '{self.name}': type {self.type} has ports {declared}; use 'ports'"
                )
            self.ports = {declared[0]: self.bus}
            self.bus = None
        assert self.ports is not None
        if set(self.ports) != set(declared):
            raise ValueError(
                f"unit '{self.name}': ports {sorted(self.ports)} do not match {self.type} "
                f"ports {declared}"
            )
        try:
            mode = Mode(self.mode) if self.mode is not None else ut.default_mode
        except ValueError:
            raise ValueError(f"unit '{self.name}': unknown mode '{self.mode}'") from None
        if mode not in ut.modes:
            supported = sorted(m.value for m in ut.modes)
            raise ValueError(
                f"unit '{self.name}': type {self.type} does not support mode '{mode.value}' "
                f"{supported}"
            )
        self.mode = mode.value
        if self.droop is not None and mode is not Mode.DROOP:
            raise ValueError(f"unit '{self.name}': a droop law is given only in mode droop")
        if mode is Mode.DROOP and self.droop is None and not ut.cls.derives_droop:
            raise ValueError(f"unit '{self.name}': mode droop needs a droop law")
        if self.reference is not None and self.reference.q_var != 0.0:
            ref_port = ut.reference_port()
            # A bus-following reference port is checked against its bus in Scenario.
            if ref_port is None or ut.port_kind(ref_port) is PortKind.DC:
                raise ValueError(f"unit '{self.name}': reactive reference needs an AC port")
        try:
            validated = ut.params_model.model_validate(self.params, context=info.context)
        except ValidationError as exc:
            raise ValueError(f"unit '{self.name}' params: {exc}") from None
        self.params = validated.model_dump()
        return self


class _Event(Strict):
    at_s: float = Field(ge=0.0)


class ModeEvent(_Event):
    action: Literal["mode"]
    unit: Name
    mode: str


class ReferenceEvent(_Event):
    action: Literal["reference"]
    unit: Name
    p_w: float
    q_var: float = 0.0


class CurrentReferenceEvent(_Event):
    """Current reference of mode ``I`` (A), with the quantity and sign of the type's
    ``i_set_a``; the mode is not changed (use a ``mode`` event)."""

    action: Literal["current_reference"]
    unit: Name
    i_a: float


class LifecycleEvent(_Event):
    action: Literal["lifecycle"]
    unit: Name
    command: LifecycleCommand
    code: str = ""


class TieEvent(_Event):
    action: Literal["tie"]
    tie: Name
    closed: bool


class TapEvent(_Event):
    """Tap-changer command (units with ``set_tap``, for example ``AcTransformer``)."""

    action: Literal["tap"]
    unit: Name
    tap_index: float


TimelineEvent = Annotated[
    ModeEvent | ReferenceEvent | CurrentReferenceEvent | LifecycleEvent | TieEvent | TapEvent,
    Field(discriminator="action"),
]


class SupervisorSpec(Strict):
    type: Name
    every_n_steps: PosInt = 1
    units: dict[str, Name] = Field(default_factory=dict)
    bus_roles: dict[str, Name] = Field(default_factory=dict)
    # Supervisor-specific settings; validated by the supervisor (WP1 step 5).
    config: dict[str, Any] = Field(default_factory=dict)


class LoggingSpec(Strict):
    profile: Literal["kpi", "standard", "full"] = "standard"
    format: Literal["parquet", "csv"] = "parquet"
    decimation: PosInt = 1
    channels: list[str] = Field(default_factory=list)


class Scenario(Strict):
    schema_version: Literal[1]
    meta: Meta = Field(default_factory=Meta)
    runtime: Runtime
    buses: list[BusSpec] = Field(min_length=1)
    ties: list[TieSpec] = Field(default_factory=list)
    units: list[UnitSpec] = Field(default_factory=list)
    supervisor: SupervisorSpec | None = None
    timeline: list[TimelineEvent] = Field(default_factory=list)
    logging: LoggingSpec = Field(default_factory=LoggingSpec)

    @model_validator(mode="before")
    @classmethod
    def _not_v01(cls, data: Any) -> Any:
        if isinstance(data, dict) and ("modules" in data or "schema_version" not in data):
            raise ValueError(
                "not a schema v1 scenario (no 'schema_version: 1'"
                + (", has v0.1 'modules'" if "modules" in data else "")
                + "); convert v0.1 files with tools/migrate_v01.py"
            )
        return data

    @model_validator(mode="after")
    def _cross_checks(self, info: ValidationInfo) -> Scenario:
        reg = registry_from(info)
        errors: list[str] = []
        for label, items in (("bus", self.buses), ("tie", self.ties), ("unit", self.units)):
            seen: set[str] = set()
            for it in items:
                if it.name in seen:
                    errors.append(f"duplicate {label} name '{it.name}'")
                seen.add(it.name)
        buses = {b.name: b for b in self.buses}
        units = {u.name: u for u in self.units}
        ties = {t.name: t for t in self.ties}

        def ref_port_kind(u: UnitSpec) -> PortKind | None:
            ut = reg.get(u.type)
            port = ut.reference_port()
            if port is None:
                return None
            kind = ut.port_kind(port)
            bus = (u.ports or {}).get(port)
            if kind is None and bus in buses:
                kind = buses[bus].kind
            return kind

        for u in self.units:
            ut = reg.get(u.type)
            for port, bus in (u.ports or {}).items():
                kind = ut.port_kind(port)
                if bus not in buses:
                    errors.append(f"unit '{u.name}' port '{port}': unknown bus '{bus}'")
                elif kind is not None and buses[bus].kind is not kind:
                    errors.append(
                        f"unit '{u.name}' port '{port}' is {kind.value}, "
                        f"bus '{bus}' is {buses[bus].kind.value}"
                    )
            if u.reference is not None and u.reference.q_var != 0.0:
                if ref_port_kind(u) is not PortKind.AC:
                    errors.append(f"unit '{u.name}': reactive reference needs an AC port")
        for t in self.ties:
            missing = [b for b in (t.bus_a, t.bus_b) if b not in buses]
            if missing:
                errors.append(f"tie '{t.name}': unknown bus {missing}")
            elif t.bus_a == t.bus_b:
                errors.append(f"tie '{t.name}' connects bus '{t.bus_a}' to itself")
            elif buses[t.bus_a].kind is not buses[t.bus_b].kind:
                errors.append(f"tie '{t.name}' joins buses of different kind")

        for k, ev in enumerate(self.timeline):
            where = f"timeline[{k}] ({ev.action} at {ev.at_s} s)"
            if ev.at_s > self.runtime.duration_s:
                errors.append(f"{where}: after the end of the run ({self.runtime.duration_s} s)")
            if isinstance(ev, TieEvent):
                if ev.tie not in ties:
                    errors.append(f"{where}: unknown tie '{ev.tie}'")
                continue
            if ev.unit not in units:
                errors.append(f"{where}: unknown unit '{ev.unit}'")
                continue
            ut = reg.get(units[ev.unit].type)
            if isinstance(ev, ModeEvent):
                try:
                    ok = Mode(ev.mode) in ut.modes
                except ValueError:
                    ok = False
                if not ok:
                    errors.append(f"{where}: unit '{ev.unit}' does not support mode '{ev.mode}'")
            elif isinstance(ev, ReferenceEvent) and ev.q_var != 0.0:
                if ref_port_kind(units[ev.unit]) is not PortKind.AC:
                    errors.append(f"{where}: reactive reference needs an AC port")
            elif isinstance(ev, CurrentReferenceEvent) and Mode.I not in ut.modes:
                errors.append(f"{where}: unit '{ev.unit}' has no mode I for a current reference")
            elif isinstance(ev, TapEvent) and not callable(getattr(ut.cls, "set_tap", None)):
                errors.append(f"{where}: unit '{ev.unit}' has no tap changer")

        if self.supervisor is not None:
            from mcpowersimpy.control.supervisor_factory import SUPERVISORS

            if self.supervisor.type not in SUPERVISORS:
                errors.append(
                    f"unknown supervisor type '{self.supervisor.type}' "
                    f"(known: {sorted(SUPERVISORS)})"
                )
            for role, name in self.supervisor.units.items():
                if name not in units:
                    errors.append(f"supervisor unit role '{role}': unknown unit '{name}'")
            for role, name in self.supervisor.bus_roles.items():
                if name not in buses:
                    errors.append(f"supervisor bus role '{role}': unknown bus '{name}'")
        if errors:
            raise ValueError("; ".join(errors))
        return self


def validate_scenario(
    data: dict[str, Any], base_dir: Path | str = ".", registry: UnitRegistry | None = None
) -> Scenario:
    """Validate a scenario document (already merged from overlays)."""
    context = {"registry": registry or default_registry(), "base_dir": Path(base_dir)}
    return Scenario.model_validate(data, context=context)

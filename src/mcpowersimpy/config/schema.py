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

import math
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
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
    """Time base: ``steps`` steps of ``dt_s`` from t = 0. ``duration_s`` is the horizon
    T = steps dt (every KPI sum covers it); give either, or both when consistent (WP6)."""

    dt_s: float = Field(gt=0.0)
    steps: PosInt | None = None
    duration_s: float | None = Field(None, gt=0.0)
    seed: int = 1
    fidelity: Literal["L1"] = "L1"
    # steady_state: step 0 is solved without ramp limits, so units start at the operating point
    # of the first step (D4.2 initialization); "none" (default) starts from the initial states.
    initialization: Literal["none", "steady_state"] = "none"
    solver: SolverSpec = Field(default_factory=SolverSpec)

    @model_validator(mode="after")
    def _time_base(self) -> Runtime:
        if self.steps is None and self.duration_s is None:
            raise ValueError("runtime needs steps or duration_s")
        if self.duration_s is not None:
            ratio = self.duration_s / self.dt_s
            n = round(ratio)
            if n < 1 or abs(ratio - n) > 1e-9 * max(1.0, ratio):
                raise ValueError(
                    f"runtime.duration_s {self.duration_s} is not a whole number of steps of "
                    f"dt_s {self.dt_s}"
                )
            if self.steps is not None and self.steps != n:
                raise ValueError(
                    f"runtime.steps {self.steps} and duration_s {self.duration_s} disagree "
                    f"({n} steps of {self.dt_s} s); give one of them (set the other to null)"
                )
            self.steps = n
        else:
            self.duration_s = self.dt_s * self.steps  # type: ignore[operator]
        return self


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
    """Bus tie. Closing it while both sides are energised needs their setpoints in synchronism
    (|v_a - v_b| <= sync_dv_pu, |f_a - f_b| <= sync_df_pu; PowerSysSim Sec. 2.3.3, InSynch).
    The defaults are illustrative, not from a standard."""

    name: Name
    bus_a: Name
    bus_b: Name
    closed: bool = True
    sync_dv_pu: float = Field(0.1, ge=0.0)
    sync_df_pu: float = Field(0.004, ge=0.0)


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
    # Regulated port in a balancing mode, among the type's ``balancing_ports`` (WP4; for
    # example ``mv`` for a DAB that holds the MVDC bus). None: the type default.
    regulated_port: Name | None = None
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
        if self.regulated_port is not None:
            msg = _port_choice_error(ut.cls, self.regulated_port, mode)
            if msg:
                raise ValueError(f"unit '{self.name}': {msg}")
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


def _port_choice_error(cls: Any, port: str, mode: Mode) -> str:
    """Error message if ``port`` cannot be the regulated port of type ``cls`` in ``mode``."""
    allowed = cls.balancing_ports or ()
    if port not in allowed:
        return f"regulated_port '{port}' is not selectable for {cls.__name__} {list(allowed)}"
    kind = next(p.kind for p in cls.ports if p.name == port)
    if (mode is Mode.VDC and kind is not PortKind.DC) or (
        mode is Mode.VF and kind is not PortKind.AC
    ):
        return f"mode '{mode.value}' cannot regulate {kind.value} port '{port}'"
    return ""


def _reference_error(cls: Any, p_w: float) -> str:
    """Static check of a power reference against the unit type (WP7): types that ignore
    references (``accepts_reference`` False) reject them, others check ``reference_p_min_w``."""
    if not getattr(cls, "accepts_reference", True):
        return f"type {cls.__name__} ignores power references (its demand comes from its profile)"
    p_min = getattr(cls, "reference_p_min_w", -math.inf)
    if p_w < p_min:
        return f"reference p_w {p_w} below the minimum {p_min} W of type {cls.__name__}"
    return ""


# -- actions and timeline events ---------------------------------------------------------------
# An action is a plant command without a time; a timeline event is an action with ``at_s``.
# Actions are shared by the timeline, the PMS interlock rules and (WP4) the PMS sequences.


class ModeAction(Strict):
    """Mode change; ``port`` selects the regulated port among the type's ``balancing_ports``
    (kept from earlier when omitted)."""

    action: Literal["mode"]
    unit: Name
    mode: str
    port: Name | None = None


class ReferenceAction(Strict):
    action: Literal["reference"]
    unit: Name
    p_w: float
    q_var: float = 0.0


class CurrentReferenceAction(Strict):
    """Current reference of mode ``I`` (A), with the quantity and sign of the type's
    ``i_set_a``; the mode is not changed (use a ``mode`` action)."""

    action: Literal["current_reference"]
    unit: Name
    i_a: float


class LifecycleAction(Strict):
    action: Literal["lifecycle"]
    unit: Name
    command: LifecycleCommand
    code: str = ""


class TieAction(Strict):
    action: Literal["tie"]
    tie: Name
    closed: bool


class TapAction(Strict):
    """Tap-changer command (units with ``set_tap``, for example ``AcTransformer``)."""

    action: Literal["tap"]
    unit: Name
    tap_index: float


class DerateAction(Strict):
    """Derated operation (Reddy et al. 2023, derating factor q in [0, 1]): the output window of
    the unit is limited to ``factor`` times its static window (persistent; 1 restores)."""

    action: Literal["derate"]
    unit: Name
    factor: float = Field(ge=0.0, le=1.0)


PlantAction = Annotated[
    ModeAction
    | ReferenceAction
    | CurrentReferenceAction
    | LifecycleAction
    | TieAction
    | TapAction
    | DerateAction,
    Field(discriminator="action"),
]


class _Event(Strict):
    at_s: float = Field(ge=0.0)


class ModeEvent(ModeAction, _Event):
    pass


class ReferenceEvent(ReferenceAction, _Event):
    pass


class CurrentReferenceEvent(CurrentReferenceAction, _Event):
    pass


class LifecycleEvent(LifecycleAction, _Event):
    pass


class TieEvent(TieAction, _Event):
    pass


class TapEvent(TapAction, _Event):
    pass


class DerateEvent(DerateAction, _Event):
    pass


class PmsEvent(_Event):
    """Command to the PMS state machine (WP4): ``start`` a sequence (from IDLE), ``stop`` (from
    STARTING or RUN), ``reset`` (from FAULT)."""

    action: Literal["pms"]
    command: Literal["start", "stop", "reset"]
    sequence: Name | None = None

    @model_validator(mode="after")
    def _sequence(self) -> PmsEvent:
        if self.command == "start" and self.sequence is None:
            raise ValueError("pms start needs a 'sequence'")
        return self


# -- EEMS (WP5; D4.2 Sec. 3.2, 3.3, 6.4 and Ch. 7) -------------------------------------------------


class ObjectivesSpec(Strict):
    """EEMS objectives (D4.2 Sec. 6.4 ``set_objectives``): weights of the cost terms, targets
    and prices (operating-cost terms after Reddy et al. 2024: fuel, FC and battery degradation).
    The core passes them to the strategy; it does not optimise."""

    fuel_kg: float = Field(1.0, ge=0.0)
    h2_kg: float = Field(0.0, ge=0.0)
    co2_kg: float = Field(0.0, ge=0.0)
    energy_kwh: float = Field(0.0, ge=0.0)
    fc_degradation: float = Field(0.0, ge=0.0)
    bess_degradation: float = Field(0.0, ge=0.0)
    unserved_kwh: float = Field(0.0, ge=0.0)
    soc_ref: float | None = Field(None, ge=0.0, le=1.0)
    soc_min: float | None = Field(None, ge=0.0, le=1.0)
    soc_max: float | None = Field(None, ge=0.0, le=1.0)
    reserve_w: float | None = Field(None, ge=0.0)
    fuel_price_per_kg: dict[Name, float] = Field(default_factory=dict)
    fc_cost: float | None = Field(None, ge=0.0)
    bess_cost: float | None = Field(None, ge=0.0)

    @model_validator(mode="after")
    def _soc_window(self) -> ObjectivesSpec:
        lo = 0.0 if self.soc_min is None else self.soc_min
        hi = 1.0 if self.soc_max is None else self.soc_max
        if lo > hi or (self.soc_ref is not None and not lo <= self.soc_ref <= hi):
            raise ValueError("objectives: need soc_min <= soc_ref <= soc_max")
        if any(v < 0.0 for v in self.fuel_price_per_kg.values()):
            raise ValueError("objectives: fuel prices must be >= 0")
        return self


class PlanSpec(Strict):
    """Planning rate of the EEMS (D4.2 Sec. 6.4 ``plan(t, h)``): ``plan`` is called every
    ``every_s`` with the horizon ``horizon_s``; forecasts use the grid ``step_s``."""

    every_s: float = Field(gt=0.0)
    horizon_s: float = Field(gt=0.0)
    step_s: float = Field(gt=0.0)

    @model_validator(mode="after")
    def _grid(self) -> PlanSpec:
        if self.horizon_s < self.every_s:
            raise ValueError("plan: horizon_s must be >= every_s")
        n = self.horizon_s / self.step_s
        if abs(n - round(n)) > 1e-9 * max(1.0, n):
            raise ValueError("plan: step_s must divide horizon_s")
        return self


class ForecastSpec(Strict):
    """Demand forecast for ``forecast(h)``: ``perfect`` (load profiles and timeline load
    events), ``persistence`` (last observed demand held) or ``none``; optional seeded relative
    error ``sigma_pu`` (zero-mean Gaussian, per forecast point)."""

    kind: Literal["perfect", "persistence", "none"] = "perfect"
    sigma_pu: float = Field(0.0, ge=0.0)


class LatencyRule(Strict):
    """Measurement latency (D4.2 Sec. 3.2): pure ``delay`` of ``delay_s`` or first-order
    ``lag`` with time constant ``tau_s`` on the channels matching ``channels`` (fnmatch)."""

    channels: list[str] = Field(min_length=1)
    kind: Literal["delay", "lag"]
    delay_s: float | None = Field(None, ge=0.0)
    tau_s: float | None = Field(None, gt=0.0)

    @model_validator(mode="after")
    def _param(self) -> LatencyRule:
        if self.kind == "delay" and (self.delay_s is None or self.tau_s is not None):
            raise ValueError("latency kind delay needs delay_s (and no tau_s)")
        if self.kind == "lag" and (self.tau_s is None or self.delay_s is not None):
            raise ValueError("latency kind lag needs tau_s (and no delay_s)")
        return self


class NoiseRule(Strict):
    """Measurement noise (D4.2 Sec. 3.3): zero-mean Gaussian with standard deviation ``sigma``
    (channel unit) or ``sigma_pu`` (on the S_base of the channel's bus, power channels only), on
    the channels matching ``channels``; seeded from the scenario seed."""

    channels: list[str] = Field(min_length=1)
    sigma: float | None = Field(None, ge=0.0)
    sigma_pu: float | None = Field(None, ge=0.0)

    @model_validator(mode="after")
    def _one(self) -> NoiseRule:
        if (self.sigma is None) == (self.sigma_pu is None):
            raise ValueError("noise: give exactly one of sigma and sigma_pu")
        return self


class ObservationSpec(Strict):
    """Observed signals of the EEMS: latency, then noise; ``kpi_window_s``: window of the recent
    KPIs in the observation."""

    kpi_window_s: float = Field(60.0, gt=0.0)
    latency: list[LatencyRule] = Field(default_factory=list)
    noise: list[NoiseRule] = Field(default_factory=list)


class ObjectivesEvent(_Event):
    """New EEMS objectives from ``at_s`` (mission layer, D4.2 Sec. 6.4): the given fields
    replace those of the current objectives."""

    action: Literal["objectives"]
    set: dict[str, Any] = Field(min_length=1)

    @model_validator(mode="after")
    def _fields(self) -> ObjectivesEvent:
        unknown = sorted(set(self.set) - set(ObjectivesSpec.model_fields))
        if unknown:
            raise ValueError(f"objectives event: unknown fields {unknown}")
        return self


TimelineEvent = Annotated[
    ModeEvent
    | ReferenceEvent
    | CurrentReferenceEvent
    | LifecycleEvent
    | TieEvent
    | TapEvent
    | DerateEvent
    | PmsEvent
    | ObjectivesEvent,
    Field(discriminator="action"),
]


# -- PMS: guards, permissives, interlocks (WP4) --------------------------------------------------


class StateCond(Strict):
    """Lifecycle state of a unit (or of all ``units``) is one of ``in``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, populate_by_name=True)
    unit: Name | None = None
    units: list[Name] | None = None
    in_: list[LifecycleState] = Field(alias="in", min_length=1)

    @model_validator(mode="after")
    def _one(self) -> StateCond:
        if (self.unit is None) == (self.units is None):
            raise ValueError("state guard: give exactly one of 'unit' or 'units'")
        return self

    @property
    def names(self) -> list[str]:
        return [self.unit] if self.unit is not None else list(self.units or [])


class TieCond(Strict):
    name: Name
    closed: bool


class BusCond(Strict):
    """Bus energised by a running balancing unit (L1) and, optionally, its voltage and
    frequency setpoints within ``tol_pu`` of ``v_pu`` and ``f_pu``."""

    name: Name
    energised: bool = True
    v_pu: float | None = Field(None, gt=0.0)
    f_pu: float | None = Field(None, gt=0.0)
    tol_pu: float = Field(0.05, ge=0.0)


class SignalCond(Strict):
    """A declared channel of the last committed step within [min, max]."""

    channel: Name
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _bound(self) -> SignalCond:
        if self.min is None and self.max is None:
            raise ValueError(f"signal guard '{self.channel}': give 'min' or 'max'")
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"signal guard '{self.channel}': min exceeds max")
        return self


class GuardSpec(Strict):
    """One guard; exactly one condition is given."""

    state: StateCond | None = None
    tie: TieCond | None = None
    bus: BusCond | None = None
    signal: SignalCond | None = None

    @model_validator(mode="after")
    def _one(self) -> GuardSpec:
        given = [k for k in ("state", "tie", "bus", "signal") if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError(f"a guard has exactly one of state, tie, bus, signal (got {given})")
        return self


class InterlockSpec(Strict):
    """Interlock rule: when all guards of ``when`` have held for ``delay_s``, apply ``do`` once;
    the rule re-arms when a guard no longer holds."""

    name: Name
    when: list[GuardSpec] = Field(min_length=1)
    delay_s: float = Field(0.0, ge=0.0)
    do: list[PlantAction] = Field(min_length=1)


# -- PMS sequences (WP4; D4.2 Sec. 5.2 Tables 2 and 3, Sec. 5.2.1) --------------------------------


class SeqModeAction(ModeAction):
    """Mode action of a sequence step; ``handover`` allows a change between the balancing and
    the following role of a running unit with a locked role (fallback reactions)."""

    handover: bool = False


class SeqReferenceAction(ReferenceAction):
    """Reference action of a sequence step; with ``ramp_w_per_s`` the PMS moves the configured
    reference to ``p_w`` at that rate (W/s) instead of in one step."""

    ramp_w_per_s: float | None = Field(None, gt=0.0)


class SeqLifecycleAction(LifecycleAction):
    """Lifecycle action of a sequence step; with ``run_when_ready`` a START is sent when the
    unit's permissives hold (deferred until then) and followed by RUN as soon as the unit is
    READY and its permissives hold. START or STOP of a unit that is already
    starting, ready or running (already off or stopping) counts as done."""

    run_when_ready: bool = False


StepAction = Annotated[
    SeqModeAction
    | SeqReferenceAction
    | CurrentReferenceAction
    | SeqLifecycleAction
    | TieAction
    | TapAction
    | DerateAction,
    Field(discriminator="action"),
]


class WaitSpec(GuardSpec):
    """Guard of a sequence step, or ``dwell_s``: time in the step at least dwell_s."""

    dwell_s: float | None = Field(None, ge=0.0)

    @model_validator(mode="after")
    def _one(self) -> WaitSpec:
        keys = ("state", "tie", "bus", "signal", "dwell_s")
        given = [k for k in keys if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError(f"a wait has exactly one of {', '.join(keys)} (got {given})")
        return self


class StepSpec(Strict):
    """Step of a start or stop sequence: actions ``do`` once on entry, then wait until all
    ``wait`` conditions hold (and every ``run_when_ready`` unit runs); ``timeout_s`` (optional)
    raises the alarm TIMEOUT:<name>."""

    name: Name
    do: list[StepAction] = Field(default_factory=list)
    wait: list[WaitSpec] = Field(default_factory=list)
    timeout_s: float | None = Field(None, gt=0.0)


class FaultRuleSpec(Strict):
    """Reaction to a trip (FAULT) of one of ``units`` while the sequence is active: ``degrade``
    (stay in RUN, apply ``do``; with ``escalate_after_s``, ``escalate`` if a tripped unit is not
    back in RUN in time), ``stop`` (orderly stop, then FAULT) or ``trip`` (all sequence units
    stop at once, then FAULT)."""

    units: list[Name] = Field(min_length=1)
    reaction: Literal["degrade", "stop", "trip"]
    do: list[StepAction] = Field(default_factory=list)
    escalate_after_s: float | None = Field(None, gt=0.0)
    escalate: Literal["stop", "trip"] = "stop"


class EmergencyStopSpec(Strict):
    """Emergency stop of a sequence: STOP to every sequence unit that is starting, ready or
    running; consumers (category consumer) only with ``include_consumers`` (a load that loses its
    supply keeps its demand, booked as unserved power)."""

    include_consumers: bool = False


class BusLossSpec(Strict):
    """Bus-loss interlock: ``action`` on the running units of an energised island that lost its
    last balancing unit (``stop``, ``trip``, or ``off``: keep the topology error); consumers only
    with ``include_consumers`` (load-shedding breakers), otherwise their demand stays and is
    booked as unserved power."""

    action: Literal["stop", "trip", "off"] = "stop"
    include_consumers: bool = False


class SequenceSpec(Strict):
    """Start and stop sequence of one operating mode (for example GFM or GFL).

    ``roles``: unit to mode; while the sequence is active these units keep the role family of
    that mode (balancing: Vdc, Vf, droop; following: P, I) against timeline and supervisor
    commands. ``on_timeout``: safe-state reaction to a step timeout (``stop``: orderly stop
    sequence, then FAULT; ``trip``: all sequence units stop at once, then FAULT).
    ``default_fault``: reaction to a trip of a sequence unit without a fault rule.
    """

    roles: dict[Name, str] = Field(default_factory=dict)
    start: list[StepSpec] = Field(min_length=1)
    stop: list[StepSpec] = Field(min_length=1)
    on_timeout: Literal["stop", "trip"] = "stop"
    faults: list[FaultRuleSpec] = Field(default_factory=list)
    default_fault: Literal["degrade", "stop", "trip"] = "stop"
    emergency_stop: EmergencyStopSpec = Field(default_factory=EmergencyStopSpec)


class PmsInitialSpec(Strict):
    """Initial condition (PowerSysSim Sec. 2.1.1): ``black_bus`` (state IDLE) or ``live_bus``
    (the plant configured running; with sequences, state RUN of ``sequence``)."""

    case: Literal["black_bus", "live_bus"] = "black_bus"
    sequence: Name | None = None


# -- genset PMS (WP4; Thorat and Skjetne 2017; Thorat, Skjetne and Osen 2021) ---------------------


class StartStopRow(Strict):
    """Row of the load-dependent start/stop table for ``n`` online gensets (Thorat and Skjetne
    2017, Tables 1 and 2): start the next genset when the average load (pu of rating) stays at or
    above ``p_high`` for ``tau_high`` s or at or above ``p_high_high`` for ``tau_high_high`` s;
    stop the last connected genset when it stays at or below ``p_low`` for ``tau_low`` s. A
    missing pair disables that rule for this n."""

    n: PosInt
    p_high: float | None = Field(None, ge=0.0)
    tau_high: float | None = Field(None, ge=0.0)
    p_high_high: float | None = Field(None, ge=0.0)
    tau_high_high: float | None = Field(None, ge=0.0)
    p_low: float | None = Field(None, ge=0.0)
    tau_low: float | None = Field(None, ge=0.0)

    @model_validator(mode="after")
    def _pairs(self) -> StartStopRow:
        for a, b in (
            ("p_high", "tau_high"),
            ("p_high_high", "tau_high_high"),
            ("p_low", "tau_low"),
        ):
            if (getattr(self, a) is None) != (getattr(self, b) is None):
                raise ValueError(f"start/stop table row n={self.n}: give both {a} and {b}")
        return self


class OnlineSetSpec(Strict):
    """Online-set method (Thorat, Skjetne and Osen 2021): the connected set c minimises the
    online capacity P_b^T c subject to P_b^T Gamma c >= P_load (eqs. 4, 8) and, with
    ``n_minus_1``, the same with any one connected genset lost (eqs. 10 to 13); Gamma =
    ``gamma`` I. Hysteresis: start when the present set violates the constraint for
    ``start_delay_s``; stop when a smaller set meets it with the load raised by ``stop_margin``
    for ``stop_delay_s``."""

    gamma: float = Field(0.8, gt=0.0, le=1.0)
    redundancy: Literal["none", "n_minus_1"] = "none"
    start_delay_s: float = Field(10.0, ge=0.0)
    stop_delay_s: float = Field(60.0, ge=0.0)
    stop_margin: float = Field(0.1, ge=0.0)


class GensetGroupSpec(Strict):
    """Genset group managed by the genset PMS (load-dependent start/stop).

    ``units``: gensets in standby (start) order I_stdby; stops take the last connected one.
    Start (PowerSysSim Sec. 2.2.6): START (engine start, the unit's ``precharge_s``), then
    synchronisation in READY for ``sync_s`` (StartSynch to InSynch; an L1 simplification), then
    RUN (close breaker). Stop: offload for ``offload_s`` (derating 0, the others take the load),
    then STOP (open breaker; engine stop with the unit's ``stopping_s``). ``n_min``: least number
    of online gensets; ``min_run_s`` and ``min_off_s``: dwell times.
    """

    name: Name
    units: list[Name] = Field(min_length=1, max_length=12)
    method: Literal["start_stop_table", "online_set", "eems"] = "start_stop_table"
    table: list[StartStopRow] = Field(default_factory=list)
    online_set: OnlineSetSpec = Field(default_factory=OnlineSetSpec)
    n_min: PosInt = 1
    sync_s: float = Field(0.0, ge=0.0)
    offload_s: float = Field(0.0, ge=0.0)
    min_run_s: float = Field(0.0, ge=0.0)
    min_off_s: float = Field(0.0, ge=0.0)

    @model_validator(mode="after")
    def _table(self) -> GensetGroupSpec:
        if len(set(self.units)) != len(self.units):
            raise ValueError(f"genset group '{self.name}': duplicate units")
        if self.method == "start_stop_table" and not self.table:
            raise ValueError(f"genset group '{self.name}': method start_stop_table needs a table")
        ns = [r.n for r in self.table]
        if len(set(ns)) != len(ns) or any(n > len(self.units) for n in ns):
            raise ValueError(f"genset group '{self.name}': table rows need distinct n <= units")
        return self


class PmsSpec(Strict):
    """Power management layer (WP4).

    ``permissives``: guards that must hold before a START or RUN command to a unit is accepted.
    ``interlocks``: rules checked every plant step. ``bus_loss``: reaction when an energised
    island loses its last balancing unit (``BusLossSpec``; the shorthand ``stop``, ``trip`` or
    ``off`` sets its action). ``sequences``: start/stop sequences run by the PMS state
    machine every ``every_n_steps`` plant steps, from ``initial``.
    """

    every_n_steps: PosInt = 1
    permissives: dict[Name, list[GuardSpec]] = Field(default_factory=dict)
    interlocks: list[InterlockSpec] = Field(default_factory=list)
    bus_loss: BusLossSpec = Field(default_factory=BusLossSpec)
    sequences: dict[Name, SequenceSpec] = Field(default_factory=dict)

    @field_validator("bus_loss", mode="before")
    @classmethod
    def _bus_loss_shorthand(cls, v: Any) -> Any:
        return {"action": v} if isinstance(v, str) else v

    initial: PmsInitialSpec = Field(default_factory=PmsInitialSpec)
    gensets: list[GensetGroupSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _live_bus(self) -> PmsSpec:
        if self.initial.case == "live_bus" and self.sequences and self.initial.sequence is None:
            raise ValueError("pms.initial live_bus needs a 'sequence' when sequences are defined")
        return self


class SupervisorSpec(Strict):
    """EEMS strategy (supervisor) of the scenario (WP5, ``docs/modules/eems_api.md``).

    ``type``: built-in strategy or plugin (entry-point group ``mcpowersimpy.strategies``).
    ``every_n_steps``: EEMS rate; T_eems = every_n_steps dt must be a multiple of the PMS period
    (D4.2 Sec. 6.4 rate contract). ``config``: strategy settings, validated by the strategy's
    ``config_model`` when it declares one. ``objectives``, ``plan``, ``forecast``,
    ``observation``: inputs of the EEMS API.
    """

    type: Name
    every_n_steps: PosInt = 1
    units: dict[str, Name] = Field(default_factory=dict)
    bus_roles: dict[str, Name] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    objectives: ObjectivesSpec = Field(default_factory=ObjectivesSpec)
    plan: PlanSpec | None = None
    forecast: ForecastSpec = Field(default_factory=ForecastSpec)
    observation: ObservationSpec = Field(default_factory=ObservationSpec)


class KpiWeights(Strict):
    """Weights of the D4.2 Ch. 8 aging indices: Aging = alpha_cyc EFC + alpha_rate mean|C|,
    Degrad = beta_v V_decay + beta_j Phi_J (no values given in D4.2: zero by default)."""

    alpha_cyc: float = Field(0.0, ge=0.0)
    alpha_rate: float = Field(0.0, ge=0.0)
    beta_v: float = Field(0.0, ge=0.0)
    beta_j: float = Field(0.0, ge=0.0)


class KpiPrices(Strict):
    """Prices of the cost section of the KPI book (operating cost after Reddy et al. 2024):
    fuel per kg by fuel name (``hydrogen`` for the fuel cells), FC and battery acquisition cost
    per unit, battery end-of-life SoH."""

    fuel_per_kg: dict[Name, float] = Field(default_factory=dict)
    fc_cost: float | None = Field(None, ge=0.0)
    bess_cost: float | None = Field(None, ge=0.0)
    soh_eol: float = Field(0.8, gt=0.0, lt=1.0)


class KpiSpec(Strict):
    """Settings of the KPI book (WP5, ``docs/modules/kpi_book.md``)."""

    dc_link_tol_pu: float = Field(0.01, gt=0.0)
    soc_ref: float = Field(0.5, ge=0.0, le=1.0)
    reserve_target_w: float | None = Field(None, ge=0.0)
    weights: KpiWeights | None = None
    prices: KpiPrices | None = None


class LoggingSpec(Strict):
    profile: Literal["kpi", "standard", "full"] = "standard"
    format: Literal["parquet", "csv"] = "parquet"
    decimation: PosInt = 1
    channels: list[str] = Field(default_factory=list)


class VerificationSpec(Strict):
    """Declared outcomes for ``mcpowersimpy verify`` (WP8; D4.2 Ch. 8 "verified" list).

    A scenario with an intended trip, timeout or physical shortfall declares it here, so that the
    check compares against the declaration instead of zero: ``expected_alarms`` and
    ``expected_timeouts`` (PMS counts), ``expected_unserved_kwh`` and ``expected_curtailed_kwh``
    (None: must be zero; a value: must equal it within ``rel_tol``). ``note`` states the reason.
    """

    expected_alarms: NonNegInt = 0
    expected_timeouts: NonNegInt = 0
    expected_unserved_kwh: float | None = Field(None, ge=0.0)
    expected_curtailed_kwh: float | None = Field(None, ge=0.0)
    rel_tol: float = Field(1.0e-6, gt=0.0)
    note: str = ""


class Scenario(Strict):
    schema_version: Literal[1]
    meta: Meta = Field(default_factory=Meta)
    runtime: Runtime
    buses: list[BusSpec] = Field(min_length=1)
    ties: list[TieSpec] = Field(default_factory=list)
    units: list[UnitSpec] = Field(default_factory=list)
    supervisor: SupervisorSpec | None = None
    timeline: list[TimelineEvent] = Field(default_factory=list)
    pms: PmsSpec | None = None
    kpi: KpiSpec = Field(default_factory=KpiSpec)
    logging: LoggingSpec = Field(default_factory=LoggingSpec)
    verification: VerificationSpec | None = None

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
            if u.reference is not None:
                msg = _reference_error(ut.cls, u.reference.p_w)
                if msg:
                    errors.append(f"unit '{u.name}': {msg}")
        for t in self.ties:
            missing = [b for b in (t.bus_a, t.bus_b) if b not in buses]
            if missing:
                errors.append(f"tie '{t.name}': unknown bus {missing}")
            elif t.bus_a == t.bus_b:
                errors.append(f"tie '{t.name}' connects bus '{t.bus_a}' to itself")
            elif buses[t.bus_a].kind is not buses[t.bus_b].kind:
                errors.append(f"tie '{t.name}' joins buses of different kind")

        def action_errors(ev: Any, where: str) -> list[str]:
            if isinstance(ev, TieAction):
                return [] if ev.tie in ties else [f"{where}: unknown tie '{ev.tie}'"]
            if ev.unit not in units:
                return [f"{where}: unknown unit '{ev.unit}'"]
            ut = reg.get(units[ev.unit].type)
            if isinstance(ev, ModeAction):
                try:
                    ok = Mode(ev.mode) in ut.modes
                except ValueError:
                    ok = False
                if not ok:
                    return [f"{where}: unit '{ev.unit}' does not support mode '{ev.mode}'"]
                if ev.port is not None:
                    msg = _port_choice_error(ut.cls, ev.port, Mode(ev.mode))
                    if msg:
                        return [f"{where}: unit '{ev.unit}': {msg}"]
            elif isinstance(ev, ReferenceAction):
                msg = _reference_error(ut.cls, ev.p_w)
                if msg:
                    return [f"{where}: unit '{ev.unit}': {msg}"]
                if ev.q_var != 0.0 and ref_port_kind(units[ev.unit]) is not PortKind.AC:
                    return [f"{where}: reactive reference needs an AC port"]
            elif isinstance(ev, CurrentReferenceAction) and Mode.I not in ut.modes:
                return [f"{where}: unit '{ev.unit}' has no mode I for a current reference"]
            elif isinstance(ev, TapAction) and not callable(getattr(ut.cls, "set_tap", None)):
                return [f"{where}: unit '{ev.unit}' has no tap changer"]
            return []

        def guard_errors(g: GuardSpec, where: str) -> list[str]:
            out: list[str] = []
            if g.state is not None:
                out += [f"{where}: unknown unit '{n}'" for n in g.state.names if n not in units]
            elif g.tie is not None and g.tie.name not in ties:
                out.append(f"{where}: unknown tie '{g.tie.name}'")
            elif g.bus is not None and g.bus.name not in buses:
                out.append(f"{where}: unknown bus '{g.bus.name}'")
            return out  # signal channels are checked against the declared channels at build

        seqs = self.pms.sequences if self.pms is not None else {}
        for k, ev in enumerate(self.timeline):
            where = f"timeline[{k}] ({ev.action} at {ev.at_s} s)"
            if ev.at_s > self.runtime.duration_s:
                errors.append(f"{where}: after the end of the run ({self.runtime.duration_s} s)")
            if isinstance(ev, PmsEvent):
                if not seqs:
                    errors.append(f"{where}: no pms sequences defined")
                elif ev.sequence is not None and ev.sequence not in seqs:
                    errors.append(f"{where}: unknown sequence '{ev.sequence}'")
                continue
            if isinstance(ev, ObjectivesEvent):
                if self.supervisor is None:
                    errors.append(f"{where}: no supervisor (EEMS) defined")
                else:
                    try:
                        ObjectivesSpec.model_validate(
                            {**self.supervisor.objectives.model_dump(), **ev.set}
                        )
                    except ValueError as exc:
                        errors.append(f"{where}: {exc}")
                continue
            errors += action_errors(ev, where)

        if self.pms is not None:
            for name, guards in self.pms.permissives.items():
                if name not in units:
                    errors.append(f"pms.permissives: unknown unit '{name}'")
                for g in guards:
                    errors += guard_errors(g, f"pms.permissives.{name}")
            seen_rules: set[str] = set()
            for rule in self.pms.interlocks:
                where = f"pms.interlocks '{rule.name}'"
                if rule.name in seen_rules:
                    errors.append(f"{where}: duplicate name")
                seen_rules.add(rule.name)
                for g in rule.when:
                    errors += guard_errors(g, where)
                for a in rule.do:
                    errors += action_errors(a, where)
            for sname, seq in self.pms.sequences.items():
                for uname, mode in seq.roles.items():
                    where = f"pms.sequences.{sname}.roles"
                    if uname not in units:
                        errors.append(f"{where}: unknown unit '{uname}'")
                        continue
                    try:
                        ok = Mode(mode) in reg.get(units[uname].type).modes
                    except ValueError:
                        ok = False
                    if not ok:
                        errors.append(f"{where}: unit '{uname}' does not support mode '{mode}'")
                for part in ("start", "stop"):
                    for step in getattr(seq, part):
                        where = f"pms.sequences.{sname}.{part} step '{step.name}'"
                        for a in step.do:
                            errors += action_errors(a, where)
                        for w in step.wait:
                            if w.dwell_s is None:
                                errors += guard_errors(w, where)
                for fr in seq.faults:
                    where = f"pms.sequences.{sname}.faults"
                    errors += [f"{where}: unknown unit '{n}'" for n in fr.units if n not in units]
                    for a in fr.do:
                        errors += action_errors(a, where)
            init = self.pms.initial
            if init.sequence is not None and init.sequence not in self.pms.sequences:
                errors.append(f"pms.initial: unknown sequence '{init.sequence}'")
            grouped: set[str] = set()
            for g in self.pms.gensets:
                where = f"pms.gensets '{g.name}'"
                for n in g.units:
                    if n not in units:
                        errors.append(f"{where}: unknown unit '{n}'")
                    elif n in grouped:
                        errors.append(f"{where}: unit '{n}' is in another genset group")
                    grouped.add(n)

        if self.supervisor is not None:
            from mcpowersimpy.control.eems.plugins import check_strategy_config

            sup = self.supervisor
            errors += check_strategy_config(sup.type, sup.config)
            dt = self.runtime.dt_s
            n_pms = self.pms.every_n_steps if self.pms is not None else 1
            if sup.every_n_steps % n_pms:
                errors.append(
                    f"supervisor.every_n_steps ({sup.every_n_steps}) must be a multiple of "
                    f"pms.every_n_steps ({n_pms}): the EEMS runs at the PMS rate or slower, on "
                    "PMS ticks (D4.2 Sec. 6.4 rate contract)"
                )
            if sup.plan is not None:
                ratio = sup.plan.every_s / (sup.every_n_steps * dt)
                if ratio < 1.0 - 1e-9 or abs(ratio - round(ratio)) > 1e-9 * max(1.0, ratio):
                    errors.append(
                        f"supervisor.plan.every_s ({sup.plan.every_s}) must be a multiple of the "
                        f"EEMS period ({sup.every_n_steps * dt} s)"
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

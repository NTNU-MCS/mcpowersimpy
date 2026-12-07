"""Unit contract (local-control interface) of the v1 engine.

Every plant unit exposes typed ports attached to buses, a control mode, a lifecycle state,
capabilities and a loss model. The network solver only uses this interface; the category of a
unit is taxonomy and defaults, network behaviour follows its ports and its mode.

Sign convention (D4.2 Sec. 6.3, adopted; deviation No. 1 in ``docs/d42_deviations.md``):

    P_k > 0  power flows from the bus into the unit at port k (the unit consumes),
    P_k < 0  power flows from the unit into the bus (the unit supplies).

Loss closure of a unit with ports k = 1..n:

    P_loss = sum_k P_k + P_int >= 0

P_int is the internal electrical source power (``Unit.internal_power_w``), positive when the
internal source delivers electrical power into the unit: genset air-gap power; battery OCV * i
(negative when charging); fuel cell gross stack power v_fc * i_fc; consumer -P_useful, the useful
power leaving the electrical domain (an ideal load has loss 0). Converters have P_int = 0. Fuel
and hydrogen chemical energy are not part of loss closure; they enter the fuel KPIs.

Bus balance at L1 (checked by the network solver every step):

    sum over all ports attached to the bus of P_k = 0

Reactive power. AC ports carry Q_k (positive from the bus into the unit) as bookkeeping at L1.
Q does not enter the active-power balance; it enters the port limits through the apparent power
and the current

    S_k = sqrt(P_k^2 + Q_k^2)
    I_k = |P_k| / V                  (DC port, V = bus voltage)
    I_k = S_k / (sqrt(3) * V_LL)     (three-phase AC port, V_LL = line-to-line bus voltage)

Bus voltage at L1. Each bus is held at the setpoint (v_ref, and f_ref for AC) of its balancing
unit (``Unit.voltage_setpoint``). The network writes it into ``BusState.v_pu`` and
``BusState.f_pu``; units use it for currents and current limits.

Commanded limits. A supervisor may restrict the active-power range of a port for the present
step (``Unit.set_limit``); the solver uses ``Unit.limited_capability``, the intersection of the
physical capability with the commanded window. Unit parameters are never changed by commands.

Derating (WP4; Reddy et al. 2023, derating factor q in [0, 1]). ``Unit.set_derate(q)`` limits the
output port to q times its static window (the capability without ramp limits), until changed;
q = 0 is equivalent to disconnection, q = 1 restores normal operation.

Lower-case quantities are per unit on the bus base (S_base, V_base, f_base); upper-case are SI.
"""

from __future__ import annotations

import dataclasses
import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any, ClassVar

from mcpowersimpy.core.lifecycle import Lifecycle, LifecycleState
from mcpowersimpy.core.per_unit import PUBase

SQRT3 = math.sqrt(3.0)


class PortKind(str, Enum):
    """Electrical kind of a port and of a bus."""

    DC = "DC"
    AC = "AC"


class Category(str, Enum):
    """Component category (taxonomy and defaults only)."""

    PRODUCER = "producer"
    CONVERTER = "converter"
    CONSUMER = "consumer"
    STORAGE = "storage"


class Mode(str, Enum):
    """Control mode of a unit.

    ``P``: follow a power reference at a named port. ``I``: follow a current reference.
    ``Vdc``: regulate a DC bus voltage. ``Vf``: form an AC bus (voltage and frequency).
    ``droop``: share the balancing of a bus by a static droop law. ``standby`` and ``off``:
    no power. ``passive``: elements without control (transformer, cable).
    """

    P = "P"
    I = "I"  # noqa: E741  (D4.2 symbol for current control)
    VDC = "Vdc"
    VF = "Vf"
    DROOP = "droop"
    STANDBY = "standby"
    OFF = "off"
    PASSIVE = "passive"


BALANCING_MODES: frozenset[Mode] = frozenset({Mode.VDC, Mode.VF, Mode.DROOP})


@dataclass(frozen=True)
class PortSpec:
    """Declared port of a unit type.

    ``kind=None`` declares a bus-following port: its kind is the kind of the bus it is attached
    to, resolved per instance (``Unit(..., port_kinds=...)``; the schema build passes it).
    """

    name: str
    kind: PortKind | None


@dataclass(frozen=True)
class PortFlow:
    """Power at one port, positive from the bus into the unit (W, var)."""

    p_w: float
    q_var: float = 0.0

    @property
    def s_va(self) -> float:
        return math.hypot(self.p_w, self.q_var)


@dataclass
class BusState:
    """State of a bus seen by the units during one step.

    At L1, ``v_pu`` and ``f_pu`` hold the setpoint of the balancing unit of the bus. ``V_base``
    of an AC bus is the line-to-line voltage.
    """

    name: str
    kind: PortKind
    base: PUBase
    f_base_hz: float | None = None
    v_pu: float = 1.0
    f_pu: float = 1.0

    def __post_init__(self) -> None:
        if self.kind is PortKind.AC and (self.f_base_hz is None or self.f_base_hz <= 0.0):
            raise ValueError(f"AC bus '{self.name}' needs a positive f_base_hz")
        if self.kind is PortKind.DC and self.f_base_hz is not None:
            raise ValueError(f"DC bus '{self.name}' must not define f_base_hz")

    @property
    def v_v(self) -> float:
        """Bus voltage in V (line-to-line on AC)."""
        return self.base.v_from_pu(self.v_pu)

    @property
    def f_hz(self) -> float | None:
        """Bus frequency in Hz (None on DC)."""
        return None if self.f_base_hz is None else self.f_base_hz * self.f_pu

    def p_to_pu(self, p_w: float) -> float:
        return self.base.p_to_pu(p_w)

    def current_a(self, flow: PortFlow) -> float:
        """Port current magnitude in A at the present bus voltage."""
        v = max(abs(self.v_v), 1.0e-9)
        if self.kind is PortKind.DC:
            return abs(flow.p_w) / v
        return flow.s_va / (SQRT3 * v)


@dataclass(frozen=True)
class PortCapability:
    """Admissible operating region of one port for the present step (SI).

    Active power: ``p_min_w <= P <= p_max_w``. AC ports also: ``q_min_var <= Q <= q_max_var``,
    ``S <= s_max_va`` and ``I <= i_max_a``. DC ports use ``I = |P| / V``.
    """

    p_min_w: float
    p_max_w: float
    q_min_var: float = 0.0
    q_max_var: float = 0.0
    s_max_va: float = math.inf
    i_max_a: float = math.inf

    def __post_init__(self) -> None:
        values = (self.p_min_w, self.p_max_w, self.q_min_var, self.q_max_var)
        if any(math.isnan(x) for x in values + (self.s_max_va, self.i_max_a)):
            raise ValueError("capability values must not be NaN")
        if self.p_min_w > self.p_max_w or self.q_min_var > self.q_max_var:
            raise ValueError("capability minimum exceeds maximum")
        if self.s_max_va < 0.0 or self.i_max_a < 0.0:
            raise ValueError("apparent-power and current limits must be non-negative")

    def clip_p(self, p_w: float) -> float:
        """Clip an active power to ``[p_min_w, p_max_w]``."""
        return min(max(p_w, self.p_min_w), self.p_max_w)

    def restrict(self, p_min_w: float = -math.inf, p_max_w: float = math.inf) -> PortCapability:
        """Intersect the active-power range with a commanded window ``[p_min_w, p_max_w]``.

        The physical range always holds: if the windows do not overlap, the range collapses to
        the physical bound nearest to the command.
        """
        lo, hi = max(self.p_min_w, p_min_w), min(self.p_max_w, p_max_w)
        if lo > hi:
            lo = hi = self.p_min_w if p_max_w < self.p_min_w else self.p_max_w
        return dataclasses.replace(self, p_min_w=lo, p_max_w=hi)

    def violations(self, flow: PortFlow, bus: BusState, tol: float = 1.0e-9) -> list[str]:
        """Return the violated limits of ``flow`` (empty list = admissible).

        ``tol`` is relative to the limit magnitude (absolute 1 W, var, VA or A at least).
        """

        def over(x: float, lim: float) -> bool:
            return x > lim + tol * max(1.0, abs(lim))

        out: list[str] = []
        if over(self.p_min_w, flow.p_w) or over(flow.p_w, self.p_max_w):
            out.append(f"P={flow.p_w:.6g} W outside [{self.p_min_w:.6g}, {self.p_max_w:.6g}]")
        if over(self.q_min_var, flow.q_var) or over(flow.q_var, self.q_max_var):
            out.append(
                f"Q={flow.q_var:.6g} var outside [{self.q_min_var:.6g}, {self.q_max_var:.6g}]"
            )
        if bus.kind is PortKind.AC and over(flow.s_va, self.s_max_va):
            out.append(f"S={flow.s_va:.6g} VA above {self.s_max_va:.6g}")
        i_a = bus.current_a(flow)
        if over(i_a, self.i_max_a):
            out.append(f"I={i_a:.6g} A above {self.i_max_a:.6g}")
        return out


@dataclass(frozen=True)
class VoltageSetpoint:
    """Setpoint a balancing unit holds on its bus (per unit; ``f_ref_pu`` None on DC)."""

    v_ref_pu: float = 1.0
    f_ref_pu: float | None = None


@dataclass(frozen=True)
class StatusFlags:
    """Published status flags (D4.2: READY, RUN, FAULT, LIMITING, GFM_ROLE, GFL_ROLE)."""

    ready: bool
    run: bool
    fault: bool
    limiting: bool
    gfm_role: bool
    gfl_role: bool


@dataclass
class StepContext:
    """Information a unit receives for one step.

    ``ramp_free``: the step is a steady-state initialization (``runtime.initialization:
    steady_state``, step 0 only): ramp limits do not apply, so units use ``ramp_dt_s`` (infinite)
    instead of ``dt_s`` for their ramp windows. State integration always uses ``dt_s``.
    """

    t_s: float
    dt_s: float
    buses: Mapping[str, BusState]
    ramp_free: bool = False

    @property
    def ramp_dt_s(self) -> float:
        """Time available for ramping in this step (infinite in a ramp-free step)."""
        return math.inf if self.ramp_free else self.dt_s


@dataclass(frozen=True)
class Droop:
    """Static droop law of a balancing unit.

    Delivered power at the regulated port: D = p0_w + k_w * delta, with delta the common
    per-unit deviation of the droop set and k_w > 0 in W per pu. Proportional sharing by rating
    is the special case p0_w = 0, k_w = rating.
    """

    k_w: float
    p0_w: float = 0.0

    def __post_init__(self) -> None:
        if not (self.k_w > 0.0 and math.isfinite(self.k_w)):
            raise ValueError(f"droop k_w must be positive and finite, got {self.k_w}")
        if not math.isfinite(self.p0_w):
            raise ValueError("droop p0_w must be finite")


def _non_negative_int(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be an integer >= 0, got {value!r}")
    return value


class Unit(ABC):
    """Base class of every plant unit on the v1 contract.

    Subclasses declare ``category``, ``ports`` and ``modes`` and implement ``capability``,
    ``transfer``, ``commit`` and ``channels``. A unit outside lifecycle state RUN contributes
    zero power and cannot balance a bus.

    Network roles (used by the balance solver):

    - follower (mode ``P`` or ``I``): its flow at ``ref_port()`` is ``reference(ctx)`` clipped to
      ``capability``; ``transfer`` gives the other ports. The initial reference is the
      ``reference`` argument (default zero).
    - balancing (``Vdc``, ``Vf``, ``droop``): delivers a share of its island's balance at
      ``regulated_port()``. Sets with several units share by ``balance_priority`` (lower first)
      or by ``droop``. In a droop set with ``isochronous`` units, the other units hold their
      droop power at the reference (delta = 0) while the isochronous units share the residual.
    - passive: two-port whose flows follow from the node balances.

    Regulated port (WP4). By default the class ``balancing_port`` (or the only port); a type may
    regulate another port in some modes (``mode_ports``, for example a grid-forming AFE in
    ``Vf`` on its AC port) and may let the scenario choose among ``balancing_ports`` per
    instance (``regulated_port`` argument, ``set_mode(mode, port)``; for example a DAB holding
    the MVDC bus). ``output_port()`` stays the class default; supervisors use it as the output.
    The kind of the regulated port must match the mode: ``Vdc`` on a DC port, ``Vf`` on an AC
    port.

    ``shed_priority`` and ``curtail_priority`` (0 = never; higher values first) select followers
    that are shed in a deficit or curtailed in a surplus when a balancing set saturates.
    """

    category: ClassVar[Category]
    ports: ClassVar[tuple[PortSpec, ...]]
    modes: ClassVar[frozenset[Mode]]
    default_mode: ClassVar[Mode]
    # Port whose bus the unit regulates in a balancing mode (None: the only port).
    balancing_port: ClassVar[str | None] = None
    # Regulated port per balancing mode where it differs from ``balancing_port``.
    mode_ports: ClassVar[Mapping[Mode, str]] = {}
    # Ports a scenario may select as the regulated port per instance (None: no choice).
    balancing_ports: ClassVar[tuple[str, ...] | None] = None
    # Port at which a follower's reference applies (None: the regulated port).
    reference_port: ClassVar[str | None] = None
    # The type follows power references (False: a reference would be ignored, so the scenario
    # check rejects it) and the lowest admissible reference p_w (W, port-power sign).
    accepts_reference: ClassVar[bool] = True
    reference_p_min_w: ClassVar[float] = -math.inf
    # Metrics recorded in the ``kpi`` log profile besides the port powers and the loss.
    kpi_channels: ClassVar[tuple[str, ...]] = ()
    # The type derives its droop law from its own parameters (no scenario ``droop`` needed).
    derives_droop: ClassVar[bool] = False
    # Isochronous balancing unit in a droop set (instance attribute; see ``core/solver.py``).
    isochronous: bool = False
    # Type-specific names of the generic lifecycle states (for example the D4.2 fuel-cell
    # states OFF, STBY, START, RUN, SHDN, TRIP); no new generic states.
    state_labels: ClassVar[Mapping[LifecycleState, str]] = {}

    def __init__(
        self,
        name: str,
        port_buses: Mapping[str, str],
        mode: Mode | str | None = None,
        params: Mapping[str, Any] | None = None,
        lifecycle: Lifecycle | None = None,
        *,
        shed_priority: int = 0,
        curtail_priority: int = 0,
        balance_priority: int | None = None,
        droop: Droop | None = None,
        v_ref_pu: float = 1.0,
        f_ref_pu: float = 1.0,
        reference: PortFlow | None = None,
        port_kinds: Mapping[str, PortKind | str] | None = None,
        regulated_port: str | None = None,
    ) -> None:
        declared = [p.name for p in self.ports]
        if len(set(declared)) != len(declared):
            raise ValueError(f"{type(self).__name__}: duplicate port names {declared}")
        if set(port_buses) != set(declared):
            raise ValueError(
                f"unit '{name}': ports {sorted(port_buses)} do not match declared {declared}"
            )
        if self.default_mode not in self.modes:
            raise ValueError(f"{type(self).__name__}: default mode not in supported modes")
        if any(p.kind is None for p in self.ports):
            kinds = dict(port_kinds or {})
            resolved = []
            for p in self.ports:
                if p.kind is not None:
                    resolved.append(p)
                elif p.name in kinds:
                    resolved.append(PortSpec(p.name, PortKind(kinds[p.name])))
                else:
                    raise ValueError(f"unit '{name}': bus-following port '{p.name}' needs a kind")
            # Instance-level ports shadow the class declaration.
            self.ports = tuple(resolved)  # type: ignore[misc]
        self.name = name
        self.port_buses: dict[str, str] = dict(port_buses)
        self.params: dict[str, Any] = dict(params or {})
        self.lifecycle = lifecycle if lifecycle is not None else Lifecycle()
        # Data files read by the unit: {"kind", "path", "sha256"} (for the run record).
        self.provenance: list[dict[str, Any]] = []
        self.mode: Mode = self.default_mode
        self.limiting = False
        # Commanded active-power windows per port (W), see ``set_limit``.
        self.limits: dict[str, tuple[float, float]] = {}
        # Derating factor of the output window (persistent, ``set_derate``).
        self.derate = 1.0
        self.shed_priority = _non_negative_int("shed_priority", shed_priority)
        self.curtail_priority = _non_negative_int("curtail_priority", curtail_priority)
        self.balance_priority = (
            None
            if balance_priority is None
            else _non_negative_int("balance_priority", balance_priority)
        )
        self.droop = droop
        for label, value in (("v_ref_pu", v_ref_pu), ("f_ref_pu", f_ref_pu)):
            if not (value > 0.0 and math.isfinite(value)):
                raise ValueError(f"unit '{name}': {label} must be positive and finite")
        self.v_ref_pu = float(v_ref_pu)
        self.f_ref_pu = float(f_ref_pu)
        self._reference = PortFlow(0.0)
        if reference is not None:
            self.set_reference(reference.p_w, reference.q_var)
        # Current reference of mode I (A); types with mode I set it from their ``i_set_a``.
        self._current_ref = 0.0
        # Instance choice of the regulated port (None: the type default for the mode).
        self.port_override: str | None = None
        self.set_mode(self.default_mode if mode is None else mode, regulated_port)

    # -- contract -------------------------------------------------------------------------

    @abstractmethod
    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        """Admissible region of every port for this step (ramp, SoC and current envelopes)."""

    @abstractmethod
    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        """Return the flows at all ports, given the flow at ``port`` (pure, no state change)."""

    @abstractmethod
    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        """Advance internal states with the solved flows and return SI metrics."""

    @abstractmethod
    def channels(self) -> list[str]:
        """Names of the metrics ``commit`` returns, declared before the run."""

    # -- common behaviour -----------------------------------------------------------------

    def set_limit(self, port: str, p_min_w: float = -math.inf, p_max_w: float = math.inf) -> None:
        """Command an active-power window at ``port`` (W, port-power sign) until cleared."""
        self.port_spec(port)
        if math.isnan(p_min_w) or math.isnan(p_max_w) or p_min_w > p_max_w:
            raise ValueError(f"unit '{self.name}': invalid limit [{p_min_w}, {p_max_w}]")
        lo, hi = self.limits.get(port, (-math.inf, math.inf))
        self.limits[port] = (max(lo, float(p_min_w)), min(hi, float(p_max_w)))

    def clear_limits(self) -> None:
        self.limits.clear()

    def set_derate(self, factor: float) -> None:
        """Derate the output window to ``factor`` (0 to 1) of its static window."""
        if not (0.0 <= factor <= 1.0):
            raise ValueError(f"unit '{self.name}': derating factor must be in [0, 1], got {factor}")
        self.derate = float(factor)

    def limited_capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        """Physical capability restricted by the commanded windows and the derating factor
        (used by the solver)."""
        caps = self.capability(ctx)
        for port, (lo, hi) in self.limits.items():
            caps[port] = caps[port].restrict(lo, hi)
        if self.derate < 1.0:
            out = self.output_port()
            static = self.capability(dataclasses.replace(ctx, ramp_free=True))[out]
            lo = self.derate * static.p_min_w if math.isfinite(static.p_min_w) else -math.inf
            hi = self.derate * static.p_max_w if math.isfinite(static.p_max_w) else math.inf
            caps[out] = caps[out].restrict(min(lo, 0.0), max(hi, 0.0))
        return caps

    def port_spec(self, port: str) -> PortSpec:
        for spec in self.ports:
            if spec.name == port:
                return spec
        raise KeyError(f"unit '{self.name}' has no port '{port}'")

    def set_mode(self, mode: Mode | str, port: str | None = None) -> None:
        """Set the control mode and, optionally, the regulated port (``balancing_ports``).

        Unsupported modes or ports raise ``ValueError`` (configuration error). Without ``port``
        an earlier port choice is kept.
        """
        m = Mode(mode)
        if m not in self.modes:
            supported = sorted(x.value for x in self.modes)
            raise ValueError(f"unit '{self.name}' does not support mode '{m.value}' {supported}")
        override = self.port_override
        if port is not None:
            allowed = self.balancing_ports or ()
            if port not in allowed:
                raise ValueError(
                    f"unit '{self.name}': port '{port}' cannot be selected as the regulated port "
                    f"(selectable: {list(allowed)})"
                )
            override = port
        if m in BALANCING_MODES:
            reg = override or self._default_regulated_port(m)
            kind = self.port_spec(reg).kind
            if (m is Mode.VDC and kind is not PortKind.DC) or (
                m is Mode.VF and kind is not PortKind.AC
            ):
                raise ValueError(
                    f"unit '{self.name}': mode '{m.value}' cannot regulate {kind.value} port '{reg}'"
                )
        self.mode = m
        self.port_override = override

    @property
    def is_running(self) -> bool:
        return self.lifecycle.delivers_power

    @property
    def is_balancing(self) -> bool:
        """True if the unit is in a balancing mode and in lifecycle state RUN."""
        return self.mode in BALANCING_MODES and self.is_running

    def output_port(self) -> str:
        """Class default regulated port (``balancing_port`` or the only port): the output port
        seen by supervisors, independent of the mode and of an instance port choice."""
        if self.balancing_port is not None:
            return self.balancing_port
        if len(self.ports) == 1:
            return self.ports[0].name
        raise ValueError(f"{type(self).__name__} must declare balancing_port")

    def _default_regulated_port(self, mode: Mode) -> str:
        return self.mode_ports.get(mode) or self.output_port()

    def regulated_port(self) -> str:
        """Port whose bus the unit regulates in a balancing mode (instance choice, else the
        type's port for the present mode, else ``balancing_port``)."""
        if self.port_override is not None:
            return self.port_override
        return self._default_regulated_port(self.mode)

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        """Internal electrical source power P_int for these flows (W).

        Positive when the internal source delivers electrical power into the unit: genset
        air-gap power, battery OCV * i (negative when charging), fuel cell gross stack power
        v_fc * i_fc; consumer -P_useful (useful power leaving the electrical domain). Zero for
        converters (the default). Chemical fuel or hydrogen power is not
        included. Pure, no state change. Units whose P_int depends on the bus state (for
        example the stator loss of a generator set) require ``ctx``.
        """
        return 0.0

    def loss_w(self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None) -> float:
        """Unit loss P_loss = sum of port powers + internal power (W)."""
        return unit_loss_w(flows) + self.internal_power_w(flows, ctx)

    def ref_port(self) -> str:
        """Port at which a follower's reference applies."""
        return self.reference_port if self.reference_port is not None else self.regulated_port()

    def set_reference(self, p_w: float, q_var: float = 0.0) -> None:
        """Set the follower reference at ``ref_port()`` (W, var; sign as port power)."""
        if not (math.isfinite(p_w) and math.isfinite(q_var)):
            raise ValueError(f"unit '{self.name}': reference must be finite")
        if q_var != 0.0 and self.port_spec(self.ref_port()).kind is PortKind.DC:
            raise ValueError(f"unit '{self.name}': reactive reference on a DC port")
        self._reference = PortFlow(float(p_w), float(q_var))

    @property
    def reference_setpoint(self) -> PortFlow:
        """Reference set by ``set_reference`` (before profiles of ``reference``)."""
        return self._reference

    def attach(self, buses: Mapping[str, BusState]) -> None:
        """Called once by the network with its buses (for example to read port bus bases)."""

    def network_warnings(self, network: Any) -> list[str]:
        """Configuration warnings that need the whole network (checked at build); none."""
        return []

    def state_label(self, state: LifecycleState | None = None) -> str:
        """Type-specific label of a lifecycle state (default: the generic name)."""
        s = self.lifecycle.state if state is None else state
        return self.state_labels.get(s, s.value)

    def summary_kpis(self) -> dict[str, float]:
        """Run-level unit KPIs for the run summary (``kpis.units.<name>``); default none."""
        return {}

    def bind_run(
        self, dt_s: float, steps: int, buses: Mapping[str, BusState] | None = None
    ) -> None:
        """Called once by the engine before the first step with the time base (steps of dt_s
        from t = 0, horizon steps * dt_s) and the buses. Default: nothing."""
        return None

    def forecast_p_w(self, t_s: Any) -> Any:
        """Forecast of the reference power at the times ``t_s`` (numpy array, W) for the EEMS
        ``perfect`` forecast (consumers; deterministic part only); None: not forecastable (the
        forecaster holds the present reference)."""
        return None

    def ratings(self, buses: Mapping[str, BusState]) -> dict[str, float | str]:
        """Static ratings in SI for the run record and post-processing (``run.json`` unit
        ``ratings``), for example ``p_max_w``, ``ramp_w_per_s``, ``e_nom_wh``; default none."""
        return {}

    def set_current_reference(self, i_a: float) -> None:
        """Set the current reference of mode ``I`` (A).

        The quantity and sign are those of the type's ``i_set_a`` (its initial value), documented
        per type: for example the control-port current of ``DcDcConverter`` (positive from the
        bus into the unit) or the LVDC current i_lvdc of ``FcLvdcConv`` (positive into LVDC,
        D4.2). Types without mode ``I`` reject it. The mode is not changed.
        """
        if Mode.I not in self.modes:
            raise ValueError(f"unit '{self.name}' has no mode I for a current reference")
        if not math.isfinite(i_a):
            raise ValueError(f"unit '{self.name}': current reference must be finite")
        self._current_ref = float(i_a)

    @property
    def current_setpoint(self) -> float:
        """Current reference of mode ``I`` set by ``set_current_reference`` (A)."""
        return self._current_ref

    def reference(self, ctx: StepContext) -> PortFlow:
        """Follower reference for this step. Units with profiles override this."""
        return self._reference

    def voltage_setpoint(self) -> VoltageSetpoint:
        """Setpoint held on the regulated bus (``v_ref_pu``; ``f_ref_pu`` on AC; default 1)."""
        kind = self.port_spec(self.regulated_port()).kind
        f_ref = self.f_ref_pu if kind is PortKind.AC else None
        return VoltageSetpoint(v_ref_pu=self.v_ref_pu, f_ref_pu=f_ref)

    def flags(self) -> StatusFlags:
        """Status flags. GFM_ROLE: balancing in RUN; GFL_ROLE: following (P, I) in RUN."""
        state = self.lifecycle.state
        running = self.is_running
        return StatusFlags(
            ready=state in (LifecycleState.READY, LifecycleState.RUN),
            run=running,
            fault=state is LifecycleState.FAULT,
            limiting=self.limiting,
            gfm_role=self.is_balancing,
            gfl_role=running and self.mode in (Mode.P, Mode.I),
        )


def unit_loss_w(flows: Mapping[str, PortFlow]) -> float:
    """Sum of port active powers (W); the unit loss of units without internal source."""
    return math.fsum(f.p_w for f in flows.values())


def check_port_flows(
    unit: Unit,
    flows: Mapping[str, PortFlow],
    tol_w: float = 1.0e-6,
    ctx: StepContext | None = None,
) -> list[str]:
    """Return contract violations of a set of port flows (empty list = valid).

    Checks: every declared port present and no other, finite values, Q = 0 on DC ports,
    loss = sum of port powers + internal power >= -tol_w (finite).
    """
    problems: list[str] = []
    declared = {p.name for p in unit.ports}
    missing = declared - set(flows)
    extra = set(flows) - declared
    if missing:
        problems.append(f"{unit.name}: missing ports {sorted(missing)}")
    if extra:
        problems.append(f"{unit.name}: unknown ports {sorted(extra)}")
    finite = True
    for port in sorted(declared & set(flows)):
        f = flows[port]
        if not (math.isfinite(f.p_w) and math.isfinite(f.q_var)):
            problems.append(f"{unit.name}.{port}: non-finite flow ({f.p_w}, {f.q_var})")
            finite = False
        elif unit.port_spec(port).kind is PortKind.DC and f.q_var != 0.0:
            problems.append(f"{unit.name}.{port}: reactive power {f.q_var:.6g} var on DC port")
    if finite and not missing:
        loss = unit.loss_w({k: flows[k] for k in declared}, ctx)
        if not math.isfinite(loss):
            problems.append(f"{unit.name}: non-finite loss {loss}")
        elif loss < -tol_w:
            problems.append(f"{unit.name}: negative loss {loss:.6g} W")
    return problems


def port_channels(unit: Unit) -> list[str]:
    """Standard metric names: port powers in SI with per-unit mirrors (Q only on AC ports),
    internal source power ``P_int_W`` and loss ``P_loss_W``."""
    out: list[str] = []
    for spec in unit.ports:
        out += [f"{spec.name}.P_W", f"{spec.name}.p_pu"]
        if spec.kind is PortKind.AC:
            out += [f"{spec.name}.Q_var", f"{spec.name}.q_pu"]
    out += ["P_int_W", "P_loss_W"]
    return out


def port_metrics(unit: Unit, flows: Mapping[str, PortFlow], ctx: StepContext) -> dict[str, float]:
    """Values of ``port_channels(unit)`` for solved flows (per unit on each port's bus base)."""
    out: dict[str, float] = {}
    for spec in unit.ports:
        bus = ctx.buses[unit.port_buses[spec.name]]
        f = flows[spec.name]
        out[f"{spec.name}.P_W"] = f.p_w
        out[f"{spec.name}.p_pu"] = bus.p_to_pu(f.p_w)
        if spec.kind is PortKind.AC:
            out[f"{spec.name}.Q_var"] = f.q_var
            out[f"{spec.name}.q_pu"] = bus.p_to_pu(f.q_var)
    own = {s.name: flows[s.name] for s in unit.ports}
    p_int = unit.internal_power_w(own, ctx)
    out["P_int_W"] = p_int
    out["P_loss_W"] = unit_loss_w(own) + p_int
    return out

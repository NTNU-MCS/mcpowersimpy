"""EEMS plugin API, version 1.0 (D4.2 Sec. 6.4 and Ch. 7; ``docs/modules/eems_api.md``).

A strategy subclasses ``EemsStrategy``. The engine gives it an ``EemsIO`` (simulator side) and
calls, in this order:

- ``set_objectives(obj)`` once at bind and at every ``objectives`` timeline event;
- ``plan(t, h)`` every ``supervisor.plan.every_s`` (when a plan rate is configured); the returned
  ``Plan`` is kept until the next plan;
- ``step(t)`` every ``supervisor.every_n_steps`` plant steps (the EEMS rate); it reads
  ``io.observe()``, ``io.forecast(h)`` and issues references through ``io.refs`` (p*, v*, i*,
  limits, taps) and PMS requests through ``io.pms``.

Every command returns a ``CommandResult`` at once (accepted, or rejected with a reason).
Accepted references carry the value reached in the step (``achieved``) in the next observation's
``results``; PMS requests are executed at the next PMS tick (``accepted`` None until then).
Commands hold until the next EEMS run; then the configured modes, references, setpoints, taps
and limits return.

Units and buses are addressed by role (``supervisor.units``, ``supervisor.bus_roles``) or, when
the name is not a declared role, by unit name (strategies configured by unit lists); the
observation is keyed by unit and bus name (``io.roles`` maps roles to names). Two present-state
estimates complement the observation: ``io.soc(role)`` (state of charge at the start of the EEMS
run, defined also at k = 0) and ``io.transfer(role, port, p_w)`` (port powers from the unit's loss
model).

Versioning: ``API_VERSION`` changes only when the strategy contract changes, independent of the
simulator version: additions raise the minor version, breaking changes the major version. A
strategy declares the version it targets (``api_version``); its major must equal the core's.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict

from mcpowersimpy.config.schema import ObjectivesSpec

if TYPE_CHECKING:
    from mcpowersimpy.control.eems.io import EemsIO

API_VERSION = "1.0"

Objectives = ObjectivesSpec


class NoConfig(BaseModel):
    """Default strategy configuration: no settings (``supervisor.config`` must be empty)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# -- observation ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class BusBase:
    kind: str
    v_base_v: float
    s_base_va: float
    f_base_hz: float | None


@dataclass(frozen=True)
class BusObs:
    """Bus quantities from the last committed step (D4.2 Ch. 7: bus V/I/P).

    ``p_in_w``: power injected into the bus (sum of the negative port powers);
    ``i_a``: p_in / V (DC) or p_in / (sqrt(3) V) (AC, line current of the active power).
    """

    name: str
    kind: str
    v_pu: float
    v_v: float
    f_hz: float | None
    p_in_w: float
    i_a: float
    energized: bool
    residual_pu: float
    unserved_w: float
    base: BusBase


@dataclass(frozen=True)
class PortObs:
    bus: str
    p_w: float
    q_var: float
    i_a: float


@dataclass(frozen=True)
class UnitObs:
    """Unit state (D4.2 Sec. 6.3 status and flags; Ch. 7 SoC/SoH).

    Measured quantities (ports, loss, SoC, SoH, temperature, k_eol) come from the last committed
    step through the measurement layer; status (lifecycle state, mode, role, lock) and the
    capability are those of the present step. Fields a type does not have are None.

    ``rating_w``: rated active power in W, static for the run: ``rated_power_w()``
    where the type defines it (gensets: ``p_rated_for_droop_w``, else ``s_rating_va``; the
    rating of the genset PMS), else ``p_max_w`` of the run-record ratings, else None.
    ``output_port``: the port of ``p_out`` and ``limit`` (the class output port; None
    for a unit without one).
    """

    name: str
    type: str
    category: str
    state: str
    state_label: str
    mode: str
    role: str
    locked: str | None
    ports: Mapping[str, PortObs]
    p_loss_w: float
    flags: Mapping[str, bool]
    soc: float | None
    soh: float | None
    temp_c: float | None
    k_eol: float | None
    fc_state: float | None
    n_starts: float | None
    capability: Mapping[str, tuple[float, float]]
    margins: Mapping[str, float]
    rating_w: float | None = None
    output_port: str | None = None


@dataclass(frozen=True)
class PmsObs:
    state: str
    sequence: str | None
    step: str
    alarm: str
    online_gensets: tuple[str, ...]


@dataclass(frozen=True)
class KpiObs:
    """Recent KPIs: cumulative since the start and over the last ``window_s``."""

    cumulative: Mapping[str, float]
    window: Mapping[str, float]
    window_s: float


@dataclass
class CommandResult:
    """Outcome of one EEMS command.

    ``accepted``: True, False (``code`` and ``reason`` say why) or None (PMS request queued).
    ``achieved``: value reached in the step after an accepted reference (W for ``p``, pu for
    ``p_out`` and ``v``, the output power in W for ``limit``, the tap for ``tap``; None for
    ``i`` and PMS requests).
    """

    t_s: float
    kind: str
    unit: str | None
    value: Any
    accepted: bool | None
    code: str = ""
    reason: str = ""
    achieved: float | None = None
    source: str = "eems"

    def as_event(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "t_s": self.t_s,
            "action": f"eems:{self.kind}",
            "source": self.source,
            "unit": self.unit,
            "value": self.value,
            "accepted": self.accepted,
        }
        if self.reason:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class Observation:
    """Typed snapshot returned by ``EemsIO.observe`` (D4.2 Sec. 6.4 ``observe(t)``)."""

    t_s: float
    k: int
    age_s: float
    buses: Mapping[str, BusObs]
    units: Mapping[str, UnitObs]
    pms: PmsObs
    kpis: KpiObs
    results: tuple[CommandResult, ...]


# -- forecast and plan ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Forecast:
    """Demand forecast over ``t_s`` (D4.2 Sec. 6.4 ``forecast(h)``); prices and CO2 factors
    are constant over the horizon (from the objectives and the genset parameters)."""

    kind: str
    t_s: np.ndarray
    demand_w: Mapping[str, np.ndarray]
    by_unit: Mapping[str, np.ndarray]
    prices: Mapping[str, float]
    co2_kg_per_kg: Mapping[str, float]


@dataclass(frozen=True)
class RefTrajectory:
    """Reference trajectory of one role: ``p`` (W at the reference port), ``p_out`` (pu at the
    output port), ``i`` (A) or ``v`` (pu setpoint), one value per plan step."""

    kind: Literal["p", "p_out", "i", "v"]
    values: tuple[float, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", tuple(float(v) for v in self.values))
        if not self.values or not all(math.isfinite(v) for v in self.values):
            raise ValueError("a reference trajectory needs finite values")


@dataclass
class Plan:
    """Result of ``plan(t, h)``: references from ``t0_s`` on a grid ``step_s`` (sample and hold;
    the last value holds after the end), and PMS requests ``(t_s, target, command, name)`` with
    target ``sequence`` (name: sequence) or ``unit`` (name: unit role)."""

    t0_s: float
    step_s: float
    refs: dict[str, RefTrajectory] = field(default_factory=dict)
    pms: list[tuple[float, str, str, str | None]] = field(default_factory=list)

    def value(self, role: str, t_s: float) -> float:
        tr = self.refs[role]
        i = int(math.floor((t_s - self.t0_s) / self.step_s + 1e-9))
        return tr.values[min(max(i, 0), len(tr.values) - 1)]


@dataclass(frozen=True)
class RateContract:
    """Rates of the run (D4.2 Sec. 6.4): plant step, PMS and EEMS periods, plan rate."""

    dt_s: float
    pms_period_s: float
    eems_period_s: float
    plan_every_s: float | None
    horizon_s: float | None
    step_s: float | None


# -- strategies ----------------------------------------------------------------------------------


class EemsStrategy(ABC):
    """Base class of EEMS strategies (plugins and built-ins)."""

    api_version: ClassVar[str] = API_VERSION
    # Strict pydantic model of ``supervisor.config`` (validated at load); None: the raw dict.
    config_model: ClassVar[type[BaseModel] | None] = NoConfig

    def __init__(self, config: Any, io: EemsIO) -> None:
        self.config = config
        self.io = io
        self.objectives: Objectives = io.objectives

    def set_objectives(self, obj: Objectives) -> None:
        self.objectives = obj

    def plan(self, t_s: float, h_s: float) -> Plan | None:
        return None

    @abstractmethod
    def step(self, t_s: float) -> Mapping[str, float]:
        """Act at the EEMS rate; return metrics logged as ``supervisor.<name>``."""


class PlanFollower(EemsStrategy):
    """Applies the active plan sample-and-hold at each EEMS tick (D4.2 Sec. 6.4)."""

    def step(self, t_s: float) -> Mapping[str, float]:
        plan = self.io.active_plan
        if plan is None:
            return {}
        refs = self.io.refs
        for role, tr in plan.refs.items():
            v = plan.value(role, t_s)
            if tr.kind == "p":
                refs.p(role, v)
            elif tr.kind == "p_out":
                refs.p_out(role, v)
            elif tr.kind == "i":
                refs.i(role, v)
            else:
                refs.v(role, v)
        return {}


def api_major(version: str) -> str:
    return str(version).split(".", 1)[0]

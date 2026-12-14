"""Simulator side of the EEMS API (WP5): ``EemsIO`` with ``observe``, ``forecast``, the reference
sink (p*, v*, i*, limits, taps) and the PMS requests.

Rejection codes of references (``CommandResult.code``):

| Code | Reason |
|---|---|
| ``unknown_role`` | the role is not in ``supervisor.units`` |
| ``non_finite`` | a non-finite value |
| ``not_running`` | the unit is not in RUN (lifecycle) |
| ``mode_not_supported`` | the type has no mode for the command (P, I) or the port differs |
| ``not_balancing`` | ``v`` to a unit that is not in a balancing mode |
| ``role_lock`` | ``p``/``p_out``/``i`` would move a unit locked as balancing by the active sequence |
| ``sequence_owned`` | ``limit``/``tap``/a unit request to a unit of the active sequence |
| ``invalid`` | other invalid input (message in ``reason``) |

PMS requests (``io.pms``) are queued and executed at the next PMS tick through the PMS (plant
operations with permissives and the role lock, the state machine, the genset groups); their
result is final then (``accepted`` True or False, codes ``no_sequences``, ``pms_managed``,
``sequence_owned``, ``rejected`` with the PMS reason).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mcpowersimpy.control.eems.api import (
    BusBase,
    BusObs,
    CommandResult,
    Forecast,
    KpiObs,
    Objectives,
    Observation,
    PmsObs,
    PortObs,
    RateContract,
    UnitObs,
)
from mcpowersimpy.control.interface import Commands
from mcpowersimpy.control.pms.plant_ops import role_family
from mcpowersimpy.core.contract import BALANCING_MODES, PortFlow, PortKind, Unit

if TYPE_CHECKING:
    from mcpowersimpy.control.eems.runner import EemsRunner

_SQRT3 = math.sqrt(3.0)
_UNIT_EXTRAS = (("soc", "soc"), ("soh", "soh"), ("temp_c", "T_C"), ("k_eol", "k_eol"))


@dataclass(frozen=True)
class Roles:
    """Role mappings of the scenario (``supervisor.units`` and ``supervisor.bus_roles``).

    A name that is not a declared role but is a unit of the plant (``names``) addresses
    that unit; a declared role always wins over a unit of the same name."""

    units: Mapping[str, str]
    buses: Mapping[str, str]
    names: frozenset[str] = frozenset()

    def unit(self, role: str) -> str | None:
        name = self.units.get(role)
        if name is None and role in self.names:
            return role
        return name

    def bus(self, role: str) -> str | None:
        return self.buses.get(role)


class ReferenceSink:
    """References of one EEMS run; each call returns a ``CommandResult``."""

    def __init__(self, rt: EemsRunner) -> None:
        self._rt = rt

    @property
    def _cmds(self) -> Commands:
        return self._rt.commands

    def _resolve(self, kind: str, role: str, value: Any) -> tuple[Unit | None, CommandResult]:
        rt = self._rt
        name = rt.roles.unit(role)
        res = CommandResult(rt.t, kind, name, value, True)
        if name is None:
            return None, rt.reject(res, "unknown_role", f"unknown unit role '{role}'")
        vals = value if isinstance(value, tuple) else (value,)
        if not all(v is None or math.isfinite(float(v)) for v in vals):
            return None, rt.reject(res, "non_finite", "non-finite value")
        u = rt.net.units[name]
        if kind != "tap" and not u.is_running:
            return None, rt.reject(
                res, "not_running", f"unit '{name}' is not running ({u.lifecycle.state.value})"
            )
        lock = rt.lock(name)
        if kind in ("p", "p_out", "i") and lock == "balancing":
            rt.count_role_rejection()
            return None, rt.reject(
                res, "role_lock", "role locked (balancing) by the active PMS sequence"
            )
        if kind in ("limit", "tap") and lock is not None:
            return None, rt.reject(
                res, "sequence_owned", f"unit '{name}' is owned by the active PMS sequence"
            )
        return u, res

    def _do(self, u: Unit, res: CommandResult, fn: Any, port: str | None) -> CommandResult:
        try:
            fn()
        except ValueError as exc:
            msg = str(exc)
            code = "not_balancing" if "balancing mode" in msg else "mode_not_supported"
            if "no tap changer" in msg or "must be finite and positive" in msg:
                code = "invalid"
            return self._rt.reject(res, code, msg)
        return self._rt.accept(res, u, port)

    def p(self, role: str, p_w: float, port: str | None = None) -> CommandResult:
        """P-mode reference p_w (W) at the unit's reference port (port power sign)."""
        u, res = self._resolve("p", role, p_w)
        if u is None:
            return res
        if port is not None and port != u.ref_port():
            msg = f"reference port of '{u.name}' is '{u.ref_port()}', not '{port}'"
            return self._rt.reject(res, "mode_not_supported", msg)
        return self._do(u, res, lambda: self._cmds.follow(u, p_w), u.ref_port())

    def p_out(self, role: str, p_pu: float) -> CommandResult:
        """P-mode reference: deliver p_pu (on the S_base of the output bus) at the output port."""
        u, res = self._resolve("p_out", role, p_pu)
        if u is None:
            return res
        out = u.output_port()
        if u.ref_port() != out:
            msg = f"unit '{u.name}': reference port is not the output port"
            return self._rt.reject(res, "mode_not_supported", msg)
        s = self._rt.net.buses[u.port_buses[out]].base.s_base_va
        return self._do(u, res, lambda: self._cmds.follow(u, -p_pu * s), out)

    def i(self, role: str, i_a: float) -> CommandResult:
        """I-mode reference (A; quantity and sign of the type's ``i_set_a``)."""
        u, res = self._resolve("i", role, i_a)
        if u is None:
            return res
        return self._do(u, res, lambda: self._cmds.follow_current(u, i_a), None)

    def v(self, role: str, v_pu: float, f_pu: float | None = None) -> CommandResult:
        """Balancing setpoint v* (and f* on AC) of a unit in a balancing mode."""
        u, res = self._resolve("v", role, (v_pu, f_pu) if f_pu is not None else v_pu)
        if u is None:
            return res
        if u.mode not in BALANCING_MODES:
            msg = f"unit '{u.name}' is not in a balancing mode ({u.mode.value})"
            return self._rt.reject(res, "not_balancing", msg)
        return self._do(u, res, lambda: self._cmds.voltage(u, v_pu, f_pu), u.regulated_port())

    def limit(self, role: str, p_max_pu: float) -> CommandResult:
        """Cap the delivered output power at p_max_pu (on the S_base of the output bus)."""
        u, res = self._resolve("limit", role, p_max_pu)
        if u is None:
            return res
        out = u.output_port()
        s = self._rt.net.buses[u.port_buses[out]].base.s_base_va
        return self._do(
            u, res, lambda: self._cmds.limit(u, out, p_min_w=-max(0.0, p_max_pu) * s), out
        )

    def tap(self, role: str, tap_index: float) -> CommandResult:
        u, res = self._resolve("tap", role, tap_index)
        if u is None:
            return res
        return self._do(u, res, lambda: self._cmds.tap(u, tap_index), None)


class PmsRequests:
    """Requests to the PMS (D4.2 Ch. 7: the PMS keeps authority); executed at the next PMS
    tick, subject to permissives and the role lock."""

    def __init__(self, rt: EemsRunner) -> None:
        self._rt = rt

    def sequence(self, command: str, name: str | None = None) -> CommandResult:
        """``start`` a sequence (name required), ``stop`` or ``reset`` the state machine."""
        rt = self._rt
        res = CommandResult(
            rt.t, "pms_sequence", None, {"command": command, "sequence": name}, None
        )
        if command not in ("start", "stop", "reset") or (command == "start" and name is None):
            return rt.reject(res, "invalid", "sequence command: start NAME, stop or reset")
        return rt.queue(res, ("sequence", command, name))

    def unit(self, role: str, command: str) -> CommandResult:
        """``start``, ``stop`` or ``reset`` a unit (gensets of a ``method: eems`` group: with
        synchronisation, offload and dwell times)."""
        rt = self._rt
        name = rt.roles.unit(role)
        res = CommandResult(rt.t, "pms_unit", name, {"command": command}, None)
        if name is None:
            return rt.reject(res, "unknown_role", f"unknown unit role '{role}'")
        if command not in ("start", "stop", "reset"):
            return rt.reject(res, "invalid", "unit command: start, stop or reset")
        return rt.queue(res, ("unit", command, name))


class EemsIO:
    """What a strategy sees: observation, forecast, present-state estimates (``soc``,
    ``transfer``), references, PMS requests, roles, bases, rates, objectives and the active
    plan."""

    def __init__(self, rt: EemsRunner) -> None:
        self._rt = rt
        self.spec = rt.spec
        self.roles = rt.roles
        self.bases: Mapping[str, BusBase] = {
            n: BusBase(b.kind.value, b.base.v_base_v, b.base.s_base_va, b.f_base_hz)
            for n, b in rt.net.buses.items()
        }
        self.rates: RateContract = rt.rates
        self.refs = ReferenceSink(rt)
        self.pms = PmsRequests(rt)

    # -- present-state estimates (present EEMS run, read-only) ----------------------------------

    def _unit_of(self, role: str) -> Unit:
        name = self.roles.unit(role)
        if name is None:
            raise ValueError(f"unknown unit role '{role}'")
        return self._rt.net.units[name]

    def soc(self, role: str) -> float | None:
        """Present state of charge of the unit of ``role`` (its state at the start of this EEMS
        run, through the measurement layer); None for a unit without a SoC."""
        u = self._unit_of(role)
        raw = getattr(u, "soc", None)
        if raw is None:
            return None
        return self._rt.measured(f"unit.{u.name}.soc", float(raw))

    def transfer(self, role: str, port: str, p_w: float) -> dict[str, float]:
        """Active power at every port (W, port sign: positive from the bus into the unit) when
        the unit carries p_w at ``port``, from its loss model at the present operating point (no
        state change)."""
        u = self._unit_of(role)
        flows = u.transfer(self._rt.ctx, port, PortFlow(float(p_w)))
        return {p: f.p_w for p, f in flows.items()}

    @property
    def objectives(self) -> Objectives:
        return self._rt.objectives

    @property
    def active_plan(self) -> Any:
        return self._rt.active_plan

    def forecast(self, h_s: float, step_s: float | None = None) -> Forecast:
        """Demand forecast over the horizon h_s on the grid step_s (default: the plan step, else
        the EEMS period)."""
        rt = self._rt
        if step_s is None:
            step_s = rt.rates.step_s or rt.rates.eems_period_s
        return rt.forecaster.forecast(rt.t, h_s, step_s, rt.observed_demand())

    def fuel_model(self, role: str, method: str = "hull", **kwargs: Any) -> Any:
        """Convex fuel model of the genset of ``role`` (``plant.producers.sfoc.fuel_rate_model``:
        ``hull`` or ``quadratic``; keyword arguments ``n_grid``, ``p_min_w``, ``p_max_w``). The
        plant keeps its measured SFOC curve; the model is for convex strategies (WP5)."""
        from mcpowersimpy.plant.producers.sfoc import fuel_rate_model

        name = self.roles.unit(role)
        if name is None:
            raise ValueError(f"unknown unit role '{role}'")
        unit = self._rt.net.units[name]
        if not callable(getattr(unit, "fuel_rate_at", None)):
            raise ValueError(f"unit '{name}' has no fuel model (not a genset)")
        key = (name, method, tuple(sorted(kwargs.items())))
        cache = self.__dict__.setdefault("_fuel_models", {})
        if key not in cache:
            cache[key] = fuel_rate_model(unit, method, **kwargs)  # type: ignore[arg-type]
        return cache[key]

    def observe(self, t_s: float | None = None) -> Observation:
        """Snapshot of the plant at the present EEMS run (``t_s`` None or the present time)."""
        rt = self._rt
        if t_s is not None and abs(t_s - rt.t) > 1e-9:
            raise ValueError("observe(t) is available for the present EEMS run only")
        return rt.observation()


# -- observation builder (used by the runner) ----------------------------------------------------


def unit_rating_w(u: Unit, buses: Mapping[str, Any]) -> float | None:
    """Rated active power of a unit (``UnitObs.rating_w``): ``rated_power_w()`` where defined,
    else ``p_max_w`` of ``ratings()``, else None."""
    fn = getattr(u, "rated_power_w", None)
    p = fn() if callable(fn) else None
    if p is None:
        p = u.ratings(buses).get("p_max_w")
    return float(p) if isinstance(p, (int, float)) else None


def build_observation(rt: EemsRunner) -> Observation:
    net = rt.net
    row = rt.last_row
    m = rt.measured

    def val(ch: str, default: float = math.nan) -> float:
        raw = row.get(ch)
        return default if raw is None else m(ch, raw)

    topo = net.topology()
    buses: dict[str, BusObs] = {}
    p_in = {b: 0.0 for b in net.buses}
    for u in net.units.values():
        for port, bus in u.port_buses.items():
            p_in[bus] += max(0.0, -val(f"unit.{u.name}.{port}.P_W", 0.0))
    for name, b in net.buses.items():
        base = BusBase(b.kind.value, b.base.v_base_v, b.base.s_base_va, b.f_base_hz)
        v_pu = val(f"bus.{name}.v_pu", b.v_pu)
        v_v = v_pu * b.base.v_base_v
        ac = b.kind is PortKind.AC
        f_hz = val(f"bus.{name}.f_pu", b.f_pu) * b.f_base_hz if ac and b.f_base_hz else None
        i_a = p_in[name] / ((_SQRT3 if ac else 1.0) * v_v) if v_v > 0.0 else 0.0
        isl = topo.island(topo.island_of_bus[name])
        buses[name] = BusObs(
            name,
            b.kind.value,
            v_pu,
            v_v,
            f_hz,
            p_in[name],
            i_a,
            bool(isl.balancing),
            val(f"bus.{name}.p_residual_pu", 0.0),
            val(f"bus.{name}.unserved_w", 0.0),
            base,
        )
    units: dict[str, UnitObs] = {}
    for u in net.units.values():
        ports: dict[str, PortObs] = {}
        for port, bus in u.port_buses.items():
            p = val(f"unit.{u.name}.{port}.P_W", 0.0)
            q = val(f"unit.{u.name}.{port}.Q_var", 0.0)
            v_v = buses[bus].v_v
            if net.buses[bus].kind is PortKind.AC:
                i_a = math.hypot(p, q) / (_SQRT3 * v_v) if v_v > 0.0 else 0.0
            else:
                i_a = abs(p) / v_v if v_v > 0.0 else 0.0
            ports[port] = PortObs(bus, p, q, i_a)
        extras = {
            key: (val(f"unit.{u.name}.{ch}") if f"unit.{u.name}.{ch}" in row else None)
            for key, ch in _UNIT_EXTRAS
        }
        fc_state = row.get(f"unit.{u.name}.fc_state")
        n_starts = row.get(f"unit.{u.name}.n_starts")
        flags = {
            ch.rsplit(".", 1)[1]: bool(row[ch]) for ch in rt.flag_channels[u.name] if ch in row
        }
        cap = {port: (c.p_min_w, c.p_max_w) for port, c in u.capability(rt.ctx).items()}
        margins: dict[str, float] = {}
        cfg = getattr(u, "cfg", None)
        if extras["soc"] is not None and cfg is not None:
            if isinstance(getattr(cfg, "soc_min", None), (int, float)):
                margins["soc_to_min"] = extras["soc"] - cfg.soc_min
            if isinstance(getattr(cfg, "soc_max", None), (int, float)):
                margins["soc_to_max"] = cfg.soc_max - extras["soc"]
        try:
            out = u.output_port()
        except ValueError:
            out = None
        if out is not None and out in cap:
            delivered = -ports[out].p_w
            margins["p_headroom_w"] = -cap[out][0] - delivered
        lock = rt.lock(u.name)
        units[u.name] = UnitObs(
            u.name,
            type(u).__name__,
            u.category.value,
            u.lifecycle.state.value,
            u.state_label(),
            u.mode.value,
            role_family(u.mode),
            lock,
            ports,
            val(f"unit.{u.name}.P_loss_W", 0.0),
            flags,
            extras["soc"],
            extras["soh"],
            extras["temp_c"],
            extras["k_eol"],
            fc_state,
            n_starts,
            cap,
            margins,
            rt.unit_ratings[u.name],
            out,
        )
    sq = rt.engine.sequencer
    if sq is not None:
        pms = PmsObs(sq.state, sq.seq, sq._step_name(), sq.alarm, rt.online_gensets())
    else:
        pms = PmsObs("NONE", None, "", "", rt.online_gensets())
    return Observation(
        t_s=rt.t,
        k=rt.k,
        age_s=rt.t - float(row.get("t_s", rt.t)) if row else 0.0,
        buses=buses,
        units=units,
        pms=pms,
        kpis=KpiObs(rt.kpi_cumulative(), rt.kpi_window(), rt.spec.observation.kpi_window_s),
        results=tuple(rt.delivered),
    )

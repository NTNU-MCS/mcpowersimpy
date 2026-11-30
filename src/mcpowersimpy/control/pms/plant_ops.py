"""One entry point for plant commands from the timeline and the PMS (WP4).

``PlantOps.apply(action, t_s, source)`` executes a plant action (``config.schema.PlantAction``
or a timeline event) and returns an event-log entry with ``accepted`` and, if rejected, a
``reason``. Rejections never stop a run; they are counted (``n_rejected``).

Checks before a command takes effect:

- lifecycle legality of the unit (``core.lifecycle``);
- start permissives (D4.2 Sec. 5.2.1): a START or RUN command to a unit with guards in
  ``pms.permissives`` is accepted only if all of them hold (``control.pms.guards``);
- tie close (PowerSysSim Sec. 2.3.3, bus-tie breaker): if both sides are energised, their
  voltage and frequency setpoints must agree within the tie's ``sync_dv_pu`` and ``sync_df_pu``
  (InSynch at L1); a dead side is energised by the close (dead-bus closing). The close is also
  rejected if the merged island would have no valid balancing set (for example two ``Vf``
  units without a droop law), so a tie action never breaks the topology;
- role lock (WP4 state machine): while a PMS sequence is active, a timeline ``mode`` event that
  changes the role family (balancing or following) of a unit in the sequence's ``roles`` is
  rejected (``role_lock``, set by the engine).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from mcpowersimpy.config.schema import (
    CurrentReferenceAction,
    DerateAction,
    GuardSpec,
    LifecycleAction,
    ModeAction,
    ReferenceAction,
    TapAction,
    TieAction,
)
from mcpowersimpy.control.pms.guards import PlantView, first_failing, guard_text
from mcpowersimpy.core.contract import BALANCING_MODES, Mode, PortKind
from mcpowersimpy.core.lifecycle import LifecycleCommand
from mcpowersimpy.core.network import Network

_PERMISSIVE_COMMANDS = (LifecycleCommand.START, LifecycleCommand.RUN)


def role_family(mode: Mode | str) -> str:
    """``balancing`` (Vdc, Vf, droop), ``following`` (P, I) or ``none`` (other modes)."""
    m = Mode(mode)
    if m in BALANCING_MODES:
        return "balancing"
    if m in (Mode.P, Mode.I):
        return "following"
    return "none"


class PlantOps:
    """Executes plant actions with permissives and the tie close check."""

    def __init__(
        self,
        net: Network,
        permissives: Mapping[str, list[GuardSpec]] | None = None,
        tie_sync: Mapping[str, tuple[float, float]] | None = None,
    ) -> None:
        self.net = net
        self.permissives = dict(permissives or {})
        self.tie_sync = dict(tie_sync or {})
        self.view = PlantView(net)
        self.n_rejected = 0
        # Role family a unit must keep (None: free); set by the engine from the state machine.
        self.role_lock: Callable[[str], str | None] | None = None

    def apply(self, ev: Any, t_s: float, source: str = "timeline") -> dict[str, Any]:
        entry: dict[str, Any] = {"t_s": t_s, "action": ev.action, "source": source}
        reason = ""
        if isinstance(ev, TieAction):
            entry.update(tie=ev.tie, closed=ev.closed)
            reason = self._tie(ev.tie, ev.closed)
        else:
            u = self.net.units[ev.unit]
            entry["unit"] = ev.unit
            if isinstance(ev, ModeAction):
                entry["mode"] = ev.mode
                if ev.port is not None:
                    entry["port"] = ev.port
                lock = self.role_lock(ev.unit) if self.role_lock is not None else None
                if source == "timeline" and lock is not None and role_family(ev.mode) != lock:
                    reason = f"role locked ({lock}) by the active PMS sequence"
                else:
                    u.set_mode(ev.mode, ev.port)
            elif isinstance(ev, ReferenceAction):
                u.set_reference(ev.p_w, ev.q_var)
                entry.update(p_w=ev.p_w, q_var=ev.q_var)
            elif isinstance(ev, CurrentReferenceAction):
                u.set_current_reference(ev.i_a)
                entry["i_a"] = ev.i_a
            elif isinstance(ev, LifecycleAction):
                entry["command"] = ev.command.value
                reason = self._lifecycle(ev.unit, ev.command, t_s, ev.code)
            elif isinstance(ev, TapAction):
                u.set_tap(ev.tap_index)  # type: ignore[attr-defined]
                entry["tap_index"] = ev.tap_index
            elif isinstance(ev, DerateAction):
                u.set_derate(ev.factor)
                entry["factor"] = ev.factor
            else:  # pragma: no cover - the schema admits no other action
                raise TypeError(f"unknown action {ev!r}")
        entry["accepted"] = not reason
        if reason:
            entry["reason"] = reason
            self.n_rejected += 1
        return entry

    def permissive_ok(self, unit: str) -> bool:
        """True if the start permissives of ``unit`` hold (no command, nothing counted)."""
        guards = self.permissives.get(unit)
        return not guards or first_failing(guards, self.view) is None

    def lifecycle(self, unit: str, cmd: LifecycleCommand | str, t_s: float, code: str = "") -> str:
        """Lifecycle command with permissives; returns the rejection reason ('' = accepted)."""
        reason = self._lifecycle(unit, LifecycleCommand(cmd), t_s, code)
        if reason:
            self.n_rejected += 1
        return reason

    # -- checks ---------------------------------------------------------------------------------

    def _lifecycle(self, unit: str, cmd: LifecycleCommand, t_s: float, code: str) -> str:
        u = self.net.units[unit]
        guards = self.permissives.get(unit)
        if guards and cmd in _PERMISSIVE_COMMANDS:
            failing = first_failing(guards, self.view)
            if failing is not None:
                return f"permissive not met: {guard_text(failing)}"
        state = u.lifecycle.state
        if not u.lifecycle.command(cmd, t_s, code):
            return f"{cmd.value} not allowed in {state.value}"
        return ""

    def _tie(self, name: str, closed: bool) -> str:
        net = self.net
        tie = net.ties[name]
        if not closed or tie.closed:
            net.set_tie(name, closed)
            return ""
        topo = self.view.topology()
        side = [topo.island(topo.island_of_bus[b]) for b in (tie.bus_a, tie.bus_b)]
        if all(isl.balancing for isl in side) and side[0].name != side[1].name:
            dv_max, df_max = self.tie_sync.get(name, (0.1, 0.004))
            a, b = net.buses[tie.bus_a], net.buses[tie.bus_b]
            dv = abs(a.v_pu - b.v_pu)
            df = abs(a.f_pu - b.f_pu) if a.kind is PortKind.AC else 0.0
            if dv > dv_max or df > df_max:
                return (
                    f"tie {name} not in synchronism (dv = {dv:.4g} pu, df = {df:.4g} pu; "
                    f"limits {dv_max:g}, {df_max:g})"
                )
        before = set(topo.problems)
        net.set_tie(name, True)
        new = [p for p in net.topology().problems if p not in before]
        if new:
            net.set_tie(name, False)
            return f"tie {name} close would leave an invalid island: {'; '.join(new)}"
        return ""

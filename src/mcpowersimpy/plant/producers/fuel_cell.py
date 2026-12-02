"""PEM fuel-cell system with balance of plant (v1 contract; D4.2 Sec. 4.4, L1).

Port ``dc`` (stack bus, or a bus balanced by another unit). Stack, BoP, fuel and degradation
models: ``plant.producers.fc_stack`` (equations there and in ``docs/modules/fuel_cell.md``).

    P_dc = -P_net,  P_int = P_gross = v_fc i,  P_loss = P_dc + P_int = P_bop >= 0

Modes (D4.2 names in brackets):

- ``P`` (PR): net-power reference at ``dc``; the current follows from P_net(i) = P*.
- ``I`` (CR): stack-current reference i_fc* (initial value ``i_set_a``, then the timeline event
  ``current_reference`` or the supervisor command ``set_current``), clipped to the current window;
  the port reference is -P_net(i_cmd).
- ``Vdc``: the stack follows its converter (option A, deviation No. 14): the FC balances its
  stack bus and publishes v_ref_pu = v_fc(i_prev) / V_base (one-step lag at L1, F4).
- ``off``.

Optional reference filter (``tau_ref_s``, default 0): first-order lag on the PR or CR reference
(Najjaran and Skjetne 2024), exact discretisation as the other lags (deviation No. 2). It is a
tunable reference filter, not a plant limit; the ramp rates stay the protective limits. It is
inactive in ``Vdc``.

Limits per step (dt), with i_prev and P_prev of the last step:

    current:  [max(0, i_prev - rho_I dt), min(i_cap, i_prev + rho_I dt)], floor i_min_a
    power:    [P_net(i_lo), min(P_net(i_hi), P_cap)] intersected with
              [P_prev - rho_P P_rated dt, P_prev + rho_P P_rated dt] (if ``ramp_p_pu_per_s``),
              floor p_min_pu P_rated (if ``p_min_pu``); an empty intersection holds the value
              nearest to the previous one, a floor above the window holds the window top

Minimum-load floors after a start (WP4): the floors ``p_min_pu`` and ``i_min_a`` apply once the
stack has reached its minimum load in RUN ("armed"); after a start through the lifecycle the
stack ramps up to the minimum within its ramp window instead of being forced to it in one step.
A unit configured to start in RUN starts armed (WP3 behaviour). Leaving RUN (or mode ``off``)
disarms the floors.

P_cap = p_rated_w. ``rating_check``: ``reject`` (default) refuses p_rated_w above the maximum
P_net of the model; ``cap`` warns and uses that maximum.

States (D4.2 sigma_fc on the generic lifecycle, deviation No. 12): OFF = OFF, STBY = READY,
START = PRECHARGE (timer ``precharge_s``), RUN = RUN, SHDN = STOPPING (timer ``stopping_s``),
TRIP = FAULT. Channel ``fc_state`` codes them 0 to 5 in this order. Only RUN delivers power;
outside RUN the stack current is 0.

Run KPIs (``summary_kpis``): H2 mass, start-ups, voltage loss, V_decay = dV / Q_through, Phi_J.
``docs/modules/fuel_cell.md``.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Mapping
from typing import ClassVar

from mcpowersimpy.core.contract import (
    BusState,
    Category,
    Mode,
    PortCapability,
    PortFlow,
    PortKind,
    PortSpec,
    StepContext,
    VoltageSetpoint,
    port_metrics,
)
from mcpowersimpy.core.lifecycle import LifecycleState
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import PlantUnit, clamp, first_order_lag, ramp_span
from mcpowersimpy.plant.producers.fc_stack import (
    RATING_RTOL,
    DegHoursAtLoad,
    DegVoltageDecay,
    FcStack,
    FcStackParams,
    decay_increments_uv,
)

S = LifecycleState
# D4.2 fuel-cell states on the generic lifecycle, in D4.2 order (code = index).
FC_STATE_LABELS: dict[LifecycleState, str] = {
    S.OFF: "OFF",
    S.READY: "STBY",
    S.PRECHARGE: "START",
    S.RUN: "RUN",
    S.STOPPING: "SHDN",
    S.FAULT: "TRIP",
}
FC_STATE_CODES: dict[LifecycleState, int] = {s: k for k, s in enumerate(FC_STATE_LABELS)}


class FuelCellParams(FcStackParams):
    """Parameters of ``FuelCell`` (all stack parameters; see ``FcStackParams``)."""


@register_unit(FuelCellParams)
class FuelCell(PlantUnit):
    category = Category.PRODUCER
    ports = (PortSpec("dc", PortKind.DC),)
    modes = frozenset({Mode.P, Mode.I, Mode.VDC, Mode.OFF})
    default_mode = Mode.P
    state_labels = FC_STATE_LABELS
    kpi_channels = ("sfc_g_per_kwh", "damage", "m_h2_kg", "n_starts", "dv_v", "phi_j", "k_eol")
    extra_channels = (
        "I_fc_A",
        "I_net_A",
        "I_bop_A",
        "V_fc_V",
        "P_gross_W",
        "P_bop_W",
        "damage",
        "k_eol",
        "sfc_g_per_kwh",
        "eta_net",
        "mdot_h2_kg_s",
        "m_h2_kg",
        "fc_state",
        "n_starts",
        "q_through_ah",
        "phi_j",
        "dv_v",
    )

    # Parameter model and the name of the power model in messages (``FuelCellSystem`` overrides).
    params_cls: ClassVar[type[FcStackParams]] = FuelCellParams
    model_label: ClassVar[str] = "polarization and BoP model"
    # The stack cannot take power in (checked by converters on the stack bus at build).
    absorbs_power: ClassVar[bool] = False

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        c = self.cfg = self.params_cls.model_validate(self.params)
        self.stack = FcStack(c, self.provenance)
        self.setup_port_map(c)
        self.p_cap = self._rating(c)
        self.p_max_w = c.p_max_w if c.p_max_w is not None else c.p_rated_w
        self.p_min_w = c.p_min_pu * c.p_rated_w if c.p_min_pu is not None else 0.0
        # Per-unit base of the fuel and degradation reference power (p_rated_w for FuelCell).
        self.p_ref_base_w = self.fuel_power_base_w()
        self.stack.set_fuel_pu_base(self.p_ref_base_w)
        self.set_current_reference(c.i_set_a)
        # Minimum-load floors apply once reached in RUN; armed if configured to start in RUN.
        self.min_armed = self.lifecycle.state is S.RUN
        self.i_fc = min(c.i_init_a, self.stack.i_cap)
        self.p_prev_w = self.p_port_of_i(self.i_fc)
        self._p_fuel_prev_w = self.fuel_power_w(self.i_fc, self.p_prev_w)
        self._pref_state = -self.p_prev_w  # filtered PR reference (port power)
        self._iref_state = self.i_fc  # filtered CR reference (A)
        self.m_h2_kg = 0.0
        self.n_starts = 0
        self.q_through_ah = 0.0
        self.t_total_s = 0.0
        self.t_high_j_s = 0.0
        self._n_events = 0
        self._v_base_v: float | None = None
        deg = self.stack.deg
        self._v_cell_ref = math.nan
        if isinstance(deg, DegVoltageDecay):
            if deg.v_cell_ref_v is not None:
                self._v_cell_ref = deg.v_cell_ref_v
            else:  # BoL cell voltage at the rated operating point (D4.2: 10 % loss there)
                i_rated = self.i_of_p_port(self.p_cap, 0.0, self.stack.i_cap)
                self._v_cell_ref = self.stack.v_bol(i_rated) / deg.n_cells

    # -- port power map (identity on the stack net power; FuelCellSystem maps through its
    # converter or combined map) ---------------------------------------------------------------

    def setup_port_map(self, c: FcStackParams) -> None:
        """Build the map from stack current to port power (none for ``FuelCell``)."""

    def p_port_of_i(self, i: float) -> float:
        """Power delivered at the port at stack current i (W): P_net(i) for ``FuelCell``."""
        return self.stack.p_net(i)

    def i_of_p_port(self, p_w: float, lo: float, hi: float) -> float:
        """Stack current on [lo, hi] that delivers ``p_w`` at the port."""
        return self.stack.current_of_net_power(p_w, lo, hi)

    def fuel_power_w(self, i: float, p_port: float) -> float:
        """Reference power of the fuel table and the degradation load regimes (W): the port
        power, which is the stack net power for ``FuelCell``."""
        return p_port

    def fuel_power_base_w(self) -> float:
        """Rated value of ``fuel_power_w`` (per-unit base of the fuel table and the degradation
        regimes): ``p_rated_w`` for ``FuelCell``."""
        return self.cfg.p_rated_w

    def port_channels_extra(self, i: float, p_port: float, p_gross: float) -> dict[str, float]:
        """Type-specific channels of ``commit`` at the step's operating point (stack current,
        port power, gross power v_fc i before the voltage-decay update); none for ``FuelCell``."""
        return {}

    def min_net_power_w(self) -> float:
        """Minimum delivered power in RUN from ``p_min_pu`` or ``i_min_a`` (BoL), else 0."""
        if self.p_min_w > 0.0:
            return self.p_min_w
        if self.cfg.i_min_a is not None:
            return self.p_port_of_i(self.cfg.i_min_a)
        return 0.0

    def _rating(self, c: FcStackParams) -> float:
        """P_cap: p_rated_w, checked against the maximum port power of the model (change 2)."""
        p_max = self.p_port_of_i(self.stack.i_cap)
        if c.p_rated_w <= p_max * (1.0 + RATING_RTOL):
            return min(c.p_rated_w, p_max)
        msg = (
            f"unit '{self.name}': p_rated_w = {c.p_rated_w:.6g} W exceeds the maximum net power "
            f"{p_max:.6g} W of the {self.model_label} (at i = {self.stack.i_cap:.6g} A)"
        )
        if c.rating_check == "reject":
            raise ValueError(msg + "; set rating_check: cap to use that maximum")
        warnings.warn(msg + "; capped", stacklevel=2)
        return p_max

    def attach(self, buses: Mapping[str, BusState]) -> None:
        self._v_base_v = buses[self.port_buses["dc"]].base.v_base_v

    # -- stack model (delegates) -----------------------------------------------------------------

    def v_fc(self, i: float) -> float:
        return self.stack.v_fc(i)

    def p_bop(self, i: float) -> float:
        return self.stack.p_bop(i)

    def p_net(self, i: float) -> float:
        return self.stack.p_net(i)

    @property
    def damage(self) -> float:
        return self.stack.damage

    def k_eol(self) -> float:
        deg = self.stack.deg
        if isinstance(deg, DegHoursAtLoad):
            return 1.0 - self.stack.damage
        if isinstance(deg, DegVoltageDecay):
            dv_eol = deg.dv_eol_frac * self._v_cell_ref
            return clamp(1.0 - self.stack.dv_cell_v / dv_eol, 0.0, 1.0)
        return 1.0

    # -- limits ----------------------------------------------------------------------------------

    def ramp_current_window(self, dt_s: float) -> tuple[float, float]:
        """Current window from the ramp rate and i_cap (no minimum-load floor)."""
        d = ramp_span(self.cfg.di_max_a_per_s, dt_s)
        hi = min(self.stack.i_cap, self.i_fc + d)
        return min(max(0.0, self.i_fc - d), hi), hi

    def current_window(self, dt_s: float) -> tuple[float, float]:
        """Ramp window with the minimum-load current floor ``i_min_a``."""
        lo, hi = self.ramp_current_window(dt_s)
        if self.cfg.i_min_a is not None and self.min_armed:
            lo = min(max(lo, self.cfg.i_min_a), hi)
        return lo, hi

    def net_window(self, ctx: StepContext) -> tuple[float, float]:
        """Admissible P_net of this step (W)."""
        c = self.cfg
        lo_i, hi_i = self.current_window(ctx.ramp_dt_s)
        hi = min(self.p_port_of_i(hi_i), self.p_cap)
        lo = min(self.p_port_of_i(lo_i), hi)
        if c.ramp_p_pu_per_s is not None:
            d = ramp_span(c.ramp_p_pu_per_s * c.p_rated_w, ctx.ramp_dt_s)
            a, b = max(lo, self.p_prev_w - d), min(hi, self.p_prev_w + d)
            lo, hi = (a, b) if a <= b else (clamp(self.p_prev_w, lo, hi),) * 2
        if self.p_min_w > 0.0 and self.min_armed:
            lo = min(max(lo, self.p_min_w), hi)
        return lo, hi

    def current_of_net_power(self, p_net: float, dt_s: float) -> float:
        """Stack current that delivers ``p_net`` at the port within the ramp window."""
        lo, hi = self.ramp_current_window(dt_s)
        return self.i_of_p_port(p_net, lo, hi)

    # -- contract --------------------------------------------------------------------------------

    def capability(self, ctx: StepContext) -> dict[str, PortCapability]:
        lo, hi = self.net_window(ctx)
        return {"dc": PortCapability(-hi, -lo)}

    def transfer(self, ctx: StepContext, port: str, flow: PortFlow) -> dict[str, PortFlow]:
        return {"dc": flow}

    def _p_ref_filtered(self, ctx: StepContext) -> float:
        return first_order_lag(
            self._pref_state, self.reference_setpoint.p_w, self.cfg.tau_ref_s, ctx.ramp_dt_s
        )

    def _i_ref_filtered(self, ctx: StepContext) -> float:
        i_ref = clamp(self.current_setpoint, 0.0, self.stack.i_cap)
        return first_order_lag(self._iref_state, i_ref, self.cfg.tau_ref_s, ctx.ramp_dt_s)

    def reference(self, ctx: StepContext) -> PortFlow:
        if self.mode is Mode.I:
            lo, hi = self.current_window(ctx.ramp_dt_s)
            i_cmd = clamp(self._i_ref_filtered(ctx), lo, hi)
            return PortFlow(-self.p_port_of_i(i_cmd))
        if self.mode is Mode.P:
            return PortFlow(self._p_ref_filtered(ctx))
        return super().reference(ctx)

    def voltage_setpoint(self) -> VoltageSetpoint:
        """In ``Vdc``: the stack voltage at the last current, v_fc(i_prev) / V_base (F4)."""
        if self._v_base_v is None:
            return super().voltage_setpoint()
        return VoltageSetpoint(max(self.stack.v_fc(self.i_fc), 1.0e-9) / self._v_base_v)

    def internal_power_w(
        self, flows: Mapping[str, PortFlow], ctx: StepContext | None = None
    ) -> float:
        if not self.is_running:
            return 0.0
        dt = ctx.ramp_dt_s if ctx is not None else 0.0
        i = self.current_of_net_power(-flows["dc"].p_w, dt)
        return self.stack.v_fc(i) * i

    def commit(
        self, ctx: StepContext, flows: Mapping[str, PortFlow], dt_s: float
    ) -> dict[str, float]:
        c, st = self.cfg, self.stack
        ports_before = port_metrics(self, flows, ctx)
        running = self.is_running
        p_net = max(0.0, -flows["dc"].p_w) if running else 0.0
        i = self.current_of_net_power(p_net, ctx.ramp_dt_s) if running else 0.0
        v = st.v_fc(i) if running else 0.0
        p_bop = st.p_bop(i) if running else 0.0
        i_bop = p_bop / v if v > 0.0 else 0.0
        p_ref = self.fuel_power_w(i, p_net) if running else 0.0  # fuel and degradation basis
        # Lifecycle transitions since the last commit: start-ups and stops from RUN.
        new = self.lifecycle.events[self._n_events :]
        self._n_events = len(self.lifecycle.events)
        self.n_starts += sum(1 for e in new if e.to_state is S.PRECHARGE)
        stops = sum(1 for e in new if e.from_state is S.RUN and e.to_state is not S.RUN)
        # Degradation.
        deg = st.deg
        if isinstance(deg, DegHoursAtLoad) and running:
            load = clamp(p_ref / (self.p_max_w * self.p_ref_base_w / c.p_rated_w), 0.0, 1.0)
            st.damage = clamp(st.damage + dt_s / 3600.0 / st.t_life_h(load), 0.0, 1.0)
        elif isinstance(deg, DegVoltageDecay):
            p_pu = p_ref / self.p_ref_base_w
            dp_pu = (p_ref - self._p_fuel_prev_w) / self.p_ref_base_w
            inc = decay_increments_uv(deg, p_pu, dp_pu, dt_s, running, stops)
            st.dv_cell_v += sum(inc.values()) * 1.0e-6
            st.damage = 1.0 - self.k_eol()
            st.maybe_update_peak(self._v_cell_ref * deg.n_cells)
        k_eol = self.k_eol()
        # Fuel and hydrogen.
        mdot, sfc, eta = st.fuel_state(p_ref, i, k_eol)
        self.m_h2_kg += mdot * dt_s
        # Lifetime KPI inputs (D4.2 Ch. 8): charge throughput and high current-density time.
        self.q_through_ah += abs(i) * dt_s / 3600.0
        self.t_total_s += dt_s
        if c.a_act_cm2 is not None and c.j_thr_a_cm2 is not None:
            if abs(i) / c.a_act_cm2 >= c.j_thr_a_cm2:
                self.t_high_j_s += dt_s
        phi_j = self.t_high_j_s / self.t_total_s if self.t_total_s > 0.0 else 0.0
        # Reference-filter states: the filtered reference in its mode, else the operating point.
        self._pref_state = self._p_ref_filtered(ctx) if self.mode is Mode.P else -p_net
        self._iref_state = self._i_ref_filtered(ctx) if self.mode is Mode.I else i
        self.i_fc = i
        self.p_prev_w = p_net
        self._p_fuel_prev_w = p_ref
        if not running or self.mode is Mode.OFF:
            self.min_armed = False
        elif p_net >= self.min_net_power_w() * (1.0 - 1.0e-9):
            self.min_armed = True
        extra = {
            "I_fc_A": i,
            "I_net_A": i - i_bop,
            "I_bop_A": i_bop,
            "V_fc_V": v,
            "P_gross_W": v * i,
            "P_bop_W": p_bop,
            "damage": st.damage,
            "k_eol": k_eol,
            "sfc_g_per_kwh": sfc,
            "eta_net": eta,
            "mdot_h2_kg_s": mdot,
            "m_h2_kg": self.m_h2_kg,
            "fc_state": float(FC_STATE_CODES[self.lifecycle.state]),
            "n_starts": float(self.n_starts),
            "q_through_ah": self.q_through_ah,
            "phi_j": phi_j,
            "dv_v": st.dv_stack_v,
        }
        extra.update(self.port_channels_extra(i, p_net, v * i))
        return self.finish_metrics(ctx, flows, extra, ports_before)

    def ratings(self, buses):  # type: ignore[override]
        """Rating, power window and ramp on ``p_rated_w`` (``FuelCellSystem``: at the LVDC
        output)."""
        c = self.cfg
        out: dict[str, float | str] = {
            "rating_port": self.output_port(),
            "p_rated_w": c.p_rated_w,
            "p_max_w": float(self.p_cap),
            "lhv_kwh_per_kg": c.lhv_kwh_per_kg,
        }
        if c.p_min_pu is not None:
            out["p_min_w"] = c.p_min_pu * c.p_rated_w
        if c.ramp_p_pu_per_s is not None:
            out["ramp_w_per_s"] = c.ramp_p_pu_per_s * c.p_rated_w
        return out

    def summary_kpis(self) -> dict[str, float]:
        dv = self.stack.dv_stack_v
        q = self.q_through_ah
        return {
            "h2_kg": self.m_h2_kg,
            "n_starts": float(self.n_starts),
            "dv_v": dv,
            "q_through_ah": q,
            "v_decay_v_per_ah": dv / q if q > 0.0 else 0.0,
            "phi_j": self.t_high_j_s / self.t_total_s if self.t_total_s > 0.0 else 0.0,
            "k_eol": self.k_eol(),
            "damage": self.stack.damage,
        }

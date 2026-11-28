"""Fuel-cell system with its isolated converter as one unit (option B; v1 contract; D4.2
Sec. 4.3.2 and 4.4, L1).

Port ``dc`` (LVDC). The stack, BoP, fuel and degradation models are those of ``FuelCell``
(``plant.producers.fc_stack``); the power at the port p_out follows from the stack current i
through the system efficiency (``system_efficiency``):

    converter:     p_in(p_out) = p_out + P_loss(p_out)   (loss model, e.g. D4.2 quadratic d0..d2)
                   p_in(p_out) = p_out / eta(p_out)      (efficiency curve on the output power)
                   P_net(i) = p_in(p_out)                (stack net power after BoP)
    combined_map:  p_out = eta_fc+dcfc(x, k) v_fc i      (D4.2 option B; BoP inside the map, so
                   the BoP must be ``lumped``), x = p_out / p_rated_w (``p_out_pu``) or i
                   (``i_fc_a``); eta = k eta_BoL(x) + (1 - k) eta_EoL(x), EoL absent:
                   (1 - f) eta_BoL (as the fuel fallback)

    P_dc = -p_out,  P_int = P_gross = v_fc i,  P_loss = P_gross - p_out >= 0 (BoP and converter)

p_out must be non-decreasing in i on [0, i_cap] (checked at init). Efficiency curves in per unit
use p_rated_w as the base (``FcLvdcConv`` uses the S_base of its output bus); curves on the
current axis and voltage-dependent tables are not supported here (use option A).

Modes: ``P`` (PR at LVDC: p_out reference), ``I`` (CR: stack-current reference), ``off``.
Ratings and limits (p_rated_w, p_min_pu, ramp_p_pu_per_s) refer to p_out, the system
designation of D4.2 at the LVDC port. The fuel ``sfc`` table and the degradation load regimes
refer to the power P_ref (``fuel.power_ref``):

    stack   (default with ``converter``):     P_ref = P_net(i), the converter input; with the same
            converter model, H2 and voltage decay equal those of option A
    output  (default with ``combined_map``):  P_ref = p_out (the map includes the converter)

    m_dot_H2 = P_ref SFC(P_ref) / 3.6e9,  p = P_ref / p_rated_w (degradation regimes)

``faraday`` uses the stack current (P_ref only for the degradation regimes). States, reference
filter, H2 and degradation otherwise as ``FuelCell``.
``docs/modules/fuel_cell_system.md``.
"""

from __future__ import annotations

from typing import Annotated, Any, ClassVar, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.config.schema import DataFile
from mcpowersimpy.core.contract import Mode
from mcpowersimpy.core.registry import register_unit
from mcpowersimpy.plant.common import solve_increasing
from mcpowersimpy.plant.efficiency_config import (
    EfficiencySpec,
    build_efficiency,
    curve_quantity,
    voltage_ports,
)
from mcpowersimpy.plant.producers.fc_stack import (
    MONOTONE_RTOL,
    BopLumped,
    FcStackParams,
    column,
    read_rows,
)
from mcpowersimpy.plant.producers.fuel_cell import FuelCell

ETA_FLOOR = 1.0e-6


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class SystemConverter(_M):
    type: Literal["converter"]
    efficiency: EfficiencySpec


class SystemCombinedMap(_M):
    type: Literal["combined_map"]
    file: DataFile
    axis: Literal["p_out_pu", "i_fc_a"] = "p_out_pu"
    x_col: str = "x"
    bol_col: str = "eta_bol"
    eol_col: str | None = None


SystemEfficiency = Annotated[SystemConverter | SystemCombinedMap, Field(discriminator="type")]


def power_reference(c: Any) -> str:
    """Reference power of the fuel table and the degradation load regimes: ``fuel.power_ref``
    of an ``sfc`` fuel if given, else ``stack`` for a converter and ``output`` for a combined
    map (the map includes the converter)."""
    fuel = getattr(c, "fuel", None)
    ref = getattr(fuel, "power_ref", None)
    if ref is not None:
        return str(ref)
    return "output" if isinstance(c.system_efficiency, SystemCombinedMap) else "stack"


class FuelCellSystemParams(FcStackParams):
    """Stack parameters (``FcStackParams``) plus the system efficiency."""

    system_efficiency: SystemEfficiency

    @model_validator(mode="after")
    def _system(self) -> FuelCellSystemParams:
        se = self.system_efficiency
        if isinstance(se, SystemCombinedMap):
            if self.electrical_performance is not None or not (
                self.bop is None or isinstance(self.bop, BopLumped)
            ):
                raise ValueError(
                    "combined_map includes the BoP: use 'polarization' with bop lumped"
                )
        elif curve_quantity(se.efficiency) == "current" or voltage_ports(se.efficiency):
            raise ValueError(
                "system converter efficiency must be on the output power (no current axis, no "
                "voltage table); use FuelCell + FcLvdcConv for those"
            )
        return self


@register_unit(FuelCellSystemParams)
class FuelCellSystem(FuelCell):
    modes = frozenset({Mode.P, Mode.I, Mode.OFF})
    default_mode = Mode.P
    params_cls: ClassVar[type[FcStackParams]] = FuelCellSystemParams
    model_label: ClassVar[str] = "stack and system efficiency model"
    extra_channels = FuelCell.extra_channels + ("P_stack_W", "eta_sys")

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._k_map = self.k_eol()  # combined map: degradation scaler of the present step
        if self._power_ref == "stack":  # initial state: stack power at the initial current
            self._p_fuel_prev_w = self.stack.p_net(self.i_fc)

    # -- port power map --------------------------------------------------------------------------

    def setup_port_map(self, c: Any) -> None:
        se = c.system_efficiency
        self._k_map = 1.0  # BoL during construction (rating check)
        self._combined = isinstance(se, SystemCombinedMap)
        self._power_ref = power_reference(c)
        if self._combined:
            rows = read_rows(se.file, self.provenance, "fuelcell_system_map")
            self._map_x = column(rows, se.x_col, se.file)
            self._map_bol = column(rows, se.bol_col, se.file)
            if se.eol_col is not None:
                self._map_eol = column(rows, se.eol_col, se.file, fill=True)
            else:
                self._map_eol = [(1.0 - self.stack.eol_frac) * x for x in self._map_bol]
            self._axis = se.axis
        else:
            self._eff = build_efficiency(se.efficiency, self.provenance, 1.0)
        grid = np.linspace(0.0, self.stack.i_cap, 401)
        p = np.array([self.p_port_of_i(float(x)) for x in grid])
        tol = MONOTONE_RTOL * max(1.0, float(p.max()))
        if np.any(np.diff(p) < -tol):
            raise ValueError(
                f"unit '{self.name}': the port power p_out(i) of the stack and system efficiency "
                "is not non-decreasing in the stack current"
            )

    def eta_map(self, x: float) -> float:
        k = self._k_map
        bol = float(np.interp(x, self._map_x, self._map_bol))
        eol = float(np.interp(x, self._map_x, self._map_eol))
        return max(ETA_FLOOR, k * bol + (1.0 - k) * eol)

    def p_in_of_out(self, p_out: float) -> float:
        """Converter input (stack net power) for the output p_out (converter mode)."""
        p_out = max(0.0, p_out)
        op = {"output_power_w": p_out, "output_current_a": 0.0, "forward": True}
        load_pu = p_out / self.cfg.p_rated_w
        if self._eff.is_loss_model:
            return p_out + float(self._eff.loss_w(-p_out, load_pu, **op))
        if p_out <= 0.0:
            return 0.0
        return p_out / max(ETA_FLOOR, float(self._eff.eta(load_pu, **op)))

    def gross_of_out(self, p_out: float) -> float:
        """Gross stack power for the output p_out (combined map, power axis)."""
        if p_out <= 0.0:
            return 0.0
        return p_out / self.eta_map(p_out / self.cfg.p_rated_w)

    def _invert(self, f, target: float) -> float:
        """p_out >= 0 with f(p_out) = target for an increasing f with f(p_out) >= p_out."""
        if target <= f(0.0):
            return 0.0
        return solve_increasing(f, target, 0.0, target, tol=1.0e-9 * max(1.0, target))

    def p_port_of_i(self, i: float) -> float:
        p_stack = self.stack.p_net(i)  # gross for a combined map (lumped BoP)
        if not self._combined:
            return self._invert(self.p_in_of_out, p_stack)
        if self._axis == "i_fc_a":
            return self.eta_map(i) * p_stack
        return self._invert(self.gross_of_out, p_stack)

    def i_of_p_port(self, p_w: float, lo: float, hi: float) -> float:
        if not self._combined:
            return self.stack.current_of_net_power(self.p_in_of_out(p_w), lo, hi)
        if self._axis == "p_out_pu":
            return self.stack.current_of_net_power(self.gross_of_out(p_w), lo, hi)
        if hi < lo or p_w <= self.p_port_of_i(lo):
            return lo
        if p_w >= self.p_port_of_i(hi):
            return hi
        return solve_increasing(self.p_port_of_i, p_w, lo, hi, tol=1.0e-9 * max(1.0, p_w))

    def fuel_power_w(self, i: float, p_port: float) -> float:
        """Stack net power (``power_ref: stack``; the gross power for a combined map with lumped
        BoP) or the LVDC output (``output``). The stack power comes from the map of p_out (as
        the converter input in option A), not from the root-solved current."""
        if self._power_ref == "output":
            return p_port
        if not self._combined:
            return self.p_in_of_out(p_port)
        if self._axis == "p_out_pu":
            return self.gross_of_out(p_port)
        return self.stack.p_net(i)

    def fuel_power_base_w(self) -> float:
        """Rated reference power: p_rated_w (``output``) or the stack power at the rated output
        (``stack``, BoL), so that per-unit stack quantities match option A with that stack
        rating."""
        p_rated = self.cfg.p_rated_w
        if self._power_ref == "output":
            return p_rated
        if not self._combined:
            return self.p_in_of_out(p_rated)
        if self._axis == "p_out_pu":
            return self.gross_of_out(p_rated)
        return self.stack.p_net(self.i_of_p_port(p_rated, 0.0, self.stack.i_cap))

    def port_channels_extra(self, i: float, p_port: float, p_gross: float) -> dict[str, float]:
        """P_stack_W: the converter input p_in(p_out) (the gross power for a combined map, lumped
        BoP); eta_sys = p_out / P_gross, both at the step's operating point."""
        if not self.is_running:
            return {"P_stack_W": 0.0, "eta_sys": 0.0}
        p_stack = p_gross if self._combined else self.p_in_of_out(p_port)
        return {
            "P_stack_W": p_stack,
            "eta_sys": p_port / p_gross if p_gross > 0.0 else 0.0,
        }

    def commit(self, ctx, flows, dt_s):  # type: ignore[no-untyped-def]
        out = super().commit(ctx, flows, dt_s)
        self._k_map = self.k_eol()  # the map of the next step uses the updated k_eol
        return out

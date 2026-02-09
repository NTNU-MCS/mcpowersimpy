from __future__ import annotations
from typing import Dict, List

from mcpowersimpy.core.units import Unit
from mcpowersimpy.core.context import SimulationContext


def dispatch_load_driven_network(
    ctx: SimulationContext,
    units: List[Unit],
    base_demand_w_by_bus: Dict[str, float],
    max_iter: int = 5,
) -> Dict[str, float]:
    """
    Load-driven network dispatch (simple, rule-based):
      - Start with demand on each bus in W (from consumers).
      - Satisfy demand by:
        (a) local generators on that bus
        (b) converters feeding that bus (create upstream demand including losses)
      - Iterate a few times to propagate demand upstream.

    Returns:
      setpoints_pu for:
        - generators: per-unit on their bus base
        - converters: output per-unit on their out_bus base
    """
    # classify
    gens = [u for u in units if u.category == "power_generators"]
    convs = [u for u in units if u.category == "power_converters"]

    # remaining demand in W
    remaining = {b: float(p) for b, p in base_demand_w_by_bus.items()}

    setpoints: Dict[str, float] = {}

    for _ in range(max_iter):
        changed = False

        # (1) local generation: satisfy remaining[bus] directly
        gens_by_bus: Dict[str, List[Unit]] = {}
        for g in gens:
            gens_by_bus.setdefault(g.bus, []).append(g)

        for bus, dem_w in list(remaining.items()):
            if dem_w <= 0:
                continue
            glist = gens_by_bus.get(bus, [])
            if not glist:
                continue

            base = ctx.buses[bus].base
            # generator caps in W
            caps_w = []
            for g in glist:
                pmax_pu = float(g.params.get("p_max_pu", 1.0))
                caps_w.append(max(0.0, pmax_pu) * base.s_base_va)

            cap_sum = sum(caps_w)
            if cap_sum <= 0:
                continue

            supply_w = min(dem_w, cap_sum)

            # proportional split
            for g, cap_w in zip(glist, caps_w):
                share_w = supply_w * (cap_w / cap_sum)
                sp_pu = share_w / base.s_base_va
                setpoints[g.name] = min(sp_pu, float(g.params.get("p_max_pu", 1.0)))

            remaining[bus] = dem_w - supply_w
            changed = True

        # (2) converters feeding a bus: satisfy remaining on out_bus, add upstream demand on in_bus
        convs_by_outbus: Dict[str, List[Unit]] = {}
        for c in convs:
            outb = str(c.params.get("out_bus", ""))
            convs_by_outbus.setdefault(outb, []).append(c)

        for out_bus, dem_w in list(remaining.items()):
            if dem_w <= 0:
                continue
            clist = convs_by_outbus.get(out_bus, [])
            if not clist:
                continue

            base_out = ctx.buses[out_bus].base

            for c in clist:
                in_bus = str(c.params["in_bus"])
                base_in = ctx.buses[in_bus].base

                pmax_pu = float(c.params.get("p_max_pu", 1.0))
                pmax_out_w = max(0.0, pmax_pu) * base_out.s_base_va

                if dem_w <= 0:
                    break

                p_out_w = min(dem_w, pmax_out_w)
                p_out_pu = p_out_w / base_out.s_base_va
                setpoints[c.name] = p_out_pu

                # use converter's efficiency model if available (PWL/CSV etc.)
                if hasattr(c, "eta_at"):
                    eta = float(c.eta_at(p_out_pu))
                else:
                    # fallback
                    eta = float(c.params.get("eta", 0.98))
                    eta = max(1e-6, min(eta, 1.0))

                # reduce downstream remaining
                dem_w -= p_out_w
                remaining[out_bus] = dem_w

                # add upstream demand including losses
                p_in_w = p_out_w / eta
                remaining[in_bus] = remaining.get(in_bus, 0.0) + p_in_w

                changed = True

        if not changed:
            break

    return setpoints

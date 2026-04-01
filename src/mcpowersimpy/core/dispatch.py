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
        - producers: per-unit on their bus base
        - converters: output per-unit on their out_bus base
    """
    # classify
    gens = [u for u in units if u.category == "power_producers"]
    convs = [u for u in units if u.category == "power_converters"]

    # remaining demand in W
    remaining = {b: float(p) for b, p in base_demand_w_by_bus.items()}
    setpoints: Dict[str, float] = {}

    # ---- Stage A: propagate demand upstream (converters) + local storage supply ----
    for _ in range(max_iter):
        changed = False

        # (A1) converters feeding a bus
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
                pmax_pu = float(c.params.get("p_max_pu", 1.0))
                pmax_out_w = max(0.0, pmax_pu) * base_out.s_base_va
                if dem_w <= 0:
                    break

                p_out_w = min(dem_w, pmax_out_w)
                p_out_pu = p_out_w / base_out.s_base_va
                setpoints[c.name] = p_out_pu

                # efficiency (use model)
                if hasattr(c, "eta_at"):
                    eta = float(c.eta_at(p_out_pu))
                else:
                    eta = float(c.params.get("eta", 0.98))
                    eta = max(1e-6, min(eta, 1.0))

                # reduce downstream demand
                dem_w -= p_out_w
                remaining[out_bus] = dem_w

                # add upstream demand
                p_in_w = p_out_w / eta
                remaining[in_bus] = remaining.get(in_bus, 0.0) + p_in_w

                changed = True

        # (A2) power_cs_producers (BESS) supply remaining locally (discharge-only for now)
        cs_by_bus: Dict[str, List[Unit]] = {}
        for u in units:
            if u.category == "power_cs_producers":
                cs_by_bus.setdefault(u.bus, []).append(u)

        for bus, dem_w in list(remaining.items()):
            if dem_w <= 0:
                continue
            clist = cs_by_bus.get(bus, [])
            if not clist:
                continue

            base = ctx.buses[bus].base
            for u in clist:
                if hasattr(u, "available_p_range_pu"):
                    p_min_pu, p_max_pu = u.available_p_range_pu(ctx)
                else:
                    p_min_pu, p_max_pu = (-0.0, float(u.params.get("p_max_pu", 0.0)))

                cap_w = max(0.0, p_max_pu) * base.s_base_va

                # already assigned to this cs-producer on this bus (W)
                existing_w = float(setpoints.get(u.name, 0.0)) * base.s_base_va

                # remaining headroom
                headroom_w = cap_w - existing_w
                if headroom_w <= 0.0:
                    continue

                # add only what is still needed (and what we can still provide)
                add_w = min(dem_w, headroom_w)
                if add_w <= 0.0:
                    continue

                new_w = existing_w + add_w
                setpoints[u.name] = new_w / base.s_base_va

                dem_w -= add_w
                remaining[bus] = dem_w
                changed = True
                

        if not changed:
            break

    # ---- Stage B: allocate producers based on remaining demand ----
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
        caps_w = []
        for g in glist:
            pmax_pu = float(g.params.get("p_max_pu", 1.0))
            caps_w.append(max(0.0, pmax_pu) * base.s_base_va)

        cap_sum = sum(caps_w)
        if cap_sum <= 0:
            continue

        supply_w = min(dem_w, cap_sum)

        for g, cap_w in zip(glist, caps_w):
            share_w = supply_w * (cap_w / cap_sum)
            sp_pu = share_w / base.s_base_va
            setpoints[g.name] = min(sp_pu, float(g.params.get("p_max_pu", 1.0)))

        # remaining[bus] left as deficit if dem_w > cap_sum

    return setpoints
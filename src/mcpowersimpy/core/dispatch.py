from __future__ import annotations

from typing import Dict, List

from mcpowersimpy.core.context import SimulationContext
from mcpowersimpy.core.units import Unit


def _converter_output_cap_w(c: Unit, ctx: SimulationContext, base_out) -> float:
    """
    Return the converter output ceiling in W, including any dynamic unit hook.
    """
    pmax_out_w = max(0.0, float(c.params.get("p_max_pu", 1.0))) * base_out.s_base_va

    if hasattr(c, "available_output_power_pu"):
        p_dyn_pu = float(c.available_output_power_pu(ctx))
        pmax_out_w = min(pmax_out_w, max(0.0, base_out.p_from_pu(p_dyn_pu)))

    return pmax_out_w

def _producer_output_cap_w(g: Unit, ctx: SimulationContext, base) -> float:
    """
    Return producer output ceiling in W, including any dynamic unit hook.
    """
    pmax_w = max(0.0, float(g.params.get("p_max_pu", 1.0))) * base.s_base_va

    if hasattr(g, "available_output_power_pu"):
        p_dyn_pu = float(g.available_output_power_pu(ctx))
        pmax_w = min(pmax_w, max(0.0, base.p_from_pu(p_dyn_pu)))
    elif hasattr(g, "available_p_range_pu"):
        _, pmax_pu = g.available_p_range_pu(ctx)
        pmax_w = min(pmax_w, max(0.0, float(pmax_pu)) * base.s_base_va)

    return pmax_w

def _cs_discharge_headroom_w(
    u: Unit,
    ctx: SimulationContext,
    setpoints: Dict[str, float],
) -> float:
    """
    Remaining discharge headroom of a controllable storage producer on its bus, in W.
    """
    base = ctx.buses[u.bus].base

    if hasattr(u, "available_discharge_bus_w"):
        cap_w = float(u.available_discharge_bus_w(ctx))
    elif hasattr(u, "available_p_range_pu"):
        _, pmax_pu = u.available_p_range_pu(ctx)
        cap_w = max(0.0, pmax_pu) * base.s_base_va
    else:
        cap_w = max(0.0, float(u.params.get("p_max_pu", 0.0))) * base.s_base_va

    existing_w = float(setpoints.get(u.name, 0.0)) * base.s_base_va

    # Only positive existing dispatch uses discharge headroom.
    return max(0.0, cap_w - max(existing_w, 0.0))


def _bus_cs_discharge_headroom_w(
    bus: str,
    cs_by_bus: Dict[str, List[Unit]],
    ctx: SimulationContext,
    setpoints: Dict[str, float],
) -> float:
    """
    Total remaining discharge headroom from power_cs_producers on a bus, in W.
    """
    return sum(
        _cs_discharge_headroom_w(u, ctx, setpoints)
        for u in cs_by_bus.get(bus, [])
    )

def dispatch_load_driven_network(
    ctx: SimulationContext,
    units: List[Unit],
    base_demand_w_by_bus: Dict[str, float],
    max_iter: int = 1,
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

    # Track converters with manual setpoints to exclude from dispatch logic (to test reverse flow).
    manual_converters = set()

    for c in convs:
        if not bool(c.params.get("manual_setpoint", False)):
            continue

        in_bus = str(c.params["in_bus"])
        out_bus = str(c.params["out_bus"])
        base_out = ctx.buses[out_bus].base

        p_sp_pu = float(c.params.get("p_ref_pu", 0.0))
        setpoints[c.name] = p_sp_pu
        manual_converters.add(c.name)

        p_abs_pu = abs(p_sp_pu)
        p_abs_w = base_out.p_from_pu(p_abs_pu)

        if hasattr(c, "eta_at"):
            eta = float(c.eta_at(ctx, p_abs_pu))
        else:
            eta = float(c.params.get("eta", 0.98))
            eta = max(1e-6, min(eta, 1.0))

        if p_sp_pu >= 0.0:
            # forward: MVDC -> LVDC
            remaining[out_bus] = remaining.get(out_bus, 0.0) - p_abs_w
            remaining[in_bus] = remaining.get(in_bus, 0.0) + p_abs_w / max(eta, 1e-6)
        else:
            # reverse: LVDC -> MVDC
            remaining[out_bus] = remaining.get(out_bus, 0.0) + p_abs_w
            remaining[in_bus] = remaining.get(in_bus, 0.0) - eta * p_abs_w

    # --- Battery charging plan (optional) ---
    unit_by_name = {u.name: u for u in units}
    locked_converters = set()

    for u in units:
        if u.category != "power_cs_producers":
            continue

        if not bool(u.params.get("charge_enable", False)):
            continue

        soc_ref = u.params.get("soc_ref", None)
        if soc_ref is None:
            continue

        # Need access to the unit's current soc (BatteryPack has u.soc)
        soc = float(getattr(u, "soc", 1.0))
        err = float(soc_ref) - soc
        if err <= 0.0:
            continue

        conv_name = str(u.params.get("charge_via", "")).strip()
        if not conv_name:
            raise ValueError(f"{u.name}: charge_enable=True requires params.charge_via = <converter_name>")

        conv = unit_by_name.get(conv_name, None)
        if conv is None:
            raise ValueError(f"{u.name}: charge_via='{conv_name}' not found among units")

        # Converter must connect out_bus -> in_bus, where in_bus is the battery bus
        in_bus = str(conv.params.get("in_bus", ""))
        out_bus = str(conv.params.get("out_bus", ""))
        if in_bus != u.bus:
            raise ValueError(f"{u.name}: charge_via '{conv_name}' must have in_bus == {u.bus} (got {in_bus})")
        if out_bus not in ctx.buses:
            raise ValueError(f"{u.name}: charge_via '{conv_name}' uses unknown out_bus '{out_bus}'")

        base_ess = ctx.buses[u.bus].base
        base_out = ctx.buses[out_bus].base

        # desired ESS charging power in pu (positive magnitude), then command battery negative
        p_charge_max_pu = float(u.params.get("p_charge_max_pu", 0.0))
        k_charge = float(u.params.get("k_charge", 1.0))
        p_req_pu = min(p_charge_max_pu, k_charge * err)
        if p_req_pu <= 0.0:
            continue

        # Respect battery's own charging capability (p_min_pu is negative)
        if hasattr(u, "available_p_range_pu"):
            p_min_pu, p_max_pu = u.available_p_range_pu(ctx)
            p_req_pu = min(p_req_pu, max(0.0, -float(p_min_pu)))

        if p_req_pu <= 0.0:
            continue

        p_charge_ess_w = p_req_pu * base_ess.s_base_va

        # Compute LVDC draw needed so that converter supplies p_charge_ess_w to ESS:
        # reverse flow: P_to_ESS = eta * P_draw_from_LVDC
        # => P_draw_from_LVDC = P_to_ESS / eta
        pmax_conv_pu = float(conv.params.get("p_max_pu", 1.0))
        pmax_draw_w = max(0.0, pmax_conv_pu) * base_out.s_base_va

        eta = float(conv.params.get("eta", 0.98))
        draw_w = min(pmax_draw_w, p_charge_ess_w / max(eta, 1e-6))
        for _ in range(2):
            load_pu_mag = abs(draw_w) / base_out.s_base_va
            if hasattr(conv, "eta_at"):
                eta = float(conv.eta_at(ctx, load_pu_mag))  # use SI-aware lookup internally
            else:
                eta = float(conv.params.get("eta", 0.98))
                eta = max(1e-6, min(eta, 1.0))
            draw_w = min(pmax_draw_w, p_charge_ess_w / max(eta, 1e-6))

        # Actual ESS power delivered by converter (may be < request if conv capped)
        p_to_ess_w = eta * draw_w

        # Lock converter to reverse direction: set p_out_w = -draw_w (negative on out_bus base)
        p_out_pu = -draw_w / base_out.s_base_va
        setpoints[conv.name] = p_out_pu
        locked_converters.add(conv.name)

        # Battery consumes that ESS power: negative injection on ESS bus
        setpoints[u.name] = -p_to_ess_w / base_ess.s_base_va

        # Charging creates additional demand on out_bus (LVDC): draw_w
        remaining[out_bus] = remaining.get(out_bus, 0.0) + draw_w
    
    cs_by_bus: Dict[str, List[Unit]] = {}
    for u in units:
        if u.category == "power_cs_producers":
            cs_by_bus.setdefault(u.bus, []).append(u)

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
                # Skip if already locked by charging plan
                if c.name in locked_converters or c.name in manual_converters:
                    continue

                in_bus = str(c.params["in_bus"])
                pmax_out_w = _converter_output_cap_w(c, ctx, base_out)

                if dem_w <= 0:
                    break

                # Existing positive forward dispatch for this converter.
                existing_out_w = max(0.0, float(setpoints.get(c.name, 0.0)) * base_out.s_base_va)

                # Do not overwrite previous dispatch. Only add remaining headroom.
                headroom_out_w = max(0.0, pmax_out_w - existing_out_w)
                if headroom_out_w <= 0.0:
                    continue

                add_out_req_w = min(dem_w, headroom_out_w)
                if add_out_req_w <= 0.0:
                    continue

                def _eta_at_output_w(output_w: float) -> float:
                    output_pu = output_w / base_out.s_base_va
                    if hasattr(c, "eta_at"):
                        return float(c.eta_at(ctx, output_pu))
                    eta_local = float(c.params.get("eta", 0.98))
                    return max(1.0e-6, min(eta_local, 1.0))

                # Existing upstream input already propagated in previous iterations.
                eta_existing = _eta_at_output_w(existing_out_w) if existing_out_w > 0.0 else 1.0
                existing_in_w = existing_out_w / max(eta_existing, 1.0e-6) if existing_out_w > 0.0 else 0.0

                new_out_w = existing_out_w + add_out_req_w
                eta_new = _eta_at_output_w(new_out_w)

                # If the converter input bus is supplied by controllable storage
                # such as ESS_DC -> LVDC, cap only the additional input demand by
                # remaining storage headroom.
                upstream_cs_units = cs_by_bus.get(in_bus, [])
                if upstream_cs_units:
                    p_in_headroom_w = _bus_cs_discharge_headroom_w(
                        in_bus, cs_by_bus, ctx, setpoints
                    )

                    # Fixed-point refinement because eta may depend on total output power.
                    for _ in range(3):
                        max_new_in_w = existing_in_w + p_in_headroom_w
                        new_out_w = min(existing_out_w + add_out_req_w, max_new_in_w * eta_new)
                        eta_new = _eta_at_output_w(new_out_w)

                if new_out_w <= existing_out_w + 1.0e-12:
                    continue

                new_out_pu = new_out_w / base_out.s_base_va
                setpoints[c.name] = new_out_pu

                # Reduce downstream demand only by the additional output added now.
                actual_add_out_w = new_out_w - existing_out_w
                dem_w -= actual_add_out_w
                remaining[out_bus] = dem_w

                # Add upstream demand only for the incremental input not already propagated.
                new_in_w = new_out_w / max(eta_new, 1.0e-6)
                add_in_w = max(0.0, new_in_w - existing_in_w)

                remaining[in_bus] = remaining.get(in_bus, 0.0) + add_in_w

                changed = True


        # (A2) power_cs_producers (BESS) supply remaining locally
        for bus, dem_w in list(remaining.items()):
            if dem_w <= 0:
                continue
            clist = cs_by_bus.get(bus, [])
            if not clist:
                continue

            base = ctx.buses[bus].base
            for u in clist:
                # Skip if already commanded to charge (negative injection)
                if u.name in setpoints and float(setpoints[u.name]) < 0.0:
                    continue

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

                # add only what is still needed (and can still be provided)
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
            caps_w.append(_producer_output_cap_w(g, ctx, base))

        cap_sum = sum(caps_w)
        if cap_sum <= 0:
            continue

        supply_w = min(dem_w, cap_sum)

        for g, cap_w in zip(glist, caps_w):
            share_w = supply_w * (cap_w / cap_sum)
            share_w = min(share_w, cap_w)
            setpoints[g.name] = share_w / base.s_base_va

        # remaining[bus] left as deficit if dem_w > cap_sum

    return setpoints
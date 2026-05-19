from __future__ import annotations

from typing import Any


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """Support both Pydantic objects and dictionaries."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _unit_is_available(unit: Any) -> bool:
    """
    Functional availability check.

    For V1, this only checks simple params:
      - running
      - connected
      - mode not off/standby/idle
    """
    params = getattr(unit, "params", {}) or {}

    running = bool(params.get("running", True))
    connected = bool(params.get("connected", True))
    mode = str(params.get("mode", "run")).lower()

    if mode in ("off", "standby", "idle", "stopped"):
        return False

    return running and connected


def apply_voltage_ownership(ctx: Any, units: list[Any], control: Any) -> dict[str, float]:
    """
    Apply functional voltage/frequency ownership.

    For V1:
      - validates controlled buses and owner units
      - optionally sets bus.v_pu = v_ref_pu for stiff controlled buses
      - returns numeric metrics that can be added to logs

    This does not implement dynamic DC-link or AC-voltage dynamics yet.
    """

    metrics: dict[str, float] = {}

    operation_case = str(_get(control, "operation_case", "unspecified"))
    owners = _get(control, "bus_voltage_owners", {}) or {}
    strict = bool(_get(control, "strict_voltage_ownership", True))

    # Store a simple numeric flag. The string operation_case remains in YAML metadata.
    metrics["operation_case_defined"] = 1.0 if operation_case != "unspecified" else 0.0
    metrics["n_voltage_owned_buses"] = float(len(owners))

    if not owners:
        return metrics

    units_by_name = {u.name: u for u in units}

    seen_buses: set[str] = set()

    for bus_name, owner_cfg in owners.items():
        bus_name = str(bus_name)

        if bus_name in seen_buses:
            msg = f"Duplicate voltage owner definition for bus '{bus_name}'"
            if strict:
                raise ValueError(msg)
            metrics[f"bus.{bus_name}.voltage_owner_duplicate"] = 1.0
            continue

        seen_buses.add(bus_name)

        enabled = bool(_get(owner_cfg, "enabled", True))
        unit_name = str(_get(owner_cfg, "unit", ""))
        variable = str(_get(owner_cfg, "variable", "dc_voltage"))
        v_ref_pu = float(_get(owner_cfg, "v_ref_pu", 1.0))
        f_ref_hz = _get(owner_cfg, "f_ref_hz", None)
        enforce_stiff = bool(_get(owner_cfg, "enforce_stiff", True))

        prefix = f"bus.{bus_name}"

        metrics[f"{prefix}.voltage_owner_enabled"] = 1.0 if enabled else 0.0
        metrics[f"{prefix}.v_ref_pu"] = v_ref_pu
        metrics[f"{prefix}.enforce_stiff"] = 1.0 if enforce_stiff else 0.0

        if f_ref_hz is not None:
            metrics[f"{prefix}.f_ref_hz"] = float(f_ref_hz)

        # Encode variable type as simple flags.
        metrics[f"{prefix}.owner_dc_voltage"] = 1.0 if variable == "dc_voltage" else 0.0
        metrics[f"{prefix}.owner_ac_voltage"] = 1.0 if variable == "ac_voltage" else 0.0
        metrics[f"{prefix}.owner_frequency"] = 1.0 if variable == "frequency" else 0.0
        metrics[f"{prefix}.owner_ac_voltage_frequency"] = 1.0 if variable in (
            "ac_voltage_frequency",
            "voltage_frequency",
        ) else 0.0

        if not enabled:
            metrics[f"{prefix}.voltage_owner_ok"] = 1.0
            continue

        if bus_name not in ctx.buses:
            msg = f"Voltage ownership references unknown bus '{bus_name}'"
            if strict:
                raise ValueError(msg)
            metrics[f"{prefix}.voltage_owner_ok"] = 0.0
            continue

        if unit_name not in units_by_name:
            msg = f"Voltage ownership for bus '{bus_name}' references unknown unit '{unit_name}'"
            if strict:
                raise ValueError(msg)
            metrics[f"{prefix}.voltage_owner_ok"] = 0.0
            continue

        owner_unit = units_by_name[unit_name]
        available = _unit_is_available(owner_unit)

        metrics[f"{prefix}.voltage_owner_unit_available"] = 1.0 if available else 0.0

        if not available:
            msg = f"Voltage owner unit '{unit_name}' for bus '{bus_name}' is not available"
            if strict:
                raise ValueError(msg)
            metrics[f"{prefix}.voltage_owner_ok"] = 0.0
            continue

        if v_ref_pu <= 0.0:
            msg = f"Invalid v_ref_pu={v_ref_pu} for bus '{bus_name}'"
            if strict:
                raise ValueError(msg)
            metrics[f"{prefix}.voltage_owner_ok"] = 0.0
            continue

        # V1 behavior: stiff controlled voltage.
        if enforce_stiff:
            ctx.buses[bus_name].v_pu = v_ref_pu

        metrics[f"{prefix}.voltage_owner_ok"] = 1.0
        metrics[f"{prefix}.v_applied_pu"] = float(getattr(ctx.buses[bus_name], "v_pu", v_ref_pu))

    return metrics
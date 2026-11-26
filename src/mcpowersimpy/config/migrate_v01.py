"""One-off conversion of v0.1 scenario documents to schema v1 (WP1 decision D3).

Structural rules:

- ``schema_version: 1`` is added; ``runtime.dt`` becomes ``dt_s``; ``dispatch_max_iter`` and
  ``residual_tol_w`` are dropped (the v1 solver has its own tolerances).
- ``control.operation_case`` moves to ``meta.operation_case``; ``bus_voltage_owners`` and
  ``strict_voltage_ownership`` are replaced by unit modes and balancing sets (below).
- Buses keep ``name``, ``kind``, ``v_base_v``, ``s_base_va``; AC buses get ``f_base_hz`` from the
  voltage owner's ``f_ref_hz`` (else 50 Hz, noted); ``nominal_v`` is dropped (noted if it differs
  from ``v_base_v``).
- ``modules`` become ``units``: the type, the port names (from ``bus``, ``in_bus``, ``out_bus``)
  and parameter renames come from the type table; ``category`` is removed (inferred from the
  registry); the v0.1 control flags ``mode``, ``running`` and ``connected`` are dropped (noted).

Balancing (WP1 decision D2, reproducing the load-driven v0.1 dispatch): islands are formed over
passive units; in each island the balancing set is, in this order, the converters regulating a
bus of the island (module order), the converters whose other side hosts storage, the storage
units, and the sources. One candidate balances alone (``Vdc`` on DC, ``Vf`` on AC); several get
``balance_priority`` 1, 2, ... Passive units get mode ``passive``; all others mode ``P``. The
v0.1 voltage owner of a bus sets ``v_ref_pu`` and ``f_ref_pu`` of the balancing unit; an owner
that is not balancing in v1 is noted.

Per-type rules (``V01_TYPE_MAP``): port names, parameter drops and renames, the ``eta`` shortcut
and efficiency or SFOC type aliases, voltage references moved to the unit field ``v_ref_pu``,
and ``DCLinkConverter`` as a forward-only ``DcDcConverter`` (``p_reverse_max_pu: 0``). A v0.1
``manual_setpoint`` makes the unit a ``P``-mode follower with the reference
``-p_ref_pu * S_base`` at its output port; ``FcLvdcConv`` mode CC becomes an ``I`` follower,
CP and CV (which followed the v0.1 dispatcher setpoint) are balancing candidates; ``FuelCell``
CSV references drop ``type: csv``.

Control (WP1 step 5): the battery charging plan of the v0.1 dispatcher (``charge_enable``,
``soc_ref``, ``charge_via``, ``k_charge``, ``p_charge_max_pu``) becomes supervisor
``SocChargePlan``; an enabled supervisor keeps its type (the v0.1 average-fuel modes select
``AverageFuelStrategicLoadingPms``), unit roles and settings, and gets the bus roles ``lvdc``
(LV port of the ``dab``, else output of the ``bess_converter``) and ``lvac`` (AC bus of an
inverter fed from ``lvdc``); ``enabled`` defaults to false as in v0.1. The top-level key
``controls``, not read by v0.1, is dropped with a note.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["load", "source", "storage", "converter", "passive"]

V01_TOP_KEYS = {"meta", "runtime", "buses", "modules", "control", "controls", "supervisor"}
V01_RUNTIME_KEYS = {"dt", "steps", "seed", "dispatch_max_iter", "residual_tol_w"}
V01_BUS_KEYS = {"name", "kind", "nominal_v", "v_base_v", "s_base_va"}
V01_MODULE_KEYS = {"name", "type", "category", "bus", "in_bus", "out_bus", "params"}
V01_CONTROL_FLAGS = ("mode", "running", "connected")
WIRING_KEYS = ("bus", "in_bus", "out_bus")
# v0.1 dispatcher charging plan, set as battery parameters.
V01_CHARGE_KEYS = ("charge_enable", "soc_ref", "charge_via", "k_charge", "p_charge_max_pu")
# v0.1 supervisor modes that selected the average-fuel strategy whatever the type.
V01_AVG_FUEL_MODES = (
    "average_fuel_strategic_loading",
    "avg_fuel_strategic_loading",
    "strategic_loading",
    "average_fuel",
)


# transform(params after drops and renames, original v0.1 params, notes)
#   -> (v1 params, unit fields); unit fields may set "v_ref_pu" and the migration hints
#   "_follower" (never balancing) and "_mode" (follower mode).
Transform = Callable[
    [dict[str, Any], Mapping[str, Any], list[str]], tuple[dict[str, Any], dict[str, Any]]
]


@dataclass(frozen=True)
class TypeMap:
    """How one v0.1 unit type maps to v1."""

    v1_type: str
    role: Role
    ports: Mapping[str, str]  # v0.1 wiring key ("bus", "in_bus", "out_bus") -> v1 port
    regulates: str | None = None  # v1 port regulated in a balancing mode (converters)
    drop_params: tuple[str, ...] = ()
    rename_params: Mapping[str, str] = field(default_factory=dict)
    transform: Transform | None = None


def _efficiency(params: dict[str, Any], notes: list[str], name: str, axis: bool = False) -> None:
    """v0.1 ``eta`` shortcut and efficiency type aliases to the v1 ``efficiency`` spec."""
    from mcpowersimpy.plant.efficiency_config import V01_ALIASES

    eta = params.pop("eta", None)
    eff = params.get("efficiency")
    if isinstance(eff, dict):
        eff = dict(eff)
        t = str(eff.get("type", "constant")).lower()
        eff["type"] = V01_ALIASES.get(t, t)
        params["efficiency"] = eff
        if eta is not None:
            notes.append(f"{name}: 'eta' ignored (efficiency curve given)")
        if axis and eff["type"] == "current_csv_si":
            params["efficiency_axis"] = {"port": "dc_out", "quantity": "current"}
    elif eta is not None:
        params["efficiency"] = {"type": "constant", "eta": float(eta)}


def _setpoint_field(params: dict[str, Any], key: str, fields: dict[str, Any]) -> None:
    v = params.pop(key, None)
    if v is not None and float(v) != 1.0:
        fields["v_ref_pu"] = float(v)


def _t_dcdc(reverse: bool) -> Transform:
    def t(params, v01, notes):
        _efficiency(params, notes, "DC/DC converter", axis=True)
        if not reverse:
            params["p_reverse_max_pu"] = 0.0
        return params, {}

    return t


def _t_afe(params, v01, notes):
    _efficiency(params, notes, "AFE")
    fields: dict[str, Any] = {}
    _setpoint_field(params, "vdc_ref_pu", fields)
    return params, fields


def _t_dab(params, v01, notes):
    _efficiency(params, notes, "DAB")
    fields: dict[str, Any] = {}
    _setpoint_field(params, "v_lv_ref_pu", fields)
    return params, fields


def _t_inverter(params, v01, notes):
    _efficiency(params, notes, "inverter")
    fields: dict[str, Any] = {}
    _setpoint_field(params, "v_ac_ref_pu", fields)
    return params, fields


def _t_genset(params, v01, notes):
    from mcpowersimpy.plant.producers.sfoc import V01_SFOC_TYPES

    fields: dict[str, Any] = {}
    _setpoint_field(params, "v_ref_pu", fields)
    if "fuel_power_basis" in params:
        basis = str(params["fuel_power_basis"]).lower()
        params["fuel_power_basis"] = (
            "p_internal" if basis in ("p_internal", "internal", "mechanical") else "p_out"
        )
    sfoc = params.get("sfoc")
    if isinstance(sfoc, dict):
        sfoc = dict(sfoc)
        t = str(sfoc.get("type", "constant")).lower()
        sfoc["type"] = V01_SFOC_TYPES.get(t, t)
        if "value_g_per_kwh" in sfoc:
            sfoc["value"] = sfoc.pop("value_g_per_kwh")
        elif "value_kg_per_kwh" in sfoc:
            sfoc["value"], sfoc["unit"] = sfoc.pop("value_kg_per_kwh"), "kg/kWh"
        params["sfoc"] = sfoc
    return params, fields


def _t_fc_conv(params, v01, notes):
    # v0.1 CP and CV followed the dispatcher setpoint (they carried the output-bus demand):
    # balancing candidates in v1. CC followed the fixed current i_set_a: an I-mode follower.
    _efficiency(params, notes, "FC converter", axis=True)
    fields: dict[str, Any] = {}
    mode = str(v01.get("mode", "CP")).upper()
    if mode == "CC":
        params.pop("v_set_pu", None)
        fields["_follower"] = True
        fields["_mode"] = "I"
    else:
        _setpoint_field(params, "v_set_pu", fields)
    return params, fields


def _t_fuel_cell(params, v01, notes):
    # v0.1 CSV references carried "type: csv"; v1 references are {file: ...}.
    for key in ("electrical_performance", "sfc_curve", "lifetime_curve"):
        ref = params.get(key)
        if isinstance(ref, dict) and str(ref.get("type", "csv")).lower() == "csv":
            params[key] = {k: v for k, v in ref.items() if k != "type"}
    return params, {}


_PASSIVE_DROPS = (
    "ramp_p_pu_per_s",
    "ramp_q_pu_per_s",
    "p_init_pu",
    "q_init_pu",
    "q_ref_pu",
    "p_ref_pu",
    "i_limit_hit_tol_a",
)

V01_TYPE_MAP: dict[str, TypeMap] = {
    "ConstantPowerLoad": TypeMap("ConstantPowerLoad", "load", {"bus": "terminal"}),
    "TimeSeriesLoad": TypeMap("TimeSeriesLoad", "load", {"bus": "terminal"}),
    "DispatchablePowerSource": TypeMap("PowerSource", "source", {"bus": "terminal"}),
    "DCLinkConverter": TypeMap(
        "DcDcConverter",
        "converter",
        {"in_bus": "dc_in", "out_bus": "dc_out"},
        regulates="dc_out",
        transform=_t_dcdc(reverse=False),
    ),
    "BidirDCLinkConverter": TypeMap(
        "DcDcConverter",
        "converter",
        {"in_bus": "dc_in", "out_bus": "dc_out"},
        regulates="dc_out",
        transform=_t_dcdc(reverse=True),
    ),
    "AFEMvacMvdcConverter": TypeMap(
        "AFEMvacMvdcConverter",
        "converter",
        {"in_bus": "ac", "out_bus": "dc"},
        regulates="dc",
        drop_params=("p_ref_pu",),
        transform=_t_afe,
    ),
    "DABMvdcLvdcConverter": TypeMap(
        "DABMvdcLvdcConverter",
        "converter",
        {"in_bus": "mv", "out_bus": "lv"},
        regulates="lv",
        drop_params=(
            "p_ref_pu",
            "kp_v_lv",
            "ki_v_lv",
            "p_ff_lv_pu",
            "xi_v_lv_init",
            "xi_v_lv_min",
            "xi_v_lv_max",
        ),
        transform=_t_dab,
    ),
    "LvdcLvacInverter": TypeMap(
        "LvdcLvacInverter",
        "converter",
        {"in_bus": "dc", "out_bus": "ac"},
        regulates="ac",
        drop_params=("p_ref_pu", "f_ref_hz", "i_limit_hit_tol_a"),
        transform=_t_inverter,
    ),
    "AcTransformer": TypeMap(
        "AcTransformer",
        "passive",
        {"in_bus": "primary", "out_bus": "secondary"},
        drop_params=_PASSIVE_DROPS,
        rename_params={
            "i_in_max_a": "i_primary_max_a",
            "i_out_max_a": "i_secondary_max_a",
            "r_series_pu": "r_pu",
            "x_series_pu": "x_pu",
        },
    ),
    "ACGeneratorSet": TypeMap(
        "ACGeneratorSet",
        "source",
        {"bus": "ac"},
        drop_params=("p_ref_pu",),
        rename_params={"r_stator_pu": "rs_pu"},
        transform=_t_genset,
    ),
    "BatteryPack": TypeMap("BatteryPack", "storage", {"bus": "dc"}),
    "FuelCell": TypeMap("FuelCell", "source", {"bus": "dc"}, transform=_t_fuel_cell),
    "FcLvdcConv": TypeMap(
        "FcLvdcConv",
        "converter",
        {"in_bus": "dc_in", "out_bus": "dc_out"},
        regulates="dc_out",
        transform=_t_fc_conv,
    ),
}


class MigrationError(ValueError):
    """The v0.1 document cannot be converted."""


@dataclass
class MigrationResult:
    document: dict[str, Any]
    notes: list[str]


class _UF:
    def __init__(self, items: list[str]) -> None:
        self.p = {i: i for i in items}

    def find(self, x: str) -> str:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def migrate(
    doc: Mapping[str, Any], type_map: Mapping[str, TypeMap] | None = None
) -> MigrationResult:
    """Convert a v0.1 scenario document; returns the v1 document and migration notes."""
    tmap = V01_TYPE_MAP if type_map is None else type_map
    notes: list[str] = []
    errors: list[str] = []
    if "schema_version" in doc:
        raise MigrationError("document already has schema_version")
    unknown = set(doc) - V01_TOP_KEYS
    if unknown:
        raise MigrationError(f"unknown v0.1 top-level keys {sorted(unknown)}")

    if "controls" in doc:
        notes.append(f"top-level 'controls' dropped (not read by v0.1): {doc['controls']}")

    # meta, control
    meta = dict(doc.get("meta") or {})
    if isinstance(meta.get("description"), str):
        meta["description"] = meta["description"].strip()
    control = dict(doc.get("control") or {})
    if control.get("operation_case") not in (None, "", "unspecified"):
        meta["operation_case"] = control["operation_case"]
    owners: dict[str, dict[str, Any]] = dict(control.get("bus_voltage_owners") or {})
    extra_control = set(control) - {
        "operation_case",
        "bus_voltage_owners",
        "strict_voltage_ownership",
    }
    if extra_control:
        errors.append(f"unknown control keys {sorted(extra_control)}")

    # runtime
    rt_in = dict(doc.get("runtime") or {})
    if set(rt_in) - V01_RUNTIME_KEYS:
        errors.append(f"unknown runtime keys {sorted(set(rt_in) - V01_RUNTIME_KEYS)}")
    runtime: dict[str, Any] = {"dt_s": rt_in.get("dt", 0.1), "steps": rt_in.get("steps", 100)}
    if "seed" in rt_in:
        runtime["seed"] = rt_in["seed"]
    for k in ("dispatch_max_iter", "residual_tol_w"):
        if k in rt_in:
            notes.append(f"runtime.{k} dropped (v1 solver tolerances apply)")

    # buses
    buses: list[dict[str, Any]] = []
    kinds: dict[str, str] = {}
    bus_bases: dict[str, float] = {}
    for b in doc.get("buses") or []:
        extra = set(b) - V01_BUS_KEYS
        if extra:
            errors.append(f"bus '{b.get('name')}': unknown keys {sorted(extra)}")
        name = b["name"]
        kind = str(b.get("kind", "DC")).upper()
        kinds[name] = kind
        bus_bases[name] = float(b.get("s_base_va", 1.0e6))
        v_base = float(b.get("v_base_v", 750.0))
        out: dict[str, Any] = {
            "name": name,
            "kind": kind,
            "v_base_v": v_base,
            "s_base_va": float(b.get("s_base_va", 1.0e6)),
        }
        if "nominal_v" in b and float(b["nominal_v"]) != v_base:
            notes.append(
                f"bus '{name}': nominal_v {b['nominal_v']} differs from v_base_v; v1 uses v_base_v"
            )
        if kind == "AC":
            f_ref = (owners.get(name) or {}).get("f_ref_hz")
            if f_ref is None:
                notes.append(f"bus '{name}': f_base_hz set to 50 Hz (no v0.1 frequency given)")
            out["f_base_hz"] = float(f_ref) if f_ref is not None else 50.0
        buses.append(out)

    # modules -> units
    units: list[dict[str, Any]] = []
    roles: dict[str, Role] = {}
    maps: dict[str, TypeMap] = {}
    charge_plans: list[tuple[str, dict[str, Any]]] = []
    for m in doc.get("modules") or []:
        name = m.get("name", "?")
        extra = set(m) - V01_MODULE_KEYS
        if extra:
            errors.append(f"module '{name}': unknown keys {sorted(extra)}")
        tm = tmap.get(m.get("type", ""))
        if tm is None:
            errors.append(f"module '{name}': v0.1 type '{m.get('type')}' is not mapped to v1")
            continue
        ports: dict[str, str] = {}
        for key in WIRING_KEYS:
            if m.get(key) and key not in tm.ports:
                errors.append(f"module '{name}': '{key}' is not a port of {m['type']}")
        for key, port in tm.ports.items():
            if not m.get(key):
                errors.append(f"module '{name}': missing '{key}'")
            else:
                ports[port] = m[key]
        v01_params = copy.deepcopy(dict(m.get("params") or {}))
        params = copy.deepcopy(v01_params)
        if tm.role == "storage":
            charge = {k: params.pop(k) for k in V01_CHARGE_KEYS if k in params}
            if charge.get("charge_enable") and charge.get("soc_ref") is not None:
                charge_plans.append((name, charge))
            elif charge:
                notes.append(f"unit '{name}': inactive v0.1 charging plan dropped {charge}")
        manual = bool(params.pop("manual_setpoint", False))
        p_ref_pu = params.get("p_ref_pu")
        dropped = {k: params.pop(k) for k in (*V01_CONTROL_FLAGS, *tm.drop_params) if k in params}
        if dropped:
            notes.append(f"unit '{name}': dropped v0.1 params {dropped}")
        for old, new in tm.rename_params.items():
            if old in params:
                params[new] = params.pop(old)
        fields: dict[str, Any] = {}
        if tm.transform is not None:
            params, fields = tm.transform(params, v01_params, notes)
        unit: dict[str, Any] = {"name": name, "type": tm.v1_type, "ports": ports}
        if "v_ref_pu" in fields:
            unit["v_ref_pu"] = fields["v_ref_pu"]
        if manual:
            # v0.1 manual setpoint: a follower with the reference at the regulated port
            # (p_ref_pu > 0 delivers power there: port power -p_ref_pu * S_base).
            if tm.regulates is None:
                errors.append(f"module '{name}': manual_setpoint on a unit without output port")
            else:
                s_base = bus_bases.get(ports.get(tm.regulates, ""), 1.0e6)
                unit["reference"] = {"p_w": -float(p_ref_pu or 0.0) * s_base}
                fields["_follower"] = True
                notes.append(f"unit '{name}': v0.1 manual setpoint becomes a P-mode reference")
        if fields.get("_follower"):
            unit["_follower"] = True
            unit["_mode"] = fields.get("_mode", "P")
        if params:
            unit["params"] = params
        units.append(unit)
        roles[name] = tm.role
        maps[name] = tm
    if errors:
        raise MigrationError("; ".join(errors))

    _assign_balancing(units, roles, maps, kinds, owners, notes)
    units = [_ordered_unit(u) for u in units]

    out_doc: dict[str, Any] = {"schema_version": 1}
    if meta:
        out_doc["meta"] = meta
    out_doc["runtime"] = runtime
    out_doc["buses"] = buses
    out_doc["units"] = units
    sup = doc.get("supervisor") or {}
    active = bool(sup) and bool(sup.get("enabled", False))
    if active:
        out_doc["supervisor"] = _supervisor(sup, units, notes)
    elif sup:
        notes.append("supervisor disabled in v0.1: omitted")
    if charge_plans:
        if active:
            raise MigrationError("v0.1 battery charging plan together with a supervisor")
        if len(charge_plans) > 1:
            raise MigrationError("more than one v0.1 battery charging plan")
        out_doc["supervisor"] = _charge_plan_supervisor(*charge_plans[0], units)
        notes.append(
            f"unit '{charge_plans[0][0]}': v0.1 charging plan becomes supervisor SocChargePlan"
        )
    return MigrationResult(out_doc, notes)


_UNIT_KEY_ORDER = (
    "name",
    "type",
    "ports",
    "mode",
    "balance_priority",
    "v_ref_pu",
    "f_ref_pu",
    "reference",
    "params",
)


def _ordered_unit(u: dict[str, Any]) -> dict[str, Any]:
    out = {k: u[k] for k in _UNIT_KEY_ORDER if k in u}
    out.update({k: v for k, v in u.items() if k not in out})
    return out


def _supervisor(
    sup: Mapping[str, Any], units: list[dict[str, Any]], notes: list[str]
) -> dict[str, Any]:
    """v0.1 supervisor block to v1 (type, unit roles, bus roles, settings)."""
    sup_type = str(sup.get("type", "RuleBasedPmsEems"))
    mode = str(sup.get("mode", "")).lower().strip()
    if mode in V01_AVG_FUEL_MODES and sup_type != "AverageFuelStrategicLoadingPms":
        notes.append(f"supervisor: v0.1 mode '{mode}' selected AverageFuelStrategicLoadingPms")
        sup_type = "AverageFuelStrategicLoadingPms"
    unit_roles = {str(k): str(v) for k, v in (sup.get("units") or {}).items()}
    by_name = {u["name"]: u for u in units}
    for role in ("genset", "dab", "bess_converter", "battery"):
        if role not in unit_roles:
            notes.append(f"supervisor: unit role '{role}' not set (v0.1 used a default name)")
    bus_roles: dict[str, str] = {}
    dab = by_name.get(unit_roles.get("dab", ""))
    conv = by_name.get(unit_roles.get("bess_converter", ""))
    if dab is not None and "lv" in dab["ports"]:
        bus_roles["lvdc"] = dab["ports"]["lv"]
    elif conv is not None and "dc_out" in conv["ports"]:
        bus_roles["lvdc"] = conv["ports"]["dc_out"]
    if "lvdc" in bus_roles:
        for u in units:
            if u["type"] == "LvdcLvacInverter" and u["ports"].get("dc") == bus_roles["lvdc"]:
                bus_roles["lvac"] = u["ports"]["ac"]
                break
    for role in ("lvdc", "lvac"):
        if role not in bus_roles:
            notes.append(f"supervisor: bus role '{role}' not found")
    out: dict[str, Any] = {"type": sup_type, "units": unit_roles, "bus_roles": bus_roles}
    rest = {k: v for k, v in sup.items() if k not in ("enabled", "type", "units")}
    if rest:
        out["config"] = copy.deepcopy(rest)
    return out


def _charge_plan_supervisor(
    battery: str, plan: Mapping[str, Any], units: list[dict[str, Any]]
) -> dict[str, Any]:
    via = str(plan.get("charge_via", "")).strip()
    if via not in {u["name"] for u in units}:
        raise MigrationError(f"unit '{battery}': charge_via '{via}' is not a unit")
    return {
        "type": "SocChargePlan",
        "units": {"battery": battery, "bess_converter": via},
        "config": {
            "soc_ref": float(plan["soc_ref"]),
            "k_charge": float(plan.get("k_charge", 1.0)),
            "p_charge_max_pu": float(plan.get("p_charge_max_pu", 0.0)),
        },
    }


def _assign_balancing(
    units: list[dict[str, Any]],
    roles: Mapping[str, Role],
    maps: Mapping[str, TypeMap],
    kinds: Mapping[str, str],
    owners: Mapping[str, Mapping[str, Any]],
    notes: list[str],
) -> None:
    uf = _UF(sorted(kinds))
    for u in units:
        if roles[u["name"]] == "passive":
            a, b = list(u["ports"].values())[:2]
            uf.union(a, b)

    def island(bus: str) -> str:
        return uf.find(bus)

    storage_islands = {
        island(bus) for u in units if roles[u["name"]] == "storage" for bus in u["ports"].values()
    }
    # Candidates per island in v0.1 dispatch order.
    ranked: dict[str, list[tuple[int, int, dict[str, Any], str]]] = {}
    for order, u in enumerate(units):
        role = roles[u["name"]]
        tm = maps[u["name"]]
        if u.get("_follower"):
            continue
        if role == "converter":
            if tm.regulates is None or tm.regulates not in u["ports"]:
                continue
            bus = u["ports"][tm.regulates]
            others = [b for p, b in u["ports"].items() if p != tm.regulates]
            rank = 1 if any(island(b) in storage_islands for b in others) else 0
        elif role in ("storage", "source"):
            bus = next(iter(u["ports"].values()))
            rank = 2 if role == "storage" else 3
        else:
            continue
        ranked.setdefault(island(bus), []).append((rank, order, u, bus))

    balancing: dict[str, str] = {}  # unit name -> regulated bus
    for isl, cands in ranked.items():
        cands.sort(key=lambda c: (c[0], c[1]))
        if sum(1 for c in cands if c[0] == 3) > 1:
            names = [c[2]["name"] for c in cands if c[0] == 3]
            notes.append(
                f"sources {names} shared by capacity in v0.1; v1 uses priority order "
                "(set a droop law for proportional sharing)"
            )
        for k, (_, _, u, bus) in enumerate(cands, start=1):
            u["mode"] = "Vf" if kinds[bus] == "AC" else "Vdc"
            balancing[u["name"]] = bus
            if len(cands) > 1:
                u["balance_priority"] = k
    for u in units:
        mode = u.pop("_mode", "P")
        u.pop("_follower", None)
        if roles[u["name"]] == "passive":
            u["mode"] = "passive"
        elif u["name"] not in balancing:
            u["mode"] = mode

    by_name = {u["name"]: u for u in units}
    covered = {island(b) for b in balancing.values()}
    for bus in sorted(kinds):
        if island(bus) not in covered:
            notes.append(f"bus '{bus}' has no balancing unit after migration")
    for bus, cfg in owners.items():
        unit = str((cfg or {}).get("unit", ""))
        if (cfg or {}).get("enabled", True) is False:
            continue
        if unit not in by_name:
            notes.append(f"v0.1 voltage owner '{unit}' of bus '{bus}' does not exist")
            continue
        if balancing.get(unit) == bus:
            # f_base_hz of an owned AC bus is the owner's f_ref_hz, so f_ref_pu stays 1.
            v_ref = float(cfg.get("v_ref_pu", 1.0))
            if v_ref != 1.0:
                by_name[unit]["v_ref_pu"] = v_ref
        elif unit in balancing and island(balancing[unit]) == island(bus):
            notes.append(f"bus '{bus}': v0.1 owner '{unit}' balances it through a passive unit")
        else:
            notes.append(f"bus '{bus}': v0.1 owner '{unit}' is not balancing in v1")

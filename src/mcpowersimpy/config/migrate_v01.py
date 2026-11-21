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

The type table ``V01_TYPE_MAP`` is completed when the unit types are ported (WP1 step 4).
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["load", "source", "storage", "converter", "passive"]

V01_TOP_KEYS = {"meta", "runtime", "buses", "modules", "control", "supervisor"}
V01_RUNTIME_KEYS = {"dt", "steps", "seed", "dispatch_max_iter", "residual_tol_w"}
V01_BUS_KEYS = {"name", "kind", "nominal_v", "v_base_v", "s_base_va"}
V01_MODULE_KEYS = {"name", "type", "category", "bus", "in_bus", "out_bus", "params"}
V01_CONTROL_FLAGS = ("mode", "running", "connected")
WIRING_KEYS = ("bus", "in_bus", "out_bus")


@dataclass(frozen=True)
class TypeMap:
    """How one v0.1 unit type maps to v1."""

    v1_type: str
    role: Role
    ports: Mapping[str, str]  # v0.1 wiring key ("bus", "in_bus", "out_bus") -> v1 port
    regulates: str | None = None  # v1 port regulated in a balancing mode (converters)
    drop_params: tuple[str, ...] = ()
    rename_params: Mapping[str, str] = field(default_factory=dict)


# Completed in WP1 step 4 together with the ported unit types.
V01_TYPE_MAP: dict[str, TypeMap] = {}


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


def migrate(doc: Mapping[str, Any], type_map: Mapping[str, TypeMap] | None = None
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

    # meta, control
    meta = dict(doc.get("meta") or {})
    control = dict(doc.get("control") or {})
    if control.get("operation_case") not in (None, "", "unspecified"):
        meta["operation_case"] = control["operation_case"]
    owners: dict[str, dict[str, Any]] = dict(control.get("bus_voltage_owners") or {})
    extra_control = set(control) - {"operation_case", "bus_voltage_owners",
                                    "strict_voltage_ownership"}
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
    for b in doc.get("buses") or []:
        extra = set(b) - V01_BUS_KEYS
        if extra:
            errors.append(f"bus '{b.get('name')}': unknown keys {sorted(extra)}")
        name = b["name"]
        kind = str(b.get("kind", "DC")).upper()
        kinds[name] = kind
        v_base = float(b.get("v_base_v", 750.0))
        out: dict[str, Any] = {
            "name": name,
            "kind": kind,
            "v_base_v": v_base,
            "s_base_va": float(b.get("s_base_va", 1.0e6)),
        }
        if "nominal_v" in b and float(b["nominal_v"]) != v_base:
            notes.append(f"bus '{name}': nominal_v {b['nominal_v']} differs from v_base_v; "
                         "v1 uses v_base_v")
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
        params = copy.deepcopy(dict(m.get("params") or {}))
        dropped = {k: params.pop(k) for k in (*V01_CONTROL_FLAGS, *tm.drop_params) if k in params}
        if dropped:
            notes.append(f"unit '{name}': dropped v0.1 params {dropped}")
        for old, new in tm.rename_params.items():
            if old in params:
                params[new] = params.pop(old)
        unit: dict[str, Any] = {"name": name, "type": tm.v1_type, "ports": ports}
        if params:
            unit["params"] = params
        units.append(unit)
        roles[name] = tm.role
        maps[name] = tm
    if errors:
        raise MigrationError("; ".join(errors))

    _assign_balancing(units, roles, maps, kinds, owners, notes)

    out_doc: dict[str, Any] = {"schema_version": 1}
    if meta:
        out_doc["meta"] = meta
    out_doc["runtime"] = runtime
    out_doc["buses"] = buses
    out_doc["units"] = units
    sup = doc.get("supervisor") or {}
    if sup and sup.get("enabled", True):
        rest = {k: v for k, v in sup.items() if k not in ("enabled", "type", "units")}
        out_doc["supervisor"] = {"type": sup.get("type", ""), "units": dict(sup.get("units", {}))}
        if rest:
            out_doc["supervisor"]["config"] = copy.deepcopy(rest)
        notes.append("supervisor: bus_roles to be set when the supervisor is ported (WP1 step 5)")
    elif sup:
        notes.append("supervisor disabled in v0.1: omitted")
    return MigrationResult(out_doc, notes)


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
            notes.append(f"sources {names} shared by capacity in v0.1; v1 uses priority order "
                         "(set a droop law for proportional sharing)")
        for k, (_, _, u, bus) in enumerate(cands, start=1):
            u["mode"] = "Vf" if kinds[bus] == "AC" else "Vdc"
            balancing[u["name"]] = bus
            if len(cands) > 1:
                u["balance_priority"] = k
    for u in units:
        if roles[u["name"]] == "passive":
            u["mode"] = "passive"
        elif u["name"] not in balancing:
            u["mode"] = "P"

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

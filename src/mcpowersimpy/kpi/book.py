"""KPI book of a run (WP5; D4.2 Ch. 8; ``docs/modules/kpi_book.md``).

The engine feeds every committed row (``add``); the book keeps the channels it needs in a
preallocated matrix and evaluates the KPIs at the end (``result``), independent of the log
profile and decimation. ``from_run`` replays a written run folder with the same code: exact for
the ``full`` profile at decimation 1, approximate otherwise (missing channels give None, sums use
the logged row spacing).

Notation: dt row spacing, sums over all rows, P_out,u = -(sum of the port powers of u) (delivered
power), E [kWh] = sum P dt / 3.6e6. Units are identified by category and type from the run record
(``units``, with ``ratings``), never by name.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

BOOK_VERSION = 1
J_PER_KWH = 3.6e6
LC_RUN = 3.0
PMS_STATES = {0: "IDLE", 1: "STARTING", 2: "RUN", 3: "STOPPING", 4: "FAULT"}
FC_TYPES = ("FuelCell", "FuelCellSystem")
GENSET_TYPES = ("ACGeneratorSet",)
_UNIT_METRICS = (
    "P_loss_W",
    "P_int_W",
    "lc_state",
    "I_b_A",
    "soc",
    "soh",
    "P_ocv_W",
    "fuel_flow_kg_s",
    "co2_flow_kg_s",
    "nox_flow_kg_s",
    "mdot_h2_kg_s",
    "k_eol",
    "P_unserved_W",
    "P_clipped_W",
    "P_shaft_W",
    "P_shaft_demand_W",
    "P_loss_drive_W",
)
_SYSTEM = (
    "system.unserved_power_w",
    "system.curtailed_power_w",
    "system.clipped_power_w",
    "system.reserve_w",
    "pms.state",
)


def _ocv_integral(points: list[list[float]], s: float) -> float:
    """Integral of the piecewise-linear OCV curve from SoC 0 to s (V), flat outside the points."""
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    s = min(max(s, 0.0), 1.0)
    total = 0.0
    lo = 0.0
    knots = [x for x in xs if 0.0 < x < 1.0]
    for hi in [*knots, 1.0]:
        a, b = lo, min(hi, s)
        if b > a:
            ya, yb = np.interp([a, b], xs, ys)
            total += 0.5 * (ya + yb) * (b - a)
        if hi >= s:
            break
        lo = hi
    return float(total)


def _stored_kwh(r: dict[str, Any], s0: float, s1: float, soh: np.ndarray | None) -> float:
    """Stored-energy change between SoC s0 and s1: Q_nom SoH int_{s0}^{s1} OCV(s) ds with the
    mean SoH of the run (the SoC refers to SoH Q_nom); E_nom (s1 - s0) without an OCV curve."""
    pts = r.get("ocv_points")
    if not pts or not r.get("q_nom_ah"):
        return (s1 - s0) * r["e_nom_wh"] / 1000.0
    h = float(np.mean(soh)) if soh is not None else float(r.get("soh_init", 1.0))
    return r["q_nom_ah"] * h * (_ocv_integral(pts, s1) - _ocv_integral(pts, s0)) / 1000.0


@dataclass
class KpiConfig:
    """Settings of the book (scenario block ``kpi``; prices fall back to the EEMS objectives)."""

    dc_link_tol_pu: float = 0.01
    soc_ref: float = 0.5
    reserve_target_w: float | None = None
    weights: dict[str, float] | None = None
    prices: dict[str, Any] | None = None
    slack_tol_pu: float = 1.0e-8

    @classmethod
    def from_scenario(cls, scenario: Any) -> KpiConfig:
        k = scenario.kpi
        sup = scenario.supervisor
        prices = k.prices.model_dump() if k.prices is not None else None
        if prices is None and sup is not None:
            o = sup.objectives
            if o.fuel_price_per_kg or o.fc_cost is not None or o.bess_cost is not None:
                prices = {
                    "fuel_per_kg": dict(o.fuel_price_per_kg),
                    "fc_cost": o.fc_cost,
                    "bess_cost": o.bess_cost,
                    "soh_eol": 0.8,
                }
        reserve = k.reserve_target_w
        if reserve is None and sup is not None:
            reserve = sup.objectives.reserve_w
        return cls(
            dc_link_tol_pu=k.dc_link_tol_pu,
            soc_ref=k.soc_ref,
            reserve_target_w=reserve,
            weights=k.weights.model_dump() if k.weights is not None else None,
            prices=prices,
            slack_tol_pu=scenario.runtime.solver.slack_tol_pu,
        )


@dataclass
class KpiBook:
    units: list[dict[str, Any]]
    buses: dict[str, dict[str, Any]]
    cfg: KpiConfig
    dt_s: float
    n_rows: int
    channels: list[str]
    cols: list[str] = field(init=False)
    idx: dict[str, int] = field(init=False)
    data: np.ndarray = field(init=False)
    n: int = field(init=False, default=0)

    def __post_init__(self) -> None:
        avail = set(self.channels)
        cols: list[str] = []
        for u in self.units:
            name = u["name"]
            cols += [f"unit.{name}.{p}.P_W" for p in u["ports"]]
            cols += [f"unit.{name}.{m}" for m in _UNIT_METRICS]
            cols += sorted(
                c for c in avail if c.startswith(f"unit.{name}.flag_") and c.count(".") == 2
            )
        for b in self.buses:
            cols += [f"bus.{b}.v_pu", f"bus.{b}.p_residual_pu", f"bus.{b}.unserved_w"]
            cols += [f"bus.{b}.dead"]
        cols += list(_SYSTEM)
        self.cols = [c for c in cols if c in avail]
        self.idx = {c: i for i, c in enumerate(self.cols)}
        self.data = np.full((self.n_rows, len(self.cols)), math.nan)

    # -- input --------------------------------------------------------------------------------------

    def add(self, row: dict[str, float]) -> None:
        self.data[self.n, :] = [row.get(c, math.nan) for c in self.cols]
        self.n += 1

    def col(self, name: str) -> np.ndarray | None:
        i = self.idx.get(name)
        if i is None:
            return None
        x = self.data[: self.n, i]
        return None if np.all(np.isnan(x)) else x

    def _e(self, x: np.ndarray) -> float:
        return float(np.sum(x)) * self.dt_s / J_PER_KWH

    def _p_out(self, u: dict[str, Any]) -> np.ndarray | None:
        cols = [self.col(f"unit.{u['name']}.{p}.P_W") for p in u["ports"]]
        if any(c is None for c in cols):
            return None
        return -np.sum(np.vstack(cols), axis=0)  # type: ignore[arg-type]

    # -- result -------------------------------------------------------------------------------------

    def result(
        self,
        unit_kpis: dict[str, dict[str, float]] | None = None,
        pms_kpis: dict[str, Any] | None = None,
        events: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        unit_kpis = unit_kpis or {}
        out: dict[str, Any] = {"book_version": BOOK_VERSION, "rows": self.n, "dt_s": self.dt_s}
        if self.n == 0:
            return out
        T = self.n * self.dt_s
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for u in self.units:
            by_cat.setdefault(u["category"], []).append(u)
        out["energy"], p_out = self._energy(by_cat)
        out["fuel"], out["h2"], out["emissions"] = self._fuel(by_cat, out["energy"])
        out["losses"] = self._losses(out["energy"]["prime_kwh"])
        out["supply"] = self._supply(by_cat)
        out["grid"] = self._grid()
        out["compliance"] = self._compliance(p_out)
        out["storage"] = self._storage(by_cat.get("storage", []), T)
        out["fuel_cells"] = self._fuel_cells(unit_kpis)
        out["gensets"] = self._gensets(p_out, out["fuel"])
        out["pms"] = self._pms(pms_kpis, events)
        costs = self._costs(out)
        if costs is not None:
            out["costs"] = costs
        return out

    def _energy(self, by_cat):
        sources: dict[str, dict[str, float]] = {}
        p_out: dict[str, np.ndarray] = {}
        prime_parts: list[float] = []  # totals over units: math.fsum (order-free, WP8)
        for cat in ("producer", "storage"):
            for u in by_cat.get(cat, []):
                p = self._p_out(u)
                if p is None:
                    continue
                p_out[u["name"]] = p
                e_out, e_in = self._e(np.maximum(p, 0.0)), self._e(np.maximum(-p, 0.0))
                sources[u["name"]] = {"out_kwh": e_out, "in_kwh": e_in}
                if cat == "producer":
                    prime_parts.append(e_out)
        prime = math.fsum(prime_parts)
        for u in by_cat.get("converter", []) + by_cat.get("consumer", []):
            p = self._p_out(u)
            if p is not None:
                p_out[u["name"]] = p
        d_ocv_parts: list[float] = []
        d_soc_parts: list[float] = []
        soc_known = False
        for u in by_cat.get("storage", []):
            ocv = self.col(f"unit.{u['name']}.P_ocv_W")
            if ocv is not None:
                d_ocv_parts.append(-self._e(ocv))  # P_ocv = OCV i_eff, i > 0 discharging
            r = u.get("ratings", {})
            soc = self.col(f"unit.{u['name']}.soc")
            if soc is not None and (r.get("ocv_points") or r.get("e_nom_wh")):
                d_soc_parts.append(
                    _stored_kwh(
                        r,
                        float(r.get("soc_init", soc[0])),
                        float(soc[-1]),
                        self.col(f"unit.{u['name']}.soh"),
                    )
                )
                soc_known = True
        d_ocv, d_soc = math.fsum(d_ocv_parts), math.fsum(d_soc_parts)
        d_store = d_soc if soc_known else d_ocv
        # Consumer flows include the demand of loads on an island without a source (dead bus,
        # saturated balancing set), which the balance books as unserved power at the island;
        # shedding and limits reduce a load's own flow (P_unserved_W).
        flow_parts: list[float] = []
        short_parts: list[float] = []
        for u in by_cat.get("consumer", []):
            if u["name"] in p_out:
                flow_parts.append(self._e(-p_out[u["name"]]))
            x = self.col(f"unit.{u['name']}.P_unserved_W")
            if x is not None:
                short_parts.append(self._e(x))
        flows, shortfall = math.fsum(flow_parts), math.fsum(short_parts)
        island = self.col("system.unserved_power_w")
        island_kwh = self._e(island) if island is not None else 0.0
        served = flows - island_kwh
        out = {
            "sources": sources,
            "prime_kwh": prime,
            "storage_delta_kwh": d_store,
            "storage_delta_ocv_kwh": d_ocv,
            "prime_soc_corrected_kwh": prime - d_store,
            "load_served_kwh": served,
            "load_demand_kwh": flows + shortfall,
        }
        loads = self._drive_loads(by_cat, p_out)
        if loads:
            out["loads"] = loads
        return out, p_out

    def _drive_loads(self, by_cat, p_out) -> dict[str, dict[str, float]]:
        """Terminal, shaft and drive-loss energy of loads with a drive (WP6); shaft demand for
        loads driven by a shaft-power trace."""
        out: dict[str, dict[str, float]] = {}
        for u in by_cat.get("consumer", []):
            name = u["name"]
            shaft = self.col(f"unit.{name}.P_shaft_W")
            if shaft is None or name not in p_out:
                continue
            rec = {"terminal_kwh": self._e(-p_out[name]), "shaft_kwh": self._e(shaft)}
            loss = self.col(f"unit.{name}.P_loss_drive_W")
            if loss is not None:
                rec["drive_loss_kwh"] = self._e(loss)
            dem = self.col(f"unit.{name}.P_shaft_demand_W")
            if dem is not None:
                rec["shaft_demand_kwh"] = self._e(dem)
            out[name] = rec
        return out

    def _fuel(self, by_cat, energy):
        per: dict[str, dict[str, Any]] = {}
        by_fuel_parts: dict[str, list[float]] = defaultdict(list)
        fe_parts: list[float] = []
        lhv_known = False
        co2_parts: list[float] = []
        nox_parts: list[float] = []
        has_nox = False
        for u in by_cat.get("producer", []):
            name = u["name"]
            flow = self.col(f"unit.{name}.fuel_flow_kg_s")
            if flow is None:
                continue
            kg = float(np.sum(flow)) * self.dt_s
            info = u.get("ratings", {}).get("fuel", {}) or {}
            fname = info.get("fuel") or "unspecified"
            e_out = energy["sources"].get(name, {}).get("out_kwh", 0.0)
            per[name] = {
                "fuel": fname,
                "kg": kg,
                "sfoc_mean_g_per_kwh": 1000.0 * kg / e_out if e_out > 0.0 else None,
            }
            by_fuel_parts[fname].append(kg)
            lhv = info.get("lhv_mj_per_kg")
            if lhv:
                fe_parts.append(kg * lhv / 3.6)
                lhv_known = True
            c = self.col(f"unit.{name}.co2_flow_kg_s")
            if c is not None:
                co2_parts.append(float(np.sum(c)) * self.dt_s)
            n = self.col(f"unit.{name}.nox_flow_kg_s")
            if n is not None:
                has_nox = True
                nox_parts.append(float(np.sum(n)) * self.dt_s)
        h2: dict[str, Any] = {}
        h2_parts: list[float] = []
        for u in by_cat.get("producer", []):
            if u["type"] not in FC_TYPES:
                continue
            m = self.col(f"unit.{u['name']}.mdot_h2_kg_s")
            if m is None:
                continue
            kg = float(np.sum(m)) * self.dt_s
            h2[u["name"]] = {"kg": kg}
            h2_parts.append(kg)
            lhv = u.get("ratings", {}).get("lhv_kwh_per_kg")
            if lhv:
                fe_parts.append(kg * lhv)
                lhv_known = True
        shore_parts: list[float] = []
        for u in by_cat.get("producer", []):
            g = u.get("ratings", {}).get("co2_g_per_kwh")
            if g:
                shore_parts.append(
                    energy["sources"].get(u["name"], {}).get("out_kwh", 0.0) * g / 1000.0
                )
        shore = math.fsum(shore_parts)
        co2 = math.fsum([*co2_parts, *shore_parts])
        nox = math.fsum(nox_parts)
        h2_total = math.fsum(h2_parts)
        fuel_energy = math.fsum(fe_parts)
        by_fuel = {f: math.fsum(v) for f, v in by_fuel_parts.items()}
        served = energy["load_served_kwh"]
        emissions: dict[str, Any] = {
            "co2": {
                "kg": co2,
                "shore_kg": shore,
                "g_per_kwh_served": 1000.0 * co2 / served if served > 0.0 else None,
            }
        }
        if has_nox:
            emissions["nox"] = {"kg": nox}
        fuel = {
            "units": per,
            "by_fuel": dict(sorted(by_fuel.items())),
            "total_kg": math.fsum([kg for v in by_fuel_parts.values() for kg in v]),
            "energy_kwh": fuel_energy if lhv_known else None,  # needs a fuel with its LHV
        }
        return fuel, {"units": h2, "total_kg": h2_total}, emissions

    def _losses(self, prime: float):
        stages: dict[str, dict[str, Any]] = {}
        by_type_parts: dict[str, list[float]] = defaultdict(list)
        for u in self.units:
            name = u["name"]
            loss = self.col(f"unit.{name}.P_loss_W")
            if loss is None:
                continue
            kwh = self._e(loss)
            entry: dict[str, Any] = {"kwh": kwh, "eta": None}
            ports = [self.col(f"unit.{name}.{p}.P_W") for p in u["ports"]]
            if all(c is not None for c in ports):
                pm = np.vstack(ports)  # type: ignore[arg-type]
                if u["category"] == "converter":
                    e_in = self._e(np.sum(np.maximum(pm, 0.0), axis=0))
                    e_out = self._e(np.sum(np.maximum(-pm, 0.0), axis=0))
                    entry["eta"] = e_out / e_in if e_in > 0.0 else None
                elif u["type"] in GENSET_TYPES:
                    p_int = self.col(f"unit.{name}.P_int_W")
                    if p_int is not None:
                        e_air = self._e(p_int)
                        e_out = self._e(-np.sum(pm, axis=0))
                        entry["eta"] = e_out / e_air if e_air > 0.0 else None
                elif u["category"] == "consumer":
                    p_int = self.col(f"unit.{name}.P_int_W")
                    e_in = self._e(np.sum(pm, axis=0))
                    if p_int is not None and e_in > 0.0:
                        entry["eta"] = self._e(-p_int) / e_in
            stages[name] = entry
            by_type_parts[u["type"]].append(kwh)
        by_type = {t: math.fsum(v) for t, v in by_type_parts.items()}
        total = math.fsum(e["kwh"] for e in stages.values())
        for e in stages.values():
            e["share"] = e["kwh"] / total if total > 0.0 else None
        return {
            "stages": stages,
            "by_type": {k: {"kwh": v} for k, v in sorted(by_type.items())},
            "total_kwh": total,
            "share_of_prime": total / prime if prime > 0.0 else None,
        }

    def _runs(self, mask: np.ndarray) -> tuple[int, int]:
        """Number of runs of True and the longest run length (rows)."""
        if not mask.any():
            return 0, 0
        m = mask.astype(np.int8)
        edges = np.diff(np.concatenate(([0], m, [0])))
        starts, ends = np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)
        return len(starts), int(np.max(ends - starts))

    def _supply(self, by_cat):
        out: dict[str, Any] = {}
        uns = self.col("system.unserved_power_w")
        if uns is not None:
            out["unserved_kwh"] = self._e(uns)
            out["max_unserved_w"] = float(np.max(uns))
        # Unserved power by condition (WP8): blackout = a dead island (running units, no
        # balancing unit; bus.<b>.dead), saturation = an energised island whose balancing set
        # cannot cover its demand. Runs written before WP8 have no dead flag: all unserved power
        # then counts as blackout (``basis``).
        any_mask = np.zeros(self.n, dtype=bool)
        masks = {
            "blackout": np.zeros(self.n, dtype=bool),
            "saturation": np.zeros(self.n, dtype=bool),
        }
        by_bus: dict[str, dict[str, dict[str, float]]] = {"blackout": {}, "saturation": {}}
        has_flag = False
        for b, info in self.buses.items():
            x = self.col(f"bus.{b}.unserved_w")
            if x is None:
                continue
            d = self.col(f"bus.{b}.dead")
            has_flag = has_flag or d is not None
            dead = d > 0.5 if d is not None else np.ones(self.n, dtype=bool)
            mask = x > self.cfg.slack_tol_pu * info["s_base_va"]
            any_mask |= mask
            for cond, sel in (("blackout", dead), ("saturation", ~dead)):
                m = mask & sel
                masks[cond] |= m
                n_ev, run = self._runs(m)
                if n_ev:
                    by_bus[cond][b] = {
                        "kwh": self._e(np.where(sel, x, 0.0)),
                        "events": n_ev,
                        "max_duration_s": run * self.dt_s,
                    }
        out["unserved_duration_s"] = float(np.sum(any_mask)) * self.dt_s
        for cond in ("blackout", "saturation"):
            n_ev, run = self._runs(masks[cond])
            out[cond] = {
                "events": n_ev,
                "max_duration_s": run * self.dt_s,
                "duration_s": float(np.sum(masks[cond])) * self.dt_s,
                "by_bus": by_bus[cond],
            }
        out["blackout"]["basis"] = "dead islands" if has_flag else "all unserved (no dead flag)"
        loads = {}
        for u in by_cat.get("consumer", []):
            x = self.col(f"unit.{u['name']}.P_unserved_W")
            if x is not None:
                loads[u["name"]] = {"unserved_kwh": self._e(x)}
        out["loads"] = loads
        for key, ch in (("clipped_kwh", "clipped_power_w"), ("curtailed_kwh", "curtailed_power_w")):
            x = self.col(f"system.{ch}")
            if x is not None:
                out[key] = self._e(x)
        clipped = {}
        for u in self.units:
            x = self.col(f"unit.{u['name']}.P_clipped_W")
            if x is not None:
                clipped[u["name"]] = {"kwh": self._e(x)}
        out["clipped"] = clipped
        return out

    def _grid(self):
        res = {}
        dc = {}
        tol = self.cfg.dc_link_tol_pu
        links = self.dc_links()
        for b in self.buses:
            r = self.col(f"bus.{b}.p_residual_pu")
            if r is not None:
                res[b] = {"max_abs_residual_pu": float(np.max(np.abs(r)))}
            v = self.col(f"bus.{b}.v_pu")
            if v is not None and b in links:
                dev = np.abs(v - 1.0)
                dc[b] = {
                    "max_abs_v_dev_pu": float(np.max(dev)),
                    "time_outside_tol_s": float(np.sum(dev > tol)) * self.dt_s,
                }
        overall = max((e["max_abs_residual_pu"] for e in res.values()), default=None)
        return {"max_abs_residual_pu": overall, "by_bus": res, "dc": dc, "dc_link_tol_pu": tol}

    def dc_links(self) -> list[str]:
        """DC links: DC buses with a converter port and no producer or storage port (the bus of a
        fuel cell or a battery follows its source voltage and is not a DC link)."""
        conv: set[str] = set()
        src: set[str] = set()
        for u in self.units:
            buses = set(u["ports"].values())
            if u["category"] == "converter":
                conv |= buses
            elif u["category"] in ("producer", "storage"):
                src |= buses
        return [b for b, info in self.buses.items() if info["kind"] == "DC" and b in conv - src]

    def _compliance(self, p_out):
        limits: dict[str, dict[str, float]] = {}
        for u in self.units:
            prefix = f"unit.{u['name']}.flag_"
            flags = {}
            for c in self.cols:
                if c.startswith(prefix):
                    x = self.col(c)
                    if x is not None:
                        flags[c.rsplit(".", 1)[1] + "_s"] = float(np.sum(x > 0.5)) * self.dt_s
            if flags:
                limits[u["name"]] = flags
        ramp: dict[str, dict[str, float]] = {}
        for u in self.units:
            r = u.get("ratings", {})
            rate = r.get("ramp_w_per_s")
            port = r.get("rating_port")
            if not rate or port is None:
                continue
            p = self.col(f"unit.{u['name']}.{port}.P_W")
            if p is None or self.n < 2:
                continue
            ratio = np.abs(np.diff(-p)) / (rate * self.dt_s)
            lc = self.col(f"unit.{u['name']}.lc_state")
            running = np.ones(self.n - 1, dtype=bool)
            if lc is not None:
                running = (lc[1:] == LC_RUN) & (lc[:-1] == LC_RUN)
            ratio = np.where(running, ratio, 0.0)
            over = ratio > 1.0 + 1e-9
            n_ev, _ = self._runs(over)
            ramp[u["name"]] = {
                "events": n_ev,
                "time_s": float(np.sum(over)) * self.dt_s,
                "max_ratio": float(np.max(ratio)) if len(ratio) else 0.0,
            }
        out: dict[str, Any] = {"limits": limits, "ramp": ramp}
        res = self.col("system.reserve_w")
        if res is not None:
            target = self.cfg.reserve_target_w
            out["reserve"] = {
                "min_w": float(np.min(res)),
                "target_w": target,
                "below_target_s": (
                    float(np.sum(res < target)) * self.dt_s if target is not None else None
                ),
            }
        return out

    def _storage(self, units, T):
        out = {}
        w = self.cfg.weights
        for u in units:
            name = u["name"]
            r = u.get("ratings", {})
            p = self._p_out(u)
            entry: dict[str, Any] = {}
            if p is not None:
                entry["throughput_kwh"] = self._e(np.abs(p))
            i = self.col(f"unit.{name}.I_b_A")
            q = r.get("q_nom_ah")
            if i is not None:
                ah = float(np.sum(np.abs(i))) * self.dt_s / 3600.0
                entry["throughput_ah"] = ah
                if q:
                    entry["efc"] = ah / (2.0 * q)
                    c_rate = np.abs(i) / r.get("i_1c_a", q)
                    entry["mean_abs_c_rate"] = float(np.sum(c_rate)) * self.dt_s / T
                    entry["max_abs_c_rate"] = float(np.max(c_rate))
            soc = self.col(f"unit.{name}.soc")
            if soc is not None:
                entry.update(
                    soc_min=float(np.min(soc)),
                    soc_max=float(np.max(soc)),
                    soc_final=float(soc[-1]),
                    soc_dev_h=float(np.sum(np.abs(soc - self.cfg.soc_ref))) * self.dt_s / 3600.0,
                )
            soh = self.col(f"unit.{name}.soh")
            if soh is not None:
                entry["dsoh"] = float(soh[0] - soh[-1])
            if r.get("e_nom_wh"):
                entry["e_nom_kwh"] = r["e_nom_wh"] / 1000.0
                entry["e_nom_basis"] = r.get("e_nom_basis")
            if w is not None and "efc" in entry:
                entry["aging"] = (
                    w["alpha_cyc"] * entry["efc"] + w["alpha_rate"] * entry["mean_abs_c_rate"]
                )
            out[name] = entry
        return out

    def _fuel_cells(self, unit_kpis):
        out = {}
        w = self.cfg.weights
        for u in self.units:
            if u["type"] not in FC_TYPES:
                continue
            k = dict(unit_kpis.get(u["name"], {}))
            entry = {
                key: k.get(key)
                for key in ("h2_kg", "dv_v", "q_through_ah", "v_decay_v_per_ah", "phi_j", "k_eol")
            }
            entry["n_starts"] = k.get("n_starts")
            ke = self.col(f"unit.{u['name']}.k_eol")  # 1 at BoL, 0 at EoL
            entry["k_eol_used"] = float(ke[0] - ke[-1]) if ke is not None else None
            if (
                w is not None
                and entry["v_decay_v_per_ah"] is not None
                and entry["phi_j"] is not None
            ):
                entry["degrad"] = (
                    w["beta_v"] * entry["v_decay_v_per_ah"] + w["beta_j"] * entry["phi_j"]
                )
            out[u["name"]] = entry
        return out

    def _gensets(self, p_out, fuel):
        out = {}
        for u in self.units:
            if u["type"] not in GENSET_TYPES:
                continue
            name = u["name"]
            lc = self.col(f"unit.{name}.lc_state")
            p = p_out.get(name)
            entry: dict[str, Any] = {
                "energy_kwh": self._e(np.maximum(p, 0.0)) if p is not None else None,
                "fuel_kg": fuel["units"].get(name, {}).get("kg"),
            }
            if lc is not None:
                run = lc == LC_RUN
                entry["starts"] = int(np.sum(run[1:] & ~run[:-1]))
                entry["stops"] = int(np.sum(~run[1:] & run[:-1]))
                entry["running_h"] = float(np.sum(run)) * self.dt_s / 3600.0
                s_r = u.get("ratings", {}).get("s_rating_va")
                if p is not None and s_r and run.any():
                    entry["mean_load_pu"] = float(np.mean(p[run])) / s_r
            out[name] = entry
        return out

    def _pms(self, pms_kpis, events):
        out: dict[str, Any] = {}
        st = self.col("pms.state")
        if st is not None:
            out["time_in_state_s"] = {
                label: float(np.sum(st == code)) * self.dt_s for code, label in PMS_STATES.items()
            }
        if pms_kpis:
            for key in ("alarms", "timeouts", "rejected_commands", "role_rejections"):
                if key in pms_kpis:
                    out[key] = pms_kpis[key]
            if "gensets" in pms_kpis:
                out["gensets"] = pms_kpis["gensets"]
        if events is not None:
            rej = Counter(
                str(e.get("source", "timeline")) for e in events if e.get("accepted") is False
            )
            out["rejected_by_source"] = dict(sorted(rej.items()))
        return out

    def _costs(self, out):
        pr = self.cfg.prices
        if not pr:
            return None
        fuel_prices = pr.get("fuel_per_kg") or {}
        c_fuel = math.fsum(kg * fuel_prices.get(f, 0.0) for f, kg in out["fuel"]["by_fuel"].items())
        c_h2 = out["h2"]["total_kg"] * fuel_prices.get("hydrogen", 0.0)
        c_fc = 0.0
        if pr.get("fc_cost"):
            c_fc = math.fsum(
                pr["fc_cost"] * (e.get("k_eol_used") or 0.0) for e in out["fuel_cells"].values()
            )
        c_bat = 0.0
        if pr.get("bess_cost"):
            c_bat = math.fsum(
                pr["bess_cost"] * (e.get("dsoh") or 0.0) / (1.0 - pr.get("soh_eol", 0.8))
                for e in out["storage"].values()
            )
        return {
            "fuel": c_fuel,
            "h2": c_h2,
            "fc_degradation": c_fc,
            "bess_degradation": c_bat,
            "total": c_fuel + c_h2 + c_fc + c_bat,
        }


def from_run(run_dir: Path | str, cfg: KpiConfig | None = None) -> dict[str, Any]:
    """KPI book recomputed from a written run folder (``run.json`` and the time series)."""
    from mcpowersimpy.io.writers import read_timeseries

    run_dir = Path(run_dir)
    rec = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    df = read_timeseries(run_dir / (rec["logging"].get("file") or "timeseries.parquet"))
    dt = float(rec["runtime"]["dt_s"]) * int(rec["logging"].get("decimation", 1) or 1)
    if cfg is None:
        cfg = KpiConfig(slack_tol_pu=float(rec["runtime"]["solver"].get("slack_tol_pu", 1e-8)))
    buses = rec.get("buses") or {}
    if not buses:  # record version 1: kinds from the channel names (bases unknown)
        names = {c.split(".")[1] for c in df.columns if c.startswith("bus.")}
        buses = {
            b: {"kind": "AC" if f"bus.{b}.f_pu" in df.columns else "DC", "s_base_va": math.nan}
            for b in names
        }
    book = KpiBook(rec.get("units", []), buses, cfg, dt, len(df), list(df.columns))
    if book.cols:
        book.data[:, :] = df[book.cols].to_numpy(dtype=float)
    book.n = len(df)
    result = book.result(
        rec.get("kpis", {}).get("units"), rec.get("kpis", {}).get("pms"), rec.get("events")
    )
    result["recomputed"] = {
        "from": "run folder",
        "decimation": int(rec["logging"].get("decimation", 1) or 1),
        "profile": rec["logging"].get("profile"),
        "exact": rec["logging"].get("profile") == "full"
        and int(rec["logging"].get("decimation", 1) or 1) == 1,
    }
    return result

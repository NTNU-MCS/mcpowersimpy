"""Generic rule-based EEMS: genset peak shaving and low-load recharge (WP8, EEMS API 1.1).

``GensetPeakShaving`` is configured by unit lists, not by role names: each group names the
gensets it watches and the BESS converters it may command, so the same strategy runs on one
chain or on several sides (D4.2 Ch. 7: "for scale-up studies the EEMS operates unchanged"). It
issues power references only; the PMS keeps sole authority over genset start and stop, breakers
and ties (D4.2 Ch. 7), and it has no ride-through logic of its own.

Per EEMS run and group, from ``io.observe()`` (last committed step; status of the present step):

    R   = sum of rating_w of the online watched gensets          (online rating, W; online:
          RUN at this and at the previous EEMS run, so R and P_g describe the same set)
    P_g = sum of the power delivered by them at their terminals  (W)
    l   = P_g / R                                                (genset loading, pu)
    P_b = sum of the power delivered by the group's converters at their output ports (W;
          negative while charging)

Peak shaving (discharge), active when l > start_pu, held while the new reference stays > 0:

    P*  = clip(P_b + gain (P_g - target_pu R), 0, sum_i P_dis,i)

Recharge, when not shaving and no watched genset is starting or stopping (lifecycle PRECHARGE,
READY or STOPPING), active when l < below_pu, held while the new charge stays > 0:

    P_c* = clip(-P_b + gain (target_pu,rc R - P_g), 0, sum_i P_chg,i)

with the converter windows, for converter i with output rating S_i (``rating_w``) and the
storage units on its input bus (SoC s_i: the lowest for discharge, the highest for charge):

    P_dis,i = min(-p_min_w(conv, out), eta_assumed (-p_min_w(storage)))   if s_i > min_support
    P_chg,i = min(p_max_w(conv, out), p_max_w(storage), p_max_pu S_i,
                  k_soc (soc_target - s_i) S_i)                           if s_i < min(soc_target,
                                                                          max_charge)

and zero otherwise. With ``load_ramp_pu_per_s`` = r, the reference is kept at or above
P_b - r R T_eems, so the strategy moves load onto the gensets (less discharge, more charge) at
most at the rate r R (a release then continues as a discharge after shaving has ended).
``gain`` < 1 avoids the sign alternation caused by the chain loss (1 W more at
the converter output moves the genset output by about 1 / eta_chain W). The group reference is
split over the converters in proportion to their windows (``share: headroom``) or equally with
the excess passed on (``share: equal``), and sent as ``p_out`` (pu on the S_base of the output
bus). A converter without a reference returns to its configured mode at the next EEMS run (for
example a Vdc backup role).

Hold-off: while any unit of ``hold_off_units`` is not in RUN, no reference is issued at all, so
the configured roles and the PMS rules act alone (for example a ride-through interlock after a
converter trip). A group with no online genset, or without running converters, is idle.

Logged per group ``<group>.load_pu``, ``<group>.p_ref_w`` (positive: discharge) and
``<group>.mode`` (1 shaving, -1 recharge, 0 idle). Module page:
``docs/modules/genset_peak_shaving.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mcpowersimpy.control.eems.api import EemsStrategy, Observation, UnitObs

_RUN = "RUN"
_CHANGING = ("PRECHARGE", "READY", "STOPPING")  # a genset starting or stopping


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class GroupSpec(_Cfg):
    """One watched genset set and the BESS converters that may shave its load."""

    name: str = Field(min_length=1)
    gensets: list[str] = Field(min_length=1)
    bess_converters: list[str] = Field(min_length=1)
    # Storage units behind the converters; None: every storage unit on a converter's input bus.
    batteries: list[str] | None = None


class ShavingSpec(_Cfg):
    enabled: bool = True
    start_pu: float = Field(0.85, gt=0.0)
    target_pu: float = Field(0.80, gt=0.0)
    gain: float = Field(0.8, gt=0.0, le=1.0)


class RechargeSpec(_Cfg):
    enabled: bool = True
    below_pu: float = Field(0.60, ge=0.0)
    target_pu: float = Field(0.65, ge=0.0)
    soc_target: float = Field(0.60, gt=0.0, lt=1.0)
    p_max_pu: float = Field(0.2, ge=0.0)  # on the converter rating
    k_soc: float = Field(10.0, ge=0.0)  # pu of the converter rating per unit SoC error


class SocSpec(_Cfg):
    min_support: float = Field(0.30, ge=0.0, lt=1.0)
    max_charge: float = Field(0.78, gt=0.0, le=1.0)


class PeakShavingConfig(_Cfg):
    """``supervisor.config`` of ``GensetPeakShaving`` (strict)."""

    groups: list[GroupSpec] = Field(min_length=1)
    shaving: ShavingSpec = Field(default_factory=ShavingSpec)
    recharge: RechargeSpec = Field(default_factory=RechargeSpec)
    soc: SocSpec = Field(default_factory=SocSpec)
    share: Literal["headroom", "equal"] = "headroom"
    eta_assumed: float = Field(0.9, gt=0.0, le=1.0)  # converter efficiency for the storage window
    # Largest rate at which the strategy moves load onto the gensets (release of discharge or
    # increase of charge), pu of the online rating per second; None: no limit.
    load_ramp_pu_per_s: float | None = Field(None, gt=0.0)
    hold_off_units: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check(self) -> PeakShavingConfig:
        if self.shaving.target_pu > self.shaving.start_pu:
            raise ValueError("shaving.target_pu must not exceed shaving.start_pu")
        if self.recharge.target_pu < self.recharge.below_pu:
            raise ValueError("recharge.target_pu must not be below recharge.below_pu")
        if self.recharge.target_pu > self.shaving.start_pu:
            raise ValueError("recharge.target_pu must not exceed shaving.start_pu")
        if self.soc.min_support >= self.soc.max_charge:
            raise ValueError("soc.min_support must be below soc.max_charge")
        names = [g.name for g in self.groups]
        if len(set(names)) != len(names):
            raise ValueError("group names must be unique")
        convs = [c for g in self.groups for c in g.bess_converters]
        if len(set(convs)) != len(convs):
            raise ValueError("a BESS converter may belong to one group only")
        return self


@dataclass
class _GroupState:
    shaving: bool = False
    charging: bool = False
    batteries: dict[str, list[str]] = field(default_factory=dict)


def _delivered_w(u: UnitObs) -> float:
    """Power delivered at the output port (W; port sign: negative port power is delivery)."""
    if u.output_port is None:
        return -sum(p.p_w for p in u.ports.values())
    return -u.ports[u.output_port].p_w


def _split(total: float, caps: list[float], share: str) -> list[float]:
    """Split ``total`` (0 <= total <= sum(caps)) over windows ``caps``."""
    s = sum(caps)
    if total <= 0.0 or s <= 0.0:
        return [0.0] * len(caps)
    if share == "headroom":
        return [total * c / s for c in caps]
    out = [0.0] * len(caps)
    left = total
    open_ = [i for i, c in enumerate(caps) if c > 0.0]
    while left > 1e-9 and open_:
        each = left / len(open_)
        nxt = []
        for i in open_:
            add = min(each, caps[i] - out[i])
            out[i] += add
            left -= add
            if caps[i] - out[i] > 1e-9:
                nxt.append(i)
        open_ = nxt
    return out


class GensetPeakShaving(EemsStrategy):
    """Genset peak shaving and low-load recharge by BESS converters, configured by unit lists
    (rule-based baseline; equations in the module docstring)."""

    config_model = PeakShavingConfig

    def __init__(self, config: PeakShavingConfig, io: object) -> None:
        super().__init__(config, io)  # type: ignore[arg-type]
        names = self.io.roles.names
        listed = [
            *config.hold_off_units,
            *(n for g in config.groups for n in (*g.gensets, *g.bess_converters)),
            *(n for g in config.groups for n in (g.batteries or [])),
        ]
        missing = sorted({n for n in listed if n not in names})
        if missing:
            raise ValueError(f"GensetPeakShaving: unknown units {missing}")
        self.state = {g.name: _GroupState() for g in config.groups}
        self._prev_run: set[str] = set()

    # -- helpers ----------------------------------------------------------------------------------

    def _batteries(self, g: GroupSpec, obs: Observation, st: _GroupState) -> dict[str, list[str]]:
        if st.batteries:
            return st.batteries
        out: dict[str, list[str]] = {}
        for c in g.bess_converters:
            cu = obs.units[c]
            in_buses = {p.bus for n, p in cu.ports.items() if n != cu.output_port}
            found = [
                u.name
                for u in obs.units.values()
                if u.category == "storage"
                and (g.batteries is None or u.name in g.batteries)
                and any(p.bus in in_buses for p in u.ports.values())
            ]
            if not found:
                raise ValueError(f"GensetPeakShaving: no storage unit on the input of '{c}'")
            out[c] = found
        st.batteries = out
        return out

    def _windows(
        self, obs: Observation, convs: list[str], bats: Mapping[str, list[str]]
    ) -> tuple[list[float], list[float]]:
        c = self.config
        dis: list[float] = []
        chg: list[float] = []
        soc_hi = min(c.recharge.soc_target, c.soc.max_charge)
        for name in convs:
            u = obs.units[name]
            lo, hi = u.capability.get(u.output_port or "", (0.0, 0.0))
            socs = [obs.units[b].soc for b in bats[name]]
            if any(s is None for s in socs):
                dis.append(0.0)
                chg.append(0.0)
                continue
            caps = [w for b in bats[name] for w in obs.units[b].capability.values()]
            b_dis = sum(max(0.0, -w[0]) for w in caps)
            b_chg = sum(max(0.0, w[1]) for w in caps)
            s_min, s_max = min(socs), max(socs)  # type: ignore[type-var]
            d = 0.0
            if s_min > c.soc.min_support:
                d = max(0.0, min(-lo, c.eta_assumed * b_dis))
            dis.append(d)
            q = 0.0
            if c.recharge.enabled and s_max < soc_hi:
                rating = u.rating_w or 0.0
                q = max(
                    0.0,
                    min(
                        hi,
                        b_chg,
                        c.recharge.p_max_pu * rating,
                        c.recharge.k_soc * (c.recharge.soc_target - s_max) * rating,
                    ),
                )
            chg.append(q)
        return dis, chg

    # -- strategy ---------------------------------------------------------------------------------

    def step(self, t_s: float) -> Mapping[str, float]:
        c = self.config
        obs = self.io.observe()
        metrics: dict[str, float] = {}
        hold = obs.k == 0 or any(obs.units[n].state != _RUN for n in c.hold_off_units)
        running = {n for n, u in obs.units.items() if u.state == _RUN}
        prev, self._prev_run = self._prev_run, running
        t_eems = self.io.rates.eems_period_s
        for g in c.groups:
            st = self.state[g.name]
            # Online: RUN now and at the previous EEMS run, so that the rating and the measured
            # power (last committed row) describe the same set of gensets.
            online = [n for n in g.gensets if n in running and n in prev]
            convs = [n for n in g.bess_converters if obs.units[n].state == _RUN]
            rating = sum(obs.units[n].rating_w or 0.0 for n in online)
            p_g = sum(_delivered_w(obs.units[n]) for n in online)
            load = p_g / rating if rating > 0.0 else 0.0
            p_ref = 0.0
            mode = 0.0
            if hold or not online or not convs or rating <= 0.0:
                st.shaving = st.charging = False
            else:
                bats = self._batteries(g, obs, st)
                p_b = sum(_delivered_w(obs.units[n]) for n in convs)
                dis, chg = self._windows(obs, convs, bats)
                sh, rc = c.shaving, c.recharge
                if sh.enabled and (st.shaving or load > sh.start_pu):
                    want = p_b + sh.gain * (p_g - sh.target_pu * rating)
                    p_ref = min(max(want, 0.0), sum(dis))
                    st.shaving = want > 0.0 and p_ref > 0.0
                    st.charging = False
                # No charging while a watched genset starts or stops (the PMS changes the set).
                changing = any(obs.units[n].state in _CHANGING for n in g.gensets)
                if not st.shaving:
                    p_ref = 0.0
                    if rc.enabled and not changing and (st.charging or load < rc.below_pu):
                        want = -p_b + sh.gain * (rc.target_pu * rating - p_g)
                        q = min(max(want, 0.0), sum(chg))
                        st.charging = q > 0.0
                        p_ref = -q
                    else:
                        st.charging = False
                if c.load_ramp_pu_per_s is not None:
                    # Load moved onto the gensets (less discharge, more charge) per EEMS period.
                    floor = p_b - c.load_ramp_pu_per_s * rating * t_eems
                    if p_ref < floor:
                        p_ref = min(floor, sum(dis)) if floor > 0.0 else floor
                        if p_ref < 0.0:
                            p_ref = max(p_ref, -sum(chg)) if st.charging else 0.0
                if p_ref > 0.0:
                    parts, mode = _split(p_ref, dis, c.share), 1.0
                elif p_ref < 0.0:
                    parts, mode = [-x for x in _split(-p_ref, chg, c.share)], -1.0
                else:
                    parts = []
                for name, p in zip(convs, parts, strict=False):
                    if p == 0.0:
                        continue  # no window: the converter keeps its configured mode
                    u = obs.units[name]
                    s_out = obs.buses[u.ports[u.output_port].bus].base.s_base_va  # type: ignore[index]
                    self.io.refs.p_out(name, p / s_out)
            metrics[f"{g.name}.load_pu"] = load
            metrics[f"{g.name}.p_ref_w"] = p_ref
            metrics[f"{g.name}.mode"] = mode
        return metrics

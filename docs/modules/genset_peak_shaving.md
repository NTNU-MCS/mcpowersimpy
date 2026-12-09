# Generic rule-based EEMS: genset peak shaving (`GensetPeakShaving`)

Module: `mcpowersimpy.control.eems.strategies.peak_shaving` (WP8). Built-in strategy on the EEMS
API 1.1 (`docs/modules/eems_api.md`), registered as `supervisor.type: GensetPeakShaving`.

## Purpose and scope

A rule-based baseline that shaves the load of a set of gensets with battery energy and recharges
the batteries at low load, configured by unit lists instead of fixed role names. The same
strategy therefore runs on one power chain (the SST vessel) and on several sides of a larger
plant (the scale-up exemplar), as D4.2 Ch. 7 requires ("for scale-up studies the EEMS operates
unchanged; only scenario YAMLs, maps, and ratings differ").

Following D4.2 Ch. 7, the strategy issues power references only. The PMS keeps sole authority
over genset start and stop, breakers and ties, and protection and ride-through rules stay PMS
rules: the strategy calls neither `io.pms` nor any breaker or tie command. Optimised strategies
(for example linear-programming EEMS) belong to T4.4 and come as plugins.

## Inputs

Per EEMS run and group, from `io.observe()` (measured quantities of the last committed step;
status of the present step):

| Symbol | Quantity |
|---|---|
| R | sum of `rating_w` of the online watched gensets (online: lifecycle RUN at this and at the previous EEMS run, so that R and P_g describe the same set of gensets) |
| P_g | power delivered by the online watched gensets at their terminals |
| l = P_g / R | genset loading (pu of the online rating; the measure of the genset PMS, Thorat, Skjetne and Osen 2021) |
| P_b | power delivered by the group's BESS converters at their output ports (negative while charging) |
| s_i | SoC of the storage units on the input bus of converter i (the lowest for discharge, the highest for charge) |

## Rules

Peak shaving (discharge), active when l > `start_pu`, held while the new reference stays above
zero:

    P* = clip(P_b + g (P_g - l_t R), 0, sum_i P_dis,i)

with g = `gain` and l_t = `shaving.target_pu`. Recharge, when not shaving and no watched genset is
starting or stopping (lifecycle PRECHARGE, READY or STOPPING), active when l < `below_pu`, held
while the new charge stays above zero:

    P_c* = clip(-P_b + g (l_rc R - P_g), 0, sum_i P_chg,i)

with l_rc = `recharge.target_pu`. The windows of converter i (output rating S_i = `rating_w`):

    P_dis,i = min(-p_min_w(conv, out), eta_a (-p_min_w(storage)))     if s_i > min_support, else 0
    P_chg,i = min(p_max_w(conv, out), p_max_w(storage), p_max_pu S_i,
                  k_soc (soc_target - s_i) S_i)                      if s_i < min(soc_target,
                                                                      max_charge), else 0

with eta_a = `eta_assumed` (the converter efficiency assumed to map the storage window to the
output). The feedback acts on the measured genset output. One watt more at the converter output
moves the genset output by about 1 / eta_chain W, so the error per EEMS period falls by the factor
1 - g / eta_chain; g < 1 avoids the sign alternation of a deadbeat gain.

With `load_ramp_pu_per_s` = r the reference is kept at or above P_b - r R T_eems: the strategy
moves load back onto the gensets (less discharge, more charge) at most at r R per second, and a
release then continues as a discharge after shaving has ended. This matters where the gensets are
ramp-limited and the online set changes (the scale-up: 1 MW/s per genset).

Allocation over the group's converters: in proportion to their windows (`share: headroom`) or
equally with the excess passed on (`share: equal`). Each converter receives `p_out` (pu on the
S_base of its output bus). A converter without a reference returns to its configured mode at the
next EEMS run, for example a Vdc backup role behind the DAB.

Hold-off: while any unit of `hold_off_units` is not in RUN, no reference is issued, so the
configured roles and the PMS rules act alone. In the scale-up exemplar the AFEs are listed: after
an AFE trip the degraded ride-through (PMS interlocks: LVDC tie open, DAB to Vdc on MVDC, BESS
converter balancing LVDC) acts exactly as without the EEMS.

## Parameters

| Key | Default | Meaning |
|---|---|---|
| `groups[]` | required | `name`, `gensets` (watched), `bess_converters` (commanded), `batteries` (None: every storage unit on a converter's input bus) |
| `shaving` | `enabled` true, `start_pu` 0.85, `target_pu` 0.80, `gain` 0.8 | target <= start |
| `recharge` | `enabled` true, `below_pu` 0.60, `target_pu` 0.65, `soc_target` 0.60, `p_max_pu` 0.2, `k_soc` 10 | below <= target <= shaving start |
| `soc` | `min_support` 0.30, `max_charge` 0.78 | min_support < max_charge |
| `share` | `headroom` | or `equal` |
| `eta_assumed` | 0.9 | storage window mapped to the converter output |
| `load_ramp_pu_per_s` | None | rate limit of the load moved onto the gensets |
| `hold_off_units` | [] | no reference while any of them is not in RUN |

The configuration is strict (unknown keys rejected); unknown unit names are an error at start.
A converter belongs to one group only.

Logged per group: `supervisor.<group>.load_pu` (l), `supervisor.<group>.p_ref_w` (P*, positive
for discharge) and `supervisor.<group>.mode` (1 shaving or release, -1 recharge, 0 idle).

## Interaction with the PMS

- Genset start/stop stays with the genset PMS (`docs/modules/genset_pms.md`). The online-set
  method decides on the delivered genset power, so shaving lowers the load the PMS sees: a
  shaving start level below the PMS start bound (gamma) defers a genset start while the battery
  window lasts. The scale-up results show the consequence (`docs/verification/wp8_generic_eems.md`).
- No charge reference is issued while a watched genset starts or stops.
- Breakers, ties, interlocks and ride-through rules belong to the PMS; `hold_off_units` makes the
  strategy step aside while they act.

## Examples

- `scenarios/examples/sst_vessel/sst_vessel_c2_generic_eems.yaml`: the C2 plant with this strategy
  (cross-check against the legacy `RuleBasedPmsEems`).
- `scenarios/examples/scale_up/scale_up_eems.yaml` (one group, four gensets, both BESS converters)
  and `scale_up_split_eems.yaml` (one group per side).

## Verification

`tests/unit/test_peak_shaving.py` (hand calculations: shaving reference, hysteresis and release,
recharge limited by the target and by k_soc, SoC gates, storage window, headroom and equal split,
hold-off, online consistency, load ramp, configuration checks);
`tests/integration/test_peak_shaving_chain.py` (full SST chain: genset held at the target to 1e-6
pu after a load step, release to the Vdc backup role, terminal closure);
`tests/system/test_scale_up.py` (EEMS variants verified; degraded ride-through with the EEMS
equal to the hand values without it); `docs/verification/wp8_generic_eems.md`.

## References

- STEESMAT D4.2, Ch. 7 (PMS/EEMS functional interface) and Ch. 8 (paired runs).
- L. Thorat, R. Skjetne, O. L. Osen, "Genset scheduling in a redundant electric power system for
  an offshore vessel using mixed integer linear programming", J. Offshore Mech. Arct. Eng. 143(6)
  (2021) 061401, doi:10.1115/1.4050643 (load of the online gensets on their ratings).

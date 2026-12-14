# Generic rule-based EEMS on the SST vessel and the scale-up exemplar

`GensetPeakShaving` (`docs/modules/genset_peak_shaving.md`) runs unchanged on the SST vessel (one
chain) and on the two-sided scale-up exemplar, configured only by unit lists in the scenario
(D4.2 Ch. 7: "for scale-up studies, the EEMS operates unchanged; only scenario YAMLs, maps, and
ratings differ"). This page compares each EEMS case with its base (the paired runs
`sst_vessel` vs `sst_vessel_eems` and `scale_up` vs `scale_up_eems` of the CI recipe, and the split
variant) and states the reasons for the differences, each backed by the numbers of the runs. All
runs: dt = 1 s, verified (`verify_run`: no unserved or curtailed energy, residual <= 1e-3 pu,
terminal closure <= 1e-8), no rejected EEMS command. The loss totals include the
charge-efficiency loss of the battery (booked since WP8).

**What the strategy is and is not.** `GensetPeakShaving` is a rule-based baseline. It
demonstrates D4.2 Ch. 7: the same code runs on one chain and on two sides, configured by unit
lists, with references only and the PMS in charge of genset start/stop. It is not a fuel-saving
strategy. On these SFOC curves it costs fuel against no EEMS: SST vessel +0.22 %, scale-up
+0.034 % (base) and +0.021 % (split). In the scale-up it raises the peak loading of the online
gensets (0.910 against 0.880) because it defers the second genset start. The reasons, with
numbers, are in Sections 1 and 2. Miyazaki et al. (2016) show that a storage device saves fuel
only through the concavity of the fuel-rate curve between the discharge and charge points, and
that the largest savings need generator disconnection (the storage carries the load with the
genset off); a monotonically falling SFOC curve with one genset online leaves no such saving.
Savings need genset disconnection or optimisation (for example over the forecast mission), which
is the scope of T4.4 (strategic loading and optimised strategies are planned as plugins, v1.1 or
T4.4). The D4.2 Ch. 8 targets (10 to 20 % energy-efficiency gain, 5 to 10 % lifetime improvement)
are assessed there with optimised strategies; this page is the evidence-based statement of
verification item 6 for the rule-based EEMS.

All EEMS cases pass `verify_run` without any declaration: zero unserved and curtailed energy
(`scale_up_eems`: 1.2e-13 kWh, the solver residue), so no shortfall is declared. Before the
genset offload ramp of WP8, `scale_up_eems` booked 0.93 Wh unserved at one PMS offload step; that
was the reason for the ramp.

## 1. SST vessel: without and with the generic EEMS

`sst_vessel.yaml` (no BESS, no EEMS: the genset follows the load) and `sst_vessel_eems.yaml`
(same plant and loads plus an LVDC BESS, its DC/DC converter and `GensetPeakShaving`: start =
target 0.78, recharge below 0.70 up to 0.70 towards SoC 0.5, support down to SoC 0.25, charge up
to 0.78, charge power 0.2 of the 1 MW converter rating, k 10). Genset loading on the 1 MVA
rating, 6 h at 1 s.

| KPI | `sst_vessel` | `sst_vessel_eems` |
|---|---|---|
| Genset loading max | 0.9891 | 0.7805 |
| P99 / P95 / P90 | 0.9706 / 0.8616 / 0.8400 | 0.7805 / 0.7802 / 0.7801 |
| P50 | 0.7454 | 0.7454 |
| SoC min / max / final | n/a | 0.40939 / 0.5 / 0.49980 |
| BESS discharge / charge at the battery (kWh) | 0 | 89.94 / 92.51 |
| Throughput (kWh), (Ah) | 0 | 182.44, 230.41 |
| EFC (Ah basis) | 0 | 0.09143 |
| Mean / max abs C-rate (1/h) | 0 | 0.03048 / 0.2039 |
| Genset terminal energy (kWh) | 4075.694 | 4080.211 |
| Specific fuel (g per terminal kWh) | 222.064 | 222.308 |
| Fuel (kg) | 905.0652 | 907.0636 |
| SoC-corrected prime energy (kWh) | 4075.6945 | 4080.4179 |

Strategy: shaving 5402 s (88.5 kWh at LVDC), recharge 3379 s (94.7 kWh). The genset peak falls
from 0.989 to 0.781 pu (0.78 plus the one-step lag of the measured loading), which is the purpose
of peak shaving here. BESS aging proxy (D4.2 Ch. 8, Aging = alpha_cyc EFC + alpha_rate mean abs
C-rate): positive with the EEMS and zero without a battery, so the D4.2 lifetime gain is not
defined for this pair (`compare` reports it as None). The SoH law is not enabled (dSoH 0).

Reasons for the differences (EEMS minus no EEMS):

1. **Energy (+4.517 kWh at the genset terminals, +1.003 kg).** The BESS path costs energy: DC/DC
   converter 3.671 kWh and battery 2.778 kWh (ohmic and the charge-efficiency loss
   (1 - eta_c)). Lower peaks reduce the quadratic losses between genset and loads
   (transformer -0.581, AFE -1.139, DAB -0.005 kWh). Net +4.725 kWh of losses downstream of the
   genset terminals, less 0.206 kWh released from the battery (end SoC 0.4998).
2. **Specific fuel (+0.244 g/kWh, +0.995 kg).** The SFOC curve of record (Sørensen et al. 2017,
   per-unit shape) falls monotonically up to the engine rating (206.6 g/kWh at 0.75 pu, 202.3 at
   0.875 pu of the 1.1 MW engine). Lowering the genset in the peaks and raising it during the
   recharge moves energy from efficient high-load points to less efficient lower-load points;
   the lower generator loss (-1.744 kWh) does not offset it.
3. **One-step lag.** The strategy reads the last committed row; on this profile the lag is
   visible only in the peak (0.7805 instead of 0.78).

Decomposition of the fuel difference (+1.9984 kg): energy 4.517 kWh x 222.064 g/kWh = 1.0030 kg,
specific fuel 4080.211 kWh x 0.244 g/kWh = 0.9953 kg. Peak shaving on a monotonically falling
SFOC curve does not save fuel; it lowers the genset peak.

## 2. Scale-up exemplar: base and split, without and with the EEMS

`scale_up_eems.yaml` (one group: four gensets, both BESS converters; the MVAC tie is closed) and
`scale_up_split_eems.yaml` (one group per side), overlays of `scale_up.yaml` and
`scale_up_split.yaml`. Thresholds on the online genset rating (3.0 MW per genset): shaving above
0.75 to 0.72 (below the online-set start bound gamma 0.8 of the genset PMS), recharge below 0.55
up to 0.62 towards SoC 0.6 (the initial SoC), support down to 0.30, charge up to 0.75, load ramp
0.05 pu/s, hold-off on the AFEs. 3 h at 1 s; side B is equal to side A in the base cases (tied).

| KPI | Base | Base + EEMS | Split | Split + EEMS |
|---|---|---|---|---|
| Fuel (kg) | 3159.1765 | 3160.2453 | 3160.4648 | 3161.1391 |
| Difference | | +1.0688 (+0.034 %) | | +0.6743 (+0.021 %) |
| Genset terminal energy (kWh) | 13961.938 | 13975.522 | 13967.547 | 13979.211 |
| Specific fuel (g/kWh) | 226.2706 | 226.1272 | 226.2720 | 226.1314 |
| Losses, all stages (kWh) | 2280.39 | 2294.22 | 2286.25 | 2298.04 |
| SoC-corrected prime energy (kWh) | 14924.05 | 14937.67 | 14929.65 | 14941.36 |
| Second genset per side: start (s) | 1656 | 1779 | 1658 / 1655 | 1783 / 1777 |
| Second genset per side: stop (s) | 5696 | 5744 | 5701 / 5692 | 5750 / 5736 |
| Running hours, second genset per side (h) | 1.1181 | 1.0972 | 1.1189 / 1.1172 | 1.0978 / 1.0956 |
| Genset starts per side | 1 | 1 | 1 | 1 |
| Loading side A: P50 / P90 / P99 | 0.5945 / 0.6982 / 0.7055 | 0.5954 / 0.6989 / 0.7244 | 0.5916 / 0.6988 / 0.7054 | 0.5923 / 0.6994 / 0.7244 |
| Loading side A: max | 0.8803 | 0.9104 | 0.8792 | 0.9080 |
| SoC A min / final | 0.6 / 0.6 | 0.57185 / 0.59999 | 0.6 / 0.6 | 0.57127 / 0.59999 |
| Throughput per battery (kWh) | 0 | 86.50 | 0 | 88.27 / 86.38 |
| EFC per battery (Ah basis) | 0 | 0.02843 | 0 | 0.02901 / 0.02839 |
| Mean / max abs C-rate (1/h) | 0 / 0 | 0.01895 / 0.969 | 0 / 0 | 0.01934 / 0.969, 0.01893 / 0.969 |
| BESS aging proxy | 0 (battery idle) | > 0 | 0 (battery idle) | > 0 |
| Shaving / recharge (s) | | 171 / 2943 | | 174 / 2951 (A), 169 / 2931 (B) |

In the base files the batteries stay idle (the BESS converters are Vdc backups behind the DABs),
so the aging proxy is zero there and any EEMS use of the battery is pure added aging (the
D4.2 gain is not defined against a zero base). The maximum C-rate of 0.97 occurs in the shaving
window of the acceleration (the 1 C current limit is not reached).

Behaviour and reasons:

1. **Shaving acts in the acceleration only.** The transit needs two gensets per side (up to 4.24 MW
   per side at the genset terminals); one 1.5 MWh, 1.5 MW battery per side cannot replace the second genset. The
   strategy shaves when the single online genset per side passes 0.75 and so keeps the load the
   PMS sees below the online-set bound (0.8) for about 2 min: the second gensets start 123 s later
   (1779 s instead of 1656 s) and run 75 s less each.
2. **Binding limit during shaving.** In the acceleration the discharge reference reaches the
   strategy's window, 2 x 0.9 (`eta_assumed`) x the battery discharge window, 2.66 MW in total
   (battery and converter not limiting). The genset loading then rises to 0.91 before the PMS
   connects the second gensets at 1794 s (start delay 10 s, engine start 10 s, synchronisation
   5 s). The peak loading is therefore higher than in the base case (0.910 against 0.880): a
   shaving level below the PMS start bound defers the start into a steeper part of the load
   ramp. Reported, not tuned.
3. **Recharge.** After shaving, the strategy recharges at low load (2943 s, 90.6 kWh at LVDC)
   back to SoC 0.6; the stop of the second gensets comes 48 s later (5744 s) because the
   recharge raises the delivered genset power.
4. **Fuel (+1.0688 kg in the base).** Energy: +13.584 kWh at the genset terminals x 226.27 g/kWh
   = +3.074 kg (BESS path and DAB reverse losses; all-stage losses +13.82 kWh, of which the
   battery charge-efficiency loss 1.76 kWh); specific fuel: -0.1434 g/kWh x 13975.5 kWh = -2.004 kg (the
   recharge raises the load of the single genset per side from below 0.55 to 0.62 on the falling
   SFOC curve, and two gensets run 75 s less). Split: +2.639 kg and -1.966 kg, net +0.674 kg.
5. **Same strategy, other plant.** The only differences between the SST vessel and the scale-up
   configurations are the unit lists, the thresholds and the load ramp; no code differs.

The degraded configuration with the EEMS overlay (test only, `tests/system/test_scale_up.py`)
gives the hand values of the ride-through without the EEMS: the strategy releases both BESS
converters in the step of the AFE trip (`hold_off_units`), and the PMS rules act alone.

## 3. Reading

`GensetPeakShaving` is a rule-based baseline that demonstrates D4.2 Ch. 7, not a fuel-saving
strategy. On these missions it does not save fuel against no EEMS: +0.22 % on the SST vessel
and +0.02 to +0.03 % on the scale-up. It lowers the
genset peak on the SST vessel and defers genset starts on the scale-up. The losses of the battery
path and the falling SFOC curve outweigh the benefit of the deferred start. It also ages the
battery (from no battery on the SST vessel, from an idle battery on the scale-up).
This is the expected behaviour of a threshold rule on a monotonically falling SFOC curve with no
genset disconnection (Miyazaki et al. 2016) and the reference for the optimised strategies of
T4.4.

## References

- M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal, "Reduction of Fuel Consumption on Hybrid
  Marine Power Plants by Strategic Loading With Energy Storage Devices," IEEE Power and Energy
  Technology Systems Journal, 2016 (Eq. 5; concavity of the fuel-rate curve; generator
  disconnection).
- STEESMAT D4.2, Ch. 7 and Ch. 8.

Run time (development machine, single process): SST vessel 15 s, with EEMS 30.1 s; scale-up
34.9 s, with EEMS 44.3 s (measured with four runs in parallel).

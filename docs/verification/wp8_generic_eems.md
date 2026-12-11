# WP8: generic rule-based EEMS on the SST vessel and the scale-up exemplar

`GensetPeakShaving` (`docs/modules/genset_peak_shaving.md`) runs unchanged on the SST vessel (one
chain) and on the two-sided scale-up exemplar, configured only by unit lists in the scenario
(D4.2 Ch. 7: "for scale-up studies, the EEMS operates unchanged; only scenario YAMLs, maps, and
ratings differ"). This page compares each EEMS case with its base and states the reasons for the
differences, each backed by the numbers of the runs. All runs: dt = 1 s, verified
(`verify_run`: no unserved or curtailed energy, residual <= 1e-3 pu, terminal closure <= 1e-8),
no rejected EEMS command. Values at the WP8 close (regenerated after the battery charge-loss
booking and the canonical unit order of WP8): the loss totals include the charge-efficiency loss
of the battery; fuel, energies, SoC and loading are unchanged by those two changes at the
precision shown.

**What the strategy is and is not.** `GensetPeakShaving` is a rule-based baseline. It
demonstrates D4.2 Ch. 7: the same code runs on one chain and on two sides, configured by unit
lists, with references only and the PMS in charge of genset start/stop. It is not a fuel-saving
strategy. On these SFOC curves it costs fuel: C2 +0.15 % against the legacy rule, scale-up
+0.034 % (base) and +0.021 % (split) against no EEMS. In the scale-up it raises the peak loading
of the online gensets (0.910 against 0.880) because it defers the second genset start. The
reasons, with numbers, are in Sections 1 and 2. Miyazaki et al. (2016) show that a storage device
saves fuel only through the concavity of the fuel-rate curve between the discharge and charge
points, and that the largest savings need generator disconnection (the storage carries the load
with the genset off); a monotonically falling SFOC curve with one genset online leaves no such
saving (`docs/verification/wp7_v0_1_to_v1.md`, strategic loading in C3). Savings need genset
disconnection or optimisation (for example over the forecast mission), which is the scope of
T4.4. The D4.2 Ch. 8 targets (10 to 20 % energy-efficiency gain, 5 to 10 % lifetime improvement)
are assessed there with optimised strategies; this page is the evidence-based statement of
verification item 6 for the rule-based EEMS.

All EEMS cases pass `verify_run` without any declaration: zero unserved and curtailed energy
(`scale_up_eems`: 1.2e-13 kWh, the solver residue), so no shortfall is declared. Before the
genset offload ramp of WP8 commit (a1), `scale_up_eems` booked 0.93 Wh unserved at one PMS
offload step; that was the reason for the ramp.

## 1. SST vessel: C2 plant, legacy rule vs generic strategy

`sst_vessel_c2_bess_peak_shaving.yaml` (legacy `RuleBasedPmsEems`, the paired-run reference,
unchanged) and `sst_vessel_c2_generic_eems.yaml` (same plant and loads, `GensetPeakShaving` with
the C2 thresholds: start = target 0.78, recharge below 0.70 up to 0.70 towards SoC 0.5, support
down to SoC 0.25, charge up to 0.78, charge power 0.2 of the 1 MW converter rating, k 10). C1 (no
BESS) for reference. Genset loading on the 1 MVA rating, 6 h at 1 s.

| KPI | C1 | C2 legacy | C2 generic |
|---|---|---|---|
| Genset loading max | 0.9891 | 0.8177 | 0.7805 |
| P99 / P95 / P90 | 0.9706 / 0.8616 / 0.8400 | 0.8174 / 0.8159 / 0.8151 | 0.7805 / 0.7802 / 0.7801 |
| P50 | 0.7454 | 0.7454 | 0.7454 |
| SoC min / max / final | n/a | 0.45958 / 0.5 / 0.49999 | 0.40939 / 0.5 / 0.49980 |
| BESS discharge / charge at the battery (kWh) | 0 | 48.71 / 50.08 | 89.94 / 92.51 |
| Throughput (kWh), (Ah) | 0 | 98.79, 124.06 | 182.44, 230.41 |
| EFC (Ah basis) | 0 | 0.04923 | 0.09143 |
| Mean / max abs C-rate (1/h) | 0 | 0.01641 / 0.1980 | 0.03048 / 0.2039 |
| BESS aging proxy, ratio to C2 legacy | n/a | 1 | 1.857 |
| Genset terminal energy (kWh) | 4075.694 | 4078.273 | 4080.211 |
| Specific fuel (g per terminal kWh) | 222.064 | 222.080 | 222.308 |
| Fuel (kg) | 905.0652 | 905.7028 | 907.0636 |
| SoC-corrected prime energy (kWh) | 4075.6945 | 4078.2841 | 4080.4179 |

Generic strategy: shaving 5402 s (88.5 kWh at LVDC), recharge 3379 s (94.7 kWh).

BESS aging proxy (D4.2 Ch. 8): Aging = alpha_cyc EFC + alpha_rate mean abs C-rate. D4.2 gives no
weights (`compare --weights`). Both inputs are proportional to the Ah throughput over the same
mission (EFC = throughput / (2 Q_nom), mean abs C-rate = throughput / (Q_nom T)), so their ratio
generic / legacy is 1.857 for both and the aging proxy rises by 85.7 % for any weights
(Gain_BESS,life = -85.7 %). The SoH law is not enabled in these cases (dSoH 0).

Reasons for the differences (generic minus legacy):

1. **Loading measure.** The legacy rule caps the load demand summed over all buses (load
   references, without the chain losses) at 0.78 of the genset bus S_base; the genset terminal
   output then reaches 0.818 (the generator, transformer, AFE, DAB and inverter losses of about
   4.6 % on top). The generic strategy acts on the measured genset terminal output, so it holds
   the genset at 0.78 itself (max 0.7805, the one-step lag of the measurement).
2. **More battery energy.** Shaving 0.037 pu deeper needs 41.2 kWh more discharge and 42.4 kWh
   more charge; the SoC falls to 0.409 instead of 0.460.
3. **Energy (+1.938 kWh at the genset terminals, +0.430 kg).** The BESS path costs more (DC/DC
   converter +1.813 kWh; battery +1.405 kWh, of which ohmic 0.564 kWh and the charge-efficiency
   loss (1 - eta_c) 0.841 kWh, booked as a battery loss since WP8). Lower peaks reduce the
   quadratic losses upstream (generator -1.141, transformer -0.371, AFE -0.734 kWh). All-stage
   losses: 725.028 (legacy) and 726.021 kWh (generic), +0.993 kWh; net +1.938 kWh at the
   terminals with the stored-energy difference.
4. **Specific fuel (+0.228 g/kWh, +0.930 kg).** The SFOC curve of record (Sørensen et al. 2017,
   per-unit shape) falls monotonically up to the engine rating (206.6 g/kWh at 0.75 pu, 202.3 at
   0.875 pu of the 1.1 MW engine). Lowering the genset in the peaks and raising it during the
   recharge moves energy from efficient high-load points to less efficient lower-load points.
5. **One-step lag.** The generic strategy reads the last committed row, the legacy rule the load
   references of the present step (feed-forward). On this profile the difference is visible only
   in the peak (0.7805 instead of 0.78).

Decomposition of the fuel difference (+1.3608 kg): energy 1.938 kWh x 222.080 g/kWh = 0.4304 kg,
specific fuel 4080.211 kWh x 0.228 g/kWh = 0.9303 kg. Both strategies use slightly more fuel than
C1 (no BESS): peak shaving on a monotonically falling SFOC curve does not save fuel; it lowers the
genset peak (0.989 to 0.818 or 0.781 pu), which is its purpose here.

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
strategy. On these missions it does not save fuel: +0.15 % on the SST vessel
(versus the legacy rule) and +0.02 to +0.03 % on the scale-up (versus no EEMS). It lowers the
genset peak on the SST vessel and defers genset starts on the scale-up. The losses of the battery
path and the falling SFOC curve outweigh the benefit of the deferred start. It also ages the
battery more (C2: aging proxy x 1.857 against the legacy rule; scale-up: from an idle battery).
This is the expected behaviour of a threshold rule on a monotonically falling SFOC curve with no
genset disconnection (Miyazaki et al. 2016) and the reference for the optimised strategies of
T4.4.

## References

- M. R. Miyazaki, A. J. Sørensen and B. J. Vartdal, "Reduction of Fuel Consumption on Hybrid
  Marine Power Plants by Strategic Loading With Energy Storage Devices," IEEE Power and Energy
  Technology Systems Journal, 2016 (Eq. 5; concavity of the fuel-rate curve; generator
  disconnection).
- STEESMAT D4.2, Ch. 7 and Ch. 8.

Run time (development machine, single process): C2 legacy 24.5 s, C2 generic 30.1 s; scale-up
34.9 s, with EEMS 44.3 s (measured with four runs in parallel).

# WP5 paired runs: generic SST vessel C2 vs C3

Acceptance of WP5 (ROADMAP): the paired-run KPI table regenerated from the command line
(D4.2 Ch. 8). Both runs are baselines of the generic SST vessel (DeWaTra type, 6 h at dt = 1 s,
21 601 steps): C2 with the rule-based peak shaving (`RuleBasedPmsEems`) as the baseline and C3
with strategic loading after Miyazaki et al. (2016) (`AverageFuelStrategicLoadingPms`) as the
compared run. No optimised strategy is part of the core; external strategies are compared the
same way.

Note (WP7): the values below record the pair on the v0.1 plant models (WP5 state). WP7 moved the
examples to the v1 models with public data; the commands below now give the v1 values
(C2 905.70 kg, C3 906.04 kg of fuel), and `docs/verification/wp7_v0_1_to_v1.md` attributes the
difference. The bit-for-bit check of the command-line gains is unchanged.

```
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c2_bess_peak_shaving.yaml --out outputs/wp5_paired/c2
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c3_bess_strategic_loading.yaml --out outputs/wp5_paired/c3
mcpowersimpy compare outputs/wp5_paired/c2 outputs/wp5_paired/c3 --out outputs/wp5_paired/compare --strict
```

`tests/system/test_paired_runs.py` (slow) repeats these commands and checks that the gains in
`compare.json` equal the gains formed from the in-memory run summaries bit for bit.

## Fairness

| Check | Result |
|---|---|
| same dt and steps | 1.0 s x 21 601 in both runs |
| load demand equal (rel 1e-9) | 3895.116215 kWh in both runs |
| same load data files (SHA-256) | both load profiles identical |
| end SoC of the battery (information) | 0.499990 (C2) vs 0.499002 (C3), difference -0.000988 |

Both runs are clean: no unserved energy, maximum bus residual 1.0e-9 pu, no rejected command.

## Gains (D4.2 Ch. 8)

| Gain | C2 (baseline) | C3 | Gain |
|---|---|---|---|
| Energy, E_prime (kWh) | 4037.2052 | 4036.6541 | +0.0136 % |
| Energy, SoC-corrected (kWh) | 4037.2149 | 4037.6520 | -0.0108 % |
| Fuel (kg) | 766.6980 | 765.8705 | +0.1079 % |
| CO2 (kg) | 2458.0339 | 2455.3807 | +0.1079 % |
| H2 | 0 | 0 | n/a (no fuel cell) |
| BESS life | n/a | n/a | n/a (no weights) |
| FC life | n/a | n/a | n/a (no fuel cell) |

Battery health inputs (side by side; D4.2 gives no weights for the aging index):

| KPI | C2 | C3 |
|---|---|---|
| EFC (Ah basis) | 0.04786 | 0.05382 |
| mean abs C-rate (1/h) | 0.01595 | 0.01794 |
| throughput (Ah) | 119.65 | 134.55 |
| end SoC | 0.499990 | 0.499002 |

## Reading

Strategic loading saves 0.83 kg of fuel (0.11 %) and 0.55 kWh of prime energy against the
peak-shaving baseline, with 12 % more battery throughput. It ends 0.099 % of SoC lower, about
1.0 kWh of the 1 MWh battery (E_nom = Q_nom OCV(0.5)); on the SoC-corrected prime energy the
comparison turns to -0.011 %. The difference between the two baselines is small, as expected for
two rule-based strategies on the same plant.

Scope: the C2 vs C3 pair demonstrates the paired-run toolchain (fairness checks, SoC correction,
regeneration of the table from the run folders) between two baseline strategies. It is not an
assessment of the D4.2 Ch. 8 EEMS targets (10 to 20 % energy-efficiency gains, 5 to 10 % lifetime
improvements), which are evaluated with optimised strategies in T4.4.

Stored energy is counted on the SoC basis, dE = Q_nom SoH times the integral of the OCV curve
between the initial and the final SoC (-0.0097 kWh in C2, -0.9979 kWh in C3). The energy at the
open-circuit-voltage terminals (`storage_delta_ocv_kwh`: +0.95 kWh in C2, +0.07 kWh in C3) is
larger by the charge-efficiency loss of the battery model (eta_c = 0.98 on the charge: 0.962 kWh
in C2, 1.071 kWh in C3), which the battery's loss closure did not book as a loss at WP5;
without charging the two bases agree to 1e-5. Since WP8 the battery books this loss (P_int =
OCV i_eff - P_C) and the two bases agree to the quadrature of the start-of-step OCV (CHANGELOG
WP8).

## Record

Commit `0b62b79` plus the WP5 (e) working tree (3 Dec 2026), scenario SHA-256 (LF):
C2 `82d9335f25c896ea879baaca4c0359899c6f6fa4f49708bdbdddbf85022e0189`,
C3 `2c21f8875e69e559419340d836cc9b001e55082ba8f6cb1f84f091b1f28284ac`.

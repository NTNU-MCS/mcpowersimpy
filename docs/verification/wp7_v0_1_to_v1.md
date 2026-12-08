# WP7: generic examples from the v0.1 to the v1 models

The curated examples SST vessel C1 to C3 (`scenarios/examples/sst_vessel/`) and the conventional
AC baseline (`scenarios/examples/conventional_ac/`) moved in WP7 from the v0.1 plant models
(synthetic converter curves, electrical-basis SFOC, stator loss only, no drive chain) to the v1
models with public data (`data/generic/SOURCES.md`, section "v1 generic examples"). This page
records the v0.1 values, attributes the change to its causes, and gives two sensitivity rows. The
regression snapshot `tests/regression/reference/sst_vessel_v1.json` replaced
`sst_vessel_v0_1.json` (deleted; values below and in git history). The R/V Gunnerus example
(`scenarios/examples/gunnerus/`) is unchanged: its plant is an ideal LVDC source and two
propulsion loads with the Ghimire et al. (2022) inverter and motor chain on the output basis
(WP6), so it has no genset, AFE, DAB, BESS or inverter to which the other v1 settings would apply.
Its KPIs are identical at relative tolerance 0 (KPI snapshot of the WP7 commits).

## Method

Attribution ladder: cumulative overlays of the v0.1 example files, run with the same engine
(working tree of WP7 commit c; overlays written to `outputs/`, not committed). Each step adds one
group of model changes to the previous one; step 5 is identical to the committed v1 examples
(same parsed scenario, same KPIs bit for bit).

| Step | Change (all gensets, converters, loads and batteries of the case) |
|---|---|
| 1 | SFOC: Sørensen et al. (2017) 400 kW fixed-speed curve as a per-unit shape (`load_scale` 1/400 kW) on the engine rating; `fuel_power_basis: mechanical`; `engine_rated_power_w` 1.1 MW (sizing rule). The stator loss `rs_pu` 0.01 is kept in this step |
| 2 | Generator loss: `rs_pu` 0 and `generator_loss` with the Ghimire et al. (2022) generator fit |
| 3 | Converter curves on the 1 MW ratings: AFE Ghimire diode rectifier (efficiency proxy), DAB Chen et al. (2023) per direction, BESS DC/DC Ghimire boost and buck, LV inverter Ghimire inverter |
| 4 | Propulsion drive chain: Ghimire inverter then motor, `basis: output`, 0.8 MW each, `quantity: electrical` (chain applied forward from the electrical demand) |
| 5 | Battery: constant ECM from Tran et al. (2021) at SOH 92 %, 25 degC, SOC 50 %, 242s63p, 1260 Ah |

**Loss split.** "Plant loss" is the sum of the stage losses of gensets, transformers, converters
and batteries. "Drive loss" is the loss inside the propulsion load (P_cons - P_shaft, booked in
the load from step 4). The DeWaTra profile is the electrical demand at the load terminal (paper
Sec. 3.2), so the v0.1 drive loss was contained in the profile and not reported: the total loss
of v0.1 and v1 is comparable only as plant loss. The electrical demand and the served terminal
energy (3895.12 kWh) are the same in v0.1 and v1; step 4 changes no fuel value.

## SST vessel C1 (no BESS)

| Step | Fuel (kg) | CO2 (kg) | Plant loss (kWh) | Drive loss (kWh) | SoC min | SoC final | Unserved (kWh) |
|---|---|---|---|---|---|---|---|
| 0 v0.1 | 768.688 | 2464.41 | 167.28 | 0.00 | n/a | n/a | 0.00 |
| 1 + SFOC shape and mechanical basis | 856.833 | 2747.01 | 167.28 | 0.00 | n/a | n/a | 0.00 |
| 2 + generator loss | 896.876 | 2875.39 | 389.77 | 0.00 | n/a | n/a | 0.00 |
| 3 + converter curves | 905.065 | 2901.64 | 435.59 | 0.00 | n/a | n/a | 0.00 |
| 4 + drive chain | 905.065 | 2901.64 | 435.59 | 287.45 | n/a | n/a | 0.00 |
| 5 + battery ECM (= v1) | 905.065 | 2901.64 | 435.59 | 287.45 | n/a | n/a | 0.00 |
| S1 v1 with the Ghimire inverter as AFE proxy | 934.755 | 2996.82 | 604.12 | 287.45 | n/a | n/a | 1.51 |
| S2a step 1 with Perkins 4008TAG1A SFOC | 827.282 | 2652.27 | 167.28 | 0.00 | n/a | n/a | 0.00 |
| S2b v1 with Perkins 4008TAG1A SFOC | 880.148 | 2821.76 | 435.59 | 287.45 | n/a | n/a | 0.00 |

Per-stage losses (kWh):

| Step | `mvdc_prop_load` | `lvac_hotel_load` | `genset1` | `tr1` | `afe1` | `dab1` | `inv1` |
|---|---|---|---|---|---|---|---|
| 0 v0.1 | 0.0 | 0.0 | 29.4 | 34.4 | 47.2 | 27.3 | 29.0 |
| 1 + SFOC shape and mechanical basis | 0.0 | 0.0 | 29.4 | 34.4 | 47.2 | 27.3 | 29.0 |
| 2 + generator loss | 0.0 | 0.0 | 251.9 | 34.4 | 47.2 | 27.3 | 29.0 |
| 3 + converter curves | 0.0 | 0.0 | 255.0 | 35.0 | 66.2 | 36.0 | 43.5 |
| 4 + drive chain | 287.5 | 0.0 | 255.0 | 35.0 | 66.2 | 36.0 | 43.5 |
| 5 + battery ECM (= v1) | 287.5 | 0.0 | 255.0 | 35.0 | 66.2 | 36.0 | 43.5 |

## SST vessel C2 (BESS, rule-based peak shaving)

| Step | Fuel (kg) | CO2 (kg) | Plant loss (kWh) | Drive loss (kWh) | SoC min | SoC final | Unserved (kWh) |
|---|---|---|---|---|---|---|---|
| 0 v0.1 | 766.698 | 2458.03 | 170.36 | 0.00 | 0.4610 | 0.5000 | 0.00 |
| 1 + SFOC shape and mechanical basis | 858.100 | 2751.07 | 170.36 | 0.00 | 0.4610 | 0.5000 | 0.00 |
| 2 + generator loss | 897.859 | 2878.54 | 392.61 | 0.00 | 0.4610 | 0.5000 | 0.00 |
| 3 + converter curves | 905.756 | 2903.85 | 436.86 | 0.00 | 0.4591 | 0.5000 | 0.00 |
| 4 + drive chain | 905.756 | 2903.85 | 436.86 | 287.45 | 0.4591 | 0.5000 | 0.00 |
| 5 + battery ECM (= v1) | 905.703 | 2903.68 | 436.58 | 287.45 | 0.4596 | 0.5000 | 0.00 |
| S1 v1 with the Ghimire inverter as AFE proxy | 935.476 | 2999.14 | 604.54 | 287.45 | 0.4596 | 0.5000 | 0.00 |
| S2a step 1 with Perkins 4008TAG1A SFOC | 826.780 | 2650.66 | 170.36 | 0.00 | 0.4610 | 0.5000 | 0.00 |
| S2b v1 with Perkins 4008TAG1A SFOC | 878.938 | 2817.87 | 436.58 | 287.45 | 0.4596 | 0.5000 | 0.00 |

Per-stage losses (kWh):

| Step | `mvdc_prop_load` | `lvac_hotel_load` | `genset1` | `tr1` | `afe1` | `dab1` | `lvdc_ess_conv` | `battery_pack` | `inv1` |
|---|---|---|---|---|---|---|---|---|---|
| 0 v0.1 | 0.0 | 0.0 | 29.2 | 34.2 | 46.9 | 27.4 | 3.0 | 0.6 | 29.0 |
| 1 + SFOC shape and mechanical basis | 0.0 | 0.0 | 29.2 | 34.2 | 46.9 | 27.4 | 3.0 | 0.6 | 29.0 |
| 2 + generator loss | 0.0 | 0.0 | 251.5 | 34.2 | 46.9 | 27.4 | 3.0 | 0.6 | 29.0 |
| 3 + converter curves | 0.0 | 0.0 | 254.4 | 34.8 | 65.8 | 35.9 | 1.9 | 0.6 | 43.5 |
| 4 + drive chain | 287.5 | 0.0 | 254.4 | 34.8 | 65.8 | 35.9 | 1.9 | 0.6 | 43.5 |
| 5 + battery ECM (= v1) | 287.5 | 0.0 | 254.4 | 34.8 | 65.7 | 35.9 | 1.9 | 0.4 | 43.5 |

## SST vessel C3 (BESS, average-fuel strategic loading)

| Step | Fuel (kg) | CO2 (kg) | Plant loss (kWh) | Drive loss (kWh) | SoC min | SoC final | Unserved (kWh) |
|---|---|---|---|---|---|---|---|
| 0 v0.1 | 765.870 | 2455.38 | 170.48 | 0.00 | 0.4540 | 0.4990 | 0.00 |
| 1 + SFOC shape and mechanical basis | 858.334 | 2751.82 | 169.90 | 0.00 | 0.4526 | 0.4990 | 0.00 |
| 2 + generator loss | 898.203 | 2879.64 | 391.68 | 0.00 | 0.4526 | 0.4990 | 0.00 |
| 3 + converter curves | 906.106 | 2904.98 | 435.83 | 0.00 | 0.4507 | 0.4990 | 0.00 |
| 4 + drive chain | 906.106 | 2904.98 | 435.83 | 287.45 | 0.4507 | 0.4990 | 0.00 |
| 5 + battery ECM (= v1) | 906.040 | 2904.76 | 435.52 | 287.45 | 0.4512 | 0.4990 | 0.00 |
| S1 v1 with the Ghimire inverter as AFE proxy | 935.705 | 2999.87 | 602.46 | 287.45 | 0.4512 | 0.4990 | 0.00 |
| S2a step 1 with Perkins 4008TAG1A SFOC | 826.902 | 2651.05 | 169.90 | 0.00 | 0.4526 | 0.4990 | 0.00 |
| S2b v1 with Perkins 4008TAG1A SFOC | 878.958 | 2817.94 | 435.52 | 287.45 | 0.4512 | 0.4990 | 0.00 |

Per-stage losses (kWh):

| Step | `mvdc_prop_load` | `lvac_hotel_load` | `genset1` | `tr1` | `afe1` | `dab1` | `lvdc_ess_conv` | `battery_pack` | `inv1` |
|---|---|---|---|---|---|---|---|---|---|
| 0 v0.1 | 0.0 | 0.0 | 29.0 | 34.1 | 46.9 | 27.5 | 3.2 | 0.8 | 29.0 |
| 1 + SFOC shape and mechanical basis | 0.0 | 0.0 | 29.0 | 34.0 | 46.9 | 27.4 | 2.9 | 0.7 | 29.0 |
| 2 + generator loss | 0.0 | 0.0 | 250.8 | 34.0 | 46.9 | 27.4 | 2.9 | 0.7 | 29.0 |
| 3 + converter curves | 0.0 | 0.0 | 253.7 | 34.5 | 65.3 | 36.1 | 1.9 | 0.7 | 43.5 |
| 4 + drive chain | 287.5 | 0.0 | 253.7 | 34.5 | 65.3 | 36.1 | 1.9 | 0.7 | 43.5 |
| 5 + battery ECM (= v1) | 287.5 | 0.0 | 253.7 | 34.5 | 65.3 | 36.1 | 1.9 | 0.4 | 43.5 |

## Conventional AC baseline (30 min profile)

| Step | Fuel (kg) | CO2 (kg) | Plant loss (kWh) | Drive loss (kWh) | SoC min | SoC final | Unserved (kWh) |
|---|---|---|---|---|---|---|---|
| 0 v0.1 | 51.031 | 163.61 | 2.12 | 0.00 | n/a | n/a | 0.00 |
| 1 + SFOC shape and mechanical basis | 56.273 | 180.41 | 2.12 | 0.00 | n/a | n/a | 0.00 |
| 2 + generator loss | 58.957 | 189.02 | 16.56 | 0.00 | n/a | n/a | 0.00 |
| 3 + converter curves | 58.957 | 189.02 | 16.56 | 0.00 | n/a | n/a | 0.00 |
| 4 + drive chain | 58.957 | 189.02 | 16.56 | 18.16 | n/a | n/a | 0.00 |
| 5 + battery ECM (= v1) | 58.957 | 189.02 | 16.56 | 18.16 | n/a | n/a | 0.00 |
| S1 v1 with the Ghimire inverter as AFE proxy | 58.957 | 189.02 | 16.56 | 18.16 | n/a | n/a | 0.00 |
| S2a step 1 with Perkins 4008TAG1A SFOC | 53.638 | 171.96 | 2.12 | 0.00 | n/a | n/a | 0.00 |
| S2b v1 with Perkins 4008TAG1A SFOC | 56.484 | 181.09 | 16.56 | 18.16 | n/a | n/a | 0.00 |

Per-stage losses (kWh):

| Step | `prop_load_ac` | `hotel_load_lvac` | `genset1` | `hotel_tr` |
|---|---|---|---|---|
| 0 v0.1 | 0.0 | 0.0 | 1.5 | 0.6 |
| 1 + SFOC shape and mechanical basis | 0.0 | 0.0 | 1.5 | 0.6 |
| 2 + generator loss | 0.0 | 0.0 | 16.0 | 0.6 |
| 3 + converter curves | 0.0 | 0.0 | 16.0 | 0.6 |
| 4 + drive chain | 18.2 | 0.0 | 16.0 | 0.6 |
| 5 + battery ECM (= v1) | 18.2 | 0.0 | 16.0 | 0.6 |

The conventional baseline has no power-electronic converter, so step 3 does not change it; the
drive chain (step 4) books 18.16 kWh inside the propulsion load.

## Attribution of the fuel change (C1)

| Cause | Fuel (kg) | Share of the change |
|---|---|---|
| Step 1, SFOC curve and basis | +88.15 | 64.6 % |
| Step 2, generator loss (stator 0.01 pu replaced by the Ghimire fit, about 6 % at rated load) | +40.04 | 29.4 % |
| Step 3, converter curves | +8.19 | 6.0 % |
| Steps 4 and 5 | 0.00 | 0 % |
| Total v0.1 to v1 | +136.38 (+17.7 %) | 100 % |

Of the step-1 increase, scaling the 400 kW curve is the larger part: with the Perkins 4008TAG1A
curve (805 kW prime, a MW-class engine) as the per-unit shape instead (row S2a), the step-1 fuel
is 827.28 kg instead of 856.83 kg, so 29.55 kg of the 88.15 kg come from using the small-engine
curve and 58.59 kg from the change of curve and basis common to both (mechanical basis through
the stator loss, shape of the curve). In v1 the Perkins curve gives 880.15 kg instead of 905.07 kg
(-2.8 %, row S2b). The Sørensen curve stays in the examples (NTNU source priority); the SOURCES
row states that it is conservative at MW scale.

## Peak shaving, C1 vs C2

Genset loading (pu of the 1 MVA rating) over the 6 h mission:

| Variant | Case | P50 | P95 | max | Time above 0.85 pu (%) |
|---|---|---|---|---|---|
| 0 v0.1 | C1 | 0.737 | 0.853 | 0.978 | 5.31 |
| 0 v0.1 | C2 | 0.737 | 0.809 | 0.811 | 0.00 |
| 5 + battery ECM (= v1) | C1 | 0.745 | 0.862 | 0.989 | 6.94 |
| 5 + battery ECM (= v1) | C2 | 0.745 | 0.816 | 0.818 | 0.00 |
| S1 v1 with the Ghimire inverter as AFE proxy | C1 | 0.774 | 0.898 | 1.000 | 15.84 |
| S1 v1 with the Ghimire inverter as AFE proxy | C2 | 0.774 | 0.849 | 0.851 | 2.34 |

C2 still shaves the peaks on the v1 models: the maximum genset loading drops from 0.989 to
0.818 pu (v0.1: 0.978 to 0.811), P95 from 0.862 to 0.816, and the time above 0.85 pu from 6.9 %
to 0. The v1 C1 peak, 0.989 pu at the genset terminal, stays below the 1 MVA rating with 1.1 %
headroom; no generator rating change was needed (WP7 decision on the AFE proxy, below).

## Sensitivity rows (not in the examples)

- **S1, Ghimire inverter as the AFE proxy.** The Ghimire inverter is a low-voltage marine inverter
  (94 to 95 % at 0.75 to 0.9 pu). As the AFE proxy it raises the AFE loss from 66 to 221 kWh and
  the C1 genset demand to 1.034 pu (372 s above 1.0 pu, unconstrained); at 1 MVA the genset
  rating and the 1 MVA transformer limit the supply and 1.51 kWh is unserved. The examples use the
  Ghimire diode-rectifier curve instead (decision 7 Dec 2026, option B): "AFE efficiency: proxy
  from Ghimire 2022 diode-rectifier data; no public MV AFE curve found; to be replaced when one is
  available." A diode rectifier has no switching loss, so the proxy is optimistic for an active
  front end; the two rows bracket the AFE.
- **S2, Perkins 4008TAG1A SFOC** instead of Sørensen et al. (2017), see the attribution above.

## Regression snapshot

| Case | KPI | v0.1 (`sst_vessel_v0_1.json`) | v1 (`sst_vessel_v1.json`) | Change |
|---|---|---|---|---|
| C1 | `fuel_kg` | 768.688 | 905.065 | +17.74 % |
| C1 | `co2_kg` | 2464.41 | 2901.64 | +17.74 % |
| C1 | `genset_energy_kwh` | 4032.97 | 4075.69 | +1.06 % |
| C1 | `peak_genset_kw` | 978.388 | 989.118 | +1.10 % |
| C1 | `load_energy_kwh` | 3895.12 | 3895.12 | +0.00 % |
| C2 | `fuel_kg` | 766.698 | 905.703 | +18.13 % |
| C2 | `co2_kg` | 2458.03 | 2903.68 | +18.13 % |
| C2 | `genset_energy_kwh` | 4037.21 | 4078.27 | +1.02 % |
| C2 | `peak_genset_kw` | 811.17 | 817.714 | +0.81 % |
| C2 | `load_energy_kwh` | 3895.12 | 3895.12 | +0.00 % |
| C2 | `battery_discharge_kwh` | 46.8769 | 48.7145 | +3.92 % |
| C2 | `battery_charge_kwh` | 48.418 | 50.0761 | +3.42 % |
| C2 | `battery_throughput_kwh` | 95.2949 | 98.7906 | +3.67 % |
| C2 | `soc_min` | 0.460996 | 0.459578 |  |
| C2 | `soc_final` | 0.49999 | 0.499989 |  |
| C3 | `fuel_kg` | 765.87 | 906.04 | +18.30 % |
| C3 | `co2_kg` | 2455.38 | 2904.76 | +18.30 % |
| C3 | `genset_energy_kwh` | 4036.65 | 4076.91 | +1.00 % |
| C3 | `peak_genset_kw` | 811.17 | 817.714 | +0.81 % |
| C3 | `load_energy_kwh` | 3895.12 | 3895.12 | +0.00 % |
| C3 | `battery_discharge_kwh` | 53.1696 | 48.7145 | -8.38 % |
| C3 | `battery_charge_kwh` | 54.0471 | 49.1206 | -9.12 % |
| C3 | `battery_throughput_kwh` | 107.217 | 97.8351 | -8.75 % |
| C3 | `soc_min` | 0.454005 | 0.451196 |  |
| C3 | `soc_final` | 0.499002 | 0.499002 |  |

The v1 peak and loss values are at the genset terminal; the load energy is unchanged.

## Strategic loading in C3

**Result.** On the v0.1 models C3 runs one strategic-loading cycle at the start of the mission
(0 to 402 s, mean load P_L = 0.1746 pu, expected saving 7.9 %; charging 283 s, discharging
121 s), the cycle described in the DeWaTra 2026 paper (Sec. 4.2). On the v1 models it runs none.
The strategy keeps a candidate only when the saving of Miyazaki et al. (2016), Eq. (5), is at least
`min_expected_saving_pct` (0 %):

    F = (FOC(P_C) dD + FOC(P_D) dC eta) / (dD + dC eta),   dC = P_C - P_L,  dD = P_L - P_D,
    eta = eta_C eta_D = 0.93^2,   saving = 1 - F / FOC(P_L),   FOC(P) = SFOC(P) P

Miyazaki et al. state that the saving is set by the concavity of the FOC curve between P_D and
P_C, and that the largest savings need generator disconnection (P_D = 0, zero FOC while the ESD
supplies the load), which a single-genset case such as C3 cannot do. Strategic loading with
generator disconnection is part of T4.4, not of WP7.

Best candidate at the initial mean load (candidate grid of the C3 settings; strategy fuel-rate
function, P in pu of the 1 MVA generator):

| Curve | Point | P (pu) | SFOC (g/kWh) | FOC (kg/h) |
|---|---|---|---|---|
| v0.1 (`sfoc_curve_perkins_approx`, electrical basis) | P_L | 0.1746 | 257.71 | 44.989 |
| | P_C | 0.5997 | 190.01 | 113.943 |
| | P_D | 0.0500 | 330.00 | 16.500 |
| v1 (Sørensen et al. 2017 per-unit shape) | P_L | 0.1746 | 258.61 | 45.146 |
| | P_C | 0.3000 | 228.46 | 68.538 |
| | P_D | 0.0500 | 367.20 | 18.360 |

| Curve | dC | dD | eta | alpha_C | F (kg/h) | FOC(P_L) (kg/h) | Saving |
|---|---|---|---|---|---|---|---|
| v0.1 | 0.4251 | 0.1246 | 0.8649 | 0.2531 | 41.160 | 44.989 | +8.51 % |
| v1 | 0.1254 | 0.1246 | 0.8649 | 0.5345 | 45.181 | 45.146 | -0.077 % |

**Cause.** Both curves fall by the same ratio between 0.1 and 0.3 pu (300 to 212 and 324 to
228.5 g/kWh, ratios 1.415 and 1.418); the difference lies at the two ends of the cycle. (1) Charge
point: the v0.1 curve reaches 190 g/kWh at 0.6 pu (minimum 188 g/kWh at 0.7 pu), so charging at
0.6 pu runs the engine 26 % below its SFOC at P_L (ratio 1.356); the v1 curve is still at
213.1 g/kWh at 0.6 pu and falls slowly to 198.6 g/kWh at rated load. At the v0.1 pair
(P_C 0.5997, P_D 0.05) the v1 saving is -2.03 %; the best v1 candidate moves to the lower bound of
the charge grid (0.30 pu), where the concavity left after the round trip is nil. (2) Discharge
point: P_D = 0.05 pu (50 kW) lies below the first Sørensen point (30 kW of the 400 kW engine,
0.075 pu); the curve is extrapolated to 367.2 g/kWh (v0.1: 330), which raises FOC(P_D) by 11 %.
The v1 result therefore rests partly on an extrapolation of the Sørensen curve below its data;
bounding the strategy's candidates to the valid range of the SFOC curve is planned with the
WP8/WP9 fuel-rate item (no change in WP7).
Together the FOC curve between P_D and P_C is not concave enough to pay for the round trip of
0.865.

**Lookup basis.** The strategy's fuel-rate function (`_fuel_rate_kg_h`) reads SFOC at the
electrical output over the generator rating (P_el / 1 MVA) and multiplies by P_el (electrical
basis). The plant on the v1 models reads it at P_int = P_el + P_gen over the 1.1 MW engine rating
(mechanical basis) and multiplies by P_int; for example at P_L: strategy 0.1746 pu and
45.146 kg/h, plant 0.1710 pu and 49.133 kg/h. With the plant mapping the best candidate is the
same pair with a saving of +0.189 % instead of -0.077 %, so the mismatch shifts the result by
0.27 points against 8.6 points between the curves: it does not cause the change. With the plant
mapping the strategy would start one cycle, and the realised fuel would rise by 0.18 kg
(scratch run), because Eq. (5) with eta = 0.865 does not include the losses of the charge and
discharge path (transformer, AFE, DAB, BESS converter, battery).

**Conclusion.** On the v1 SFOC curve and chain losses the strategy correctly declines: cycles
forced with a higher assumed efficiency (0.95 or 0.96 per direction) or with the plant fuel
mapping cost 0.16 to 0.18 kg more fuel than the committed C3 (906.04 kg). No change to the
strategy in WP7. The C3 battery use on the v1 models comes from peak support and SoC recovery, so
its discharge energy equals that of C2 (48.714 kWh) and C3 uses 0.34 kg more fuel than C2. A
memo of the fuel-rate function (rel 0) and a plant-consistent fuel mapping are planned for WP8 or
WP9.

## Run time

Single runs on the same machine, sequential, with the curve-array cache of WP7 (which shortened
the v1 runs by 11 % (C1) and 9 % (C3) and leaves every KPI unchanged at relative tolerance 0):

| Case | v0.1 models (s) | v1 models (s) | Change |
|---|---|---|---|
| C1 | 14.3 | 16.8 | +17 % |
| C3 | 30.3 | 36.3 | +20 % |

The planned limit (C3 within +15 %) is exceeded by 5 points; accepted for WP7 (decision
7 Dec 2026). Cause, from a profile of both C3 runs (cProfile, total 103 s for v0.1 and 125 s for
v1 under the profiler; +22 s):

| Part | v0.1 (s) | v1 (s) | Change | Reason |
|---|---|---|---|---|
| Strategic-loading candidate evaluation (`_select_paper_strategic_pair`) | 45.4 | 52.4 | +7.0 | 13.5 million fuel-rate evaluations instead of 11.5 million (more candidates per call); each evaluation is the same SFOC lookup as in v0.1 |
| Network solve (`solver.solve`) | 29.4 | 37.3 | +7.9 | 1.56 million efficiency evaluations at the converter axis (`eta_axis`) instead of 0.93 million: directional pwl curves of the DAB and the BESS converter |
| Unit commit (`engine._commit`) | 14.7 | 19.6 | +4.9 | generator loss, mechanical fuel basis, drive chain per step |

The strategy's fuel-rate function (`control/average_fuel_strategy.py: _fuel_rate_kg_h`) evaluates
SFOC at the electrical output on the generator rating and multiplies by the electrical output; it
does not include the generator loss, the mechanical basis or the engine rating that the plant
uses on the v1 models (the plant fuel is unaffected; only the strategy's estimate differs). A
memo of this function, which must keep every KPI at relative tolerance 0, is planned for WP8 or
WP9; the strategy is not changed in WP7.

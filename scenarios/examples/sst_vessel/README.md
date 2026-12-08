# Generic SST vessel, cases C1 to C3

A diesel genset (440 V, 1 MVA) feeds the MVDC propulsion load (5 kV) through a transformer and an
AFE, and the LVAC hotel load (690 V) through a DAB, the LVDC bus (800 V) and an LV inverter.
Same structure, load profile and control as the cases of S. Sakhrieh and R. Skjetne, DeWaTra 2026,
with the v1 plant models and public data (WP7).

| File | Case | Supervisor |
|---|---|---|
| `sst_vessel_c1_no_bess.yaml` | C1, no BESS: the genset follows the load | none |
| `sst_vessel_c2_bess_peak_shaving.yaml` | C2, LVDC BESS, peak shaving and recharge | `RuleBasedPmsEems` |
| `sst_vessel_c3_bess_strategic_loading.yaml` | C3, as C2 with average-fuel strategic loading (Miyazaki et al. 2016) | `AverageFuelStrategicLoadingPms` |

Mission: 6 h at dt = 1 s (21 601 steps), the DeWaTra profile `dewatra_prop_hotel_profile_6h.csv`
(propulsion peak 710 kW at the MVDC terminal, hotel peak 235 kW, 3895.12 kWh served). The profile
is electrical demand at the load terminals (paper Sec. 3.2); the propulsion drive chain (Ghimire
inverter and motor, 0.8 MW) is applied forward from it, so the drive loss (287.45 kWh) is booked
inside the load and the electrical demand is that of the paper.

## Models and data

Genset: Sørensen et al. (2017) SFOC as a per-unit shape on the 1.1 MW engine rating (mechanical
basis), Ghimire et al. (2022) generator loss. AFE efficiency: proxy from Ghimire 2022
diode-rectifier data (no public MV AFE curve found; to be replaced when one is available). DAB:
Chen et al. (2023) per direction. BESS DC/DC: Ghimire boost and buck. LV inverter: Ghimire
inverter. Battery (C2, C3): constant ECM from Tran et al. (2021) at SOH 92 %, 25 degC, SOC 50 %,
242s63p. Transformer: EU 548/2014 Tier 2 values. Details and sizing rules:
`data/generic/SOURCES.md`.

## Results (v1)

| KPI | C1 | C2 | C3 |
|---|---|---|---|
| Fuel (kg) | 905.07 | 905.70 | 906.04 |
| CO2 (kg) | 2901.64 | 2903.68 | 2904.76 |
| Peak genset output (kW) | 989.1 | 817.7 | 817.7 |
| Battery throughput (kWh) | n/a | 98.79 | 97.84 |
| SoC min / final | n/a | 0.4596 / 0.5000 | 0.4512 / 0.4990 |
| Unserved energy (kWh) | 0 | 0 | 0 |

Regression snapshot: `tests/regression/reference/sst_vessel_v1.json`. v0.1 values and the
attribution of the change: `docs/verification/wp7_v0_1_to_v1.md`.

**Headroom.** The C1 peak at the genset terminal is 0.989 pu of the 1 MVA rating (989.1 kW), so
the plant serves the whole profile with 1.1 % margin. Zero unserved energy is part of the
acceptance of these examples (`tests/system/test_examples.py` and the regression test); a model
change that raises the peak above the rating would make C1 fail, not silently shed load. With
the Ghimire inverter as the AFE proxy instead, the peak would be 1.034 pu and 1.51 kWh unserved
(sensitivity row in the difference page).

C2 shaves the peaks: genset loading P95 0.816 pu and maximum 0.818 pu against 0.862 and 0.989 pu
in C1.

**Strategic loading (C3).** On the v1 SFOC curve and chain losses the strategy correctly
declines to cycle: the Miyazaki et al. (2016) Eq. (5) saving, set by the concavity of the FOC
curve between the discharge and charge points, is -0.08 % at the best candidate (v0.1 curve:
+8.5 %, one cycle at the start of the mission), and cycles forced with higher assumed
efficiencies cost about 0.18 kg more fuel. The best candidate's discharge point (0.05 pu) lies
below the Sørensen data, so the SFOC there is extrapolated and the result rests partly on it. Miyazaki et al. find the largest savings with
generator disconnection, which this single-genset case cannot do; strategic loading with
disconnection belongs to T4.4. The C3 battery use comes from peak support and SoC recovery.
Cause and numbers: `docs/verification/wp7_v0_1_to_v1.md`.

```bash
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c2_bess_peak_shaving.yaml --out outputs/c2
mcpowersimpy run scenarios/examples/sst_vessel/sst_vessel_c3_bess_strategic_loading.yaml --out outputs/c3
mcpowersimpy compare outputs/c2 outputs/c3 --out outputs/c2_vs_c3
```

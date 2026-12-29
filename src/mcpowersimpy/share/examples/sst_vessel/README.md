# Generic SST vessel

A diesel genset (440 V, 1 MVA) feeds the MVDC propulsion load (5 kV) through a transformer and an
AFE, and the LVAC hotel load (690 V) through a DAB, the LVDC bus (800 V) and an LV inverter. The
plant is a generic solid-state-transformer (SST) vessel chain with v1 plant models and public data.

| File | Case | EEMS |
|---|---|---|
| `sst_vessel.yaml` | no BESS: the genset follows the load | none |
| `sst_vessel_eems.yaml` | overlay of `sst_vessel.yaml`: LVDC BESS (about 1 MWh) with its DC/DC converter, genset peak shaving and low-load recharge | `GensetPeakShaving` |

Mission: 6 h at dt = 1 s (21 601 steps), the synthetic propulsion and hotel profile
`synthetic_prop_hotel_profile_6h.csv` (propulsion peak 710 kW at the MVDC terminal, hotel peak
235 kW, 3895.12 kWh served; provenance in `share/data/generic/SOURCES.md`). The profile is electrical
demand at the load terminals; the propulsion drive chain (Ghimire inverter and motor, 0.8 MW) is
applied forward from it, so the drive loss (287.45 kWh) is booked inside the load.

## Models and data

Genset: Sørensen et al. (2017) SFOC as a per-unit shape on the 1.1 MW engine rating (mechanical
basis), Ghimire et al. (2022) generator loss. AFE efficiency: proxy from Ghimire 2022
diode-rectifier data (no public MV AFE curve found; to be replaced when one is available). DAB:
Chen et al. (2023) per direction. BESS DC/DC: Ghimire boost and buck. LV inverter: Ghimire
inverter. Battery: constant ECM from Tran et al. (2021) at SOH 92 %, 25 degC, SOC 50 %,
242s63p. Transformer: EU 548/2014 Tier 2 values. Details and sizing rules:
`share/data/generic/SOURCES.md`.

## Results

| KPI | `sst_vessel` | `sst_vessel_eems` |
|---|---|---|
| Fuel (kg) | 905.07 | 907.06 |
| CO2 (kg) | 2901.64 | 2908.05 |
| Peak genset output (kW) | 989.1 | 780.5 |
| Battery throughput (kWh) | n/a | 182.44 |
| SoC min / final | n/a | 0.4094 / 0.4998 |
| Unserved energy (kWh) | 0 | 0 |

`GensetPeakShaving` acts on the measured genset terminal output: it holds the genset at 0.78 pu
in the peaks (0.7805 with the one-step lag) and recharges at low load towards SoC 0.5. It is a
rule-based baseline that demonstrates D4.2 Ch. 7 (the same code on one chain and on the two-sided
scale-up), not a fuel-saving strategy: on the monotonically falling SFOC curve it costs 2.00 kg
of fuel (+0.22 %), from the battery path losses and the lower-load operating points. Savings need
genset disconnection or optimization (Miyazaki et al. 2016), the scope of T4.4. Comparison and
reasons: `docs/verification/generic_eems.md`.

Regression snapshot: `tests/regression/reference/sst_vessel.json`.

**Headroom.** Without the BESS the peak at the genset terminal is 0.989 pu of the 1 MVA rating
(989.1 kW), so the plant serves the whole profile with 1.1 % margin. Zero unserved energy is part
of the acceptance of these examples (`tests/system/test_examples.py` and the regression test); a
model change that raises the peak above the rating would make `sst_vessel` fail, not silently
shed load. With the Ghimire inverter as the AFE proxy instead, the peak would be 1.034 pu and
1.51 kWh unserved.

With the EEMS the genset loading is P95 0.780 pu and maximum 0.781 pu, against 0.862 and 0.989 pu
without it.

```bash
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel.yaml --out outputs/sst_vessel
mcpowersimpy run @mcpowersimpy/examples/sst_vessel/sst_vessel_eems.yaml --out outputs/sst_vessel_eems
mcpowersimpy compare outputs/sst_vessel outputs/sst_vessel_eems --out outputs/sst_vessel_pair
```

# Conventional AC baseline

`conventional_ac_baseline.yaml`: a conventional diesel-electric plant. One diesel genset
(690 V, 1 MVA) supplies the propulsion load on the main AC bus directly and the hotel load
(440 V) through an AC transformer. Mission: 30 min of the DeWaTra-type profile
(`dewatra_prop_hotel_profile.csv`, electrical demand at the load terminals), dt = 1 s.

It is the reference without power electronics in the main path, for comparison with the SST
vessel examples (`../sst_vessel/`). Since WP7 it uses the same v1 genset and drive models as those
examples: Sørensen et al. (2017) SFOC as a per-unit shape on the 1.1 MW engine rating (mechanical
basis), Ghimire et al. (2022) generator loss, and the Ghimire inverter and motor drive chain
(0.8 MW) applied forward from the electrical propulsion demand. Data and sizing rules:
`data/generic/SOURCES.md`, section "v1 generic examples".

| KPI (v1) | Value |
|---|---|
| Fuel (kg) | 58.96 |
| Propulsion terminal energy (kWh) | 182.31 |
| Drive loss inside the propulsion load (kWh) | 18.16 |
| Total loss (kWh) | 34.72 |
| Peak genset loading (pu of 1 MVA) | 0.882 |
| Unserved energy (kWh) | 0 |

v0.1 values and the attribution: `docs/verification/wp7_v0_1_to_v1.md`.

```bash
mcpowersimpy run scenarios/examples/conventional_ac/conventional_ac_baseline.yaml --out outputs/ac
```

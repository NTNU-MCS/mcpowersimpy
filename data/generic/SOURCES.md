# Provenance of generic data

Every file in `data/generic/` is listed here with its source, licence, date and processing.
Generic data are taken from public sources where available, or are synthetic. They are never
derived from project partner data. Entries marked *to be confirmed* have no recorded source
yet; the maintainer is planned to complete them in WP2.

Date is the first commit of the file. Licence of files authored in this repository: GPL-3.0-or-later
(same as the code).

## Data files

| File | Content | Source | Licence | Date | Processing |
|---|---|---|---|---|---|
| `afe/eff_vs_power.csv` | MV active front end efficiency vs output power (50 to 1200 kW) | Synthetic, author-defined typical curve; *to be confirmed* | GPL-3.0-or-later | 2026-04-23 | None |
| `battery/ocv_linear.csv` | Linear open-circuit voltage vs SoC, 700 to 900 V | Synthetic placeholder | GPL-3.0-or-later | 2026-04-01 | None |
| `bess_converter/eff_vs_power_generic.csv` | Non-isolated BESS DC/DC efficiency vs power (0 to 1000 kW) | Synthetic, author-defined typical curve; *to be confirmed* | GPL-3.0-or-later | 2026-05-19 | None |
| `dab/eff_vs_power_generic.csv` | MVDC/LVDC dual active bridge efficiency vs power (50 to 1000 kW), eta in % | Synthetic, author-defined typical curve; *to be confirmed* | GPL-3.0-or-later | 2026-05-07 | None |
| `efficiency/pwl_example.csv` | Example piecewise-linear efficiency vs load | Synthetic example | GPL-3.0-or-later | 2026-02-09 | None |
| `genset/sfoc_curve_generic.csv` | Diesel genset SFOC vs load (0.10 to 1.0 pu) | Synthetic, author-defined typical curve | GPL-3.0-or-later | 2026-05-16 | None |
| `genset/sfoc_curve_perkins_approx.csv` | Diesel genset SFOC vs load (0.10 to 1.0 pu), minimum 187 g/kWh at 0.75 pu | Approximation of public Perkins genset data; product and document *to be confirmed* | *to be confirmed* | 2026-05-28 | Digitised and rounded to 1 g/kWh (*to be confirmed*) |
| `load_profiles/dewatra_prop_hotel_profile.csv` | 30 min propulsion and hotel load profile | Synthetic; DeWaTra-type mission | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/dewatra_prop_hotel_profile_6h.csv` | 6 h propulsion and hotel load profile (3895.1 kWh served, peak 945 kW) | Synthetic; profile of Sakhrieh and Skjetne, DeWaTra 2026, Fig. 3 | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/lvac_step_profile.csv` | LVAC load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |
| `load_profiles/ship_mvdc_lvac_profile.csv` | MVDC propulsion and LVAC hotel load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |
| `lvdc_lvac_inverter/eff_vs_power_generic.csv` | LVDC/LVAC inverter efficiency vs power (50 to 1000 kW), eta in % | Synthetic, author-defined typical curve; *to be confirmed* | GPL-3.0-or-later | 2026-05-14 | None |

The fuel-cell curves previously stored in `data/generic/fuel_cell/` were project partner data
and were removed from the generic data set in WP0. A public generic fuel-cell data set is
planned for WP3.

## Plant parameters in generic scenarios

Parameters entered directly in `scenarios/generic/**` that are not round placeholder values:

| Parameter | Value | Source | Processing |
|---|---|---|---|
| 1000 kVA dry-type transformer no-load loss | `core_loss_w: 1395.0` | Commission Regulation (EU) No 548/2014, Annex I, Table I.2 (three-phase dry-type, Um <= 24 kV / <= 1.1 kV), 1000 kVA, Tier 2 (1 July 2021): Po = Ao - 10 % = 1395 W | None |
| 1000 kVA dry-type transformer load loss | `r_pu: 0.00786`, `winding_temp_c: 120.0` | Same table, Tier 2: Pk = Ak = 9000 W, taken at the class F reference temperature of 120 °C | r(120 °C) = Pk / S = 0.009 pu, referred to the 75 °C model reference: 0.009 × (1 + α·55) / (1 + α·100), α = 0.00393 1/K |
| 1000 kVA transformer reactance | `x_pu: 0.0593` | Short-circuit impedance uk = 6 % assumed (typical catalogue value; not taken from a standard) | x = √(uk² − r²) |
| LVAC inverter current limit | `i_ac_max_a: 837.0` | Derived from the generic 1 MVA rating at 690 V | S / (√3 · V) |
| Battery capacity and current limits | `q_nom_ah: 1250.0`, `i_*_max_a: 750.0`, `p_max_pu: 0.6` | Synthetic: 1 MWh at 800 V, 0.6 C | None |
| BESS DC/DC converter limit | `p_max_pu: 1.0` | Synthetic: 1 MW converter | None |

Reference: Commission Regulation (EU) No 548/2014 of 21 May 2014 implementing Directive
2009/125/EC with regard to small, medium and large power transformers, OJ L 152, 22.5.2014,
p. 1. Text as adopted:
<https://www.legislation.gov.uk/eur/2014/548/annex/I/division/1/adopted>.

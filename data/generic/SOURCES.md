# Provenance of generic data

Every file in `data/generic/` is listed here with its source, licence, date and processing.
Generic data are taken from public sources where available, or are synthetic. They are never
derived from project partner data. Public sources are cited with the numeric values taken; no
figures or full tables are copied. Among equally suitable public sources, work by R. Skjetne and
the Department of Marine Technology, NTNU, is preferred, then regulations, other open-access
papers and public datasheets.

Date is the first commit of the file. Licence of files authored in this repository: GPL-3.0-or-later
(same as the code).

## Data files

| File | Content | Source | Licence | Date | Processing |
|---|---|---|---|---|---|
| `afe/eff_vs_power.csv` | MV active front end efficiency vs output power (50 to 1200 kW) | Synthetic, author-defined from common criteria for MV active front ends (efficiency rising to a flat maximum near rated load) | GPL-3.0-or-later | 2026-04-23 | None |
| `battery/ocv_linear.csv` | Linear open-circuit voltage vs SoC, 700 to 900 V | Synthetic placeholder | GPL-3.0-or-later | 2026-04-01 | None |
| `battery/wang2011_lfp_life_model.csv` | Pre-exponential factor of the capacity-fade law vs C-rate (columns `c_rate`, `a_pu`) for graphite/LiFePO4 cells | J. Wang et al., "Cycle-life model for graphite-LiFePO4 cells", Journal of Power Sources 196 (2011) 3942-3948, doi:10.1016/j.jpowsour.2010.11.134, Table 3: B = 31 630 (C/2), 21 681 (2C), 12 934 (6C), 15 512 (10C) for Q_loss in %; with E_a = 31 700 J/mol, 370.3 J/(mol C-rate), z = 0.55, Ah = cycle number x DOD x full cell capacity (2.2 Ah cells derated to 2.0 Ah) | Numeric values with citation (journal article, publisher copyright) | 2026-11-25 | Divided by 100 for per unit. Values checked by the maintainer against Table 3 (25 Nov 2026); the HES background note's 189.34 at 6C is a typo. **LiFePO4 only; refit for other chemistries (for example NMC).** The source calls the factor B; the code calls it A (`docs/modules/battery_pack.md`). A is not monotonic in the C-rate. |
| `bess_converter/eff_vs_power_generic.csv` | Non-isolated BESS DC/DC efficiency vs power (0 to 1000 kW) | Synthetic, author-defined from common criteria for bidirectional DC/DC converters | GPL-3.0-or-later | 2026-05-19 | None |
| `dab/eff_vs_power_generic.csv` | MVDC/LVDC dual active bridge efficiency vs power (50 to 1000 kW), eta in % | Synthetic, author-defined from common criteria for dual active bridge converters | GPL-3.0-or-later | 2026-05-07 | None |
| `efficiency/pwl_example.csv` | Example piecewise-linear efficiency vs load | Synthetic example | GPL-3.0-or-later | 2026-02-09 | None |
| `genset/sfoc_curve_generic.csv` | Diesel genset SFOC vs load (0.10 to 1.0 pu) | Synthetic, author-defined typical curve | GPL-3.0-or-later | 2026-05-16 | None |
| `genset/sfoc_curve_perkins_approx.csv` | Diesel genset SFOC vs load (0.10 to 1.0 pu), minimum 187 g/kWh at 0.75 pu | Illustrative SFOC curve, author-defined, inspired by NTNU HML experimental data for a Perkins 2506C-E15TAG1 diesel engine (Miyazaki et al. 2016) and literature-reported SFOC behaviour. Not a digitisation; values lie below the measured curve (minimum 187 vs about 200 g/kWh). Used for comparing management strategies. | GPL-3.0-or-later | 2026-05-28 | None (values unchanged; relabelled 25 Nov 2026, maintainer). The file name is historical. |
| `lvdc_lvac_inverter/eff_vs_power_generic.csv` | LVDC/LVAC inverter efficiency vs power (50 to 1000 kW), eta in % | Synthetic, author-defined from common criteria for LV inverters | GPL-3.0-or-later | 2026-05-14 | None |
| `load_profiles/dewatra_prop_hotel_profile.csv` | 30 min propulsion and hotel load profile | Synthetic; DeWaTra-type mission | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/dewatra_prop_hotel_profile_6h.csv` | 6 h propulsion and hotel load profile (3895.1 kWh served, peak 945 kW) | Synthetic; profile of Sakhrieh and Skjetne, DeWaTra 2026, Fig. 3 | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/lvac_step_profile.csv` | LVAC load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |
| `load_profiles/ship_mvdc_lvac_profile.csv` | MVDC propulsion and LVAC hotel load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |

The fuel-cell curves previously stored in `data/generic/fuel_cell/` were project partner data
and were removed from the generic data set in WP0. A public generic fuel-cell data set is
planned for WP3.

Loss fits of the efficiency curves against the +-0.3 % target: `docs/verification/wp2_fit_report.md`
(`tools/fit_loss.py`). All four converter curves meet the target with a quadratic loss fit.

## Plant parameters in generic scenarios

Parameters entered directly in `scenarios/generic/**` that are not round placeholder values:

| Parameter | Value | Source | Processing |
|---|---|---|---|
| 1000 kVA dry-type transformer no-load loss | `core_loss_w: 1395.0` | Commission Regulation (EU) No 548/2014, Annex I, Table I.2 (three-phase dry-type, Um <= 24 kV / <= 1.1 kV), 1000 kVA, Tier 2 (1 July 2021): Po = Ao - 10 % = 1395 W | None |
| 1000 kVA dry-type transformer load loss | `r_pu: 0.00786`, `winding_temp_c: 120.0` | Same table, Tier 2: Pk = Ak = 9000 W, taken at the class F reference temperature of 120 °C | r(120 °C) = Pk / S = 0.009 pu, referred to the 75 °C model reference: 0.009 × (1 + α·55) / (1 + α·100), α = 0.00393 1/K (since WP2 the reference temperature is the parameter `r_ref_temp_c`) |
| 1000 kVA transformer reactance | `x_pu: 0.0593` | Short-circuit impedance uk = 6 % assumed (typical catalogue value; not taken from a standard) | x = √(uk² − r²) |
| LVAC inverter current limit | `i_ac_max_a: 837.0` | Derived from the generic 1 MVA rating at 690 V | S / (√3 · V) |
| Battery capacity and current limits | `q_nom_ah: 1250.0`, `i_*_max_a: 750.0`, `p_max_pu: 0.6` | Synthetic: 1 MWh at 800 V, 0.6 C | None |
| BESS DC/DC converter limit | `p_max_pu: 1.0` | Synthetic: 1 MW converter | None |
| Propulsion drive efficiency (`units/propulsion_drive.yaml`) | `drive_efficiency: {type: constant, eta: 0.927}` | Commission Regulation (EU) 2019/1781, Annex I, as adopted (legislation.gov.uk, Open Government Licence v3.0; EUR-Lex content reused under Commission Decision 2011/833/EU): IE3 minimum efficiency of 4-pole 50 Hz motors 200 to 1000 kW: 96.0 % (Table 2); VSD IE2 maximum losses 25 % below the Table 6 reference; Table 6 at 1209 kVA (indicative motor 1000 kW): 49.3 kW at the (90;100) operating point | Rated-point lower bound of an IE3 motor with an IE2 drive: VSD loss 0.75 × 49.3 = 36.98 kW; motor input 1000 / 0.960 = 1041.7 kW; eta_VSD = 1041.7 / (1041.7 + 36.98) = 0.9657; eta_drv = 0.9657 × 0.960 = 0.927. The (90;100) point is used as the rated point. Part-load efficiency is not given in the regulation. |
| Battery envelope, thermal and window parameters (`units/battery_envelope_thermal_soh.yaml`) | D+ = 0.2, D- = 0.3, C_th = 2 MJ/K, R_th = 0.005 K/W, derating 45 to 60 °C, terminal window 680 to 920 V | Synthetic | None; the envelope form follows the HES background note |
| Hotel load (`units/hotel_stochastic.yaml`) | phases 150 and 220 kW, noise 15 kW (600 s) and 5 kW (60 s), crane 80 kW | Synthetic | None |
| Genset sharing (`units/genset_droop_sharing.yaml`) | 1 and 2 MVA, droop 4 %, no-load 52 Hz | Synthetic; droop 3 to 5 % typical (HES background note) | None |
| AFE inverter flow and overload (`units/afe_q3_overload.yaml`) | 200 kW, 98.5 / 98.0 %, 150 % for 60 s per 600 s | Synthetic; the overload pattern is a common drive duty class | None |
| DAB and hub converter loss fits (`subsystems/dab_regulates_lvdc.yaml`) | DAB b0 = 1.5 kW, b1 = 0.004, b2 = 6e-9 1/W; hub c0 = 0.8 kW, c1 = 1 W/A, c2 = 0.004 W/A²; 7 modules x 200 A | Synthetic | None |

References: Commission Regulation (EU) No 548/2014 of 21 May 2014 implementing Directive
2009/125/EC with regard to small, medium and large power transformers, OJ L 152, 22.5.2014,
p. 1, text as adopted: <https://www.legislation.gov.uk/eur/2014/548/annex/I/division/1/adopted>.
Commission Regulation (EU) 2019/1781 of 1 October 2019 laying down ecodesign requirements for
electric motors and variable speed drives, text as adopted:
<https://www.legislation.gov.uk/eur/2019/1781/annex/I/adopted>.
Miyazaki et al. (2016): experimental data of the NTNU Hybrid Marine Lab (HML) for a Perkins
2506C-E15TAG1 diesel engine; full bibliographic reference to be added by the maintainer.

## Public sources checked and not used (25 Nov 2026)

| Source | Why not used | Status |
|---|---|---|
| NTNU Open, master thesis by Helland (2017), "Evaluation of a Medium-Voltage High-Power Bidirectional Dual Active Bridge DC/DC Converter for Marine Applications" (<https://hdl.handle.net/11250/2446945>) | Calculated efficiency with conduction losses only and an ideal transformer, so efficiency rises at light load; not representative of a converter curve | Not used as data; background citation at most |
| California Energy Commission, Grid Support Inverter List, full data (<https://solarequipment.energy.ca.gov/Home/DownloadtoExcel?filename=InvertersList>): measured efficiency at 10 to 100 % load at three DC voltages | The Conditions of Use (<https://www.energy.ca.gov/conditions-of-use>) restrict copying and commercial use of some materials; this conflicts with redistribution under GPL-3.0 | Not in the repository (decision of 25 Nov 2026). A local import tool for a user-downloaded file may be added later. |
| Perkins 4000 Series ElectropaK sheets (4008-30TAG1, PN3107/11/15; 4008-30TAG3, PN3106/11/16) | No fuel-consumption table in the retrieved two-page sheets | Not used; the generic SFOC curve is relabelled as illustrative (see above) |

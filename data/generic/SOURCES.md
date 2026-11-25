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
| `genset/sfoc_curve_perkins_approx.csv` | Diesel genset SFOC vs load (0.10 to 1.0 pu), minimum 187 g/kWh at 0.75 pu | Illustrative SFOC curve, author-defined, inspired by NTNU HML experimental data for a Perkins 2506C-E15TAG1 diesel engine (Miyazaki et al. 2016, IEEE Access 4: 8793-8804, see References) and literature-reported SFOC behaviour. Not a digitisation; values lie below the measured curve (minimum 187 vs about 200 g/kWh). Used for comparing management strategies. | GPL-3.0-or-later | 2026-05-28 | None (values unchanged; relabelled 25 Nov 2026, maintainer). The file name is historical. |
| `genset/sfoc_sorensen2017_hml400kw_fixed1500rpm.csv` | SFOC vs output power, NTNU Hybrid Marine Lab 400 kW diesel engine (Perkins 2506C), fixed speed 1500 r/min (50 Hz curve); 30 to 400 kW (columns `power_kw`, `sfoc_g_per_kwh`) | A. J. Sørensen, R. Skjetne, T. Bø, M. R. Miyazaki, T. A. Johansen, I. B. Utne, E. Pedersen, "Toward safer, smarter, and greener ships: using hybrid marine power plants", IEEE Electrification Magazine 5(3) (2017) 68-73, doi:10.1109/MELE.2017.2718861, Fig. 7(b) | © 2017 IEEE; numeric values digitised from the figure, with citation | 2026-11-25 | Digitised from the raster of Fig. 7(b) (1045 x 517 px covering 0 to 400 kW and 150 to 350 g/kWh): axes calibrated on the 7 + 3 interior gridlines (residuals below 0.5 kW and 0.15 g/kWh), curve traced by colour, centre row per pixel column, median within +-3 kW of each grid point. Reading uncertainty about +-1.5 g/kWh and +-1 kW (line width, JPEG artefacts). At 350 kW the 50 Hz curve lies under the variable-frequency curve (coincident) and is taken from it. **Power basis: mechanical (assumption).** The figure gives SFOC against output power P_G; taken as engine (shaft) power, consistent with Miyazaki et al. (2016), Fig. 3, for the same engine. Validity 30 to 400 kW (below about 30 kW the curve leaves the plot above 350 g/kWh). |
| `genset/sfoc_sorensen2017_hml400kw_variable_speed.csv` | Same engine, optimum (variable) speed; 30 to 400 kW | Same paper, Fig. 7(b), curve "Variable frequency" | As above | 2026-11-25 | As above. Above about 350 kW the variable-frequency curve is hidden under the 50 Hz curve (coincident) and its values at 375 and 400 kW are taken from that curve. The curve has two shallow local minima (about 110 and 325 kW; rises of 2.7 g/kWh at 150 kW and 1.6 g/kWh at 375 kW), visible in the figure and larger than the reading uncertainty; kept as read, not smoothed. Power basis: mechanical (assumption, as above). Validity 30 to 400 kW. |
| `genset/sfoc_perkins_4008tag1a.csv` | SFOC vs gross engine power, Perkins 4008TAG1A ElectropaK, 1500 r/min (columns `power_kw`, `sfoc_g_per_kwh`, `rating`) | Perkins Engines Company Limited, Technical Data 4000 Series 4008TAG1A / 4008TAG2A Diesel Engine - ElectropaK, Publication No. TSL4252E, Issue 7 (distributed by TWSSA Power), table "Fuel consumption gross", 4008TAG1A (tropical and temperate identical) | © Perkins Engines Company Limited, marked "Perkins Confidential: GREEN" (unrestricted class); numeric values with citation | 2026-11-25 | Tabulated values: 217, 207, 201 g/kWh at 25, 50, 75 % of prime; 203 at continuous baseload; 206 at prime; 210 at standby. Powers: gross engine power from the data sheet's general installation table (prime 805 kWb, baseload 644 kWb, standby 882 kWb; 25 to 75 % of 805 kWb). **Power basis: mechanical (gross engine power).** Consistency: 206 g/kWh x 805 kW / 195 l/h = 850 g/l (diesel). Validity 201 to 882 kWb. Data sheet note: indicative figures, assumes complete combustion, ISO 3046/1 reference conditions; tolerance per ISO 8528-1. Values only; the data sheet itself is not stored in the repository. |
| `genset/sfoc_zahedi2014_300kw_fixed.csv` | SFOC vs mechanical power, 300 kW six-cylinder diesel engine (30 r/s), fixed speed; 85 to 300 kW | B. Zahedi, L. E. Norum, K. B. Ludvigsen, "Optimized efficiency of all-electric ships by dc hybrid power systems", Journal of Power Sources 255 (2014) 341-354, Table A.1 | Publisher copyright (Elsevier); numeric values with citation | 2026-11-25 | Tabulated: 242, 224, 204.3, 206 g/kWh at 85, 150, 220, 300 kW. **Power basis: mechanical** (as stated in the table title). Validity 85 to 300 kW. |
| `genset/sfoc_zahedi2014_300kw_variable.csv` | Same engine, variable speed | Same paper, Table A.1 | As above | 2026-11-25 | Tabulated: 219, 206.4, 197, 206 g/kWh at 85, 150, 220, 300 kW. Power basis: mechanical. Validity 85 to 300 kW. |
| `genset/fc_zahedi2014_300kw_quadratic_electrical.csv` | Fuel-rate coefficients F = c0 + a P + b P^2 [g/h], P electrical power [kW], fixed and variable speed (not an SFOC curve; reference data) | Same paper, Table A.2 | As above | 2026-11-25 | Tabulated coefficients: fixed c0 = 12 761.7 g/h, a = 92.38 g/kWh, b = 0.235 g/(kWh kW); variable 8488.1, 115.65, 0.202. **Power basis: electrical.** Check at 300 kWe: 205.4 (fixed) and 204.5 (variable) g/kWh, close to Table A.1 at 300 kW (206 g/kWh, mechanical). |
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
M. R. Miyazaki, A. J. Sørensen, N. Lefebvre, K. K. Yum, E. Pedersen, "Hybrid modeling of
strategic loading of a marine hybrid power plant with experimental validation", IEEE Access 4
(2016) 8793-8804, doi:10.1109/ACCESS.2016.2629000 (© 2016 IEEE; personal and research use,
redistribution requires IEEE permission).

## Genset SFOC cross-checks (recorded here only)

Fixed speed 1500 r/min, NTNU HML Perkins 2506C (SFOC in g/kWh against P_G):

| P_G (kW) | Sørensen et al. (2017) Fig. 7(b), 50 Hz (stored) | Miyazaki et al. (2016) Fig. 3 (digitised, same method) | Difference |
|---|---|---|---|
| 150 | 225.2 | 224.3 | 0.9 |
| 200 | 219.0 | 219.0 | 0.0 |
| 250 | 211.9 | 211.7 | 0.2 |
| 300 | 206.6 | 206.4 | 0.2 |
| 350 | 202.3 | 203.1 | -0.8 |

The two figures of the same engine agree within 1 g/kWh over 150 to 350 kW, which supports
taking Fig. 7(b) on the same (mechanical) basis as Miyazaki Fig. 3. Z. Wu, L. Thorat,
R. Skjetne, "Comparison of fuel consumption on a hybrid marine power plant with low-power versus
high-power engines", OMAE2018-77959 (© 2018 ASME), Table 1, gives 205 to 245 g/kWh for the
Perkins 2506C (minimum and maximum SFOC). The stored fixed-speed curve spans 198.6 (400 kW) to
245 g/kWh (about 79 kW) in that band, and rises above 245 g/kWh below about 79 kW; the minimum
lies about 6 g/kWh below Table 1. Their Table 1 range likely comes from the Perkins 2506C
manufacturer brochure (their ref. [9]), while Fig. 7(b) is the HML measurement, so a gap of
about 6 g/kWh at the minimum is expected; not resolved further. Maintainer check values (independent reading of Fig. 7(b)): fixed about
232/222/208/200 and variable about 220/220/205/200 g/kWh at 100/200/300/400 kW; the stored
values differ by at most 3.0 g/kWh (`tests/unit/test_genset_sfoc_data.py`).

## Public sources checked and not used (25 Nov 2026)

| Source | Why not used | Status |
|---|---|---|
| NTNU Open, master thesis by Helland (2017), "Evaluation of a Medium-Voltage High-Power Bidirectional Dual Active Bridge DC/DC Converter for Marine Applications" (<https://hdl.handle.net/11250/2446945>) | Calculated efficiency with conduction losses only and an ideal transformer, so efficiency rises at light load; not representative of a converter curve | Not used as data; background citation at most |
| California Energy Commission, Grid Support Inverter List, full data (<https://solarequipment.energy.ca.gov/Home/DownloadtoExcel?filename=InvertersList>): measured efficiency at 10 to 100 % load at three DC voltages | The Conditions of Use (<https://www.energy.ca.gov/conditions-of-use>) restrict copying and commercial use of some materials; this conflicts with redistribution under GPL-3.0 | Not in the repository (decision of 25 Nov 2026). A local import tool for a user-downloaded file may be added later. |
| Perkins 4000 Series ElectropaK sheets (4008-30TAG1, PN3107/11/15; 4008-30TAG3, PN3106/11/16) | No fuel-consumption table in the retrieved two-page sheets | Not used; the generic SFOC curve is relabelled as illustrative (see above) |

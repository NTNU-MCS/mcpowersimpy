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
| `battery/wang2011_lfp_life_model.csv` | Pre-exponential factor of the capacity-fade law vs C-rate (columns `c_rate`, `a_pu`) for graphite/LiFePO4 cells | J. Wang et al., "Cycle-life model for graphite-LiFePO4 cells", Journal of Power Sources 196 (2011) 3942-3948, doi:10.1016/j.jpowsour.2010.11.134, Table 3: B = 31 630 (C/2), 21 681 (2C), 12 934 (6C), 15 512 (10C) for Q_loss in %; with E_a = 31 700 J/mol, 370.3 J/(mol C-rate), z = 0.55, Ah = cycle number x DOD x full cell capacity (2.2 Ah cells derated to 2.0 Ah) | Numeric values with citation (journal article, publisher copyright) | 2026-11-25 | Divided by 100 for per unit. Values checked by the maintainer against Table 3 (25 Nov 2026); the HES background note's 189.34 at 6C is a typo. N. P. Reddy, R. Skjetne, O. S. Os, D. Papageorgiou, IEEE J. Emerg. Sel. Topics Ind. Electron. 5 (2024) 149-166, doi:10.1109/JESTIE.2023.3331230, Table II, use A = 19 300 (at the nominal 2C) and E_a = 31 500 J/mol, which differ from Wang Table 3 (21 681 at 2C; 31 700 J/mol); Wang's values are kept. **LiFePO4 only; refit for other chemistries (for example NMC).** The source calls the factor B; the code calls it A (`docs/modules/battery_pack.md`). A is not monotonic in the C-rate. |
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
| `efficiency/ghimire2022_table8_models.csv` | Coefficients of the component efficiency models eta(x) = (p2 x^2 + p1 x + p0) / (q2 x^2 + q1 x + q0) [%], x = load in % of rated power, taken as output power: generator, motor, buck (charging) and boost (discharging) DC/DC, inverter, diode rectifier | P. Ghimire, M. Zadeh, J. Thorstensen, E. Pedersen, "Data-driven efficiency modeling and analysis of all-electric ship powertrain: a comparison of power system architectures", IEEE Trans. Transp. Electrific. 8(2) (2022) 1930-1943, doi:10.1109/TTE.2021.3123886, Table VIII | CC BY-NC-ND 4.0 (article); numeric coefficients with citation | 2026-11-25 | Coefficients as printed (read from the table and checked: each model reproduces the printed eta_P (peak) and eta_F (100 % load) within 0.05 %). The diode rectifier model is linear (q = 0, 0, 1). The source models assume zero no-load loss. Validity 5 to 100 % load. |
| `<group>/ghimire2022_<component>_eta_vs_load.csv` (`generator/`, `drive/` motor, `bess_converter/` buck and boost, `lvdc_lvac_inverter/`, `rectifier/`) | Efficiency vs load (columns `load_pu`, `eta`), 0.05 to 1.0 pu in steps of 0.05 | Same paper, Table VIII models | As above | 2026-11-25 | Sampled from the models by `tools/gen_ghimire2022.py` (`reporting/ghimire2022.py`). Below 5 % load the efficiency is held at its 5 % value (end hold of the pwl curves), following S. Najjaran, R. Skjetne, Ocean Engineering 322 (2025) 120223 (CC BY). Najjaran and Skjetne use the earlier 2021 APEC coefficient set of Ghimire et al. for the inverter and the motor; this repository uses the 2022 TTE set. The buck (charging) and boost (discharging) curves form the reverse and forward parts of a `directional` BESS converter efficiency. |
| `efficiency/ghimire2022_quadratic_loss_fits.csv` | Quadratic loss fit per component, P_loss = a0 + a1 P + a2 P^2 on the rated power (a0, a2 in per unit of rating), with the absolute efficiency error | Derived from the sampled tables above | GPL-3.0-or-later (processing); source as above | 2026-11-25 | Non-negative least squares in the loss domain (output referred), `core.efficiency.fit_quadratic_loss`; error reported on the 5 % grid and on a 1 % grid over 5 to 100 %. All six fits are within +-0.3 % (worst 0.066 %, motor). **Model of record: the fitted quadratic (all six fit within +-0.3 %); the sampled table with the 5 % hold is the alternative.** **The fitted a0 (standby loss at zero transfer, 0.0006 to 1.8 % of rating) is an addition of this repository; the source assumes zero no-load loss.** |
| `battery/ghimire2022_battery_efficiency_models.csv` | Battery efficiency models eta(SoC, C-rate) [%] = c0 + c_soc x + c_crate y + c_soc_crate x y + c_crate2 y^2 + c_soc_crate2 x y^2 + c_crate3 y^3, x SoC in %, y C-rate; charging C 0.1 to 2.5, discharging C 0.5 to 3.0 | Same paper, Table VIII | As above | 2026-11-25 | Coefficients as printed (charging eta at SoC 0, C 0 = 98.2006 % = printed eta_P; discharging eta at SoC 100 %, 0.5 C = 99.42 % = printed eta_P). **Validation reference for the battery ECM only, not a model input** (no LHV basis applies). |
| `converters/dab_chen2023_4kv1kv.csv` | MV DAB efficiency vs transmission power, 4 kV / 1 kV, 200 kW prototype (columns `power_kw`, `p_pu` on 200 kW, `eta`, `direction`, `point_type`) | R. Chen et al., "Analysis and design for medium voltage dual active bridge converter based on series-connected SiC MOSFETs", IEEE Trans. Power Electron. 38(12) (2023) 15620-15633, doi:10.1109/TPEL.2023.3319336, Fig. 18 | © 2023 IEEE; numeric values digitised from the figure, with citation | 2026-11-25 | Digitised from the raster of Fig. 18 (1618 x 1234 px): axes calibrated on the interior gridlines (-100, 0, 100 kW; 92 to 98 %; residuals below 0.5 kW and 0.01 %), circle centres by ring-template matching on the red and blue masks; markers lie at 20 kW steps (powers stored at the nominal steps). Reading uncertainty about +-0.05 % abs. `point_type`: red circles = measured (20 to 100 kW, forward), blue = predicted by the authors' loss model (120 to 200 kW forward and the whole reverse direction). Forward = primary (MV, series SiC side) to secondary (LV), as in the paper; power taken as output power (assumption). A quadratic loss fit misses +-0.3 % (0.95 % forward, 1.45 % reverse, steep light-load drop at the mode boundaries): the table is the model of record (fit report). Validity 20 to 200 kW each direction. |
| `battery/tran2021_lfp_ecm_coefficients.csv` | Thevenin ECM parameters of 20 Ah LFP pouch cells, X = b0 + b1 SOH + b2 T + b3 SOC, X = R0, R1 [micro-ohm], C1 [F]; SOH in %, T in degC, SOC in % | M.-K. Tran et al., "A comprehensive equivalent circuit model for lithium-ion batteries, incorporating the effects of state of health, state of charge, and temperature on model parameters", Journal of Energy Storage 43 (2021) 103252, doi:10.1016/j.est.2021.103252, Table 2 and Eq. (3) | © 2021 Elsevier Ltd, all rights reserved; numeric coefficients with citation | 2026-11-25 | Coefficients as printed. **Units inferred from the figures and text, not stated with Table 2 in the paper:** resistances in micro-ohm and capacitance in F (Figs. 5 to 7 axes); SOH in %, T in degC and SOC in % (figure axes and Sec. 2); the SOC coefficients only match the reported trends with SOC in %. Cells: LiFePO4/graphite, 3.3 V, 20 Ah nominal (Table 1). Fitted on cells at SOH 92, 78.5 and 65 %, 5 to 45 degC, SOC 10 to 90 % (validation at SOH 72.9 and 85.5 %). `plant/storage/ecm_reference.py` clamps to T 5 to 45 degC, SOC 10 to 90 %, SOH 65 to 100 %; **SOH above 92 % is an extrapolation** (flagged). Sample: R0 = 2664.2 micro-ohm at SOH 100 %, 25 degC, SOC 50 %. Same chemistry (LFP) as the Wang et al. (2011) ageing law. Reference for the battery ECM; `BatteryPack` uses constant r0, rp, tau_p. Cross-check against the Ghimire et al. battery models: steady-state efficiency within 1.6 % abs at 0.5 to 2 C (up to 3.9 % at 3 C discharge), see below. |
| `fuel_cell/najjaran2025_fc_eta_vs_load.csv` | Net efficiency of a PEM fuel cell vs load, at the FC net output before the DC/DC converter (columns `p_pu`, `eta`): 10 vertices of a piecewise-linear curve, 0 to 1 pu; peak 0.61 at 0.15 pu, 0.47 at 1 pu | Source of record: S. Najjaran, R. Skjetne, "Nested optimal energy scheduling and power allocation for zero-emission high-speed passenger vessels", Ocean Engineering 322 (2025) 120223, doi:10.1016/j.oceaneng.2024.120223, Fig. 2. Vertex positions located from the vector graphic of the same curve in S. Najjaran, R. Skjetne, J. M. K. Godø, OMAE2023-104731, doi:10.1115/OMAE2023-104731, Fig. 1 (y-axis labelled [%], values are fractions); numerical values only. The same curve also appears in S. Najjaran, R. Skjetne, J. Phys.: Conf. Ser. 2867 (2024) 012007, doi:10.1088/1742-6596/2867/1/012007, Fig. 3 (cross-check). Origin given by the authors: S. Fjelldal, NTNU MSc thesis (2022), not consulted | CC BY 4.0 (source of record) | 2026-11-27 | The figures plot a polyline. Vertex positions read from the vector paths of OMAE2023 Fig. 1 (tick calibration residual below 4e-5 pt): P = 0, 5, 7, 10, 15, 30.75, 50.5, 70.25, 90.5, 100 %. Checked against the raster of the 2025 Fig. 2 (1001 x 739 px, gridline calibration residual 0.4 px in P, 1.1 px in eta; curve traced by colour, centre row per column): RMS deviation 0.0003, maximum 0.0010 in eta over P > 6 %, within the reading uncertainty (about +-0.003 in eta). Cross-check against the 2024 Fig. 3 below. The value at P = 0 (0.01) is read as about 0.015 +-0.005 from the rasters (line end) and lies below the 10 % minimum load; it is not reached in operation. **Basis:** FC net output before the DC/DC converter in all three papers (the 2024 paper applies a separate converter efficiency of 0.989; the 2025 Fig. 1 shows a separate converter). Applied to the stack net power in option A and, by default with a converter model, in option B (`fuel.power_ref: stack`, `docs/modules/fuel_cell_system.md`). The hydrogen-rate curve of the same figure is not stored: mu = P / (eta LHV) gives about 800 kW at 51.07 kg/h and eta 0.47, which matches neither the 200 kW module nor the systems of the papers. |
| `fuel_cell/fc_voltage_decay_rates.csv` | PEM fuel-cell voltage-decay rates per cell (columns `parameter`, `value`, `unit`, `basis`): low power 10.17 µV/h, high power 11.74 µV/h, transient 0.0441 µV/kW, start/stop 23.91 µV/cycle; derived transient rate 0.21168 µV per pu | T. P. Fletcher, R. H. Thring, M. Watkinson, "An energy management strategy to concurrently optimise fuel consumption & PEM fuel cell lifetime in a hybrid vehicle", Int. J. Hydrogen Energy 41(46) (2016) 21503-21515, doi:10.1016/j.ijhydene.2016.08.157, Table 2 (rates) and Table 1 (4.8 kW stack) | CC BY 4.0 (version of record, Elsevier, open access) | 2026-11-27 | Values as printed (checked on p. 21508). Per-unit transient rate = 0.0441 µV/kW x 4.8 kW = 0.21168 µV per pu change (`docs/modules/fuel_cell.md`). Regime thresholds 0.1 and 0.9 pu from N. P. Reddy et al. (2024), see the Battery row above for the reference; Fletcher et al. place the high-power split at about 0.8 of full load (p. 21507, no degradation below about 80 % of full load according to the manufacturer). Reddy et al. (2024), Table I, give alpha = 20.34 and 23.48 µV/h, twice the Fletcher rates (linear form with the same mean), beta = 0.0441 µV/kW as Fletcher, and swap the condition labels of alpha_low and alpha_high with respect to their eqs. 10 and 11. Licence note: the Loughborough repository record of the same version (<https://hdl.handle.net/2134/22541>) lists CC BY-NC-ND 4.0; the version of record states CC BY 4.0. |
| `fuels/fuels.csv` | Lower calorific value (MJ/kg) and CO2 conversion factor C_F (t-CO2/t-fuel) per fuel (columns `fuel`, `lhv_mj_per_kg`, `cf_co2_t_per_t`, `source`): diesel/gas oil, LFO, HFO, LPG propane and butane, ethane, LNG, methanol, ethanol; hydrogen | IMO, Resolution MEPC.364(79), "2022 Guidelines on the method of calculation of the attained Energy Efficiency Design Index (EEDI) for new ships", MEPC 79/15/Add.1, Annex 9, para. 2.2.1 (table of C_F), adopted at MEPC 79 (2022); <https://wwwcdn.imo.org/localresources/en/KnowledgeCentre/IndexofIMOResolutions/MEPCDocuments/MEPC.364(79).pdf>. Hydrogen: LHV 120 MJ/kg (33.33 kWh/kg, the fuel-cell value of record, Najjaran and Skjetne 2025, Table 2), C_F = 0 (no carbon) | Public IMO resolution (factual values) | 2026-12-02 | Values as printed (kJ/kg converted to MJ/kg); checked against the resolution text on 2 Dec 2026 and by the maintainer against the EEDI guideline table. C_F is a tank-to-wake factor of the fuel's carbon content; well-to-wake factors and biofuel blends are set per genset (`co2_kg_per_kg_fuel`, `emission_basis`). Hydrogen does not appear in the IMO table. The fuel-cell model keeps its own `lhv_kwh_per_kg` parameter for hydrogen |
| `lvdc_lvac_inverter/eff_vs_power_generic.csv` | LVDC/LVAC inverter efficiency vs power (50 to 1000 kW), eta in % | Synthetic, author-defined from common criteria for LV inverters | GPL-3.0-or-later | 2026-05-14 | None |
| `load_profiles/dewatra_prop_hotel_profile.csv` | 30 min propulsion and hotel load profile | Synthetic; DeWaTra-type mission | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/dewatra_prop_hotel_profile_6h.csv` | 6 h propulsion and hotel load profile (3895.1 kWh served, peak 945 kW) | Synthetic; profile of Sakhrieh and Skjetne, DeWaTra 2026, Fig. 3 | GPL-3.0-or-later | 2026-05-28 | None |
| `load_profiles/lvac_step_profile.csv` | LVAC load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |
| `load_profiles/ship_mvdc_lvac_profile.csv` | MVDC propulsion and LVAC hotel load steps | Synthetic test profile | GPL-3.0-or-later | 2026-05-19 | None |

The fuel-cell curves stored in `data/generic/fuel_cell/` before WP0 were project partner data
and were removed in WP0. The present files (WP3) are taken from the public sources listed above
only.

Loss fits of the efficiency curves against the +-0.3 % target: `docs/verification/wp2_fit_report.md`
(`tools/fit_loss.py`). The four synthetic converter curves and the six Ghimire et al. (2022)
component curves meet the target with a quadratic loss fit; the Chen et al. (2023) DAB curves do
not (table model of record).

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
| Fuel-cell stack polarization (`units/fuel_cell_pr.yaml`, `units/fuel_cell_system_cr.yaml`, `subsystems/fc_bess_lvdc_trip.yaml`, `subsystems/fc_system_bess_trip.yaml`) | `polarization: {type: linear, e_oc_v: 900, v_max_v: 800, v_min_v: 430, i_min_a: 20, i_max_a: 280}`, `n_cells: 900`, `di_max_a_per_s: 28` | N. P. Reddy, R. Skjetne, O. S. Os, D. Papageorgiou, IEEE J. Emerg. Sel. Topics Ind. Electron. 5 (2024) 149-166, doi:10.1109/JESTIE.2023.3331230: Table III (linear polarization, from Motapon et al.), Sec. II-B (900 cells; EoL at 10 % voltage loss under rated current), eq. 31 (current slew 0.1 I_max per s) | Slew 0.1 x 280 A/s. The source stack is 120 kW; the linear model gives 120.4 kW at I_max |
| Fuel-cell rating | `p_rated_w: 100000` (stack); option B `p_rated_w: 92551.947` (LVDC output at the 100 kW stack rating through the boost converter) | Repository choice (WP3 approval, change 2) | Below the 120.4 kW maximum of the stack model so that the rating stays reachable at the end of life (maximum 104.1 kW with dV = 0.1 v_BoL(i_rated); `docs/modules/fuel_cell.md`). Option B: p_out + a0 + a1 p_out + a2 p_out^2 = 100 kW |
| Fuel-cell minimum load, ramp, LHV | `p_min_pu: 0.1`, `ramp_p_pu_per_s: 0.1`, `lhv_kwh_per_kg: 33.33` | Najjaran and Skjetne (2025) (see the data file above), Sec. 2.3.1 (P_min typically 10 % of the rated power) and Table 2 (200 kW module, ramp 20 kW/s, LHV 33.33 kWh/kg; FC data from Ballard, 2024) | Ramp 20 / 200 = 0.1 pu/s; agrees with Reddy et al. (2024), 0.1 I_max per s |
| Fuel-cell reference filter (`units/fuel_cell_system_cr.yaml`) | `tau_ref_s: 10` | Najjaran and Skjetne (2024) (see the data file above), Sec. 4.1 (tau_FC = 10 s) | EMS reference-filter constant, not a plant limit |
| Fuel-cell voltage decay | rates of `fuel_cell/fc_voltage_decay_rates.csv` | Fletcher et al. (2016), see the data file above | `form: constant` (default) |
| FC converter loss (option A converter and option B system efficiency) | `quadratic_loss` a0_w 42.8558, a1 0.00242875, a2_per_w 8.38259e-7 | Ghimire et al. (2022) boost (discharging) fit, `efficiency/ghimire2022_quadratic_loss_fits.csv` (curve of record for the FC converter; Reddy et al. 2024 also model it as a unidirectional boost) | a0 and a2 from per unit of the 100 kW FC rating to W: a0 = 0.000428558 x 1e5 W, a2 = 0.0838259 / 1e5 W |
| FC-converter minimum draw (`subsystems/fc_bess_lvdc_trip.yaml`) | `p_in_min_w: 10000`, `p_min_pu: 0`, `ramp_p_pu_per_s: 0.08` | Derived: P_min = 0.1 x 100 kW (BoP lumped, P_net = P_gross); no reverse flow into the stack (C6); 8 kW/s at LVDC keeps the stack-side ramp within 0.1 pu/s with the boost loss | None |
| BESS for the FC scenarios (`subsystems/fc_*_trip.yaml`) | 125 Ah (100 kWh at 800 V), 250 A, 2 C, SoC 0.2 to 0.8, converter 97 % | Synthetic | None |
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

## Battery ECM cross-check (recorded here only)

Steady-state efficiency of a Tran et al. (2021) cell (20 Ah, OCV taken as the 3.3 V nominal,
25 degC, constant current after the RC transient: discharge eta = (OCV - I (R0 + R1)) / OCV,
charge eta = OCV / (OCV + I (R0 + R1))) against the Ghimire et al. (2022) battery models (%):

| Mode | SoC (%) | C-rate | Tran, SOH 100 % | Tran, SOH 92 % | Ghimire | Difference (SOH 100 %) |
|---|---|---|---|---|---|---|
| charging | 30 | 1.0 | 96.38 | 95.86 | 96.38 | 0.00 (96.3799 vs 96.3824; checked, not a copy error) |
| charging | 50 | 0.5 | 98.38 | 98.11 | 97.28 | +1.10 |
| charging | 50 | 1.0 | 96.82 | 96.29 | 96.39 | +0.43 |
| charging | 50 | 2.0 | 93.83 | 92.85 | 94.14 | -0.32 |
| charging | 80 | 1.0 | 97.48 | 96.94 | 96.39 | +1.08 |
| discharging | 30 | 1.0 | 96.24 | 95.68 | 95.92 | +0.33 |
| discharging | 50 | 0.5 | 98.36 | 98.07 | 97.68 | +0.68 |
| discharging | 50 | 1.0 | 96.71 | 96.15 | 96.41 | +0.30 |
| discharging | 50 | 2.0 | 93.42 | 92.29 | 94.01 | -0.58 |
| discharging | 50 | 3.0 | 90.13 | 88.44 | 93.01 | -2.88 |
| discharging | 80 | 1.0 | 97.41 | 96.85 | 97.15 | +0.26 |

Agreement within about 1.6 % at 0.5 to 2 C over SoC 30 to 80 %; at 3 C discharge the linear ECM
gives 2.9 to 3.9 % lower efficiency. The two sources describe different cells and systems (a
20 Ah cell versus a ship battery model); the comparison is a plausibility check, not a fit.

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

## Fuel-cell efficiency cross-check (recorded here only)

Efficiency at the stored vertices (`fuel_cell/najjaran2025_fc_eta_vs_load.csv`) from the three
figures of the same curve. Raster columns: least-squares values of the traced curve on the
stored vertex positions (P > 6 %; the near-vertical segment from 0 to 5 % biases the column
trace).

| P (%) | OMAE2023 Fig. 1, vector paths (stored) | 2025 Fig. 2, raster (curve of record) | 2024 Fig. 3, raster |
|---|---|---|---|
| 7 | 0.58000 | 0.5801 | 0.5804 |
| 10 | 0.60000 | 0.6000 | 0.6020 |
| 15 | 0.61000 | 0.6099 | 0.6107 |
| 30.75 | 0.59925 | 0.5992 | 0.6001 |
| 50.5 | 0.57925 | 0.5793 | 0.5801 |
| 70.25 | 0.54938 | 0.5495 | 0.5502 |
| 90.5 | 0.49850 | 0.4987 | 0.4993 |
| 100 | 0.47000 | 0.4702 | 0.4708 |
| RMS / max deviation of the trace from the stored polyline, P > 6 % | | 0.0003 / 0.0010 | 0.0011 / 0.0045 |

The 2024 Fig. 3 (lossless 640 x 480 px, gridlines at 20 % and 0.1) is read with an exact
calibration; its line is 2 px wide (0.0036 in eta), and its mean offset of +0.0009 and maximum
deviation of 0.0045 are about one line width. The three figures show one data set. Fitting free vertex positions
to the 2025 raster alone gives 30.9, 50.6 and 71.4 % for the three weak kinks (round values 30,
50 and 70 % fit with RMS 0.0006); the vector paths resolve these positions.

## Public sources checked and not used (25 Nov 2026)

| Source | Why not used | Status |
|---|---|---|
| Nikolian et al. (2016), NMC cell ECM (CC BY) | Optional later: only the Table 1 cell specification would be stored | Not used yet |
| NTNU Open, master thesis by Helland (2017), "Evaluation of a Medium-Voltage High-Power Bidirectional Dual Active Bridge DC/DC Converter for Marine Applications" (<https://hdl.handle.net/11250/2446945>) | Calculated efficiency with conduction losses only and an ideal transformer, so efficiency rises at light load; not representative of a converter curve | Not used as data; background citation at most |
| California Energy Commission, Grid Support Inverter List, full data (<https://solarequipment.energy.ca.gov/Home/DownloadtoExcel?filename=InvertersList>): measured efficiency at 10 to 100 % load at three DC voltages | The Conditions of Use (<https://www.energy.ca.gov/conditions-of-use>) restrict copying and commercial use of some materials; this conflicts with redistribution under GPL-3.0 | Not in the repository (decision of 25 Nov 2026). A local import tool for a user-downloaded file may be added later. |
| Perkins 4000 Series ElectropaK sheets (4008-30TAG1, PN3107/11/15; 4008-30TAG3, PN3106/11/16) | No fuel-consumption table in the retrieved two-page sheets | Not used; the generic SFOC curve is relabelled as illustrative (see above) |

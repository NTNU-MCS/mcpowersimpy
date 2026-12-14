# KPI book

Module: `mcpowersimpy.kpi.book` (with `kpi.fuels`, `kpi.emissions`). WP5, D4.2 Ch. 8.

Every run summary holds the KPI book under `kpis.book` (`book_version` 1), next to the engine KPIs
of WP1 to WP4, which are unchanged. The engine feeds every committed row to the book, so the book
does not depend on the log profile or the decimation. `kpi.book.from_run(run_dir)` evaluates the
same code on a written run folder (report regeneration of runs written before WP5): exact for the
`full` profile at decimation 1, approximate otherwise (missing channels give None; sums use the
logged row spacing); the result is marked `recomputed`.

Units are identified by category and type from the run record (`units`, with `ratings`), never by
name.

## Notation

dt plant step (row spacing), sums over all rows, T = n dt the run duration;
P_out,u = -(sum of the port powers of u), the power the unit delivers;
E [kWh] = sum P dt / 3.6e6. "Producers" are the units of category producer (gensets, fuel cells,
power sources), "storage" the energy storage units.

## Sections

| Key | Definition | Unit |
|---|---|---|
| `energy.sources.<u>.out_kwh`, `in_kwh` | sum max(0, P_out,u) dt, sum max(0, -P_out,u) dt (producers and storage) | kWh |
| `energy.prime_kwh` | E_prime = sum over producers of `out_kwh` (D4.2 Ch. 8: energy drawn from prime sources) | kWh |
| `energy.storage_delta_kwh` | dE_store = sum over the batteries of Q_nom mean(SoH) int from soc_init to SoC_end of OCV(s) ds (the OCV curve of the run record, piecewise linear; the SoC refers to SoH Q_nom): stored energy on the SoC basis; E_nom (SoC_end - soc_init) without an OCV curve | kWh |
| `energy.storage_delta_ocv_kwh` | -sum P_ocv dt over the batteries (`P_ocv_W` = OCV i_eff, i > 0 discharging, i_eff = eta_c i on charge): energy into the chemical store booked at the start-of-step OCV; it closes the electrical loss balance and equals the SoC basis up to the quadrature of the start-of-step OCV (WP8; until WP7 it exceeded the SoC basis by the unbooked charge-efficiency loss, about 1 kWh over the 6 h SST vessel mission) | kWh |
| `energy.prime_soc_corrected_kwh` | E_prime - dE_store (paired runs that end at different SoC) | kWh |
| `energy.load_served_kwh`, `load_demand_kwh` | served: sum over consumers of their terminal power minus the unserved power of the balance (`system.unserved_power_w`: the demand of loads on an island without a source, a dead bus or a saturated balancing set, which keep their flow); demand: the terminal power plus the flow reduction of the loads (`P_unserved_W`: shedding, limits; 0 for a load switched off or not running) | kWh |
| `energy.loads.<u>.{terminal_kwh, shaft_kwh, drive_loss_kwh, shaft_demand_kwh}` | loads with a drive (WP6): terminal energy, sum `P_shaft_W` dt, sum `P_loss_drive_W` dt; shaft demand for shaft-power traces (sum `P_shaft_demand_W` dt); the key is absent without such loads | kWh |
| `fuel.units.<u>.kg`, `.sfoc_mean_g_per_kwh` | sum mdot_fuel dt; 1000 m / E_out,u | kg, g/kWh |
| `fuel.by_fuel.<f>`, `fuel.total_kg` | by the genset's `fuel` (`unspecified` without one) | kg |
| `fuel.energy_kwh` | sum m_f LHV_f / 3.6 (LHV in MJ/kg) + m_H2 LHV_H2 (the fuel cell's `lhv_kwh_per_kg`) | kWh |
| `h2.units.<u>.kg`, `h2.total_kg` | sum mdot_H2 dt (`FuelCell`, `FuelCellSystem`) | kg |
| `emissions.co2.kg` | sum over gensets of sum mdot_CO2 dt (mdot_CO2 = factor mdot_fuel) + `shore_kg` | kg |
| `emissions.co2.shore_kg` | sum over power sources of E_out `co2_g_per_kwh` / 1000 (shore or grid supply) | kg |
| `emissions.co2.g_per_kwh_served` | 1000 m_CO2 / E_served (D4.2: CO2 per kWh) | g/kWh |
| `emissions.nox.kg` | sum mdot_NOx dt (only with a genset `nox` curve) | kg |
| `losses.stages.<u>.kwh`, `.share` | sum P_loss dt; share of the total | kWh, - |
| `losses.stages.<u>.eta` | converters: E_out / E_in with E_in = sum of the power into the unit at all ports, E_out = sum of the power out of it (direction-free); gensets: E_out / sum P_int dt (P_int: air-gap power; package review S4); consumers: E_useful / E_in = sum(-P_int) dt / sum P dt; None for storage and sources | - |
| `losses.by_type.<T>.kwh`, `losses.total_kwh`, `losses.share_of_prime` | by unit type; total; total / E_prime | kWh, - |
| `supply.unserved_kwh`, `.max_unserved_w` | from `system.unserved_power_w` | kWh, W |
| `supply.unserved_duration_s` | time with unserved power above `slack_tol_pu` S_base on any bus | s |
| `supply.blackout.events`, `.max_duration_s`, `.duration_s`, `.by_bus`, `.basis` | intervals of unserved power on a dead island (running units, no balancing unit; bus channel `bus.<b>.dead`; loads keep their demand on a dead bus, WP4). Runs logged before WP8 have no dead flag: `basis` "all unserved (no dead flag)" | -, s |
| `supply.saturation.events`, `.max_duration_s`, `.duration_s`, `.by_bus` | intervals of unserved power on an energised island whose balancing set cannot cover the demand (WP8; until WP8 counted as blackout) | -, s |
| `supply.loads.<u>.unserved_kwh`, `supply.clipped_kwh`, `.curtailed_kwh`, `.clipped.<u>.kwh` | flow reduction per load (`P_unserved_W`; the unserved power of an island is booked at its root bus, in `supply.unserved_kwh` and `blackout.by_bus` or `saturation.by_bus`, and is not attributed to single loads; the report lists the loads on each affected bus); transfer clip and curtailment | kWh |
| `grid.max_abs_residual_pu`, `.by_bus.<b>` | maximum bus residual (D4.2 target <= 1e-3 pu) | pu |
| `grid.dc.<b>.max_abs_v_dev_pu`, `.time_outside_tol_s` | for DC links (DC buses with a converter port and no producer or storage port; a stack or battery bus follows its source): max abs(v_pu - 1); time with abs(v_pu - 1) > `kpi.dc_link_tol_pu` | pu, s |
| `compliance.limits.<u>.<flag>_s` | time with each `flag_*` set | s |
| `compliance.ramp.<u>.events`, `.time_s`, `.max_ratio` | abs(dP_out) / dt above the declared ramp (`ratings.ramp_w_per_s` at the rating port, relative tolerance 1e-9) with the unit in RUN in both rows; D4.2 Sec. 3.2: ramp violations as KPI events | -, s, - |
| `compliance.reserve.min_w`, `.below_target_s` | `system.reserve_w`: sum over running producers and storage of their headroom at the output port within the step's window (ramp included; network limits downstream not included); time below the target | W, s |
| `storage.<b>.throughput_ah`, `.throughput_kwh` | sum abs(I_b) dt / 3600; sum abs(P_b) dt at the terminal | Ah, kWh |
| `storage.<b>.efc` | throughput_ah / (2 Q_nom): one EFC is one full charge plus one full discharge, on the Ah basis (independent of the voltage, consistent with the Wang SoH law) | - |
| `storage.<b>.mean_abs_c_rate`, `.max_abs_c_rate` | (1/T) sum abs(I_b)/I_1C dt with I_1C = Q_nom / 1 h (D4.2 Ch. 8); maximum | 1/h |
| `storage.<b>.soc_min`, `soc_max`, `soc_final`, `dsoh` | SoC statistics; SoH(first row) - SoH(last row) | - |
| `storage.<b>.soc_dev_h` | sum abs(SoC - `kpi.soc_ref`) dt / 3600 (Reddy et al. 2024, eq. 15, D_SOC without its rate) | h |
| `storage.<b>.e_nom_kwh`, `.e_nom_basis` | E_nom = Q_nom V_nom; V_nom the `v_nom_v` parameter (datasheet), else OCV(SoC = 0.5) | kWh |
| `storage.<b>.aging` | alpha_cyc EFC + alpha_rate mean abs C (D4.2 Ch. 8), with `kpi.weights` only | - |
| `fuel_cells.<u>` | `h2_kg`, `dv_v`, `q_through_ah`, `v_decay_v_per_ah`, `phi_j`, `k_eol`, `n_starts` (WP3 unit KPIs: V_decay and Phi_J of D4.2 Ch. 8), `k_eol_used` = k_eol(first) - k_eol(last) (k_eol is 1 at BoL, 0 at EoL); `degrad` = beta_v V_decay + beta_j Phi_J with `kpi.weights` | as WP3 |
| `gensets.<u>` | `starts`, `stops` (entries into and exits from RUN after the first row, from `lc_state`), `running_h`, `energy_kwh`, `fuel_kg`, `mean_load_pu` (mean P_out / S_r in RUN) | -, h, kWh, kg, pu |
| `pms.time_in_state_s.<STATE>` | time in IDLE, STARTING, RUN, STOPPING, FAULT (`pms.state`) | s |
| `pms.alarms`, `.timeouts`, `.rejected_commands`, `.role_rejections`, `.gensets`, `.rejected_by_source` | WP4 counters; rejected commands of the event log by source (timeline, eems, eems:view, pms, interlock) | - |
| `costs.fuel`, `.h2`, `.fc_degradation`, `.bess_degradation`, `.total` | only with prices: sum m_f price_f; m_H2 price_hydrogen; C_FC k_eol_used; C_bat dSoH / (1 - SoH_EoL) (operating-cost structure of Reddy et al. 2024 with the plant's own degradation models) | currency |

The EEMS commands are counted in `kpis.eems` (`docs/modules/eems_api.md`).

## Settings

Scenario block `kpi` (all optional): `dc_link_tol_pu` (0.01), `soc_ref` (0.5, Reddy et al.
2024), `reserve_target_w` (else `supervisor.objectives.reserve_w`), `weights` (`alpha_cyc`,
`alpha_rate`, `beta_v`, `beta_j`; D4.2 gives no values), `prices` (`fuel_per_kg` by fuel name,
`hydrogen` for the fuel cells, `fc_cost`, `bess_cost`, `soh_eol` 0.8; else the prices of the EEMS
objectives).

`dc_link_tol_pu` 0.01 is a chosen default. D4.2 Ch. 8 sets "DC-link regulation in steady state:
+-1 % of setpoint"; at L1 a bus is held at its balancing setpoint, so the deviation from the
setpoint is zero by construction. The DC-link deviation KPI therefore measures setpoint offsets
at L1: it is zero unless a setpoint (for example an EEMS v* command) differs from nominal. With
the DC-link model of v1.1 it is planned to become a dynamic check of the bus voltage against
its setpoint (the D4.2 target).

## Fuels and emission factors

`share/data/generic/fuels/fuels.csv` (provenance in `share/data/generic/SOURCES.md`): lower calorific value and
the CO2 conversion factor C_F of IMO MEPC.364(79), para. 2.2.1, for diesel/gas oil, LFO, HFO, LPG
(propane, butane), ethane, LNG, methanol and ethanol; hydrogen with LHV 120 MJ/kg and no carbon.

A genset references its fuel with `fuel` (for example `diesel`). Its CO2 factor is:

| `fuel` | `co2_kg_per_kg_fuel` | Factor used | `ratings.fuel.co2_origin` |
|---|---|---|---|
| given | not given | C_F of the fuel | `fuel table` |
| given | equal to C_F | C_F | `fuel table` |
| given | different | the parameter; build warning | `override` |
| not given | given | the parameter | `parameter` |
| not given | not given | 0 | `default (none)` |

`emission_basis` (`tank_to_wake` default, `well_to_wake`, `other`) labels the factor; the run
record keeps fuel, LHV, factor, origin and basis (`units[].ratings.fuel`), because biofuel and
well-to-wake studies need overrides. D4.2 states emission factors per kWh; the simulator uses
mass factors of the fuel (the IMO convention) and reports the per-kWh value of the run
(`g_per_kwh_served`). A `PowerSource` (shore or grid supply) has a per-kWh factor
`co2_g_per_kwh`.

NOx: an optional genset `nox` curve (the SFOC spec kinds, g/kWh on the SFOC power basis) gives
the channels `nox_flow_kg_s`, `nox_kg` and the book entry `emissions.nox`; Wu, Thorat and Skjetne
(2018) compare engines on such specific-NOx maps. No generic NOx map is shipped.
`kpi.emissions.imo_nox_limit_g_per_kwh(n_rpm, tier)` returns the MARPOL Annex VI regulation 13
limits (Tier I, II, III) as a documented bound for checks.

## Paired runs

D4.2 Ch. 8 compares a baseline and an optimised run under identical loads and limits. The gains
are formed from the books of the two runs by the `compare` command (`docs/modules/cli.md`):
Gain_energy = 1 - E_opt / E_base (E_prime, and the SoC-corrected value), Gain_fuel, Gain_H2,
Gain_CO2 likewise, Gain_BESS_life = 1 - Aging_opt / Aging_base, Gain_FC_life =
1 - Degrad_opt / Degrad_base.

## Verification

`tests/unit/test_kpi_book.py` (six synthetic rows: energies, fuel, losses and genset efficiency
on the air-gap power, EFC, C-rate, SoC deviation, blackout intervals, DC deviation, flags, ramp
events, reserve, starts and running hours, time per state, costs, missing channels),
`tests/integration/test_kpi_book_runs.py` (replay from a `full` CSV run equals the engine book
exactly; fuel, CO2 and H2 equal the unit channels; energy closure E_prime - E_served -
`storage_delta_ocv_kwh` = converter and battery losses + energy into the battery RC capacitor, to
1e-9, on discharge and on charge (charge-efficiency loss booked, WP8); stored energy on the SoC basis; no unserved demand of a switched-off load; FC health cost; fuel reference,
override warning, unknown fuel, shore CO2, battery `v_nom_v`),
`tests/unit/test_fuels_emissions.py` (fuel table as printed in MEPC.364(79), Tier limits, NOx
channels).

## References

- D4.2 Report on Model System Draft, Ch. 8 (KPIs, paired runs, validation targets), Sec. 3.2
  (ramp violations as KPI events), Sec. 3.4 (KPIs, emission factors).
- IMO, Resolution MEPC.364(79), 2022 Guidelines on the method of calculation of the attained
  EEDI for new ships, para. 2.2.1.
- MARPOL Annex VI, regulation 13 (NOx Tier limits).
- N. P. Reddy, R. Skjetne, O. S. Os and D. Papageorgiou, IEEE J. Emerg. Sel. Topics Ind.
  Electron. 5(1): 149-162, 2024 (operating cost: fuel, FC and battery degradation; D_SOC).
- Z. Wu, L. Thorat and R. Skjetne, "Comparison of fuel consumption on a hybrid marine power plant
  with low-power versus high-power engines", OMAE2018-77959 (fuel and specific NOx maps).
- J. Wang et al., "Cycle-life model for graphite-LiFePO4 cells", Journal of Power Sources 196
  (2011) 3942-3948, doi:10.1016/j.jpowsour.2010.11.134 (Ah-throughput basis of the battery aging,
  `docs/modules/battery_pack.md`).

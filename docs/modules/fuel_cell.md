# PEM fuel-cell system

Modules: `mcpowersimpy.plant.producers.fuel_cell` (unit), `mcpowersimpy.plant.producers.fc_stack`
(stack, BoP, fuel and degradation models, shared with `FuelCellSystem`). Category: producer. Unit
contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum
of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `dc` | DC |

| Mode | D4.2 | Behaviour |
|---|---|---|
| `P` (default) | PR (Ext_PowReq) | net-power reference at `dc`; the current follows from P_net(i) = P* |
| `I` | CR (Ext_CurReq) | stack-current reference i_fc* with slew rho_I; port reference -P_net(i_cmd) |
| `Vdc` | stack follows converter | balances its stack bus (option A, deviation No. 14) |
| `off` | | no power |

The current reference of mode `I` starts at `i_set_a` and is changed by the timeline event
`current_reference` or the supervisor command `set_current` (`scenario_schema.md`,
`supervisors.md`).

In option A (FC on its own stack bus behind `FcLvdcConv`), the FC is in `Vdc` and the EMS request
goes to the converter (CP or CC), which carries the stack minimum (`p_in_min_w`) and no reverse
window (`p_min_pu: 0`; the stack cannot absorb power, `absorbs_power = False`; the transfer clip of
the network balance also keeps a reverse request out of the stack).

Minimum load after a start (WP4): the floors `p_min_pu` and `i_min_a` apply once the stack has
reached its minimum load in RUN. After a start through the lifecycle the stack ramps up to the
minimum within its ramp window; a fuel cell configured to start in RUN starts with the floors
active (WP3 behaviour). In option A the converter minimum ramps in at the converter ramp
(`fc_lvdc_conv.md`), and the stack in `Vdc` follows it. PR and CR apply to
an FC on a bus balanced by another unit, and to `FuelCellSystem` (option B). Deviation No. 14,
`fc_lvdc_conv.md`.

## Equations (L1)

Stack current i is the gross current through the cells (D4.2 i_fc).

    v_fc(i) = clip(v_BoL(i), v_min_v, v_max_v) - dV,        dV = n_cells dV_cell
    v_BoL(i) = a0 + a1 i + a2 i^2                            polarization table (least squares)
    v_BoL(i) = E_oc - k_act i                  (i <= I_min)  polarization linear
             = V_max - k_opt (i - I_min)       (i >  I_min)  (Reddy et al. 2024, eqs. 27 to 29)
        k_act = (E_oc - V_max) / I_min,  k_opt = (V_max - V_min) / (I_max - I_min)
    P_bop(i) = max(0, b0 + b1 i + b2 i^2)    BoP table (fit of gross - net), polynomial;
                                             lumped: P_bop = 0 (BoP inside the net efficiency,
                                             D4.2 Sec. 3.3)
    P_gross = v_fc i,  P_net = max(0, P_gross - P_bop)
    i_bop = P_bop / v_fc,  i_net = i - i_bop               (deviation No. 13)
    P_dc = -P_net,  P_int = P_gross,  P_loss = P_bop >= 0

Fuel and hydrogen (`fuel.basis`; LHV `lhv_kwh_per_kg`, default 33.33 kWh/kg):

    sfc (default): SFC(P, k) = k SFC_BoL(P) + (1 - k) SFC_EoL(P)          [g/kWh]
                   eta_net = 1000 / (LHV SFC),  m_dot_H2 = P_net SFC / 3.6e9  [kg/s]
                   table of efficiency instead (quantity eta): eta = k eta_BoL + (1 - k) eta_EoL
                   (the D4.2 lerp), SFC = 1000 / (LHV eta)
    faraday:       m_dot_H2 = n_cells i M_H2 / (2 F u_f),  M_H2 = 2.01588e-3 kg/mol,
                   F = 96485.33212 C/mol;  eta_net = P_net / (m_dot_H2 LHV)

Without an EoL column: SFC_EoL = SFC_BoL / (1 - f) (eta_EoL = (1 - f) eta_BoL), f = `dv_eol_frac`
of a `voltage_decay` degradation, else 0.1. This takes the efficiency as proportional to the cell
voltage at the end of life (assumption). The per-step identity m_dot_H2 LHV eta_net = P_net holds
on both bases.

Degradation (`degradation.type`; scaler k_eol, 1 at BoL, 0 at EoL):

    hours_at_load (D4.2): load = clip(P_net / p_max_w, 0, 1),
        damage <- clip(damage + dt_h / t_life(load), 0, 1) in RUN,  k_eol = 1 - damage
    voltage_decay, p = P_net / p_rated_w, per cell (Fletcher et al. 2016, constant rates):
        dV_cell += r_low dt_h       (RUN, p < p_low_pu)
                 + r_high dt_h      (RUN, p > p_high_pu)
                 + r_tr |p_k - p_(k-1)|
                 + r_ss per stop from RUN
        form linear (Reddy et al. 2024, eqs. 10 and 11): r_low dt_h (p_low - p) / p_low and
        r_high dt_h (p - p_high) / (1 - p_high)
        k_eol = 1 - dV_cell / (dv_eol_frac v_cell_ref)
        v_cell_ref (default) = v_BoL(i_rated) / n_cells,  P_net,BoL(i_rated) = P_cap
        (the BoL cell voltage at the rated operating point, not E_oc; P_cap = p_rated_w unless
        rating_check: cap lowered it; D4.2 and Reddy et al.: end of life at 10 % voltage loss
        at the rated current). `v_cell_ref_v` overrides it.
    none: k_eol = 1

The voltage decay lowers v_fc(i) and so both the efficiency (fewer W per A) and the maximum net
power. With the `sfc` basis the efficiency loss enters through k_eol; with `faraday` it enters
through the higher current for the same power (k_eol is not applied again). The transient rate is
per per-unit power change: a rate per kW of a reference stack of rating P_ref [kW] converts as
r_tr [µV per pu] = r [µV/kW] P_ref. No rate has a default; generic values are data
(`share/data/generic/SOURCES.md`).

Lifetime KPI inputs (D4.2 Ch. 8): Q_through = sum |i| dt / 3600 [Ah]; V_decay = dV / Q_through;
Phi_J = (1/T) sum dt over steps with |i| / A_act >= J_thr (needs `a_act_cm2`, `j_thr_a_cm2`; 0
otherwise).

## Limits

    current:  [max(0, i_prev - rho_I dt), min(i_cap, i_prev + rho_I dt)], floor i_min_a
    power:    [P_net(i_lo), min(P_net(i_hi), P_cap)]
              intersected with [P_prev - rho_P P_rated dt, P_prev + rho_P P_rated dt]
              floor p_min_pu P_rated

An empty intersection with the power ramp holds the value nearest to P_prev; a minimum-load floor
above the window holds the window top (ramping up into the operating range). The minimum-load
floors apply to the window of the step; outside RUN the stack current is 0.

Usable current (F8): P_net(i) must be non-decreasing for the root search. If the model has a
maximum below i_max, the usable current i_cap is the first maximum, with a warning. i_cap is
recomputed when the voltage decay has grown by 0.1 % of the reference stack voltage.

Rating (change 2 of the WP3 plan): P_cap = `p_rated_w`, the maximum net rating (D4.2: the system
designation). `rating_check: reject` (default) refuses p_rated_w above the maximum P_net of the
polarization and BoP model; `cap` warns and uses that maximum. `p_max_w` (default p_rated_w) is
the load base of `hours_at_load` only.

Reference filter `tau_ref_s` (default 0, off): first-order lag on the PR or CR reference with
exact discretisation (deviation No. 2). It represents the tunable FC reference filter of Najjaran
and Skjetne (2024, 10 s there), not a plant limit; the ramp rates stay the protective limits. It
applies in `P` and `I` only, so it is inactive in option A, where the FC is in `Vdc` and the
request goes to the converter.

## Stack-bus voltage in Vdc (F4)

In `Vdc` the FC publishes v_ref_pu = v_fc(i_prev) / V_base of its bus, with i_prev the current of
the last committed step (one-step lag at L1). Converter stack-side currents, the stack-current
limit and voltage interlocks therefore use the stack voltage instead of the nominal bus voltage.

## States

D4.2 sigma_fc on the generic lifecycle (deviation No. 12; timers from the unit `lifecycle`
block):

| D4.2 | Lifecycle | `fc_state` | Timer |
|---|---|---|---|
| OFF | OFF | 0 | |
| STBY | READY | 1 | |
| START | PRECHARGE | 2 | `precharge_s` (start-up, warm-up) |
| RUN | RUN | 3 | |
| SHDN | STOPPING | 4 | `stopping_s` (shutdown incl. purge) |
| TRIP | FAULT | 5 | latched until RESET |

Only RUN delivers power. `n_starts` counts entries into START. The run summary lists the lifecycle
events with the D4.2 labels (`from_label`, `to_label`).

## Channels

`I_fc_A` (stack current), `I_net_A`, `I_bop_A`, `V_fc_V`, `P_gross_W`, `P_bop_W`, `damage`,
`k_eol`, `sfc_g_per_kwh`, `eta_net` (fraction), `mdot_h2_kg_s`, `m_h2_kg`, `fc_state`,
`n_starts`, `q_through_ah`, `phi_j`, `dv_v` (stack voltage loss), plus the port channels. KPI
profile: `sfc_g_per_kwh`, `damage`, `m_h2_kg`, `n_starts`, `dv_v`, `phi_j`, `k_eol`. Run summary
`kpis.units.<name>`: `h2_kg`, `n_starts`, `dv_v`, `q_through_ah`, `v_decay_v_per_ah`, `phi_j`,
`k_eol`, `damage`.

## Parameters

```yaml
p_rated_w: 100000          # required: maximum net rating, P_cap
p_max_w: null              # default p_rated_w (hours_at_load load base)
rating_check: reject       # or cap
lhv_kwh_per_kg: 33.33
i_max_a: 280               # required unless polarization is linear (default I_max)
di_max_a_per_s: 1.0e12     # rho_I (default: no current ramp)
v_min_v: null              # optional clip of v_BoL
v_max_v: null
polarization:              # exactly one of polarization / electrical_performance (reference model)
  type: linear             # or: {type: table, file, current_col, voltage_col}
  e_oc_v: 900
  v_max_v: 800
  v_min_v: 430
  i_min_a: 20
  i_max_a: 280
bop: {type: lumped}        # default lumped; or {type: table, file, current_col, gross_col,
                           #   net_col, power_scale_to_w: 1000} or {type: polynomial,
                           #   coeffs_w: [b0, b1, b2]}
fuel:                      # exactly one of fuel / sfc_curve (reference model)
  basis: sfc               # or {basis: faraday, n_cells, fuel_utilisation} (both required)
  file: efficiency.csv
  quantity: eta            # or sfc_g_per_kwh (default)
  power_col: p_pu          # default "Net Power Output [kW]"
  power_unit: pu           # kW (default), W or pu (of p_rated_w)
  bol_col: eta             # default "SFC BoL [g/kWh]"
  eol_col: null            # default none: EoL fallback
  power_ref: null          # FuelCellSystem only: stack or output (fuel_cell_system.md)
degradation:               # default none; or lifetime_curve (reference model) = hours_at_load
  type: voltage_decay      # or {type: hours_at_load, file, load_col, life_col} or {type: none}
  n_cells: 900
  rate_low_uv_per_h: ...   # required, no defaults (values are data)
  rate_high_uv_per_h: ...
  rate_transient_uv_per_pu: ...
  rate_start_stop_uv_per_cycle: ...
  p_low_pu: 0.1
  p_high_pu: 0.9
  dv_eol_frac: 0.1
  v_cell_ref_v: null       # default v_BoL(i_rated) / n_cells, P_net,BoL(i_rated) = P_cap
  form: constant           # or linear (Reddy)
p_min_pu: null             # or i_min_a (at most one)
i_min_a: null
ramp_p_pu_per_s: null      # rho_P
tau_ref_s: 0.0             # PR/CR reference filter
a_act_cm2: null            # with j_thr_a_cm2, for Phi_J
j_thr_a_cm2: null
i_set_a: 0.0               # initial CR reference
i_init_a: 0.0
damage_init: 0.0
dv_cell_init_uv: 0.0
```

The reference-model parameter set stays valid: `electrical_performance` (columns `Stack current [A]`,
`Stack voltage [V]`, `Gross power [kW]`, `Net power [kW]`) maps to polarization and BoP `table`,
`sfc_curve` (`Net Power Output [kW]`, `SFC BoL [g/kWh]`, `SFC EoL [g/kWh]`, empty EoL cells take
the last value) to fuel `sfc`, `lifetime_curve` (`Load [%]`, `Expected stack lifetime [h]`) to
`hours_at_load`. With that set the golden reference values are reproduced.

## Generic data and scenarios

The generic 100 kW fuel cell (`tests/fixtures/scenarios/units/fuel_cell_pr.yaml`,
`tests/fixtures/scenarios/subsystems/fc_bess_lvdc_trip.yaml`; option B: `fuel_cell_system.md`) uses public data only
(provenance in `share/data/generic/SOURCES.md`):

| Item | Value | Source |
|---|---|---|
| Polarization (`linear`) | E_oc 900 V, V_max 800 V, V_min 430 V, I_min 20 A, I_max 280 A | Reddy et al. 2024, Table III |
| Cells, current slew | 900 cells; 28 A/s (0.1 I_max per s) | Reddy et al. 2024, Sec. II-B and eq. 31 |
| Net efficiency vs load (`fuel` `sfc`, quantity `eta`, BoP `lumped`) | `share/data/generic/fuel_cell/najjaran2025_fc_eta_vs_load.csv`: peak 0.61 at 15 %, 0.47 at 100 % | Najjaran and Skjetne 2025, Fig. 2 |
| Minimum load, ramp, LHV | 10 %, 0.1 pu/s, 33.33 kWh/kg | Najjaran and Skjetne 2025, Table 2 and Sec. 2.3.1 |
| Voltage decay (`constant`, per cell) | 10.17 µV/h, 11.74 µV/h, 0.21168 µV per pu, 23.91 µV per stop | Fletcher et al. 2016, Table 2 |

Rating (rating check): the linear stack gives at most 430 V × 280 A = 120.4 kW (P(i) increases up
to I_max; its maximum would lie at 291 A). The rating is set to 100 kW (rated point 170.8 A,
585.3 V, 0.650 V per cell). At the end of life, dV = 0.1 v_BoL(i_rated) = 58.5 V lowers the
maximum to 104.1 kW at 270.5 A, so the rating stays reachable over the life (a proportional 10 %
voltage loss would give 108.4 kW).

Efficiency basis: in all three source papers the curve is the FC net output before the DC/DC
converter (Najjaran and Skjetne 2024 apply a separate converter efficiency; the 2025 Fig. 1 shows
a separate converter). It is applied to the stack net power in option A and, with a converter
model, in option B (`fuel.power_ref: stack`, `fuel_cell_system.md`); the two options then give
the same hydrogen flow at the same LVDC power.

## Notation and equation differences

- D4.2 Sec. 4.4 writes V_fc = alpha0 + alpha1 I + alpha1 I^2; the second coefficient is alpha2
  (typo, F12).
- D4.2 gives eta_net = 1000 / (LHV SFC) and the percent form 3000 / SFC. The channel `eta_net` is
  the fraction (the reference model logged the percent form under this name; changed in WP3).
- D4.2 Ch. 8 writes Q_through = sum |I_fc| dt / 1000 (kA s for dt in s); the channel
  `q_through_ah` is in Ah (dt / 3600). V_decay is reported in V/Ah.
- Reddy et al. 2024, eq. 7, writes the hydrogen use as N M_H2 I / (1000 F) without the factor 2
  of the two electrons per H2 molecule; the Faraday basis uses n i M_H2 / (2 F u_f).
- Reddy et al. 2024, Table I: the condition labels of alpha_low and alpha_high are swapped with
  respect to their eqs. 10 and 11 (alpha_low applies below 0.1 P_max); their values are twice the
  constant rates of Fletcher et al. 2016 (linear form with the same mean).

## Tests

`tests/unit/test_fuel_cell.py` (hand calculations: eta_net, m_dot_H2, BoP split, Faraday basis,
H2 consistency, EoL fallback and k_eol lerp, linear polarization, PR and CR current ramps, power
ramp, minimum load, reference filter, F8 cap and rating check, states and timers, voltage decay
per regime, Phi_J and charge throughput, parameter validation, reference-model mapping),
`tests/integration/test_fuel_cell_runs.py` (stack-bus voltage in Vdc, report by unit type and H2,
lifecycle labels and unit KPIs), `tests/unit/test_contract_suite.py`,
`tests/unit/test_plant_golden.py` (reference values, eta_net conversion),
`tests/system/test_wp3_scenarios.py` (generic scenarios: ramp, efficiency, H2, voltage decay by
regime, trip with BESS), `tests/unit/test_generic_data_fits.py` (generic data and scenario
parameters equal the recorded source values).

## References

- STEESMAT D4.2 Sec. 4.4 (fuel-cell system) and Ch. 8 (lifetime KPI).
- Reddy N.P., Skjetne R., Os O.S., Papageorgiou D. (2024). IEEE JESTIE 5(1): 149-166.
- Fletcher T., Thring R., Watkinson M. (2016). Int. J. Hydrogen Energy 41(46): 21503-21515.
- Najjaran S., Skjetne R. (2024). J. Phys. Conf. Ser. 2867: 012007 (reference filter).
- Najjaran S., Skjetne R. (2025). Ocean Eng. 322: 120223 (efficiency curve, minimum load, ramp).

# Battery pack

Module: `mcpowersimpy.plant.storage.battery_pack`. Category: storage. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `dc` | DC |

Modes: `P` (default), `Vdc`, `off`.

## Equations

Battery current i > 0 discharges; battery power p_b = -P_dc. States at the start of the step:
SoC s, polarization voltage v_p, SoH h, temperature T.

    v_b = v_oc(s) - r0 i - v_p,  p_b = (v_oc - v_p) i - r0 i^2
    i = ((v_oc - v_p) - sqrt((v_oc - v_p)^2 - 4 r0 p_b)) / (2 r0)
    P_int = v_oc i - P_C,  P_C = v_p (i - v_p / r_p)
    P_loss = P_dc + P_int = r0 i^2 + v_p^2 / r_p >= 0

P_C is the power into the RC capacitor (stored, not dissipated). With it, the loss equals the
D4.2 internal loss p_loss,int = p_r0 + p_rp and is non-negative also when the current reverses.
`P_ocv_W` (v_oc i) and `P_cap_W` (P_C) are logged.

Open-circuit voltage: the general linear law of D4.2

    v_oc(s) = v_min + (v_max - v_min) s        (parameters v_min_v, v_max_v; SI)

or a piecewise-linear CSV (`ocv: {type: csv, file}`). Logged in SI with per-unit mirrors on the
bus base (`V_ocv_V`, `v_ocv_pu`, `V_b_V`, `v_b_pu`). Worked example in D4.2: on a module voltage
base the fit v_oc(s) = 0.8678 + 0.2660 s pu corresponds to v_min = 0.8678 pu and
v_max = 1.1338 pu; it is an example, not a default.

State update, with Q_nom = q_nom_ah 3600 (As):

    v_p <- v_p + dt (-v_p / tau_p + r_p i / tau_p)                 (explicit Euler, as v0.1)
    s   <- clip(s - dt i / (h Q_nom), soc_min, soc_max)            (i >= 0)
    s   <- clip(s - dt eta_c i / (h Q_nom), soc_min, soc_max)      (i < 0)

Thermal state (optional `thermal`; D4.2 C_th dT/dt = p_loss,int - (T - T_amb) / R_th), exact
discretisation with the loss of the step held:

    T <- T_amb + R_th P_loss + (T - T_amb - R_th P_loss) exp(-dt / (R_th C_th))

SoH law (optional `soh_model: {type: wang2011}`), the generalised life model of Wang et al.
(2011) as used in the HES background note, at cell level:

    dC_loss = B(r, T) Ah^z,  B(r, T) = A(r) exp((-E_a + b r) / (R T)),  h = 1 - dC_loss
    r = i / Q_nom (pack C-rate, equal to the cell C-rate),  dAh = r C_cell dt / 3600 (discharge)
    equivalent throughput:  Ah_eq = ((1 - h) / B)^(1/z),  h <- 1 - B (Ah_eq + dAh)^z

A(r) is interpolated in `a_points` or read from `a_points_file` (CSV columns `c_rate`, `a_pu`;
exactly one is required; per unit, the published percent values / 100; generic data set
`data/generic/battery/wang2011_lfp_life_model.csv` from Table 3 of the source),
E_a = 31 700 J/mol, b = 370.3 J/(mol C-rate), z = 0.55, C_cell = 2 Ah (the cell of the source,
as recommended in the HES note), T from the thermal state or `temperature_c`. Charging does not
age the cell in this law. **The constants are for LiFePO4 (graphite/LFP) cells and must be
refitted for other chemistries, for example NMC.**

## Limits

Window of p_b: [p_min_pu, p_max_pu] S_base; no discharge at soc_min and no charge at soc_max;
current limits through p(I) = (v_oc - v_p - r0 I) I; current ramp i_prev +- di_max dt. Current
limits (magnitudes), C-rates on the nominal capacity (D4.2 r = I_b / C_nom):

    I_dis,max = f(T) min(i_discharge_max_a, rho+(s) q_nom_ah, (v_oc - v_p - v_b,min) / r0)
    I_chg,max = f(T) min(i_charge_max_a,    rho-(s) q_nom_ah, (v_b,max - v_oc + v_p) / r0)

- PWL C-rate envelope (optional `c_rate_envelope`, HES note): with x = (s - s_min)/(s_max - s_min)
  clipped to [0, 1], rho+(s) = r_max ((1 - D+) + D+ x) and rho-(s) = r_min (1 - D- x), where
  r_max = c_discharge_max, r_min = c_charge_max, D+ = delta_discharge, D- = delta_charge. These
  equal the HES lines rho+ = c s + d and rho- = a s + b. Without the envelope the limits are flat.
- Terminal-voltage window (optional v_term_min_v, v_term_max_v): the current that keeps v_b in
  the window. This is the battery-side CV mode of D4.2 at L1 (current taper near the limit).
- Temperature derating (optional `thermal.derating`, [[T, f], ...]): f(T) linear, end values held.

Flags: `flag_current_limit`, `flag_ramp_limit`, `flag_soc_limit` (SoC gate or envelope binding),
`flag_v_window_limit`, `flag_temp_limit` (f < 1). Optional channels: `r_dis_max`, `r_chg_max`
(envelope), `T_C`, `f_derating` (thermal), `Ah_cell_throughput_Ah` (SoH law).

## Parameters

`soc_init`, `soh_init`, `vp_init_v`, `i_init_a`, `q_nom_ah`, `v_nom_v` (datasheet nominal
voltage for E_nom = Q_nom V_nom; default OCV(SoC = 0.5); WP5), `eta_c`, `soc_min`, `soc_max`,
`i_discharge_max_a`, `i_charge_max_a`, `di_max_a_per_s`, `c_discharge_max`, `c_charge_max`,
`c_rate_envelope` (`delta_discharge`, `delta_charge`), `r0_ohm`, `rp_ohm`, `tau_p_s`, `p_max_pu`,
`p_min_pu`, `ocv`, `v_min_v`, `v_max_v`, `v_term_min_v`, `v_term_max_v`, `thermal`
(`c_th_j_per_k`, `r_th_k_per_w`, `t_amb_c`, `t_init_c`, `derating`), `soh_model` (`a_points` or `a_points_file`,
`ea_j_per_mol`, `b_j_per_mol`, `z`, `cell_capacity_ah`, `temperature_c`), `i_limit_hit_tol_a`.
Without the optional blocks the model is the WP1 model, except that C-rate limits use the
nominal capacity (see Changes).

## Notation and equation differences

- D4.2 Sec. 4.5 gives ds/dt = -r / (3600 h) with r = I_b / C_nom and, in the SoC dynamics,
  ds/dt = -I_b / Q_nom without h; it also defines r by I_b / C_nom and by P_b / Q_nom (Q as
  energy). Adopted: ds/dt = -eta I / (3600 h Q_nom), C-rate limits on the current
  r = I / Q_nom (Ah). The HES note's power form P_b = r Q_nom (Q in kWh) is equivalent at
  nominal voltage and is not modelled separately (`docs/d42_deviations.md`).
- D4.2 discretises the thermal state with explicit Euler; the exact discretisation is used
  (deviation No. 2).
- The HES note sums the capacity loss of each discharge interval, dC_j = B (A_h,j)^z. Because
  z < 1, this sum grows when the same throughput is split into more intervals (by n^(1-z) for n
  equal steps), so the result depends on the time step. The equivalent-throughput form above
  equals B (sum Ah)^z at constant conditions for any step (`docs/d42_deviations.md`).
- Wang et al. (2011), Table 3, call the pre-exponential factor B (Q_loss in %: 31 630 at C/2,
  21 681 at 2C, 12 934 at 6C, 15 512 at 10C); the HES note calls it A and divides by 100 for
  per unit (316.30, 216.81, 129.34, 155.12). Here it is A(r) (`a_points`) and b is the C-rate
  coefficient of the exponent (370.3 J/(mol C-rate)). The HES note's 189.34 at 6C is a typo
  (checked against Table 3). No A(r) table is built into the code; the generic values with
  provenance are in `data/generic/battery/wang2011_lfp_life_model.csv`.
- A(r) is not monotonic in the C-rate (A(10 C) > A(6 C)). It is interpolated linearly between
  the table points without any monotonicity assumption and held constant outside the table.
- Source definition of the throughput: Ah = cycle number x DOD x full cell capacity, with the
  2.2 Ah cells derated to 2.0 Ah; hence C_cell = 2 Ah.
- D4.2 writes the C-rate envelope bounds r^-(s), r^+(s); the HES note uses rho^-, rho^+ and
  r_min < 0 for the charge limit. The parameters are magnitudes (c_charge_max > 0).

## Change from v0.1

v0.1 computed the terminal voltage with the updated v_p, so the battery delivered
p_b + i (v_p,old - v_p,new) instead of the dispatched power, which left an ESS bus residual.
v1 uses v_p at the start of the step; the current, SoC and v_p updates are unchanged
(`tests/unit/test_plant_golden.py::test_battery`).

## Changes in WP2

C-rate limits refer to the nominal capacity q_nom_ah (D4.2); WP1 scaled them with SoH. Results
differ only for soh_init < 1.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_battery_transformer.py` (OCV law and mirrors, envelope against the HES coefficients, thermal closed form and exact steps, derating, SoH closed form and time-step independence, SoC with h, terminal-voltage window, all features under the contract), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.5 (battery energy storage system).
- HES background note (`HESmdl`, Sec. "BESS C-rate and SoC constraints" and "BESS degradation"):
  PWL C-rate envelope, cell-level use of the life model.
- Reference cell data for the ECM (not model inputs): Tran et al. (2021), LFP cell R0, R1, C1
  vs SOH, T and SOC (`plant/storage/ecm_reference.py`); Ghimire et al. (2022) battery efficiency
  vs SoC and C-rate (`data/generic/SOURCES.md`, with the cross-check table).
- J. Wang et al., "Cycle-life model for graphite-LiFePO4 cells", Journal of Power Sources 196
  (2011) 3942-3948, doi:10.1016/j.jpowsour.2010.11.134.

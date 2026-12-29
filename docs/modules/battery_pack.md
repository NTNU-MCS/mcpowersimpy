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
    i_eff = i (i >= 0),  eta_c i (i < 0)
    P_int = v_oc i_eff - P_C,  P_C = v_p (i - v_p / r_p)
    P_loss = P_dc + P_int = r0 i^2 + v_p^2 / r_p + (1 - eta_c) v_oc |i| [i < 0] >= 0

P_C is the power into the RC capacitor (stored, not dissipated). With it, the loss equals the
D4.2 internal loss p_loss,int = p_r0 + p_rp plus the charge-efficiency loss, and is
non-negative also when the current reverses. i_eff is the current that changes the SoC (the SoC
update below), so v_oc i_eff is the power into the chemical store and the loss closure books the
(1 - eta_c) part of the charge as a loss (about 1 kWh over the 6 h SST vessel mission). The
booking does not change SoC, current, terminal power, v_p, temperature or SoH; the thermal model keeps the
ohmic loss r0 i^2 + v_p^2 / r_p (the coulombic loss is not counted as heat).
`P_ocv_W` (v_oc i_eff), `P_eta_c_W` ((1 - eta_c) v_oc |i| on charge) and `P_cap_W` (P_C) are
logged.

Open-circuit voltage: the general linear law of D4.2

    v_oc(s) = v_min + (v_max - v_min) s        (parameters v_min_v, v_max_v; SI)

or a piecewise-linear CSV (`ocv: {type: csv, file}`). Logged in SI with per-unit mirrors on the
bus base (`V_ocv_V`, `v_ocv_pu`, `V_b_V`, `v_b_pu`). Worked example in D4.2: on a module voltage
base the fit v_oc(s) = 0.8678 + 0.2660 s pu corresponds to v_min = 0.8678 pu and
v_max = 1.1338 pu; it is an example, not a default.

State update, with Q_nom = q_nom_ah 3600 (As):

    v_p <- v_p + dt (-v_p / tau_p + r_p i / tau_p)                 (explicit Euler)
    s   <- clip(s - dt i / (h Q_nom), soc_min, soc_max)            (i >= 0)
    s   <- clip(s - dt eta_c i / (h Q_nom), soc_min, soc_max)      (i < 0)

The terminal voltage uses v_p at the start of the step, so the terminal power equals the solved
port power (`tests/unit/test_plant_golden.py::test_battery`).

Thermal state (optional `thermal`; D4.2 C_th dT/dt = p_loss,int - (T - T_amb) / R_th), exact
discretization with the loss of the step held:

    T <- T_amb + R_th P_loss + (T - T_amb - R_th P_loss) exp(-dt / (R_th C_th))

SoH law (optional `soh_model: {type: wang2011}`), the generalized life model of Wang et al.
(2011) as used in the HES background note, at cell level:

    dC_loss = B(r, T) Ah^z,  B(r, T) = A(r) exp((-E_a + b r) / (R T)),  h = 1 - dC_loss
    r = i / Q_nom (pack C-rate, equal to the cell C-rate),  dAh = r C_cell dt / 3600 (discharge)
    equivalent throughput:  Ah_eq = ((1 - h) / B)^(1/z),  h <- 1 - B (Ah_eq + dAh)^z

A(r) is interpolated in `a_points` or read from `a_points_file` (CSV columns `c_rate`, `a_pu`;
exactly one is required; per unit, the published percent values / 100; generic data set
`share/data/generic/battery/wang2011_lfp_life_model.csv` from Table 3 of the source),
E_a = 31 700 J/mol, b = 370.3 J/(mol C-rate), z = 0.55, C_cell = 2 Ah (the cell of the source,
as recommended in the HES note), T from the thermal state or `temperature_c`. Charging does not
age the cell in this law. **The constants are for LiFePO4 (graphite/LFP) cells and must be
refitted for other chemistries, for example NMC.**

The wang2011 law is a cycle aging model: capacity fade follows the discharge Ah throughput, the
C-rate and the temperature. Calendar aging (capacity fade during rest, dependent on temperature
and SoC) is not modeled, so the law is not suitable for lifetime studies over several years. A
combined calendar and cycle aging model (Naumann et al. 2018, 2020; LiFePO4/graphite) is planned
for v1.1.

## ECM parameters (`ecm`)

`ecm: {type: constant}` (default, also when `ecm` is absent) uses the constant `r0_ohm`, `rp_ohm`
and `tau_p_s`: the constant-resistance first-order equivalent circuit of D4.2 Sec. 4.5, as used by
Reddy, Skjetne, Os and Papageorgiou (2024). `ecm: {type: linear_cell}` replaces them (giving both
is rejected) by a cell law linear in each input (form of Tran et al. 2021, Eq. (3)),

    X_cell = b0 + b1 SOH + b2 T + b3 SOC,   X in {R0, R1, C1}   (SOH, SOC in %, T in degC)

with the inputs clamped to `clamp` (`soh_pct`, `t_c`, `soc_pct`; the range of the fitted data),
scaled from cell to pack with `n_series` cells in series and `n_parallel` strings in parallel:

    r0 = R0_cell n_s / n_p,   r_p = R1_cell n_s / n_p,   C1 = C1_cell n_p / n_s,
    tau_p = r_p C1 = R1_cell C1_cell

The coefficients come from a CSV (`file`; columns `parameter`, `unit`, `b0`, `b1_per_soh_pct`,
`b2_per_degc`, `b3_per_soc_pct`; units `ohm`, `milli_ohm`, `micro_ohm`, `farad`) or inline
(`coefficients`, ohm and F). The law is evaluated once per step at the start-of-step SoH, SoC
and temperature (thermal state; else `soh_model.temperature_c`; else 25 degC), and every equation
above uses these values; a non-positive value inside the clamp ranges is an error. Channels (only
with a law): `r0_ohm`, `rp_ohm`, `tau_p_s`, `ecm_clamped` (1 when an input was clamped). The run
record holds `ratings.ecm` (type, n_s, n_p, initial values). Example dataset:
`@generic/battery/tran2021_lfp_ecm_coefficients.csv` (20 Ah LFP cells; clamp SOH 65 to 100 %,
T 5 to 45 degC, SOC 10 to 90 %; SOH above 92 % is an extrapolation). Cross-check: the
steady-state pack efficiency through the hook agrees with the Ghimire et al. (2022) battery
models within 1.6 % abs at SOH 100 % and 1.8 % at SOH 92 % (0.5 to 2 C, SoC 30 to 80 %;
`share/data/generic/SOURCES.md`).

## Limits

Window of p_b: [p_min_pu, p_max_pu] S_base; no discharge at soc_min and no charge at soc_max;
current limits through p(I) = (v_oc - v_p - r0 I) I; current ramp i_prev +- di_max dt. Current
limits (magnitudes), C-rates on the nominal capacity q_nom_ah (D4.2 r = I_b / C_nom; not scaled
with SoH):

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
voltage for E_nom = Q_nom V_nom; default OCV(SoC = 0.5)), `eta_c`, `soc_min`, `soc_max`,
`i_discharge_max_a`, `i_charge_max_a`, `di_max_a_per_s`, `c_discharge_max`, `c_charge_max`,
`c_rate_envelope` (`delta_discharge`, `delta_charge`), `r0_ohm`, `rp_ohm`, `tau_p_s`, `p_max_pu`,
`p_min_pu`, `ocv`, `v_min_v`, `v_max_v`, `v_term_min_v`, `v_term_max_v`, `ecm` (`type`
`constant` or `linear_cell` with `file` or `coefficients`, `n_series`, `n_parallel`, `clamp`), `thermal`
(`c_th_j_per_k`, `r_th_k_per_w`, `t_amb_c`, `t_init_c`, `derating`), `soh_model` (`a_points` or `a_points_file`,
`ea_j_per_mol`, `b_j_per_mol`, `z`, `cell_capacity_ah`, `temperature_c`), `i_limit_hit_tol_a`.
Without the optional blocks the model has a constant ECM, flat C-rate limits on the nominal
capacity, no thermal state and no SoH law.

## Notation and equation differences

- D4.2 Sec. 4.5 gives ds/dt = -r / (3600 h) with r = I_b / C_nom and, in the SoC dynamics,
  ds/dt = -I_b / Q_nom without h; it also defines r by I_b / C_nom and by P_b / Q_nom (Q as
  energy). Adopted: ds/dt = -eta I / (3600 h Q_nom), C-rate limits on the current
  r = I / Q_nom (Ah). The HES note's power form P_b = r Q_nom (Q in kWh) is equivalent at
  nominal voltage and is not modeled separately (`docs/d42_deviations.md`).
- D4.2 discretizes the thermal state with explicit Euler; the exact discretization is used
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
  provenance are in `share/data/generic/battery/wang2011_lfp_life_model.csv`.
- A(r) is not monotonic in the C-rate (A(10 C) > A(6 C)). It is interpolated linearly between
  the table points without any monotonicity assumption and held constant outside the table.
- Source definition of the throughput: Ah = cycle number x DOD x full cell capacity, with the
  2.2 Ah cells derated to 2.0 Ah; hence C_cell = 2 Ah.
- D4.2 writes the C-rate envelope bounds r^-(s), r^+(s); the HES note uses rho^-, rho^+ and
  r_min < 0 for the charge limit. The parameters are magnitudes (c_charge_max > 0).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_battery_transformer.py` (OCV law and mirrors, envelope against the HES coefficients, thermal closed form and exact steps, derating, SoH closed form and time-step independence, SoC with h, terminal-voltage window, all features under the contract), `tests/unit/test_battery_ecm.py` (pack values at SOH 92 %, 25 degC, SOC 50 % by hand, inline and file coefficients, clamping, temperature source, per-step evaluation, constant default bit-identical, contract sweep, Ghimire cross-check), `tests/unit/test_plant_golden.py` (golden values at fixed operating points, a regression reference in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.5 (battery energy storage system).
- HES background note (`HESmdl`, Sec. "BESS C-rate and SoC constraints" and "BESS degradation"):
  PWL C-rate envelope, cell-level use of the life model.
- N. P. Reddy, R. Skjetne, O. S. Os, D. Papageorgiou, IEEE J. Emerg. Sel. Topics Ind.
  Electron. 5 (2024) 149-166, doi:10.1109/JESTIE.2023.3331230 (constant-resistance first-order
  battery model, the default `ecm: constant`).
- M.-K. Tran et al., "A comprehensive equivalent circuit model for lithium-ion batteries,
  incorporating the effects of state of health, state of charge, and temperature on model
  parameters", Journal of Energy Storage 43 (2021) 103252, doi:10.1016/j.est.2021.103252 (LFP
  cell R0, R1, C1 vs SOH, T and SOC; example dataset of `ecm: linear_cell`;
  `plant/storage/ecm_reference.py` evaluates the cell law).
- Ghimire et al. (2022) battery efficiency vs SoC and C-rate: cross-check only
  (`share/data/generic/SOURCES.md`, with the cross-check table).
- J. Wang et al., "Cycle-life model for graphite-LiFePO4 cells", Journal of Power Sources 196
  (2011) 3942-3948, doi:10.1016/j.jpowsour.2010.11.134.
- M. Naumann, M. Schimpe, P. Keil, H. C. Hesse, A. Jossen, "Analysis and modeling of calendar
  aging of a commercial LiFePO4/graphite cell", Journal of Energy Storage 17 (2018) 153-169.
- M. Naumann, F. B. Spingler, A. Jossen, "Analysis and modeling of cycle aging of a commercial
  LiFePO4/graphite cell", Journal of Power Sources 451 (2020) 227666.

# Two-winding AC transformer

Module: `mcpowersimpy.plant.converters.ac_transformer`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `primary` | AC |
| `secondary` | AC |

Modes: `passive` (default), `off` (open). The network sets the flows.

## Equations

Series impedance r_t + j x_t per unit on S_rating, referred to the secondary; shunt core-loss
conductance g_c and magnetising susceptance b_m. S_s = sqrt(P_s^2 + Q_s^2) at the secondary,
v_p and v_s the bus voltages (per unit) of the step:

    P_core = P_core,nom v_c^2          (D4.2 g_c v_lvac^2; v_c at core_loss_port, default primary;
                                        core_loss_w or g_core_pu S_rating; optionally 0 at no load)
    i_s    = S_s / (v_s S_rating)
    P_cu   = k_cu(T) r_pu i_s^2 S_rating                                  (D4.2 k_cu |i|^2 r_t)
    k_cu(T) = (1 + alpha_cu (T - 20)) / (1 + alpha_cu (T_ref - 20)),  T_ref = r_ref_temp_c (75)
    P_primary + P_secondary = P_core + P_cu
    Q_primary + Q_secondary = Q_t,  Q_t = (x_pu i_s^2 + b_m_pu v_p^2) S_rating   (include_reactive)
    eta = P_out / (P_out + P_cu + P_core)

Without `include_reactive` (default) Q_t = 0 and Q is passed through as bookkeeping. Given
P_primary: a P_s^2 - P_s + (P_core + a Q_s^2 - P_primary) = 0 with a = k_cu r_pu / (S_rating v_s^2),
root P_s = 2 c / (1 + sqrt(1 - 4 a c)), c = P_core + a Q_s^2 - P_primary; Q_s = -Q_p + Q_t by
fixed-point iteration. At v = 1 pu, tap 0 and Q_t off this is the reference model.

Ratio and tap (D4.2):

    a(n) = (V_base,sec / V_base,prim) (1 + alpha n),  n in [tap_min, tap_max], alpha = tap_step_pu
    v_ideal = a(n) v_p V_base,prim / V_base,sec
    v_s,est = v_ideal - (r_pu p + x_pu q) / v_ideal      (p, q delivered at the secondary)

The tap position starts at `tap_index` and changes with the timeline event `tap`
(`scenario_schema.md`). At L1 the bus voltages are held by the balancing units, so the tap acts on
the ratio and on the secondary-voltage estimate (`v_secondary_est_pu`, flagged outside
[v_secondary_min_pu, v_secondary_max_pu]); the losses follow the bus voltages. Propagating the
voltage across the transformer is planned for v1.1 together with the bus voltage states. The
EEMS moves the tap with `refs.tap(role, index)` (`eems_api.md`; rejected as `sequence_owned` while
the unit belongs to an active PMS sequence). A closed-loop tap controller (automatic voltage
control) is not part of v1.0.

## Limits

Reported as capability violations, not enforced (passive element): forward output limit of
the reference model (static p_max, secondary current, primary current with loss iteration), p_min (reverse flow
when p_min = 0), q range, current limits per winding.

## Parameters

`p_min_pu`, `p_max_pu`, `q_min_pu`, `q_max_pu`, `s_rating_va`, `core_loss_w` or `g_core_pu`,
`core_loss_port`, `include_core_loss_when_idle`, `r_pu`, `x_pu`, `b_m_pu`, `include_reactive`
(false), `alpha_cu_per_c`, `winding_temp_c`, `r_ref_temp_c` (75), `i_primary_max_a`,
`i_secondary_max_a` (reference-model names `i_in_max_a`, `i_out_max_a`), `tap_index`, `tap_step_pu`, `tap_min`,
`tap_max`, `phase_shift_deg` (vector-group displacement, bookkeeping), `v_secondary_min_pu`,
`v_secondary_max_pu`. The reference-model ramp and reference parameters do not apply to a passive element.

## Notation and equation differences

- D4.2 writes the current relation as i_lvac = a(n) v_hvac e^(j phi); this reads as a typo for
  the current ratio i_lvac = a(n) i_hvac e^(j phi), which is adopted (`docs/d42_deviations.md`).
- D4.2 lists the bases as V_base,hvac, V_base,lvdc; the transformer connects two AC buses.
- D4.2 gives the copper loss at the HV current; with the impedance referred to the secondary and
  the tap on that side, the secondary current is used. In per unit both are equal at tap 0.
- `r_ref_temp_c` makes the reference temperature of r_pu explicit (D4.2 k_cu = R(T) / R(75 degC));
  data stated at 120 degC (dry-type, EU 548/2014) can be entered directly.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_battery_transformer.py` (P0 and Pk at 25 to 100 % load, copper temperature reference, core loss at v = 1.05, copper loss at v_s = 0.95, tap ratio, limits and voltage estimate, reactive accounting both directions, tap timeline event), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.6 (transformer); EU Regulation 548/2014 for the generic loss levels.

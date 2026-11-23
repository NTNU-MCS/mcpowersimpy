# Two-winding AC transformer

Module: `mcpowersimpy.plant.converters.ac_transformer`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `primary` | AC |
| `secondary` | AC |

Modes: `passive` (default), `off` (open). The network sets the flows.

## Equations (losses unchanged from v0.1)

    P_core = P_core,nom v_primary^2   (core_loss_w, or g_core_pu S_rating; optionally 0 at no load)
    k_cu(T) = (1 + alpha_cu (T - 20)) / (1 + alpha_cu (75 - 20))
    P_cu = k_cu r_pu (S_s / S_rating)^2 S_rating,  S_s = sqrt(P_s^2 + Q_s^2) at the secondary
    P_primary + P_secondary = P_core + P_cu,  Q_primary = -Q_secondary

Given P_primary: a P_s^2 - P_s + (P_core + a Q_s^2 - P_primary) = 0 with a = k_cu r_pu / S_rating,
root P_s = 2 c / (1 + sqrt(1 - 4 a c)), c = P_core + a Q_s^2 - P_primary. Metrics: tap ratio
V_s,base / V_p,base (1 + tap_step tap_index), ideal secondary voltage, drop estimate
dv = r p + x q on the rating base.

## Limits

Reported as capability violations, not enforced (passive element): forward output limit of
v0.1 (static p_max, secondary current, primary current with loss iteration), p_min (reverse flow
when p_min = 0), q range, current limits per winding.

## Parameters

`p_min_pu`, `p_max_pu`, `q_min_pu`, `q_max_pu`, `s_rating_va`, `core_loss_w` or `g_core_pu`,
`include_core_loss_when_idle`, `r_pu`, `x_pu`, `alpha_cu_per_c`, `winding_temp_c`,
`i_primary_max_a`, `i_secondary_max_a` (v0.1: `i_in_max_a`, `i_out_max_a`), `tap_index`,
`tap_step_pu`, `phase_shift_deg`. The v0.1 ramp and reference parameters do not apply to a
passive element.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.6 (transformer); EU Regulation 548/2014 for the generic loss levels.

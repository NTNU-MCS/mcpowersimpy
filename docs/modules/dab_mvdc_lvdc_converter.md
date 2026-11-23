# Dual active bridge converter

Module: `mcpowersimpy.plant.converters.dab_mvdc_lvdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `mv` | DC | input in forward flow |
| `lv` | DC | output; reference and regulated port |

Modes: `P` (default), `Vdc` (regulates lv), `standby`. The v0.1 LV voltage PI mode is replaced
by `Vdc`; at L1 the bus is held at the setpoint, so the PI error was zero.

## Equations (unchanged from v0.1), p = -P_lv / S_lv

    p = k_l v_mv v_lv phi(delta),  phi(delta) = delta (1 - |delta| / pi)
    P_mv = -P_lv / eta(|P_lv|)  (forward),  P_mv = -eta(|P_lv|) P_lv  (reverse)
    delta after the step = phi^-1(p / (k_l v_mv v_lv)), |delta| <= delta_max

## Limits

The window of p is the intersection of [p_min, p_max], p_prev +- rho_p dt, the phase-shift
window k_l v_mv v_lv phi(delta_prev +- rho_delta dt) within +-delta_max, and the current limits:
forward min(v_lv I_lv,max, eta v_mv I_mv,max, k_l v v phi(delta_max)), reverse
min(v_lv I_lv,max, v_mv I_mv,max / eta, ...), with three fixed-point iterations for eta.

## Parameters

`efficiency`, `p_min_pu` (-1), `p_max_pu` (1), `k_l` (4/pi), `delta_max_rad` (0.45 pi, at most
pi/2), `ramp_delta_rad_per_s`, `ramp_p_pu_per_s`, `v_mv_min_pu`, `v_mv_max_pu`, `v_lv_min_pu`,
`v_lv_max_pu`, `i_mv_max_a`, `i_lv_max_a`, `p_init_pu`, `delta_init_rad`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.2.2 (MVDC/LVDC DAB converter).

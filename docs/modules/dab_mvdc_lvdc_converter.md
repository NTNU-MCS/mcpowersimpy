# Dual active bridge converter

Module: `mcpowersimpy.plant.converters.dab_mvdc_lvdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `mv` | DC | input in forward flow |
| `lv` | DC | output; reference and regulated port |

Modes: `P` (default), `Vdc` (regulates lv by default), `standby`. With `regulated_port: mv`
(unit field, or `port` of a `mode` event; WP4) the DAB in `Vdc` holds the MVDC bus from the LVDC
side, as D4.2 Table 2 (GFM start, step 4) requires; its window at lv is mapped through the loss
model to mv (`unit_contract.md`, regulated port). The reference-model LV voltage PI mode is replaced
by `Vdc`; at L1 the bus is held at the setpoint, so the PI error was zero. The mode in which the
DAB regulates the LVDC bus while the battery hub converter is stopped is `Vdc` on the DAB with
the hub converter in `standby`.

## Equations, p = -P_lv / S_lv

    p = k_l v_mv v_lv phi(delta),  phi(delta) = delta (1 - |delta| / pi)
    efficiency curve at lv (default, as the reference model):
        P_mv = -P_lv / eta(|P_lv|)  (forward),  P_mv = -eta(|P_lv|) P_lv  (reverse)
    D4.2 loss fit (quadratic_loss at lv):
        p_loss = b0 + b1 |p_dab| + b2 p_dab^2,  p_lv = p_dab,  p_mv = p_dab + p_loss
        i_mv = (p_dab + p_loss) / v_mv,  i_lv = p_dab / v_lv
    delta after the step = phi^-1(p / (k_l v_mv v_lv)), |delta| <= delta_max

With delta < 0 the signs invert, so the loss is evaluated at the LV-side power in both
directions. Phase-shift dynamics in mode `P` (D4.2 first-order lag on delta, exact
discretisation with `tau_delta_s`, default 0):

    delta* = clip(phi^-1(p* / (k_l v_mv v_lv)), +-delta_max)
    delta  = delta* + (delta_prev - delta*) exp(-dt / tau_delta)

## Limits

The window of p is the intersection of [p_min, p_max], p_prev +- rho_p dt, the phase-shift
window k_l v_mv v_lv phi(delta_prev +- rho_delta dt) within +-delta_max, and the current limits:
forward min(v_lv I_lv,max, eta v_mv I_mv,max, k_l v v phi(delta_max)), reverse
min(v_lv I_lv,max, v_mv I_mv,max / eta, ...), with three fixed-point iterations for eta.
ISOP stack of `n_modules` (series on MV, parallel on LV):

    I_mv,max = min(i_mv_max_a, i_mv_module_max_a),  I_lv,max = min(i_lv_max_a, n i_lv_module_max_a)

With `interlock_voltage_windows` the window collapses to zero while v_mv or v_lv is outside its
window (`flag_v_window_limit`). Voltage-dependent power limiting near the MVDC limits (stop
drawing near the lower limit, stop injecting near the upper limit) needs bus voltage dynamics
and is planned for v1.1.

## Parameters

`efficiency`, `efficiency_axis` (`port`: `lv` or `mv`; `quantity`), `n_modules` (1),
`i_mv_module_max_a`, `i_lv_module_max_a`, `tau_delta_s` (0), `interlock_voltage_windows` (false),
`p_min_pu` (-1), `p_max_pu` (1), `k_l` (4/pi), `delta_max_rad` (0.45 pi, at most pi/2),
`ramp_delta_rad_per_s`, `ramp_p_pu_per_s`, `v_mv_min_pu`, `v_mv_max_pu`, `v_lv_min_pu`,
`v_lv_max_pu`, `i_mv_max_a`, `i_lv_max_a`, `p_init_pu`, `delta_init_rad`. Defaults reproduce the
the reference model.

## Notation and equation differences

- D4.2 writes i_lv = eta_dab p_dab / v_lv with i_mv = (p_dab + p_loss) / v_mv, which counts the
  loss twice; p_lv = p_dab is adopted (`docs/d42_deviations.md`).
- D4.2 names the resulting efficiency eta_afe after the DAB loss equation; it is eta_dab.
- Module-level sharing states (D4.2: omitted for brevity) are not modelled.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loss_models.py` (loss fit both directions, ISOP module limit, phase-shift lag, window interlock), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.2.2 (MVDC/LVDC DAB converter).

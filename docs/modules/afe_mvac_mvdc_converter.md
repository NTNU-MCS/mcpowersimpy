# Active front-end converter

Module: `mcpowersimpy.plant.converters.afe_mvac_mvdc_converter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `ac` | AC | input (rectifier direction) |
| `dc` | DC | output; reference and regulated port |

Modes: `P` (default), `Vdc` (regulates the DC bus), `standby`. The v0.1 GFL/GFM labels were
metrics only; the network role now follows the mode.

## Equations (unchanged from v0.1)

    P_ac = -P_dc / eta(|P_dc|)          (efficiency at the DC output power, default 0.98)
    q_cmd = clip(q_prev + clip(q_ref - q_prev, +-rho_q dt), q_min, q_max)
    Q_ac = q_cmd * S_ac                 (reactive power drawn from the AC bus, bookkeeping)
    I_ac = sqrt(P_ac^2 + Q_ac^2) / (sqrt(3) V_ll),  V_ll = ac_voltage_ll_v_nom (default V_base)

## Limits (pu of S_dc, D = -P_dc / S_dc)

    max(p_min, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_I)
    P_in,max = sqrt((sqrt(3) V_ll I_ac,max)^2 - Q_ac^2),  D_I = eta(D_I) P_in,max / S_dc

D_I uses three fixed-point iterations, as in v0.1. Rectifier only (p_min >= 0).

## Parameters

`efficiency`, `p_min_pu`, `p_max_pu`, `q_ref_pu`, `q_min_pu`, `q_max_pu`, `ramp_p_pu_per_s`,
`ramp_q_pu_per_s`, `i_ac_max_a`, `ac_voltage_ll_v_nom`, `vdc_min_pu`, `vdc_max_pu` (window
metric), `p_init_pu`, `q_init_pu`. The v0.1 `vdc_ref_pu` is the unit field `v_ref_pu`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.2.1 (MVAC/MVDC AFE converter); L1 power port per deviation No. 3.

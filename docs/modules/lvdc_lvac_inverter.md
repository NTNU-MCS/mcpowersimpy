# LVDC/LVAC inverter

Module: `mcpowersimpy.plant.converters.lvdc_lvac_inverter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `dc` | DC | input |
| `ac` | AC | output; reference and regulated port |

Modes: `P` (default), `Vf` (forms the AC bus), `standby`. Forward only.

## Equations (unchanged from v0.1), D = -P_ac / S_ac

    P_dc = -P_ac / eta(|P_ac|)    (default eta 0.97)
    max(p_min, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_ac, D_dc)
    D_ac = sqrt((sqrt(3) V_ac I_ac,max)^2 - Q^2) / S_ac,  D_dc = eta V_dc I_dc,max / S_ac

Reactive power delivered to the AC bus: q_cmd (ramped toward q_ref) in mode `P`; the island's
reactive balance in mode `Vf`. Grid-forming metrics in `Vf`: omega = omega0 - k_omega D,
v = clip(v_ac0 - k_v q, v_ac_min, v_ac_max).

## Parameters

`efficiency`, `p_min_pu`, `p_max_pu`, `q_ref_pu`, `q_min_pu`, `q_max_pu`, `ramp_p_pu_per_s`,
`ramp_q_pu_per_s`, `v_dc_min_pu`, `v_dc_max_pu`, `v_ac_min_pu`, `v_ac_max_pu`, `i_ac_max_a`,
`i_dc_max_a`, `p_init_pu`, `q_init_pu`, `omega0_rad_per_s`, `k_omega`, `k_v`, `v_ac0_pu`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.2.3 (LVDC/LVAC inverter).

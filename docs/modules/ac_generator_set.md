# AC generator set

Module: `mcpowersimpy.plant.producers.ac_generator_set`. Category: producer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `ac` | AC |

Modes: `Vf` (default), `droop`, `P`, `standby`, `off`.

## Equations (unchanged from v0.1), D = -P_ac, Q_out = -Q_ac, S_r = rating

    P_stator = r_s (D^2 + Q_out^2) / (S_r v^2)
    P_fixed  = p_fixed_loss_w if D > 0
    P_int    = D + P_stator + P_fixed            (air-gap power)
    P_loss   = P_ac + P_int = P_stator + P_fixed
    m_fuel   = SFOC(x / S_r, x / 1000) x / 3.6e9 kg/s,  x = D (p_out) or P_int (p_internal)
    m_CO2    = co2_kg_per_kg_fuel m_fuel

Droop metrics: f = f_nl - s_f / 100 D / P_r f_ref, v = v_ref - s_v / 100 Q_out / Q_r.

## Limits (pu of S_base)

    max(0, p_prev - rho_p dt) <= D <= min(p_max, p_prev + rho_p dt, D_cap)
    D_cap = min(sqrt(S_r^2 - Q^2), sqrt((sqrt(3) V I_max)^2 - Q^2))

The lower bound is raised to p_min with `enforce_p_min_when_running`. Without it, v0.1 raised
non-zero requests below p_min to p_min; a step window cannot express that dead band, so p_min
applies only with the flag. Reactive power: q_cmd (ramped toward q_ref) in mode `P`, the island
balance in `Vf` and `droop`.

## SFOC curves (`plant/producers/sfoc.py`)

`constant` (value, unit g/kWh or kg/kWh), `points` (load pu), `load_pu_csv` (file, load_col,
sfoc_col, load_scale), `power_csv` (file, power_col, sfoc_col, power_scale_to_kw); optional linear
extrapolation at either end. Default without a curve: 200 g/kWh.

## Parameters

`p_min_pu`, `p_max_pu`, `enforce_p_min_when_running`, `q_ref_pu`, `q_min_pu`, `q_max_pu`,
`ramp_p_pu_per_s`, `ramp_q_pu_per_s`, `s_rating_va`, `i_ac_max_a`, `rs_pu`, `p_fixed_loss_w`,
`sfoc`, `fuel_power_basis`, `co2_kg_per_kg_fuel`, `f_ref_hz`, `f_no_load_hz`,
`speed_droop_percent`, `p_rated_for_droop_w`, `voltage_droop_percent`, `q_rated_for_droop_var`,
initial values, limit-flag tolerances. The v0.1 `v_ref_pu` is the unit field `v_ref_pu`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- Not specified in D4.2; generator model of the SST vessel cases (DeWaTra type).

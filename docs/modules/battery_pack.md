# Battery pack

Module: `mcpowersimpy.plant.storage.battery_pack`. Category: storage. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `dc` | DC |

Modes: `P` (default), `Vdc`, `off`.

## Equations

Battery current i > 0 discharges; battery power p_b = -P_dc. States at the start of the step:
SoC s, polarization voltage v_p.

    v_b = OCV(s) - r0 i - v_p,  p_b = (OCV - v_p) i - r0 i^2
    i = ((OCV - v_p) - sqrt((OCV - v_p)^2 - 4 r0 p_b)) / (2 r0)
    P_int = OCV i - P_C,  P_C = v_p (i - v_p / r_p)
    P_loss = P_dc + P_int = r0 i^2 + v_p^2 / r_p >= 0

P_C is the power into the RC capacitor (stored, not dissipated). With it, the loss equals the
v0.1 internal loss (`p_loss_int = p_r0 + p_rp`) and is non-negative also when the current
reverses. `P_ocv_W` (OCV i) and `P_cap_W` (P_C) are logged.

State update (explicit Euler, as v0.1), Q = SoH q_nom_ah 3600:

    v_p <- v_p + dt (-v_p / tau_p + r_p i / tau_p)
    s <- clip(s - dt i / Q, soc_min, soc_max)        (i >= 0)
    s <- clip(s - dt eta_c i / Q, soc_min, soc_max)   (i < 0)

OCV: piecewise-linear CSV (`ocv: {type: csv, file}`) or linear in [v_min_v, v_max_v].

## Limits

Window of p_b: [p_min_pu, p_max_pu] S_base; no discharge at soc_min and no charge at soc_max;
current and C-rate limits I_dis = min(i_discharge_max_a, c_discharge_max SoH q_nom_ah) (charge
analogous) through p(I); current ramp i_prev +- di_max dt.

## Change from v0.1

v0.1 computed the terminal voltage with the updated v_p, so the battery delivered
p_b + i (v_p,old - v_p,new) instead of the dispatched power, which left an ESS bus residual.
v1 uses v_p at the start of the step; the current, SoC and v_p updates are unchanged
(`tests/unit/test_plant_golden.py::test_battery`).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.5 (battery energy storage system).

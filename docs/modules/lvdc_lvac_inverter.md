# LVDC/LVAC inverter

Module: `mcpowersimpy.plant.converters.lvdc_lvac_inverter`. Category: converter. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind | Role |
|---|---|---|
| `dc` | DC | input in inverter flow |
| `ac` | AC | output in inverter flow; reference and regulated port |

Modes: `P` (default, GFL), `Vf` (GFM, forms the AC bus), `standby`. Rectifier flow (ac to dc,
active front end) is allowed when `p_min_pu < 0`.

## Equations, D = -P_ac / S_ac

D4.2: p_lvdc = -p_lvac - p_loss,inv with p_loss,inv = f_inv(p_lvac, V_lvdc) >= 0; under the
adopted sign convention (deviation No. 1) P_dc + P_ac = p_loss,inv. Losses at the axis port
(default `ac`, see `loss_models.md`):

    efficiency curve (default, as the reference model):  P_dc = -P_ac / eta(|P_ac|)    (default eta 0.97)
    f_inv(p, V_dc): table_2d with voltage_port dc (eta vs power and DC voltage, bilinear)

Reactive power delivered to the AC bus: q_cmd (ramped toward q_ref) in mode `P`; the island's
reactive balance in mode `Vf`. Grid-forming droop in `Vf` (static at L1, metrics):
omega = omega0 - k_omega D, v = clip(v_ac0 - k_v q, v_ac_min, v_ac_max). GFL P tracking in mode
`P`: exact first-order lag with `tau_p_s` (default 0).

## Limits

    max(k p_min, p_prev - rho_p dt, -D_rev) <= D <= min(k p_max, p_prev + rho_p dt, D_ac, D_dc)
    D_ac = sqrt((sqrt(3) V_ac k I_ac,max)^2 - Q^2) / S_ac,  D_dc = eta V_dc I_dc,max / S_ac
    D_rev = min(k |p_min|, D_ac, AC input that delivers V_dc I_dc,max to the DC bus)

k: overload ratio (`overload`, as for the AFE). With `interlock_voltage_windows` the window
collapses to zero while v_dc or v_ac is outside its window.

## Parameters

`efficiency`, `efficiency_axis` (`port`: `ac` or `dc`; `quantity`), `p_min_pu` (0; negative
for rectifier flow), `p_max_pu`, `q_ref_pu`, `q_min_pu`, `q_max_pu`, `ramp_p_pu_per_s`,
`ramp_q_pu_per_s`, `v_dc_min_pu`, `v_dc_max_pu`, `v_ac_min_pu`, `v_ac_max_pu`,
`interlock_voltage_windows` (false), `i_ac_max_a`, `i_dc_max_a`, `overload` (none), `tau_p_s`
(0), `p_init_pu`, `q_init_pu`, `omega0_rad_per_s`, `k_omega`, `k_v`, `v_ac0_pu`. Defaults
reproduce the reference model.

## Data

Generic public data for the 2-D map: CEC inverter test data (efficiency at six load levels and
three DC voltages), used as a PV central-inverter proxy for a generic DC/AC stage
(`share/data/generic/SOURCES.md`, WP2 commit d).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loss_models.py` (rectifier flow, reverse cap, bilinear 2-D map), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.2.3 (LVDC/LVAC inverter).

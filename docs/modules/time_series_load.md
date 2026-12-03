# Time-series load

Module: `mcpowersimpy.plant.consumers.time_series_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`. Channel `P_demand_W` (profile value before shedding).

## Equations

Profile (unchanged from v0.1):

    P_csv(t)    = power_scale_to_w * (CSV column p_col, or the sum of p_cols)
    t_csv       = time_scale_to_s * CSV time_col,  t_q = t - t_offset_s
    P_demand(t) = max(0, clip(p_scale * interp(P_csv, t_q) + p_bias_w, p_min_w, p_max_w))

`interp` is `previous` (zero-order hold) or `linear`; outside the profile the end value is held
(`hold_before_start`, `hold_after_end`) or zero. Times must strictly increase.

Propulsion electric load (D4.2 Sec. 4.7.1), with P_demand the demanded electrical power
p_prop,dem:

    P_terminal = sat(P_demand, p_min(t), p_max(t))        (shedding and commanded limits)
    P_unserved = max(0, P_demand - P_terminal)       (0 when the load is switched off, mode `off` or
                                              `standby`, or not running; WP5)
    P_useful = eta_drv P_terminal,  P_loss,drv = (1 - eta_drv) P_terminal,  P_int = -P_useful

so the unit loss is the drive loss. eta_drv (`drive_efficiency`) is constant, piecewise-linear
vs load in pu of `drive_rating_w` (default the bus S_base) or a CSV vs power; without it
eta_drv = 1 (ideal load, the v0.1 model). P_useful is the shaft power estimate (`P_shaft_W`).
Several propulsors are several load units. Hotel loads use the same unit with a profile or
`stochastic_hotel_load.md`.

## Parameters

`file` (data file, required), `time_col` (`t_s`), `p_col` (`p_w`) or `p_cols`, `interpolation`,
`time_scale_to_s`, `power_scale_to_w`, `t_offset_s`, `p_scale`, `p_bias_w`, `hold_before_start`,
`hold_after_end`, `p_min_w`, `p_max_w`, `drive_efficiency`, `drive_rating_w`.

Channels: `P_demand_W`, `P_unserved_W`; with a drive also `eta_drive`, `P_shaft_W`,
`P_loss_drive_W`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loads.py` (drive loss and unserved power when capped), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.7.1 (propulsion electric load, drive efficiency) and 4.7.3 (hotel loads as power
  profiles).

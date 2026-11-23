# Time-series load

Module: `mcpowersimpy.plant.consumers.time_series_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`. Channel `P_demand_W` (profile value before shedding).

## Equations (unchanged from v0.1)

    P_csv(t)    = power_scale_to_w * (CSV column p_col, or the sum of p_cols)
    t_csv       = time_scale_to_s * CSV time_col,  t_q = t - t_offset_s
    P_demand(t) = max(0, clip(p_scale * interp(P_csv, t_q) + p_bias_w, p_min_w, p_max_w))
    P_terminal  = P_demand (reference; shedding reduces it)
    P_useful = P_terminal,  P_int = -P_useful,  P_loss = 0  (ideal load)

`interp` is `previous` (zero-order hold) or `linear`; outside the profile the end value is held
(`hold_before_start`, `hold_after_end`) or zero. Times must strictly increase.

## Parameters

`file` (data file, required), `time_col` (`t_s`), `p_col` (`p_w`) or `p_cols`, `interpolation`,
`time_scale_to_s`, `power_scale_to_w`, `t_offset_s`, `p_scale`, `p_bias_w`, `hold_before_start`,
`hold_after_end`, `p_min_w`, `p_max_w`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.7.1 and 4.7.3 (propulsion and hotel loads as power profiles).

# Time-series load

Module: `mcpowersimpy.plant.consumers.time_series_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`. Channel `P_demand_W` (electrical demand before shedding).

Since WP6 the unit imports offline traces of electrical power, shaft power or shaft torque and
speed, from CSV or Parquet, with step means and a drive chain: `load_traces.md` (trace format,
pipeline, drive chain equations). The defaults reproduce the v1.0 behaviour bit for bit.

## Equations

Profile (defaults; unchanged from the reference model):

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
    P_useful = P_shaft(P_terminal),  P_loss,drv = P_terminal - P_shaft,  P_int = -P_useful

so the unit loss is the drive loss. The per-load P_unserved applies to sheddable loads
(`shed_priority` >= 1) and commanded limits; otherwise a supply shortfall is booked at the bus
(WP4 convention) and the load keeps its demand (`load_traces.md`). With `drive_efficiency` (one stage on the input basis)
P_shaft = eta_drv P_terminal, eta_drv constant, piecewise-linear vs load in pu of
`drive_rating_w` (default the bus S_base) or a CSV vs power; `drive_chain` gives several stages
and the output basis (`load_traces.md`). Without a drive eta_drv = 1 (ideal load, the reference
model). P_useful is the shaft power estimate (`P_shaft_W`). For `quantity: shaft_power` or
`torque_speed` the trace is the shaft demand and P_demand = chain^-1(shaft demand).
Several propulsors are several load units. Hotel loads use the same unit with a profile or
`stochastic_hotel_load.md`.

Power references (`reference` actions, unit `reference`) do not apply: the demand comes from
the trace, and the scenario check rejects them (WP7; `constant_power_load.md`).

## Parameters

`file` (CSV or Parquet, required), `time_col` (`t_s`), `time_format` (`seconds`, `iso8601`),
`time_origin` (`absolute`, `first_sample`), `t_start` (ISO origin), `quantity` (`electrical`,
`shaft_power`, `torque_speed`), `p_col` (`p_w`) or `p_cols`, `torque_col`, `speed_col`,
`speed_unit` (`rad_s`, `rpm`), `interpolation` (`previous` = `hold`, `linear`), `resample`
(`point`, `step_mean`), `coverage` (`warn`, `error`, `ignore`), `time_scale_to_s`,
`power_scale_to_w`, `t_offset_s`, `p_scale`, `p_bias_w`, `hold_before_start`, `hold_after_end`,
`p_min_w`, `p_max_w`, `drive_efficiency` or `drive_chain`, `drive_rating_w`. Shaft quantities
need a drive (an ideal one is `{type: constant, eta: 1.0}`).

Channels: `P_demand_W`, `P_unserved_W`; with a drive also `eta_drive`, `P_shaft_W`,
`P_loss_drive_W`; for shaft quantities also `P_shaft_demand_W`, `P_shaft_unserved_W`.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_loads.py` (drive loss and unserved power when capped; WP6: v1.0 reader bit for bit, shaft and torque/speed traces, coverage), `tests/unit/test_traces.py`, `tests/unit/test_drive_chain.py`, `tests/integration/test_trace_import.py`, `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.7.1 (propulsion electric load, drive efficiency), 4.7.2 (offline profile import),
  4.7.3 (hotel loads as power profiles) and 6.5 (co-simulation adapter, offline import).

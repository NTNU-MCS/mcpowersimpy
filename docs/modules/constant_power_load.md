# Constant power load

Module: `mcpowersimpy.plant.consumers.constant_power_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`.

## Equations

    P_terminal = P_ref (>= 0; shedding and commanded limits reduce it)
    P_useful = eta_drv P_terminal,  P_int = -P_useful,  P_loss = (1 - eta_drv) P_terminal
    P_unserved = max(0, P_ref - P_terminal)     (0 when the load is switched off, mode `off` or
                                              `standby`, or not running; WP5)

The reference P_ref is `p_w` at the start (or the unit's `reference`, when given) and follows the
`reference` actions of the timeline, PMS rules and sequences (WP7; before WP7 the load ignored
them and kept `p_w`). A negative reference is rejected by the scenario check. The EEMS `perfect`
forecast keeps `p_w` (deterministic part).

Drive efficiency (D4.2 Sec. 4.7.1, `drive_efficiency`): constant, piecewise-linear vs load in pu
of `drive_rating_w` (default the bus S_base) or a CSV vs power; eta_drv = 1 without it (ideal
load, loss 0). `drive_chain` (WP6) gives several stages, each on the input or output basis
(`load_traces.md`). See `time_series_load.md` for the D4.2 propulsion-load relations.

## Parameters

| Name | Default | Meaning |
|---|---|---|
| `p_w` | 1000 | consumed power in W (>= 0) |
| `drive_efficiency` | none | drive efficiency spec (`constant`, `pwl_1d`, `pwl_csv_1d`, `power_csv_si`) |
| `drive_rating_w` | none | base of the load in pu for the drive curve (default bus S_base) |
| `drive_chain` | none | drive stages bus to shaft (`efficiency`, `basis`, `rating_w`, `label`); excludes `drive_efficiency` |

Channels: `P_unserved_W`; with a drive also `eta_drive`, `P_shaft_W`, `P_loss_drive_W`.

## Loads that ignore references

`TimeSeriesLoad` and `StochasticHotelLoad` take their demand from their profile. A `reference`
action or a unit `reference` for them is a scenario error ("ignores power references"), not a
silent no-op (`accepts_reference` of the unit type; `scenario_schema.md`).

## Change from the reference model

A negative `p_w` was turned positive (`abs`); v1 rejects it.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_loads.py` (drive efficiency constant and PWL, loss closure, unserved power), `tests/unit/test_load_references.py` (reference step, unit reference, negative reference and profile-load rejection, forecast), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- D4.2 Sec. 4.7 (loads).

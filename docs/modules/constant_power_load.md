# Constant power load

Module: `mcpowersimpy.plant.consumers.constant_power_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`.

## Equations

    P_terminal = p_w (reference, >= 0; shedding and commanded limits reduce it)
    P_useful = eta_drv P_terminal,  P_int = -P_useful,  P_loss = (1 - eta_drv) P_terminal
    P_unserved = max(0, p_w - P_terminal)       (0 when the load is switched off, mode `off` or
                                              `standby`, or not running; WP5)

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

## Change from v0.1

A negative `p_w` was turned positive (`abs`); v1 rejects it.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_loads.py` (drive efficiency constant and PWL, loss closure, unserved power), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points; v0.1 results stored in `tests/unit/reference/plant_golden_v0_1.json`).

## References

- D4.2 Sec. 4.7 (loads).

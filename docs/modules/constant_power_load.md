# Constant power load

Module: `mcpowersimpy.plant.consumers.constant_power_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`.

## Equations

    P_terminal = p_w (reference, >= 0; shedding reduces it)
    P_loss = P_terminal

The consumed power leaves the electrical system, so it is booked as the unit loss.

## Parameters

| Name | Default | Meaning |
|---|---|---|
| `p_w` | 1000 | consumed power in W (>= 0) |

## Change from v0.1

A negative `p_w` was turned positive (`abs`); v1 rejects it.

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (v0.1 equivalence at fixed operating points, removed with the v0.1 engine).

## References

- D4.2 Sec. 4.7 (loads).

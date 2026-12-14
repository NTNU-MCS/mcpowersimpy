# Ideal power source

Module: `mcpowersimpy.plant.producers.power_source`. Category: producer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

Reference-model name: `DispatchablePowerSource`. Upstream grid equivalent and test bench.

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `Vdc` (DC bus only), `Vf` (AC bus only), `off`.

## Equations

    D = -P_terminal,  0 <= D <= p_max_pu * S_base
    P_int = D,  P_loss = P_terminal + P_int = 0

Reactive power on an AC bus is bookkeeping and not limited.

## Parameters

| Name | Default | Meaning |
|---|---|---|
| `p_max_pu` | 1.0 | output limit in pu of the bus S_base |
| `co2_g_per_kwh` | 0.0 | CO2 per kWh delivered (shore or grid supply; KPI book `emissions.co2.shore_kg`, WP5) |

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_plant_units.py` (hand calculations and limits), `tests/unit/test_plant_golden.py` (equivalence with the reference model at fixed operating points; reference values in `tests/unit/reference/plant_golden.json`).

## References

- Ideal element; no D4.2 counterpart.

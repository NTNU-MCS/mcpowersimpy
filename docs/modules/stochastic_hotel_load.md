# Stochastic hotel load

Module: `mcpowersimpy.plant.consumers.stochastic_hotel_load`. Category: consumer. Unit contract: `unit_contract.md` (sign: port power positive from the bus into the unit; P_loss = sum of port powers + P_int >= 0).

## Ports and modes

| Port | Kind |
|---|---|
| `terminal` | follows the bus |

Modes: `P` (default), `off`.

## Equations

D4.2 Sec. 4.7.3:

    P_hotel(t) = P_0(phase(t)) + sum_k A_k xi_k(t) + sum_m P_m chi_m(t)
    P_demand   = clip(P_hotel, p_min_w, p_max_w)

- P_0(phase): phase-dependent base load. `phases` lists the start time and base load of each
  phase; the first phase also holds before its start.
- xi_k: coloured noise with amplitude A_k (`noise`: `amplitude_w`, `tau_s`), Ornstein-Uhlenbeck
  processes with unit stationary variance and correlation time tau_k. Exact discretisation:

      xi_k[n+1] = xi_k[n] exp(-dt / tau_k) + sqrt(1 - exp(-2 dt / tau_k)) N(0, 1)

  so the stationary variance is 1 and the lag-dt autocorrelation exp(-dt / tau_k) for any dt.
  The initial state is 0 (`noise_init: zero`) or drawn from the stationary distribution
  (`stationary`, default).
- chi_m in {0, 1}: scheduled block loads of magnitude P_m (`blocks`: `p_w`, `intervals_s` with
  [on_s, off_s) intervals), for example cranes and winches.

The load is ideal: P_terminal = P_demand unless shed, P_useful = P_terminal, P_loss = 0,
P_unserved = max(0, P_demand - P_terminal) (0 when the load is switched off or not running; WP5). Per-unit representation p = P / S_base of the bus.

Random numbers: a NumPy generator seeded from the scenario seed (`runtime.seed`) and the unit
name; the engine calls `seed_rng` at the start of a run, so two runs with the same seed give the
same load and units with different names draw independent streams. Used alone, the unit seeds
from `seed`.

Power references (`reference` actions, unit `reference`) do not apply: the demand comes from
the profile, and the scenario check rejects them (WP7; `constant_power_load.md`).

## Parameters

`phases` (required), `noise`, `blocks`, `noise_init`, `p_min_w` (0), `p_max_w`, `seed` (0;
standalone use only).

Channels: `P_demand_W`, `P_base_W`, `P_noise_W`, `P_block_W`, `P_unserved_W`.

## Data

Parameters are scenario inputs. Generic values in the generic packs are synthetic and labelled
so (`share/data/generic/SOURCES.md`).

## Tests

`tests/unit/test_contract_suite.py` (sign, loss closure, limits, channels, finite outputs, mode and parameter rejection), `tests/unit/test_loads.py` (phases and blocks, clipping, OU mean, variance and lag-1 autocorrelation, reproducibility and seeding, run with the scenario seed).

## References

- D4.2 Sec. 4.7.3 (hotel and auxiliary load model).

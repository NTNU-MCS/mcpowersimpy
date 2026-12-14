# Two-sided scale-up exemplar

A generic hybrid vessel in the 10 to 15 MW class with two symmetric sides (D4.2 Sec. 2.2). Per
side A and B:

| Bus | Units |
|---|---|
| MVAC 3.3 kV | 2 diesel gensets, 3.5 MVA generator, 3.0 MW rated, 3.2 MW engine |
| MVDC 5 kV | AFE 6.0 MW (from MVAC, holds MVDC), 2 propulsion drives of 2.0 MW shaft, thruster 0.8 MW |
| LVDC 1100 V | DAB 1.5 MW (from MVDC), BESS 1.5 MWh on a 1.5 MW DC/DC converter, fuel cell 400 kW on an isolated DC/DC converter |
| LVAC 690 V | LV inverter 1.0 MVA (from LVDC, forms LVAC), hotel load 0.4 to 0.6 MW |

Ties between the sides: MVAC, MVDC and LVDC. Installed: 12.0 MW electrical in four gensets
(12.8 MW engine), 0.8 MW fuel cell, 3 MWh battery. Every rating is a sizing rule or a source in
`share/data/generic/SOURCES.md` (section "Scale-up exemplar"); the topology is generic.

## Configurations

| File | Ties | Purpose |
|---|---|---|
| `scale_up.yaml` | MVAC and LVDC closed, MVDC open | Base: both sides share the gensets and the LVDC |
| `scale_up_split.yaml` | all open | Two independent plants |
| `scale_up_degraded.yaml` | as base; LVDC opened, MVDC closed by the PMS after a fault | AFE B trips at 6600 s (slow steaming); the side-B BESS rides through for 30 s, then the PMS closes the MVDC tie |
| `scale_up_eems.yaml` | as base | Base with the generic rule-based EEMS (WP8): one `GensetPeakShaving` group (four gensets, both BESS converters) |
| `scale_up_split_eems.yaml` | all open | Split with the generic EEMS, one group per side |

Control: genset PMS with the online-set method per side (a stopped genset is offloaded by a ramp
over `offload_s` = 5 s: at most 3.0 MW / 5 s = 0.6 MW/s moves to the remaining genset, whose ramp
is 1 MW/s); the AFE holds its MVDC (Vdc); the DABs hold LVDC first and the BESS converters after
them; fuel cells and thrusters follow the timeline; no EEMS. Mission: `scale_up.mission.yaml`, 3 h at 1 s (manoeuvring at 4 kn with the thrusters,
acceleration, transit at 14 kn, slow steaming at 10 kn, loiter at 2 kn with the thrusters and the
fuel cells at rating, manoeuvring in), trace `share/data/generic/load_profiles/scale_up_multimode.csv`.

## Results (3 h)

| KPI | Base | Split | Degraded |
|---|---|---|---|
| Fuel (kg) | 3159.18 | 3160.46 | 3158.47 |
| Peak genset output, total (MW) | 8.48 | 8.48 | 8.48 |
| Peak AFE A / B (MW) | 4.66 / 3.68 | 4.18 / 4.22 | 4.66 / 3.68 |
| Peak DAB A / B (MW) | 0.97 / 0 | 0.49 / 0.53 | 0.97 / 0 |
| Unserved energy (kWh) | 0 | 0 | 3.404 (battery power limit, see below) |
| Terminal energy closure | 7.4e-12 | 6.0e-12 | 2.1e-12 |

Shaft energy 9124.35 kWh; drive loss 1036.27 kWh inside the propulsion loads. Fuel cells (base):
457.62 kWh into LVDC per side (481.05 kWh at the stack, 27.22 kg H2), stack 102.5 to 400 kW (0.26
to 1.0 pu); in loiter the 400 kW reference at LVDC exceeds what the 400 kW stack delivers after
the converter loss, so the stack runs at its rating and supplies 370 kW. Peak demand 8.48 MW
against 12.0 MW installed (one genset per side in manoeuvring and loiter, two in transit). The
batteries stay at their initial SoC: with no EEMS and the DABs within their ratings, the BESS
converters (lower priority) are not called on.

**LVDC tie.** Two DABs with equal `balance_priority` on the tied LVDC are rejected by the network
check (several balancing units on one island need distinct priorities or a droop law; the DAB has
no droop mode at L1). The exemplar uses DAB A priority 1 and DAB B priority 2, so DAB A holds the
tied LVDC alone (up to 0.97 MW) and DAB B stays at zero; the BESS converters have priorities 3 and
4. With the LVDC tie open (split) each DAB supplies its own side. Load sharing between parallel
DC/DC converters would need a DC droop mode, which is planned beyond v1.

**Degraded (BESS ride-through).** At the AFE B trip MVDC B loses its only balancing unit. Two PMS
rules (`scale_up_degraded.yaml`) act before the bus-loss interlock: the LVDC tie opens and DAB B
regulates MVDC B from LVDC B (Vdc at its mv port), so the side-B BESS converter, the only
balancing unit left on LVDC B, carries the side-B MVDC load through DAB B; 30 s later DAB B
returns to its LVDC role, the MVDC tie closes (AFE A supplies both MVDC buses, 3.63 MW of its
6 MW) and the LVDC tie closes again. The LVDC tie is opened so that the side-B BESS, and not
DAB A through the tie, carries side B.

- Trip in manoeuvring (600 s, test variant): nothing unserved. DAB B delivers 717.4 kW at MVDC B
  (two drives at 4 kn and the 600 kW thruster); the BESS supplies 8.888 kWh at LVDC (9.447 kWh at
  the battery terminals) over the 30 s and the SoC falls by 0.0062. These equal the hand values
  from the mission model and the Chen, Ghimire curves (`tests/system/test_scale_up.py`).
- Trip in slow steaming (6600 s, this scenario): the side-B demand (drives 1.345 MW at MVDC B,
  hotel about 0.51 MW, converter losses, less 0.1 MW of fuel cell) exceeds the battery power limit
  of 1.5 MW (`p_max_pu` 0.75 of the 2 MVA ESS base), and later in the window its 1 C current limit
  (1880 A). The battery delivers 12.50 kWh (SoC dip 0.0083) and 3.404 kWh is unserved on
  side B over the 30 s (MVDC B 1.790, LVDC B 0.932, LVAC B 0.683 kWh), against 11.207 kWh
  without the ride-through. The limit is reported, not resized: a battery power rating of about 1.9 MW (or
  shedding of the hotel load) would be needed to ride through slow steaming.

**Generic EEMS (WP8).** The same strategy as on the SST vessel, configured by unit lists
(`docs/modules/genset_peak_shaving.md`): it shaves the online genset load above 0.75 to 0.72 of
the online rating with the BESS converters in P mode while the DABs hold LVDC, and recharges below
0.55 up to 0.62 towards SoC 0.6. Without a reference the BESS converters return to their Vdc
backup role; while an AFE is not in RUN the strategy issues no reference (`hold_off_units`), so
the degraded ride-through stays a PMS rule. The PMS keeps genset start/stop. Result (3 h): the
second gensets start 123 s later and run 75 s less each, the peak loading of the online gensets
rises to 0.910 (base 0.880) because shaving defers the start into the load ramp, fuel +1.07 kg
(+0.034 %; split +0.67 kg), battery throughput 86.5 kWh per battery (EFC 0.028 against an idle
battery in the base), SoC 0.572 to 0.6.

`GensetPeakShaving` is a rule-based baseline that demonstrates D4.2 Ch. 7 (the same code on one
chain and on two sides), not a fuel-saving strategy. Here it costs fuel because the extra genset
energy of the battery path (+13.6 kWh, +3.07 kg) outweighs the better specific fuel of the
recharge (-0.14 g/kWh, -2.00 kg), and it raises the peak loading (0.910 against 0.880) because
the battery holds the load below the PMS start bound until its discharge window (2.66 MW) binds,
so the second gensets start later, in a steeper part of the load ramp. Savings need genset
disconnection or optimisation (Miyazaki et al. 2016), the scope of T4.4. Details:
`docs/verification/generic_eems.md`.

**Split.** A load change on side B leaves side A unchanged to the solver tolerance (differences
of at most 0.01 W in the genset and AFE outputs).

```bash
mcpowersimpy run @mcpowersimpy/examples/scale_up/scale_up_degraded.yaml --out outputs/scale_up_degraded
mcpowersimpy report outputs/scale_up_degraded
# regenerate the trace from the spec
mcpowersimpy trace mission @mcpowersimpy/examples/scale_up/scale_up.mission.yaml \
    --out outputs/traces/scale_up_multimode.csv
```

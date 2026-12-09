# WP7: verification of the examples and templates

Every scenario under `scenarios/examples/` and `scenarios/templates/` passes
`tests/system/verification.py: verify_run` (`tests/system/test_examples.py`; the 6 h SST vessel
cases in the slow tier). The checks follow the D4.2 Ch. 8 "verified" list plus terminal energy
closure:

1. generic run checks: all channels finite, max |bus residual| <= 1e-3 pu, every unit loss >= 0,
   no unserved energy, solver converged, unit flow checks;
2. sequences: no PMS alarm, timeout, rejected command or role rejection;
3. limits: battery SoC inside [soc_min, soc_max]; DC buses within the DC-link tolerance while live;
4. stage efficiency eta = P_out / P_in in (0, 1] at every step with through power
   (|P_out| > 1e-6 W); at zero through power the efficiency is not applicable and the standby
   loss (energy drawn at zero transfer) is reported separately;
5. terminal energy closure: (E_src - E_load - E_conv + E_unserved - E_curtailed) /
   max(E_src, E_load) with E_src the net energy delivered by producers and storage, E_load the
   load energy at the terminals, E_conv the conversion-stage losses (all from the logged port
   powers, `math.fsum`) and the unserved and curtailed energy booked by the balance as island
   slack (reported separately). Target 1e-9, test tolerance 1e-8.

Results (working tree of WP7 commit c):

| Scenario | Steps | E_src (kWh) | Closure (relative) | SoC range | Standby (kWh) | Result |
|---|---|---|---|---|---|---|
| `examples/conventional_ac/conventional_ac_baseline` | 1801 | 257.71 | 4.55e-14 | n/a | none | verified |
| `examples/gunnerus/mcsimpy_gunnerus_transit` | 2100 | 156.31 | -5.75e-10 | n/a | none | verified |
| `examples/sst_sequences/sst_gfl_sequence` | 200 | 18.34 | 4.05e-11 | `battery` 0.5998 to 0.6036 | none | verified |
| `examples/sst_sequences/sst_gfm_sequence` | 200 | 9.24 | 6.21e-13 | `battery` 0.5922 to 0.6001 | none | verified |
| `examples/sst_vessel/sst_vessel_c1_no_bess` | 21601 | 4075.69 | -7.30e-12 | n/a | none | verified |
| `examples/sst_vessel/sst_vessel_c2_bess_peak_shaving` | 21601 | 4076.91 | -3.97e-11 | `battery_pack` 0.4596 to 0.5000 | none | verified |
| `examples/sst_vessel/sst_vessel_c3_bess_strategic_loading` | 21601 | 4076.50 | -5.57e-12 | `battery_pack` 0.4512 to 0.5000 | none | verified |
| `templates/mission` | 900 | 69.72 | 2.09e-10 | `battery_pack` 0.5000 to 0.5000 | none | verified |
| `templates/subsystem` | 300 | 25.69 | 9.74e-13 | `battery` 0.4943 to 0.5000 | none | verified |
| `templates/system` | 900 | 81.82 | -1.02e-09 | n/a | none | verified |
| `templates/unit` | 60 | 1.90 | 1.91e-12 | n/a | none | verified |

Two-sided scale-up exemplar (`tests/system/test_scale_up.py`; 900 s windows in the fast tier,
the full missions in the slow tier). Values at WP7 (`d5d42a7`); the WP8 genset offload ramp
changed the fuel to 3159.18, 3160.46 and 3158.47 kg (closures and unserved energy unchanged;
CHANGELOG):

| Scenario | Steps | Fuel (kg) | Closure (relative) | Unserved (kWh) | Result |
|---|---|---|---|---|---|
| `examples/scale_up/scale_up` | 10800 | 3159.10 | 7.40e-12 | 0 | verified |
| `examples/scale_up/scale_up_split` | 10800 | 3160.39 | 6.02e-12 | 0 | verified |
| `examples/scale_up/scale_up_degraded` | 10800 | 3158.39 | 2.10e-12 | 3.404 (declared: AFE B trip in slow steaming, battery power limit binds during the BESS ride-through) | verified (unserved declared and asserted; manoeuvring variant: zero unserved, hand values) |

Largest closure magnitude: 1.02e-09 (`system`), within the test
tolerance 1e-8; all other scenarios meet the 1e-9 target. The closure residual is the integrated
bus balance residual (solver tolerance 1e-9 pu per step), so it scales with the number of steps
and the power level. SoC-basis closure (stored energy from the SoC and the OCV) and the
sensitivity to dt are planned for WP8, which also decides whether `verify_run` becomes a package
command.

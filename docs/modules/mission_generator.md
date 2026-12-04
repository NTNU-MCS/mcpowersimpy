# Segmented mission generator

Module: `mcpowersimpy.loads.mission` (WP6). Command: `mcpowersimpy trace mission SPEC --out FILE`.
D4.2 Sec. 4.7.2 ("operational load emulator"): a shaft power trace generated from a segmented
speed profile, written in the trace format (`load_traces.md`) and imported by `TimeSeriesLoad`
with `quantity: shaft_power`.

## Power model

Najjaran, Skjetne and Godø (2023), eq. 16; Najjaran and Skjetne (2025), eq. 1, after Goldsworthy
and Goldsworthy (2015):

    P(U) = f P_e,max (U / U_s)^3

| Symbol | Spec key | Meaning |
|---|---|---|
| P_e,max | `p_e_max_w` | maximum (main-engine, shaft) power, W |
| U_s | `service_speed` | service speed (`speed_unit`: `kn` or `m_s`) |
| f | `f` | fraction of P_e,max used at service speed |
| U | segment speeds | speed through the water |

**f is vessel-specific.** It is the fraction of the maximum power used at service speed. The
default 0.83 follows Najjaran and Skjetne (2025), after ICF International (2009); Najjaran,
Skjetne and Godø (2023) use 0.85; the typical range is 0.8 to 0.9. Users set f for their vessel.

The model gives shaft (propulsion) power. Hotel loads, auxiliaries and the drive losses are not
part of it; the drive chain of the importing load maps shaft to electrical power
(`load_traces.md`).

## Segments

Najjaran and Skjetne (2025), Sec. 2.1: the route is divided into segments, long ones at nearly
constant speed and short ones for acceleration. A segment sets one speed form and one length:

| Key | Meaning |
|---|---|
| `speed` | constant speed U_0 = U_1 |
| `ramp_to` | speed changes linearly from the end speed of the previous segment (or `initial_speed`) to this value |
| `duration_s` | T_j |
| `distance_m` | L_j: T_j = L_j / U (constant) or T_j = 2 L_j / (U_0 + U_1) (ramp); needs a non-zero speed |
| `label` | optional name |

Port stays are segments at speed 0 with a duration. Spec keys outside the two tables:
`name`, `description`, `initial_speed` (default 0), `dt_s` (sample time h, default 1 s),
`segment_mean` (default false), `propulsors` (list of `{name, share}`; shares sum to 1).

## Sampling and energy

Samples start at each segment start and are h apart; the last sample of a segment is shorter
when T_j is not a multiple of h. Each sample is the exact mean of P over its interval
[tau_a, tau_b]. With U linear in time on a segment:

    mean P = f P_e,max (U_a + U_b)(U_a^2 + U_b^2) / (4 U_s^3)

(the integral of U^3 divided by the interval; constant speed gives P(U)). The samples are
zero-order-hold values (`sample: zoh`), so their energy equals the segment energy

    E_j = f P_e,max T_j (U_0 + U_1)(U_0^2 + U_1^2) / (4 U_s^3),    P_bar_j = E_j / T_j

(Najjaran and Skjetne 2025, eq. 2) to rounding. `segment_mean: true` writes one sample per
segment with P_bar_j. A last row at T = sum T_j holds the power at the final speed; the trace
span is [0, T]. Imported with `resample: step_mean` and `interpolation: previous`, a run over
[0, T] has the shaft energy sum E_j for any step size.

## Output

| Column | Content |
|---|---|
| `p_shaft_w` | total shaft power, W |
| `p_shaft_w_<name>` | share of each propulsor (one `TimeSeriesLoad` per propulsor, D4.2 Sec. 4.7.1) |
| `u_m_s` | mean speed over the sample, m/s |
| `segment` | segment index |

The sidecar `source` holds the model, the references, the full spec and the resolved segments
(start, duration, speeds, distance, energy, mean power); the trace is regenerated from it.
Example spec: `scenarios/generic/missions/najjaran_transit_example.yaml` (synthetic vessel:
1.2 MW, 12 kn, two propulsors; 3090 s, 464.54 kWh). Mission specs are not scenarios; the
folder is outside the scenario folders `units`, `subsystems` and `systems`.

## Tests

`tests/unit/test_mission.py` (power at given speeds by hand, f and unit handling, distance
segments, ramp mean f P_e,max (U_1^4 - U_0^4) / (4 U_s^3 (U_1 - U_0)), segment energies exact
with short last samples, segment means, propulsor shares, the example spec, invalid specs),
`tests/unit/test_trace_format.py` (regeneration from the sidecar, CLI),
`tests/integration/test_mission_import.py` (the example imported by two propulsion loads: run
shaft energy equal to the generator energy to 1e-12).

## References

- S. Najjaran, R. Skjetne, "Nested optimal energy scheduling and power allocation for
  zero-emission high-speed passenger vessels", Ocean Engineering 322 (2025) 120223,
  doi:10.1016/j.oceaneng.2024.120223, eqs. 1 and 2, Sec. 2.1 (CC BY 4.0).
- S. Najjaran, R. Skjetne, J. M. K. Godø, "Optimal energy management for zero-emission
  high-speed passenger vessels", Proc. ASME OMAE 2023, OMAE2023-104731,
  doi:10.1115/OMAE2023-104731, eq. 16.
- L. Goldsworthy, B. Goldsworthy, "Modelling of ship engine exhaust emissions in ports and
  extensive coastal waters based on terrestrial AIS data: an Australian case study", Environ.
  Modell. Softw. 63 (2015) 45-60, doi:10.1016/j.envsoft.2014.09.009 (cited by the 2025 paper).
- ICF International, "Current methodologies in preparing mobile source port-related emission
  inventories", technical report, Fairfax, VA, 2009 (cited by the 2025 paper for f = 0.83).
- D4.2 Sec. 4.7.1, 4.7.2.

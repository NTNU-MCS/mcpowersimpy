# Deviations from D4.2

D4.2 "Report on Model System Draft" (STEESMAT, dissemination level public) specifies the
simulator. Everything specified in D4.2 is delivered or exceeded. Where a D4.2 statement proves
infeasible or inconsistent, the implemented solution and its justification are recorded here.

Status values: *candidate* (identified, not yet implemented), *adopted* (implemented and
tested), *rejected* (D4.2 followed after all).

| No. | Topic | D4.2 reference | Deviation | Justification | Status |
|---|---|---|---|---|---|
| 1 | Power sign convention | Sec. 3.1 and Sec. 6.3 | Sec. 6.3 is adopted: port power is positive from the bus into the unit; unit loss = sum of port powers + P_int >= 0, with P_int the internal electrical source power (genset air-gap power, battery OCV i - P_C, fuel cell gross stack power, -P_useful for loads, 0 for converters); bus balance = sum of attached port powers = 0. | The two sections state different conventions. Sec. 6.3 gives loss closure and bus balance as plain sums that can be checked at every step; P_int extends the loss closure to units with an internal source or a useful output. | adopted (WP1, v1 engine; `tests/unit/test_contract.py`, `tests/unit/test_contract_suite.py`, `tests/integration/test_networks.py`) |
| 2 | Time step and current dynamics | Sec. 3.2 (default Δt = 1 to 10 ms) | Current loops are represented as closed-loop first-order lags with exact discretisation. Long missions use the quasi-static fidelity level (L1). | Explicit dq current dynamics are not numerically stable at time steps of 1 to 10 ms. | candidate |
| 3 | AFE model | Sec. 4.2.1 | The L1 power-port model with grid-following and grid-forming roles is the default. An averaged dq model is planned as an optional L2 model. | System-level mission studies do not resolve dq transients. | candidate |
| 4 | Loss models | Ch. 4 (converters, transformer); Ch. 8 (±0.3 % efficiency target) | Quadratic loss fits and interpolated tables are both supported. The fit error is reported against the ±0.3 % target. | Vendor data are given as tables. Fits are needed for smooth optimisation-based EEMS. | candidate |
| 5 | Package layout | Sec. 6.1, Appendix A | The layout is updated to the implemented structure, including the energy storage device category (`plant/storage`). | Storage units have state (SoC, SoH) and limits distinct from producers. | candidate |
| 6 | Unit lifecycle states | Sec. 6 (module lifecycle: PRECHARGE, READY, RUN, STOPPED; FAULT latched, RESET) | States OFF, PRECHARGE, READY, RUN, STOPPING, FAULT. STOPPED is named OFF, and a timed STOPPING state precedes it. FAULT is latched until RESET, which returns to OFF. | OFF is also the initial state of a unit that has not been started. STOPPING represents the ramp-down and DC-link discharge time that D4.2 describes for orderly stops. | adopted (WP1; `tests/unit/test_lifecycle.py`); start/stop sequences and interlocks are planned for WP4 |

Each entry is planned to be updated with the implementing release and the tests that cover it.

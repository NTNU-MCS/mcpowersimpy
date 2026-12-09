# Genset PMS: load-dependent start/stop

Module: `mcpowersimpy.control.pms.genset_pms`. Scenario: `pms.gensets` (`scenario_schema.md`).
The genset PMS starts and stops the gensets of a group by load; the load sharing between the
connected gensets is done by the network balance (droop, isochronous or mixed sets,
`ac_generator_set.md`, `network_balance.md`). A group runs every `pms.every_n_steps` plant
steps, when the scenario has no start/stop sequences or while the state machine is in RUN
(`pms_fsm.md`).

## Notation

Upper-case quantities are SI, lower-case per unit (Skjetne 2025, PowerSysSim Rev. E, Sec. 1.1).
For genset i: P_i active power delivered at the genset terminals (W; port power, which
includes the losses of the network downstream, such as transformers and cables, but not the
generator's own stator and fixed losses, which are inside its air-gap power P_int; both
papers compare the terminal load with the electrical rating), P_n,i rated active power (W) = `rated_power_w()`
of `ACGeneratorSet` (`p_rated_for_droop_w`, else `s_rating_va`; PowerSysSim writes
P_n = S_b cos phi_b, so `p_rated_for_droop_w` = S_b PF_b reproduces it), p_i = P_i / P_n,i.
c_i = 1 if genset i is connected (breaker closed, lifecycle RUN), n = sum_i c_i online gensets.
I_stdby: standby (start) order, the order of `units`.

## Method `start_stop_table` (default)

Thorat and Skjetne (2017). Average load of the online gensets

    p_avg = (1 / n) sum_i c_i p_i

(for equal ratings this is the paper's p^T c / c^T c, eq. 8). For each n the table gives a High
limit p_H,n with delay tau_H,n, a High-High limit p_HH,n with delay tau_HH,n, and a Low limit
p_L,n with delay tau_L,n. The timers are states that count while their condition holds and reset
when it clears or when a genset starts or stops (paper eqs. 20 and 21):

    d tau_H / dt  = 1 if p_avg >= p_H,n,  else tau_H  := 0
    d tau_HH / dt = 1 if p_avg >= p_HH,n, else tau_HH := 0
    d tau_L / dt  = 1 if p_avg <= p_L,n,  else tau_L  := 0

Jumps: the next genset of I_stdby starts when (p_avg >= p_H,n and tau_H >= tau_H,n) or
(p_avg >= p_HH,n and tau_HH >= tau_HH,n) (jump sets D_H,n+1), and the last connected genset
stops when p_avg <= p_L,n and tau_L >= tau_L,n (D_L,n). No genset starts with all online and none
stops at n <= `n_min` (the paper: D_L,1 empty). The High-High timer is shorter: a fast load rise
gets the next genset before the running ones are overloaded.

The values of a table must be mutually exclusive to avoid switching back (the paper's remark):
after a start at p_avg = p_H,n the new average n p_H,n / (n + 1) must lie above p_L,n+1, and
after a stop at p_avg = p_L,n the new average n p_L,n / (n - 1) below p_H,n-1. The generic
scenario `tests/fixtures/scenarios/systems/conventional_ac_genset_pms.yaml` documents this check for its illustrative
table.

## Method `online_set`

Thorat, Skjetne and Osen (2021). With P_load = sum_i c_i P_i, P_b = col(P_n,i) and
Gamma = gamma I (gamma the optimal loading factor, typically 0.8), a connected set c is feasible
when

    P_b^T Gamma c >= P_load                                           (eq. 4)

(a load on the bound within 1 ppm, the solver tolerance, counts as covered)
    1^T c >= N_min                                                    (eq. 5)

and, with `redundancy: n_minus_1`, when the constraint still holds after losing any one
connected genset j (eqs. 10 to 13):

    (e_j^T diag(Gamma P_b) - P_b^T Gamma) c <= -P_load   for all j with c_j = 1

The chosen set minimises the online capacity P_b^T c (eq. 8 with the 1-norm). The minimum is
found exactly by enumerating the 2^M subsets of the group (M <= 12), so no MILP solver is
needed; ties in capacity keep the most gensets that are already online, then the standby order.
Hysteresis replaces the paper's penalty terms on connect and disconnect (Sec. 3.3): a genset
starts when the online set has been infeasible for `start_delay_s` (the first genset of the
chosen set that is not online), and one stops when a smaller subset of the online set is
feasible with the load raised by `stop_margin` for `stop_delay_s` (the last connected genset
outside that subset). `min_run_s` and `min_off_s` add dwell times to both methods.

## Method `eems`

The EEMS decides when a genset starts or stops (WP5, `docs/modules/eems_api.md`):
`io.pms.unit(role, "start" | "stop" | "reset")` is queued and executed at the next PMS tick by
`GensetGroup.request` with the procedures below, `n_min`, `min_run_s`, `min_off_s` and one start
or stop at a time; a request that breaks one of them is rejected with the reason. The group makes
no automatic decisions (no `table` needed); synchronisation and offload progress at every PMS
tick. Requests to groups with an automatic method are rejected (`pms_managed`).

## Start and stop of a genset

PowerSysSim Rev. E, Sec. 2.2.6 (generator breaker), on the generic lifecycle:

| PowerSysSim signal | L1 representation |
|---|---|
| Start engine | lifecycle START; engine start during `precharge_s` (PRECHARGE) |
| StartSynch | READY: synchronisation starts |
| InSynch | after `sync_s` in READY (synchronisation as a timer; an L1 simplification, frequency and phase are not states at L1) |
| Close-breaker | lifecycle RUN: the genset joins the load sharing in its configured mode |
| Offload (before stop) | ramp of the derating factor over `offload_s` (below; WP8) |
| Open-breaker | lifecycle STOP at the end of the offload (derating restored to 1) |
| Stop engine | STOPPING for `stopping_s` (cool-down), then OFF |
| ForceOpen (trip) | lifecycle TRIP (protection rules, `pms_fsm.md`) |

Offload before stop (WP8). With P_0 the power the genset delivered in the last committed row at
the stop decision t_0 and P_w its delivery window without ramp limits (the base of the derating
factor, `docs/modules/unit_contract.md`), the PMS sets at every PMS tick

    q(t) = (P_0 / P_w) (1 - (t - t_0) / offload_s),   t_0 <= t < t_0 + offload_s,

so the other gensets take the load through the load sharing in equal steps of
P_0 T_pms / offload_s per PMS period T_pms; the breaker opens at t_0 + offload_s with the last
step. The offload start (derate q(t_0)) and the breaker opening are logged; the ramp steps are
not. Until WP7 the offload was a step to q = 0, which needs the remaining gensets to take P_0 in
one step and can exceed their ramp. At build the group warns when the largest output window
divided by `offload_s` exceeds the smallest genset ramp rate (`ramp_p_pu_per_s` S_base), that is,
when one remaining genset could not follow the offload of the largest one. Examples: scale-up
3.0 MW / 5 s = 0.6 MW/s against 1 MW/s per genset; conventional AC fixtures 0.22 MW/s against
1 MW/s.

One genset starts or stops at a time. Loads are read from the last committed step; the delays
count from the time stamp of the step in which a condition first holds (as for the interlocks).

## Hybrid-system formulation

Thorat and Skjetne (2017) model the multi-genset plant as a hybrid dynamical system
H = (C, F, D, G) with state x = col(delta, omega, c, n, tau): the swing equations of the
connected gensets and the timers flow on the flow set C = X \ D, and the connect and disconnect
decisions are jumps on D = D_H u D_L u D_tau with the jump map c+ = c + I_DH(x) - I_DL(x),
n+ = n + i_DH(x) - i_DL(x) and the timer resets (eqs. 15 to 26). At L1 the swing equations are
replaced by the static droop and isochronous sharing of the network balance (the swing equation,
engine and AVR dynamics, Thevenin sharing and cross-flow currents of PowerSysSim are planned for
v1.1); the discrete part, the table, the timers and the jump sets, is implemented as stated.
Reddy, Skjetne and Papageorgiou (2023) use the same framework for fault classes (disconnection
and derating), which the PMS interlocks and the derate action implement (`pms_fsm.md`).

## Generic scenarios

| Scenario | Content |
|---|---|
| `tests/fixtures/scenarios/systems/conventional_ac_genset_pms.yaml` | four 1 MVA gensets in droop, load steps up and down, method `start_stop_table` with an illustrative table; three starts (two High, one High-High) and three stops at the hand-calculated times |
| `tests/fixtures/scenarios/systems/conventional_ac_genset_pms_online_set.yaml` | the same plant and load with method `online_set` (gamma 0.8, stop margin 10 %); two starts and two stops (the 2.4 MW load at 700 s is on the bound of three gensets and covered) |

Table values and timers are illustrative (Thorat and Skjetne 2017 state that their table values
are illustrative and must be chosen for the system).

## Verification

`tests/unit/test_genset_pms.py` (online set against a brute-force evaluation of eqs. 4, 8 and
10 to 13 for unequal ratings with and without N-1; N-1 selects the extra genset; High timer reset
when the load falls back; High-High delay; schema; ratings) and
`tests/system/test_wp4_scenarios.py` (start and stop times of both generic scenarios, equal
per-unit sharing, no unserved power).

## References

- L. Thorat, R. Skjetne, "Load-dependent start-stop of gensets modeled as a hybrid dynamical
  system", IFAC-PapersOnLine 50(1) (2017) 9321-9328, doi:10.1016/j.ifacol.2017.08.1180.
- L. Thorat, R. Skjetne, "Optimal online configuration and load-sharing in a redundant electric
  power system for an offshore vessel using mixed integer linear programming", OMAE2018-77955
  (equal per-unit droop sharing, eq. 3).
- L. Thorat, R. Skjetne, O. L. Osen, "Genset scheduling in a redundant electric power system for
  an offshore vessel using mixed integer linear programming", J. Offshore Mech. Arct. Eng. 143(6)
  (2021) 061401, doi:10.1115/1.4050643.
- R. Skjetne, "Power system simulator design", technical report Rev. E, NTNU IMT, 9 Oct 2025
  (Sec. 1.1 notation, Sec. 1.2.4 droop and isochronous speed control, eqs. 18 and 19, Sec. 2.2.6
  generator breaker).
- N. P. Reddy, R. Skjetne, D. Papageorgiou, OMAE2023-102570 (hybrid-system view of PMS faults).

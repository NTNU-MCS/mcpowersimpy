# Network topology and balance solver (L1)

Modules: `mcpowersimpy.core.network`, `mcpowersimpy.core.solver`.

The L1 network balance replaces the load-driven tree dispatch of the reference model. Units
balance a bus according to their control mode, not their category. Bidirectional flow, parallel
paths, ties and loops through controlled converters are supported.

## Topology

| Term | Definition |
|---|---|
| Node | buses joined by closed ties (zero impedance at L1) |
| Island | nodes joined by running passive two-ports (transformers, cables) |
| Balancing set | running units in `Vdc`, `Vf` or `droop` mode whose regulated port is attached to the island |
| Root bus | regulated bus of the first balancing unit (else the first bus by name) |
| Downstream | island K is downstream of island J when a balancing unit of K draws from J through another port |

Sharing rule of a balancing set: `single` (one unit), `priority` (all units have distinct
`balance_priority`; lower first), `droop` (all units in `droop` mode with a `Droop` law). The rule
is `none` for an island without balancing units.

Joint iteration (WP8 note). One Newton iteration solves the variables of all islands together
and stops when the largest island residual is within `tol_pu`; the Jacobian reuse is also
decided on that error. Islands without a coupling unit are therefore independent only to the
solver tolerance: in the split scale-up (all ties open) a load change on side B changes the side-A
results by at most 0.009 W (6 of 600 steps; 1e-9 pu of the 10 MVA base is 0.01 W). A per-island
convergence test (block-wise Newton) would make them independent bit for bit but changes the
iteration path, and with it the KPIs, of every multi-island scenario; it is planned for v1.1.
The terminal energy closure of a run equals minus the integrated bus residual
(`verification/checks.py`; `templates/system`: -1.02e-9 relative, net of the residual 5e-17).

Canonical unit order (WP8). The network holds its units in name order, and the balance, the
commit and every sum over units run in that order; the KPI book forms its totals over units with
`math.fsum` (exactly rounded, independent of the order). Every tie between units is resolved by
priority and name or rejected (equal `balance_priority` in one balancing set), so the results do
not depend on the order of the units list in the scenario file: any permutation gives the same
KPIs and event log bit for bit (`tests/system/test_energy_closure.py`, all generic scenarios,
reversed and permuted). Outputs (time-series columns, `unit_info`, report tables, the book's
per-unit entries) keep the declared order. Until WP7 the network iterated in declared order and
a permutation changed results at round-off (largest physical KPI change 4.2e-9 relative; event
logs equal).

Droop sharing solves sum_u clip(p0_u + k_u delta, lo_u, hi_u) = x for the common per-unit
deviation delta (for gensets delta = (f_ref - f) / f_ref). Isochronous units
(`Unit.isochronous`, for example a genset with `governor: isochronous`, p0 = 0 and k = rating, so
equal per-unit sharing) hold the reference. In a set that mixes droop and isochronous units
(`share_mixed`), the droop units deliver clip(p0_u) (their power at delta = 0) and the
isochronous units share the residual; once the isochronous units are at their limits, the droop
units take the rest along their droop lines (delta leaves 0). The result is continuous and
non-decreasing in x.

`Network.check()` rejects: passive meshes (including a passive element parallel to a closed tie),
passive elements that are not two-ports, islands that join AC and DC buses, droop units mixed with
other balancing units, several balancing units without distinct priorities or droop laws,
several balancing units on one AC island that do not form a droop (or isochronous) set (two
voltage sources forming one AC bus need a sharing law; WP4, PowerSysSim Sec. 2.3.3), and
islands with running units but no balancing unit. Construction rejects unknown buses, port kinds
that differ from the bus kind, ties between buses of different kind and duplicate names. The
topology is rebuilt every step, so tie, mode, regulated-port and lifecycle changes take effect
immediately.

**Limitation (WP1 decision D8).** Passive elements of an island must form a tree. Purely passive
meshes, for example two transformers in parallel between the same AC buses, need an
impedance-based load flow and are outside L1.

## Bus voltage at L1

Every bus of an island with a balancing set is held at the setpoint of its first balancing unit:
`v_pu = v_ref_pu`, and on AC `f_pu = f_ref_pu` (ideal ratio across passive elements; tap in
WP2). Islands without a balancing set keep their last value. The bus voltage is applied before
capabilities are evaluated, so currents and current limits use it.

## Balance formulation

Unknowns: for each island I the net active power x_I that the balancing set must deliver, and for
AC islands the net reactive power y_I.

For given (x, y):

1. Followers: P_ref,u clipped to capability and scaled by s_u in [0, 1] (shedding or
   curtailment); `transfer` gives the other ports.
2. Balancing set: c_I = sum_u D_u, with D_u = share(x_I) inside [-p_max, -p_min] at the regulated
   port. Unit flow at that port: -D_u; `transfer` gives the other ports.
   Reactive power: Q_u = y_I |D_u| / sum |D| (equal shares if all D_u = 0). Q is not limited at
   L1; violations of q, apparent-power and current limits are reported.
3. Passive trees, leaf to root: the child-side port of each passive element takes minus the sum of
   all other ports of its child node; `transfer` gives its parent-side port.
4. Slack sigma_I = x_I - c_I is a virtual source at the root bus.

Residual (active power):

    r_I = sum of all port powers in island I - sigma_I = N_I(x) - x_I

N_I is the power of all ports in I except the regulated ports of the balancing set. The residual
is smooth in x also when a set saturates. The reactive residual is analogous, with
sigma_Q = y_I when the island has no balancing set.

Solution: Newton's method with a finite-difference Jacobian (step 1e-7 of max(|z|, S_base)),
warm-started from the previous step. The Jacobian is reused while the topology key is unchanged
and the step reduces the residual by at least one half; otherwise it is rebuilt. Convergence:
max_I |r_I| / S_base <= 1e-9 pu.

## Saturation: routing, shedding, curtailment, unserved power

D4.2 Sec. 2.2.1 requires a controlled shortfall variable and load shedding with explicit
priorities.

Routing comes first. If island I has a deficit and balancing units of other islands draw power
from I (their non-regulated port is on a bus of I, delivery D_u > 0), their delivery limits are
set to f * D_u with one factor f in [0, 1], found with the Illinois method on the excess of I.
The other balancing units of their islands take over in priority order. A surplus is treated in
the same way for units that feed power into I (D_u < 0, limit f * D_u from below). If f = 0
leaves an excess in I, the feeders deliver nothing and shedding follows.

Example (`tests/integration/test_engine.py`, generic `tests/fixtures/scenarios/subsystems/bess_split`): an LVDC bus with
the balancing set (DC link from MVDC, priority 1; BESS converter, priority 2) and a 200 kW load;
the MVDC source delivers at most 40 kW. Without routing, the DC link would take 50 kW (its own
limit) and MVDC a deficit of 50 / 0.98 - 40 = 11.0 kW. With routing, the DC link delivers
0.98 * 40 = 39.2 kW and the BESS converter 160.8 kW; no power is unserved. The reference-model dispatcher
left this deficit as an MVDC residual.

Transfer clip (WP4) follows routing. A follower (`P`, `I`) with ports on two or more islands is a
transfer follower. If island I still has a deficit, the transfer followers whose ports in I draw
power from I are reduced together by one factor f in [0, 1] (Illinois method on the excess of I).
A surplus is treated in the same way for transfer followers that feed power into I. The balancing
set of their other island takes over. The reduction is booked as clipped power
(`Solution.clipped_unit_w`, channel `unit.<u>.P_clipped_W`), not as shedding, curtailment or
unserved power. At L1 this is the quasi-static equivalent of a converter's DC-link voltage
limiter: a converter cannot draw from a bus that nobody supplies, or push power into a bus that
nobody absorbs. Single-port followers (loads, sources) keep the priority rules below, so their
curtailment and shedding remain KPIs.

Example (`tests/fixtures/scenarios/subsystems/circulation_loop.yaml`): a back-to-back loop LVDC,
inverter (`Vf`), transformer, AFE (`Vdc` on MVDC, at most 0.8 MW), DAB (`P`) back to LVDC. A DAB
reference of 1 MW into LVDC needs 1 / 0.98 MW at MVDC; the AFE delivers 0.8 MW, so the DAB is
clipped to 0.98 * 0.8 = 0.784 MW and 216 kW are booked as clipped. Without the clip, the deficit
was booked as unserved power at MVDC. In the reverse direction, a DAB that pushes power into an
MVDC bus whose AFE feeds a genset-formed AC bus that cannot absorb is clipped to what the AC
loads take (`tests/integration/test_solver_clip.py`).

Shedding and curtailment:

- Deficit of island I: x_I > X_max,I (sum of the set's delivery limits).
  Candidates: followers with `shed_priority` >= 1 that consume and are attached to I or to an
  island downstream of I.
- Surplus: x_I < X_min,I. Candidates: followers with `curtail_priority` >= 1 that supply.
- The group with the highest priority shares one factor f in [0, 1]. f is found with the Illinois
  method on the excess x_I(f) - X_max,I (or X_min,I - x_I(f)), which is smooth and monotone in f.
  If f = 0 is not enough, the whole group is shed and the next group follows.
- Remaining deficit is unserved power, remaining surplus is curtailed power, both booked at the
  root bus (`IslandResult.unserved_w`, `curtailed_w`).
- Stage order per island and direction: routing, transfer clip, priority groups, slack.
- An island without a balancing unit has the exact sum of its port powers as slack (zero for a
  dead island, for example a stack bus after an FC trip with the converter stopped), not the
  Newton variable, so it books no numerical residue. The run KPI `unserved_duration_s` counts a
  step only when an island's unserved power exceeds `slack_tol_pu` times its S_base.

Commanded limits of a supervisor (`Unit.set_limit`) enter through `Unit.limited_capability`
before the solution (`docs/modules/unit_contract.md`).

## Results (`Solution`)

Port flows of every unit; per island: demand, delivered power, unserved and curtailed power,
reactive demand and imbalance, saturation flag; tie flows (spanning tree of the closed ties of a
node, positive from `bus_a` to `bus_b`; ties outside the tree carry zero); per-bus residuals in W
and pu, computed independently from the flows, the tie flows and the slack; shed, curtailed and
clipped power per unit; LIMITING flags (follower clipped or reduced, balancing unit at a limit in the
direction of demand, any capability violation); capability violations; loss-closure problems
from `check_port_flows`; Newton iterations and convergence.

## Verification

`tests/integration/test_networks.py` (radial chain with converter and passive cable, AC island with
transformer and rectifier, ties open, closed, switched mid-run and in a ring, parallel converters,
circulation loop, reverse flow into storage, droop, reactive sharing, shedding including
downstream shedding through a converter, unserved power, curtailment, units outside RUN,
validation errors, multi-step warm start) and `tests/integration/test_engine.py` (routing of a
deficit and of a surplus), `tests/integration/test_solver_clip.py` (transfer clip in a deficit
circulation loop and in a surplus chain, single-port follower unchanged, dead island) and
`tests/system/test_wp4_scenarios.py` (circulation loop). Each case checks convergence, bus residual < 1e-6 pu,
loss closure per unit and a hand calculation. `tests/unit/test_sharing.py` covers the sharing
rules.

## References

- STEESMAT D4.2, Sec. 2.2.1 (controlled demand shortfall and load shedding) and Sec. 6.3
  (module I/O contracts, evaluate, aggregate, commit).
- `docs/modules/unit_contract.md`.

# mcsimpy offline bridge

Module: `mcpowersimpy.loads.mcsimpy_bridge`. Command:
`mcpowersimpy trace mcsimpy SPEC --out FILE`. D4.2 Sec. 4.7.2 and 6.5 (offline coupling to a
hydrodynamic model), App. A (module name). Online co-simulation is planned for a
future release (`d42_deviations.md`, No. 24).

## Installation

mcsimpy is optional and is not a dependency in `pyproject.toml` (it is not on PyPI, and PyPI
rejects direct URL dependencies). It is imported only when the bridge runs:

    pip install git+https://github.com/NTNU-MCS/mcsimpy.git@55af1b3

Without mcsimpy the committed trace is still imported and tested
(`tests/system/test_mcsimpy_trace.py`); only the regeneration test is skipped.

## Vessel model

`mcsimpy.simulator.gunnerus.GunnerusManeuvering3DoF(dt, method)`: 3-DOF maneuvering model of
R/V Gunnerus (zero frequency; parameters `vessel_data/gunnerus/parV_RVG3DOF.pkl`, reference
velocity 5.144 m/s = 10 kn). State eta = [N, E, psi] (NED), nu = [u, v, r] (body); input
tau = [X, Y, N]; `integrate(U_c, beta_c, tau)` advances one step, with a current of speed U_c
flowing toward the NED direction beta_c. The parameters refer to a reference velocity of 10 kn;
results far from it are less certain. The mcsimpy README states that the package is not
complete and gives no guarantee for the validity of the vessel models.

## Bridge

mcsimpy returns motion for given forces, not a demanded power (No. 24). Per integration step k
(t_k = k h; values at the step start; tau held over the step):

    speed PI on X:    e_u = u_ref(t_k) - u
                      X_raw = k_p e_u + k_i I,   X = sat(X_raw, X_min, X_max)
                      I <- I + e_u h, except when X_raw > X_max and e_u > 0,
                      or X_raw < X_min and e_u < 0 (conditional integration, anti-windup)
    heading PD on N:  N = k_p,psi wrap(psi_ref - psi) - k_d,psi r,   wrap to (-pi, pi]
    Y = 0
    relative surge:   u_r = u - U_c cos(beta_c - psi)
    shaft power:      P_k = X max(u_r, 0) / eta_D

u_r is the surge speed relative to the water, as in the model's damping. X u_r is the effective
(towing) power; eta_D, the propulsive efficiency, lumps the hull efficiency (thrust deduction,
wake), the open-water and the relative rotative efficiencies (Fossen 2021). P_k is split over
the propulsors by fixed shares. u_ref(t) follows the mission segment schema
(`mission_generator.md`: `speed` steps or `ramp_to` ramps, by duration or distance).

Output: samples at `output_dt_s` = m h are the means of m step values (zero-order hold,
`sample: zoh`), so the trace energy equals the bridge energy sum_k P_k h to rounding. A last row
at the end time T holds the power of the controller at the final state (the trace span is
[0, T]). Columns: `t_s`, `p_shaft_w`, `p_shaft_w_<propulsor>`, and the means of `u_m_s`,
`u_ref_m_s`, `u_r_m_s`, `psi_rad`, `x_n`, `n_nm`.

## Parameters

Defaults (the committed trace; `share/examples/gunnerus/gunnerus_transit.mission.yaml` states
them explicitly). The assumed values are bridge choices, not R/V Gunnerus data.

| Group | Key | Default |
|---|---|---|
| Model | `model`, `config_file`, `method` | `GunnerusManeuvering3DoF`, `parV_RVG3DOF.pkl`, `RK4` |
| Time | `dt_s` (integration), `output_dt_s` | 0.5 s, 1.0 s |
| Mission | `segments` (speed reference), `initial_speed`, `speed_unit` | 0 kn to 120 s, 6 kn to 900 s, 10 kn to 1500 s, 6 kn to 1800 s, 0 kn to 2100 s; 0; kn |
| Current | `current.speed_m_s`, `current.direction_rad` | 0.5 m/s, pi (toward south: head current at psi_ref = 0) (assumed) |
| Heading | `psi_ref_rad` | 0 |
| Speed PI | `speed_pi.kp`, `ki`, `x_min_n`, `x_max_n` | 6e4 N/(m/s), 2e3 N/m, 0 N, 8e4 N (assumed) |
| Heading PD | `heading_pd.kp`, `kd` | 4e6 N m/rad, 4e7 N m s/rad (assumed) |
| Power | `eta_d` | 0.6 (assumed) |
| Split | `propulsors` | `ps` 0.5, `sb` 0.5 (assumed equal split) |

X_min >= 0: the bridge does not brake with reverse thrust, so P_k >= 0.

## Provenance and regeneration

The sidecar `source` records the mcsimpy URL, version and commit (from the installed
distribution), the parameter file and its SHA-256, the full spec, the number of integration
steps, the bridge energy and the Python, numpy and platform versions. The committed trace
`share/data/generic/load_profiles/mcsimpy_gunnerus_transit.csv` (`share/data/generic/SOURCES.md`) is
regenerated from its sidecar alone by `tests/system/test_mcsimpy_regen.py`: every column to
1e-9 relative (absolute floor 1e-9 of the column's largest magnitude) and the energy to 1e-9;
a different installed mcsimpy commit gives a warning.

Committed trace: 139.005 kWh shaft energy (69.502 kWh per propulsor), peak 627 kW (acceleration
at X_max), about 152 kW at 6 kn and 560 kW at 10 kn with the head current. In
`share/examples/gunnerus/mcsimpy_gunnerus_transit.yaml` the trace drives two `TimeSeriesLoad`s
through the Ghimire et al. (2022) inverter and motor curves (78.156 kWh terminal energy per
propulsor).

## Observation on the mcsimpy kinematics (55af1b3)

`src/mcsimpy/simulator/gunnerus.py`, line 82, in `GunnerusManeuvering3DoF.x_dot`:

    eta_dot = Rz(eta[2]) @ self._nu

The kinematics use `self._nu`, the velocity stored at the start of the step, instead of the
stage velocity `nu = x[self._dof:]` passed to `x_dot`. `Vessel.RK4` (`simulator/vessel.py`)
evaluates `x_dot` at four stage states, so all four stages see the step-start velocity in the
kinematics (the rotation Rz uses the stage heading). Effect: the pose (position N, E and heading
psi) is integrated with the step-start velocity, first order in h for the pose. The kinetics
(nu_dot: surge, sway, yaw rate) use the stage states and are unaffected, so u and r, and with
them X and P_k, carry no error from it; the power depends on the pose only through psi in u_r.
In the committed trace |psi| stays below 4e-15 rad (no lateral loads), so the observation has no
effect on it. The bridge uses mcsimpy as published and does not patch it.

## Not modeled

Power of the yaw moment actuators, thrust allocation and thruster power in DP mode, wave added
resistance (zero-frequency model), propeller and shaft dynamics are not modeled.

## Tests

`tests/unit/test_mcsimpy_bridge.py` (stub vessel, no mcsimpy: anti-windup, heading wrap and PD,
power formula, relative surge for both current directions, output means and energy, spec
rejection, the install message when mcsimpy is missing), `tests/system/test_mcsimpy_trace.py`
(acceptance: shaft and terminal energies through the chain to 1e-12, loss closure, capped
supply with shedding and the D4.2 Sec. 4.7.1 relations), `tests/system/test_mcsimpy_regen.py`
(regeneration and the CLI, skipped without mcsimpy).

## References

- mcsimpy, NTNU Marine Cybernetics, <https://github.com/NTNU-MCS/mcsimpy>, commit 55af1b3,
  GPL-3.0-or-later; Gezer et al. 2025, doi:10.5281/zenodo.17274093.
- T. I. Fossen, Handbook of Marine Craft Hydrodynamics and Motion Control, 2nd ed., Wiley, 2021
  (relative velocity, current, propulsive efficiency).
- D4.2 Sec. 4.7.1, 4.7.2, 6.5, App. A.

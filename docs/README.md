# mcpowersimpy documentation

Start with the [user guide](user_guide.md); the module pages give the equations, parameters and
tests of each part, with references.

## Guides

- [User guide](user_guide.md): install, run the examples, write scenarios, verify and compare.
- [Case packs](case_packs.md): project data and scenarios in a separate package.
- [Deviations from D4.2](d42_deviations.md): where the implementation departs from the
  specification, and why.
- [Changelog](../CHANGELOG.md), [Contributing](../CONTRIBUTING.md), [Citation](../CITATION.cff).

## Framework

| Page | Content |
|---|---|
| [Unit contract](modules/unit_contract.md) | ports, sign convention, loss closure, modes, lifecycle |
| [Engine](modules/engine.md) | step order, time base, supervisor commands |
| [Network balance](modules/network_balance.md) | topology and the L1 balance solver |
| [Scenario schema](modules/scenario_schema.md) | schema v1, overlays, file references and data roots |
| [Logging](modules/logging.md) | output files and the run record |
| [Command line](modules/cli.md) | `run`, `verify`, `report`, `compare`, `sweep`, `trace`, `reports`, `snapshot`, `examples` |
| [KPI book](modules/kpi_book.md) | energy, fuel, emissions, storage and supply KPIs |
| [Verification](modules/verification.md) | the "verified" list of D4.2 Ch. 8 (`mcpowersimpy verify`) |
| [Loss models](modules/loss_models.md) | converter loss and efficiency models and fits |

## Power management and energy management

| Page | Content |
|---|---|
| [PMS state machine](modules/pms_fsm.md) | sequences, plant operations, guards and interlocks |
| [Genset PMS](modules/genset_pms.md) | load-dependent genset start and stop |
| [EEMS API](modules/eems_api.md) | EEMS strategy plugin API 1.0 |
| [Built-in strategies](modules/supervisors.md) | the command interface, `SocChargePlan` |
| [Genset peak shaving](modules/genset_peak_shaving.md) | A generic rule-based EEMS |
| [Convex fuel models](modules/sfoc_convex.md) | fuel models for optimizing strategies |

## Units

| Category | Pages |
|---|---|
| Producers | [AC generator set](modules/ac_generator_set.md), [fuel cell](modules/fuel_cell.md), [fuel-cell system](modules/fuel_cell_system.md), [power source](modules/power_source.md) |
| Converters | [AFE](modules/afe_mvac_mvdc_converter.md), [DAB](modules/dab_mvdc_lvdc_converter.md), [DC/DC and DC hub](modules/dcdc_converter.md), [fuel-cell converter](modules/fc_lvdc_conv.md), [LV inverter](modules/lvdc_lvac_inverter.md), [transformer](modules/ac_transformer.md) |
| Consumers | [constant power load](modules/constant_power_load.md), [time-series load](modules/time_series_load.md), [stochastic hotel load](modules/stochastic_hotel_load.md) |
| Storage | [battery pack](modules/battery_pack.md) |

## Loads from outside the simulator

[Load traces and the drive chain](modules/load_traces.md),
[segmented mission generator](modules/mission_generator.md),
[mcsimpy offline bridge](modules/mcsimpy_bridge.md).

## Verification records

| Page | Content |
|---|---|
| [Examples and templates](verification/examples.md) | D4.2 Ch. 8 verdicts of every example and template |
| [Time-step study](verification/dt_study.md) | sensitivity of the examples to the time step |
| [Fit report](verification/fit_report.md) | loss fits of the generic efficiency data (+-0.3 %) |
| [Calibration notebook](../notebooks/calibration.ipynb) | the fits step by step: error at every point, fit evidence, DAB table, generator loss, battery ECM scaling, SFOC convex hull |
| [Generic EEMS](verification/generic_eems.md) | paired runs of the rule-based EEMS |

## Acknowledgement

mcpowersimpy is developed at the Norwegian University of Science and Technology (NTNU),
Department of Marine Technology, within the Horizon Europe project STEESMAT, grant agreement
No. 101192740.

Co-funded by the European Union. Views and opinions expressed are however those of the author(s)
only and do not necessarily reflect those of the European Union or CINEA. Neither the European
Union nor the granting authority can be held responsible for them.

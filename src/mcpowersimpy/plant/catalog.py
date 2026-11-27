"""Imports every v1 plant unit module so that the default registry holds all unit types."""

from mcpowersimpy.plant.consumers import (
    constant_power_load,
    stochastic_hotel_load,
    time_series_load,
)
from mcpowersimpy.plant.converters import (
    ac_transformer,
    afe_mvac_mvdc_converter,
    dab_mvdc_lvdc_converter,
    dcdc_converter,
    fc_lvdc_conv,
    lvdc_lvac_inverter,
)
from mcpowersimpy.plant.producers import (
    ac_generator_set,
    fuel_cell,
    fuel_cell_system,
    power_source,
)
from mcpowersimpy.plant.storage import battery_pack

UNIT_MODULES = (
    constant_power_load,
    stochastic_hotel_load,
    time_series_load,
    ac_transformer,
    afe_mvac_mvdc_converter,
    dab_mvdc_lvdc_converter,
    dcdc_converter,
    fc_lvdc_conv,
    lvdc_lvac_inverter,
    ac_generator_set,
    fuel_cell,
    fuel_cell_system,
    power_source,
    battery_pack,
)

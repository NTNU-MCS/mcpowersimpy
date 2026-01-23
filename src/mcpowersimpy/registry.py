from mcpowersimpy.plant_modules.power_consumers.constant_power_load import ConstantPowerLoad
from mcpowersimpy.plant_modules.power_generators.dispatchable_power_source import DispatchablePowerSource
from mcpowersimpy.plant_modules.power_converters.dc_link_converter import DCLinkConverter

UNIT_REGISTRY = {
    "ConstantPowerLoad": ConstantPowerLoad,
    "DispatchablePowerSource": DispatchablePowerSource,
    "DCLinkConverter": DCLinkConverter,
}

from mcpowersimpy.plant_modules.power_consumers.constant_power_load import ConstantPowerLoad
from mcpowersimpy.plant_modules.power_producers.dispatchable_power_source import DispatchablePowerSource
from mcpowersimpy.plant_modules.power_converters.dc_link_converter import DCLinkConverter
from mcpowersimpy.plant_modules.power_producers.battery_pack import BatteryPack
from mcpowersimpy.plant_modules.power_converters.bidir_dc_link_converter import BidirDCLinkConverter
from mcpowersimpy.plant_modules.power_converters.afe_mvac_mvdc_converter import AFEMvacMvdcConverter
from mcpowersimpy.plant_modules.power_converters.dab_mvdc_lvdc_converter import DABMvdcLvdcConverter
from mcpowersimpy.plant_modules.power_converters.lvdc_lvac_inverter import LvdcLvacInverter
from mcpowersimpy.plant_modules.power_converters.ac_transformer import AcTransformer


UNIT_REGISTRY = {
    "ConstantPowerLoad": ConstantPowerLoad,
    "DispatchablePowerSource": DispatchablePowerSource,
    "DCLinkConverter": DCLinkConverter,
    "BatteryPack": BatteryPack,
    "BidirDCLinkConverter": BidirDCLinkConverter,
    "AFEMvacMvdcConverter": AFEMvacMvdcConverter,
    "DABMvdcLvdcConverter": DABMvdcLvdcConverter,
    "LvdcLvacInverter": LvdcLvacInverter,
    "AcTransformer": AcTransformer,
}

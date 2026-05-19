from mcpowersimpy.plant_modules.power_consumers.constant_power_load import ConstantPowerLoad
from mcpowersimpy.plant_modules.power_producers.dispatchable_power_source import DispatchablePowerSource
from mcpowersimpy.plant_modules.power_converters.dc_link_converter import DCLinkConverter
from mcpowersimpy.plant_modules.power_producers.battery_pack import BatteryPack
from mcpowersimpy.plant_modules.power_producers.fuel_cell import FuelCell
from mcpowersimpy.plant_modules.power_converters.bidir_dc_link_converter import BidirDCLinkConverter
from mcpowersimpy.plant_modules.power_converters.afe_mvac_mvdc_converter import AFEMvacMvdcConverter
from mcpowersimpy.plant_modules.power_converters.dab_mvdc_lvdc_converter import DABMvdcLvdcConverter
from mcpowersimpy.plant_modules.power_converters.lvdc_lvac_inverter import LvdcLvacInverter
from mcpowersimpy.plant_modules.power_converters.ac_transformer import AcTransformer
from mcpowersimpy.plant_modules.power_converters.fc_lvdc_conv import FcLvdcConv
from mcpowersimpy.plant_modules.power_producers.ac_generator_set import ACGeneratorSet
from mcpowersimpy.plant_modules.power_consumers.time_series_load import TimeSeriesLoad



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
    "FuelCell": FuelCell,
    "FcLvdcConv": FcLvdcConv,
    "ACGeneratorSet": ACGeneratorSet,
    "TimeSeriesLoad": TimeSeriesLoad,
}

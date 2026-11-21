from mcpowersimpy.legacy.plant.consumers.constant_power_load import ConstantPowerLoad
from mcpowersimpy.legacy.plant.consumers.time_series_load import TimeSeriesLoad
from mcpowersimpy.legacy.plant.converters.ac_transformer import AcTransformer
from mcpowersimpy.legacy.plant.converters.afe_mvac_mvdc_converter import AFEMvacMvdcConverter
from mcpowersimpy.legacy.plant.converters.bidir_dc_link_converter import BidirDCLinkConverter
from mcpowersimpy.legacy.plant.converters.dab_mvdc_lvdc_converter import DABMvdcLvdcConverter
from mcpowersimpy.legacy.plant.converters.dc_link_converter import DCLinkConverter
from mcpowersimpy.legacy.plant.converters.fc_lvdc_conv import FcLvdcConv
from mcpowersimpy.legacy.plant.converters.lvdc_lvac_inverter import LvdcLvacInverter
from mcpowersimpy.legacy.plant.producers.ac_generator_set import ACGeneratorSet
from mcpowersimpy.legacy.plant.producers.dispatchable_power_source import DispatchablePowerSource
from mcpowersimpy.legacy.plant.producers.fuel_cell import FuelCell
from mcpowersimpy.legacy.plant.storage.battery_pack import BatteryPack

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

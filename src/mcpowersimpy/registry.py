from mcpowersimpy.plant.consumers.constant_power_load import ConstantPowerLoad
from mcpowersimpy.plant.producers.dispatchable_power_source import DispatchablePowerSource
from mcpowersimpy.plant.converters.dc_link_converter import DCLinkConverter
from mcpowersimpy.plant.storage.battery_pack import BatteryPack
from mcpowersimpy.plant.producers.fuel_cell import FuelCell
from mcpowersimpy.plant.converters.bidir_dc_link_converter import BidirDCLinkConverter
from mcpowersimpy.plant.converters.afe_mvac_mvdc_converter import AFEMvacMvdcConverter
from mcpowersimpy.plant.converters.dab_mvdc_lvdc_converter import DABMvdcLvdcConverter
from mcpowersimpy.plant.converters.lvdc_lvac_inverter import LvdcLvacInverter
from mcpowersimpy.plant.converters.ac_transformer import AcTransformer
from mcpowersimpy.plant.converters.fc_lvdc_conv import FcLvdcConv
from mcpowersimpy.plant.producers.ac_generator_set import ACGeneratorSet
from mcpowersimpy.plant.consumers.time_series_load import TimeSeriesLoad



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

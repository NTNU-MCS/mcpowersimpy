"""The default unit registry: every plant type, its category and its package."""

from __future__ import annotations

import importlib

import pytest

from mcpowersimpy.core.contract import Category
from mcpowersimpy.core.registry import default_registry

EXPECTED = {
    "ACGeneratorSet": ("producers", Category.PRODUCER),
    "FuelCell": ("producers", Category.PRODUCER),
    "FuelCellSystem": ("producers", Category.PRODUCER),
    "PowerSource": ("producers", Category.PRODUCER),
    "AcTransformer": ("converters", Category.CONVERTER),
    "AFEMvacMvdcConverter": ("converters", Category.CONVERTER),
    "DABMvdcLvdcConverter": ("converters", Category.CONVERTER),
    "DcDcConverter": ("converters", Category.CONVERTER),
    "FcLvdcConv": ("converters", Category.CONVERTER),
    "LvdcLvacInverter": ("converters", Category.CONVERTER),
    "ConstantPowerLoad": ("consumers", Category.CONSUMER),
    "TimeSeriesLoad": ("consumers", Category.CONSUMER),
    "StochasticHotelLoad": ("consumers", Category.CONSUMER),
    "BatteryPack": ("storage", Category.STORAGE),
}


def test_registry_covers_expected_types() -> None:
    assert set(default_registry().names()) == set(EXPECTED)


@pytest.mark.parametrize("type_name", sorted(EXPECTED))
def test_type_category_and_package(type_name: str) -> None:
    package, category = EXPECTED[type_name]
    cls = default_registry().get(type_name).cls
    assert cls.category is category
    assert cls.__module__.startswith(f"mcpowersimpy.plant.{package}.")


@pytest.mark.parametrize(
    "module",
    [
        "mcpowersimpy.plant_modules",
        "mcpowersimpy.legacy",
        "mcpowersimpy.registry",
        "mcpowersimpy.core.runtime",
        "mcpowersimpy.core.dispatch",
        "mcpowersimpy.core.voltage_ownership",
        "mcpowersimpy.config.loader",
    ],
)
def test_removed_modules_are_gone(module: str) -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module(module)

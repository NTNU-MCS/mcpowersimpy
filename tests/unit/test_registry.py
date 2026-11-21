"""The v0.1 unit registry resolves every type to the legacy plant package of its category."""

from __future__ import annotations

import importlib

import pytest

from mcpowersimpy.registry import UNIT_REGISTRY

EXPECTED_SUBPACKAGE = {
    "ACGeneratorSet": "producers",
    "DispatchablePowerSource": "producers",
    "FuelCell": "producers",
    "AcTransformer": "converters",
    "AFEMvacMvdcConverter": "converters",
    "BidirDCLinkConverter": "converters",
    "DABMvdcLvdcConverter": "converters",
    "DCLinkConverter": "converters",
    "FcLvdcConv": "converters",
    "LvdcLvacInverter": "converters",
    "ConstantPowerLoad": "consumers",
    "TimeSeriesLoad": "consumers",
    "BatteryPack": "storage",
}


def test_registry_covers_expected_types() -> None:
    assert set(UNIT_REGISTRY) == set(EXPECTED_SUBPACKAGE)


@pytest.mark.parametrize("type_name", sorted(EXPECTED_SUBPACKAGE))
def test_type_lives_in_category_subpackage(type_name: str) -> None:
    cls = UNIT_REGISTRY[type_name]
    assert cls.__module__.startswith(f"mcpowersimpy.legacy.plant.{EXPECTED_SUBPACKAGE[type_name]}.")


def test_old_plant_package_is_gone() -> None:
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("mcpowersimpy.plant_modules")

"""Registry of unit types for the v1 engine and schema.

Every unit type registers its class (category, ports, modes from the class) and a pydantic
``Params`` model with ``extra="forbid"``, so the scenario schema rejects unknown or mistyped
parameters. The category is derived from the class (taxonomy only).
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from mcpowersimpy.core.contract import Category, Mode, PortKind, PortSpec, Unit


class NoParams(BaseModel):
    """Params model of unit types without parameters."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class UnitType:
    name: str
    cls: type[Unit]
    params_model: type[BaseModel]

    @property
    def category(self) -> Category:
        return self.cls.category

    @property
    def ports(self) -> tuple[PortSpec, ...]:
        return self.cls.ports

    @property
    def modes(self) -> frozenset[Mode]:
        return self.cls.modes

    @property
    def default_mode(self) -> Mode:
        return self.cls.default_mode

    def port_kind(self, port: str) -> PortKind | None:
        """Declared kind of a port (None: follows the bus kind)."""
        for spec in self.cls.ports:
            if spec.name == port:
                return spec.kind
        raise KeyError(port)

    def reference_port(self) -> str | None:
        """Port of the follower reference, as ``Unit.ref_port`` resolves it (None: ambiguous)."""
        cls = self.cls
        if cls.reference_port is not None:
            return cls.reference_port
        if cls.balancing_port is not None:
            return cls.balancing_port
        return cls.ports[0].name if len(cls.ports) == 1 else None


class UnitRegistry:
    """Mapping from type name to ``UnitType``."""

    def __init__(self) -> None:
        self._types: dict[str, UnitType] = {}

    def register(
        self,
        cls: type[Unit],
        params_model: type[BaseModel] = NoParams,
        name: str | None = None,
    ) -> UnitType:
        type_name = name or cls.__name__
        if type_name in self._types:
            raise ValueError(f"unit type '{type_name}' is already registered")
        if params_model.model_config.get("extra") != "forbid":
            raise ValueError(f"params model of '{type_name}' must set extra='forbid'")
        for attr in ("category", "ports", "modes", "default_mode"):
            if not hasattr(cls, attr):
                raise ValueError(f"unit type '{type_name}' does not declare '{attr}'")
        entry = UnitType(type_name, cls, params_model)
        self._types[type_name] = entry
        return entry

    def get(self, name: str) -> UnitType:
        try:
            return self._types[name]
        except KeyError:
            known = ", ".join(sorted(self._types)) or "none"
            raise KeyError(f"unknown unit type '{name}' (registered: {known})") from None

    def __contains__(self, name: object) -> bool:
        return name in self._types

    def __iter__(self) -> Iterator[UnitType]:
        return iter(self._types.values())

    def names(self) -> list[str]:
        return sorted(self._types)


# Default registry; plant modules register their types here with ``register_unit``.
REGISTRY = UnitRegistry()


_PLUGINS_LOADED = False


def default_registry() -> UnitRegistry:
    """The default registry with all plant unit types loaded, then the unit-type plugins
    (entry-point group ``mcpowersimpy.units``: callables ``register(registry)``)."""
    global _PLUGINS_LOADED
    import mcpowersimpy.plant.catalog  # noqa: F401  (registers the unit types)

    if not _PLUGINS_LOADED:
        from mcpowersimpy.core.plugins import GROUP_UNITS, PluginError, load_group

        for plugin in load_group(GROUP_UNITS).values():
            try:
                plugin.obj(REGISTRY)
            except Exception as exc:  # noqa: BLE001 - reported with the plugin
                raise PluginError(
                    f"unit plugin '{plugin.name}' from '{plugin.dist}' failed: "
                    f"{type(exc).__name__}: {exc}"
                ) from exc
        _PLUGINS_LOADED = True
    return REGISTRY


def register_unit(params_model: type[BaseModel] = NoParams, name: str | None = None):
    """Class decorator registering a unit type in the default registry."""

    def deco(cls: type[Unit]) -> type[Unit]:
        REGISTRY.register(cls, params_model, name)
        return cls

    return deco

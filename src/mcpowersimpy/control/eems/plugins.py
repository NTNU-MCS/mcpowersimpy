"""Strategy lookup: built-ins (``supervisor_factory.SUPERVISORS``), then plugins of the
entry-point group ``mcpowersimpy.strategies`` (``core.plugins``; package review S2).

A plugin entry is an ``EemsStrategy`` subclass (its ``api_version`` major must equal the core's,
D4.2 Sec. 6.4 typed and versioned hooks) or a supervisor function (wrapped by
``FunctionStrategy``). ``supervisor.config`` is validated by the strategy's ``config_model`` at
load.
"""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from mcpowersimpy.control.eems.api import API_VERSION, EemsStrategy, api_major
from mcpowersimpy.core.plugins import GROUP_STRATEGIES, PluginError, load_group


def _builtins() -> dict[str, Any]:
    from mcpowersimpy.control import supervisor_factory

    return supervisor_factory.SUPERVISORS


def available_strategies() -> list[str]:
    builtins = _builtins()
    return sorted([*builtins, *load_group(GROUP_STRATEGIES, builtins)])


def as_strategy_class(obj: Any, name: str) -> type[EemsStrategy]:
    from mcpowersimpy.control.eems.strategies.baselines import FunctionStrategy

    if isinstance(obj, type) and issubclass(obj, EemsStrategy):
        if api_major(obj.api_version) != api_major(API_VERSION):
            raise PluginError(
                f"strategy '{name}' targets EEMS API {obj.api_version}; the core provides "
                f"{API_VERSION}"
            )
        return obj
    if callable(obj):
        return FunctionStrategy.wrap(obj, name)
    raise PluginError(f"strategy '{name}' is neither an EemsStrategy subclass nor a function")


def resolve_strategy(name: str) -> type[EemsStrategy]:
    """Strategy class of ``supervisor.type`` (ValueError if unknown, PluginError if unusable)."""
    builtins = _builtins()
    obj = builtins.get(name)
    if obj is None:
        plugins = load_group(GROUP_STRATEGIES, builtins)
        if name in plugins:
            obj = plugins[name].obj
    if obj is None:
        raise ValueError(f"unknown supervisor type '{name}' (known: {available_strategies()})")
    return as_strategy_class(obj, name)


def validate_config(cls: type[EemsStrategy], config: dict[str, Any]) -> Any:
    """``supervisor.config`` as the strategy's config model (the raw dict when it has none)."""
    if cls.config_model is None:
        return config
    return cls.config_model.model_validate(config)


def check_strategy_config(name: str, config: dict[str, Any]) -> list[str]:
    """Load-time check of ``supervisor.type`` and ``supervisor.config`` (error messages)."""
    try:
        cls = resolve_strategy(name)
        validate_config(cls, config)
    except ValidationError as exc:
        return [f"supervisor.config of '{name}': {exc}"]
    except (ValueError, PluginError) as exc:
        return [str(exc)]
    return []

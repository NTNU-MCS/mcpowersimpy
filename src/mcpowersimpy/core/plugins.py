"""Plugin discovery through package entry points (D4.2 Sec. 6.4 extensibility hooks; WP5, package
review S2).

An external package registers extensions in its ``pyproject.toml``::

    [project.entry-points."mcpowersimpy.strategies"]
    MyStrategy = "my_pkg.eems:MyStrategy"          # EemsStrategy subclass or supervisor function

    [project.entry-points."mcpowersimpy.units"]
    my_units = "my_pkg.units:register"              # callable register(registry)

    [project.entry-points."mcpowersimpy.data_roots"]
    my_data = "my_pkg.data:root"                    # callable returning a Path; '@my_data/...'

Rules: an entry-point name equal to a built-in name, or the same name from two distributions, is
an error that names both; a load error names the entry point and its distribution. Groups are
read once and cached (``clear_cache`` resets them, for tests).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from importlib import metadata
from typing import Any

GROUP_STRATEGIES = "mcpowersimpy.strategies"
GROUP_UNITS = "mcpowersimpy.units"
GROUP_DATA_ROOTS = "mcpowersimpy.data_roots"


class PluginError(RuntimeError):
    """A plugin entry point that cannot be used (load error or name clash)."""


@dataclass(frozen=True)
class Plugin:
    name: str
    obj: Any
    dist: str
    value: str


_CACHE: dict[str, dict[str, Plugin]] = {}


def entry_points(group: str) -> list[Any]:
    """Entry points of ``group`` (indirection so tests can supply fake entry points)."""
    return list(metadata.entry_points(group=group))


def _dist_name(ep: Any) -> str:
    dist = getattr(ep, "dist", None)
    return getattr(dist, "name", None) or "unknown distribution"


def load_group(group: str, reserved: Iterable[str] = ()) -> dict[str, Plugin]:
    """Load every entry point of ``group``; ``reserved`` names (built-ins) may not be reused."""
    reserved = set(reserved)
    key = group + "\0" + "\0".join(sorted(reserved))
    if key in _CACHE:
        return _CACHE[key]
    found: dict[str, Plugin] = {}
    for ep in entry_points(group):
        dist = _dist_name(ep)
        if ep.name in reserved:
            raise PluginError(
                f"plugin '{ep.name}' ({group}) from '{dist}' clashes with a built-in name"
            )
        if ep.name in found:
            raise PluginError(
                f"plugin '{ep.name}' ({group}) is defined by '{found[ep.name].dist}' and '{dist}'"
            )
        try:
            obj = ep.load()
        except Exception as exc:  # noqa: BLE001 - reported with the entry point
            raise PluginError(
                f"cannot load plugin '{ep.name}' = '{ep.value}' ({group}, '{dist}'): "
                f"{type(exc).__name__}: {exc}"
            ) from exc
        found[ep.name] = Plugin(ep.name, obj, dist, ep.value)
    _CACHE[key] = found
    return found


def clear_cache() -> None:
    _CACHE.clear()

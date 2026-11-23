"""mcpowersimpy: generic system-level simulator of hybrid ship power systems."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mcpowersimpy")
except PackageNotFoundError:  # source tree without installation
    __version__ = "0.9.0.dev0"

__all__ = ["__version__"]

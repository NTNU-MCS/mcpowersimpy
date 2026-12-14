"""mcpowersimpy: generic system-level simulator of hybrid ship power systems."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("mcpowersimpy")
except PackageNotFoundError:  # source tree without installation
    __version__ = "1.0"

__all__ = ["__version__"]

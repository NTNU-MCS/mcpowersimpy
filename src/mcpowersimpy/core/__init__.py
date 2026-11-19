"""Core runtime package.

Import submodules explicitly (for example ``mcpowersimpy.core.runtime``). The package
does not re-export ``run_scenario``: doing so imported the unit registry while plant
modules were importing ``mcpowersimpy.core.units``, which caused a circular import.
"""

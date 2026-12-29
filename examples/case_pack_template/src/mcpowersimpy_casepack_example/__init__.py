"""Case-pack template for mcpowersimpy (``docs/case_packs.md``).

The package registers one data root, ``casepack_example`` (entry-point group
``mcpowersimpy.data_roots``): its folder holds ``data/`` (component data of the case) and
``scenarios/`` (scenarios of the case, which extend the public examples through
``@mcpowersimpy/...``). Scenario files address the pack's files as
``@casepack_example/data/<file>``, so they resolve wherever the pack is installed.

``HoldSoc`` is an optional example of an EEMS strategy plugin (entry-point group
``mcpowersimpy.strategies``): a proportional SoC controller written against the EEMS API. It reads
the battery SoC from ``io.observe()``, commands the BESS converter output with ``io.refs.p_out``
and reports rejected commands back as a metric. It illustrates the API; it is not a tuned
strategy. Code in a case pack links against mcpowersimpy (GPL-3.0-or-later); see the license note
in ``README.md``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.control.eems import EemsStrategy

ROOT = Path(__file__).resolve().parent


def data_root() -> Path:
    """Folder of the data root ``@casepack_example/`` (holds ``data/`` and ``scenarios/``)."""
    return ROOT


def scenarios_root() -> Path:
    """Folder of the pack's scenarios (``@casepack_example/scenarios``)."""
    return ROOT / "scenarios"


class HoldSocConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    gain_pu: float = Field(2.0, ge=0.0)  # output pu per unit SoC error
    p_max_pu: float = Field(0.3, ge=0.0)


class HoldSoc(EemsStrategy):
    """BESS converter output p_out = clip(gain (SoC - soc_ref), -p_max, p_max).

    Roles: ``battery`` (``BatteryPack``) and ``bess_converter`` (its converter, output on the
    load bus). ``objectives.soc_ref`` sets the target (default 0.5).
    """

    config_model = HoldSocConfig

    def step(self, t_s: float) -> Mapping[str, float]:
        obs = self.io.observe()
        battery = self.io.roles.unit("battery")
        soc = obs.units[battery].soc if battery is not None else None
        rejected = sum(1 for r in obs.results if r.accepted is False)
        if soc is None:
            return {"rejected": float(rejected)}
        ref = self.objectives.soc_ref if self.objectives.soc_ref is not None else 0.5
        c = self.config
        p = max(-c.p_max_pu, min(c.p_max_pu, c.gain_pu * (soc - ref)))
        self.io.refs.p_out("bess_converter", p)
        return {"p_out_pu": p, "rejected": float(rejected)}

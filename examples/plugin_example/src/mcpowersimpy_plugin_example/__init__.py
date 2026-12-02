"""Example plugin for mcpowersimpy (WP5): one EEMS strategy and one data root.

Install next to mcpowersimpy (``pip install -e examples/plugin_example``); then a scenario can
use ``supervisor: {type: HoldSoc, ...}`` and data paths ``@example/<file>``.

``HoldSoc`` is a proportional SoC controller written against the EEMS API: it reads the battery
SoC from ``io.observe()``, commands the BESS converter output with ``io.refs.p_out`` and reports
rejected commands back as a metric. It is an illustration of the API, not a tuned strategy.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from mcpowersimpy.control.eems import EemsStrategy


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


def data_root() -> Path:
    return Path(__file__).resolve().parent / "data"

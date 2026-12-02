"""Targets of fake entry points in the plugin tests (imported as ``plugin_fixtures``)."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mcpowersimpy.control.eems.api import EemsStrategy

DATA_DIR: list[Path] = []  # set by the test before the root is resolved


class GainConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    p_out_pu: float


class FixedOutput(EemsStrategy):
    """Plugin strategy: the ``dc_link`` role delivers ``p_out_pu`` at its output."""

    config_model = GainConfig

    def step(self, t_s: float) -> Mapping[str, float]:
        self.io.refs.p_out("dc_link", self.config.p_out_pu)
        return {"plugin_ran": 1.0}


class FutureApi(EemsStrategy):
    api_version = "2.0"

    def step(self, t_s: float) -> Mapping[str, float]:
        return {}


def function_supervisor(view, cfg):  # noqa: ANN001 - legacy supervisor signature
    view.limit_output(view.unit("dc_link"), 0.01)
    return {"fn_ran": 1.0}


def data_root() -> Path:
    return DATA_DIR[0]


def register_units(registry) -> None:  # noqa: ANN001
    from ideal_units import LoadParams, _IdealConsumer

    from mcpowersimpy.core.contract import (
        Category,
        Mode,
        PortCapability,
        PortFlow,
        PortKind,
        PortSpec,
    )

    class PluginLoad(_IdealConsumer):
        category = Category.CONSUMER
        ports = (PortSpec("dc", PortKind.DC),)
        modes = frozenset({Mode.P})
        default_mode = Mode.P

        def capability(self, ctx):  # noqa: ANN001
            p = float(self.params.get("p_w", 0.0))
            return {"dc": PortCapability(0.0, p, -1e30, 1e30)}

        def reference(self, ctx):  # noqa: ANN001
            return PortFlow(float(self.params.get("p_w", 0.0)))

    registry.register(PluginLoad, LoadParams)

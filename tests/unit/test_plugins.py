"""Plugin discovery through entry points (WP5; package review S2): strategies, unit types and
data roots, with fake entry points (no package is installed)."""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import plugin_fixtures
import pytest
from helpers import REPO_ROOT

from mcpowersimpy.config.schema import validate_scenario
from mcpowersimpy.control.eems.plugins import available_strategies, resolve_strategy
from mcpowersimpy.core import plugins, registry
from mcpowersimpy.core.engine import Engine
from mcpowersimpy.core.plugins import (
    GROUP_DATA_ROOTS,
    GROUP_STRATEGIES,
    GROUP_UNITS,
    PluginError,
)
from mcpowersimpy.core.resources import resolve_data_path


@dataclass
class FakeEntryPoint:
    name: str
    value: str
    group: str
    dist_name: str = "fake-dist"

    @property
    def dist(self) -> Any:
        return SimpleNamespace(name=self.dist_name)

    def load(self) -> Any:
        module, _, attr = self.value.partition(":")
        return getattr(import_module(module), attr)


@pytest.fixture
def fake_eps(monkeypatch: pytest.MonkeyPatch):
    eps: list[FakeEntryPoint] = []
    plugins.clear_cache()
    monkeypatch.setattr(plugins, "entry_points", lambda group: [e for e in eps if e.group == group])
    yield eps
    plugins.clear_cache()


def _doc(sup: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "runtime": {"dt_s": 1.0, "steps": 2},
        "buses": [
            {"name": n, "kind": "DC", "v_base_v": 800.0, "s_base_va": 1.0e6} for n in ("MV", "LV")
        ],
        "units": [
            {"name": "src", "type": "IdealSource", "bus": "MV", "mode": "Vdc"},
            {
                "name": "link",
                "type": "EtaTwoPort",
                "ports": {"a": "MV", "b": "LV"},
                "mode": "Vdc",
                "balance_priority": 1,
                "params": {"eta": 0.98},
            },
            {"name": "load", "type": "IdealLoad", "bus": "LV", "params": {"p_w": 100.0e3}},
            {
                "name": "extra",
                "type": "IdealSource",
                "bus": "LV",
                "mode": "Vdc",
                "balance_priority": 2,
            },
        ],
        "supervisor": {"units": {"dc_link": "link"}, **sup},
    }


def test_strategy_plugin_runs_with_validated_config(fake_eps) -> None:
    from ideal_units import ideal_registry

    fake_eps.append(FakeEntryPoint("FixedOutput", "plugin_fixtures:FixedOutput", GROUP_STRATEGIES))
    fake_eps.append(
        FakeEntryPoint("PlainFn", "plugin_fixtures:function_supervisor", GROUP_STRATEGIES)
    )
    assert {"FixedOutput", "PlainFn", "GensetPeakShaving"} <= set(available_strategies())
    reg = ideal_registry()
    sc = validate_scenario(
        _doc({"type": "FixedOutput", "config": {"p_out_pu": 0.03}}), registry=reg
    )
    out = Engine(sc, reg).run()
    for r in out.timeseries:
        assert r["supervisor.plugin_ran"] == 1.0
        assert r["unit.link.b.P_W"] == pytest.approx(-30.0e3, abs=1e-6)
        assert r["unit.extra.dc.P_W"] == pytest.approx(-70.0e3, abs=1e-2)  # solver tol
    with pytest.raises(ValueError, match="supervisor.config of 'FixedOutput'"):
        validate_scenario(_doc({"type": "FixedOutput", "config": {}}), registry=reg)
    # A plain function is not a strategy (only EemsStrategy subclasses are accepted).
    with pytest.raises(PluginError, match="'PlainFn' is not an EemsStrategy subclass"):
        resolve_strategy("PlainFn")


def test_plugin_errors_name_the_entry_point_and_distribution(fake_eps) -> None:
    fake_eps.append(
        FakeEntryPoint("GensetPeakShaving", "plugin_fixtures:FixedOutput", GROUP_STRATEGIES, "a")
    )
    with pytest.raises(PluginError, match="'GensetPeakShaving'.*from 'a' clashes with a built-in"):
        available_strategies()
    fake_eps.clear()
    plugins.clear_cache()
    fake_eps += [
        FakeEntryPoint("Twice", "plugin_fixtures:FixedOutput", GROUP_STRATEGIES, "a"),
        FakeEntryPoint("Twice", "plugin_fixtures:FixedOutput", GROUP_STRATEGIES, "b"),
    ]
    with pytest.raises(PluginError, match="'Twice'.*defined by 'a' and 'b'"):
        resolve_strategy("Twice")
    fake_eps.clear()
    plugins.clear_cache()
    fake_eps.append(FakeEntryPoint("Broken", "plugin_fixtures:Missing", GROUP_STRATEGIES, "c"))
    with pytest.raises(PluginError, match="cannot load plugin 'Broken'.*'c'"):
        resolve_strategy("Broken")
    fake_eps.clear()
    plugins.clear_cache()
    fake_eps.append(FakeEntryPoint("Future", "plugin_fixtures:FutureApi", GROUP_STRATEGIES))
    with pytest.raises(PluginError, match="EEMS API 2.0; the core provides 1.0"):
        resolve_strategy("Future")
    errors = validate_errors(_doc({"type": "Future"}))
    assert "EEMS API 2.0" in errors


def validate_errors(doc: dict[str, Any]) -> str:
    from ideal_units import ideal_registry

    try:
        validate_scenario(doc, registry=ideal_registry())
    except ValueError as exc:
        return str(exc)
    return ""


def test_unit_type_plugin(fake_eps, monkeypatch) -> None:
    fake_eps.append(FakeEntryPoint("units", "plugin_fixtures:register_units", GROUP_UNITS))
    monkeypatch.setattr(registry, "REGISTRY", registry.UnitRegistry())
    monkeypatch.setattr(registry, "_PLUGINS_LOADED", False)
    reg = registry.default_registry()
    assert "PluginLoad" in reg
    assert registry._PLUGINS_LOADED


def test_data_roots(fake_eps, tmp_path: Path) -> None:
    (tmp_path / "curves").mkdir()
    (tmp_path / "curves" / "x.csv").write_text("a,b\n", encoding="utf-8")
    plugin_fixtures.DATA_DIR[:] = [tmp_path]
    fake_eps.append(FakeEntryPoint("mydata", "plugin_fixtures:data_root", GROUP_DATA_ROOTS))
    assert resolve_data_path("@mydata/curves/x.csv", Path(".")) == (tmp_path / "curves/x.csv")
    generic = resolve_data_path("@generic/genset/sfoc_perkins_4008tag1a.csv", Path("."))
    assert (
        generic
        == (
            REPO_ROOT / "src/mcpowersimpy/share/data/generic/genset/sfoc_perkins_4008tag1a.csv"
        ).resolve()
    )
    with pytest.raises(FileNotFoundError, match=r"unknown data root '@nope'.*generic.*mydata"):
        resolve_data_path("@nope/x.csv", Path("."))
    with pytest.raises(FileNotFoundError, match="data root '@mydata'"):
        resolve_data_path("@mydata/missing.csv", Path("."))
    fake_eps.append(FakeEntryPoint("generic", "plugin_fixtures:data_root", GROUP_DATA_ROOTS))
    plugins.clear_cache()
    with pytest.raises(PluginError, match="clashes with a built-in"):
        resolve_data_path("@mydata/curves/x.csv", Path("."))

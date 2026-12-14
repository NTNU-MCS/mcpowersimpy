"""Case-pack template (``examples/case_pack_template``; WP9): its data root resolves through the
entry point (faked here, nothing installed), its scenario extends a packaged example through
``@mcpowersimpy/`` and passes ``mcpowersimpy verify --strict``. The CI wheel job runs the same
template from an installed wheel with the pack installed."""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from helpers import REPO_ROOT

from mcpowersimpy.cli import main
from mcpowersimpy.config.discovery import labelled_scenarios
from mcpowersimpy.config.overlay import document_chain
from mcpowersimpy.core import plugins
from mcpowersimpy.core.plugins import GROUP_DATA_ROOTS, GROUP_STRATEGIES

TEMPLATE = REPO_ROOT / "examples" / "case_pack_template"


@dataclass
class _EntryPoint:
    name: str
    value: str
    group: str

    @property
    def dist(self) -> Any:
        return SimpleNamespace(name="mcpowersimpy-casepack-example")

    def load(self) -> Any:
        module, _, attr = self.value.partition(":")
        return getattr(import_module(module), attr)


@pytest.fixture
def pack(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend(str(TEMPLATE / "src"))
    eps = [
        _EntryPoint(
            "casepack_example", "mcpowersimpy_casepack_example:data_root", GROUP_DATA_ROOTS
        ),
        _EntryPoint("HoldSoc", "mcpowersimpy_casepack_example:HoldSoc", GROUP_STRATEGIES),
    ]
    plugins.clear_cache()
    monkeypatch.setattr(plugins, "entry_points", lambda group: [e for e in eps if e.group == group])
    yield
    plugins.clear_cache()
    sys.modules.pop("mcpowersimpy_casepack_example", None)


def test_template_pin_and_entry_points() -> None:
    text = (TEMPLATE / "pyproject.toml").read_text(encoding="utf-8")
    assert '"mcpowersimpy >=1.0,<1.1"' in text
    assert 'casepack_example = "mcpowersimpy_casepack_example:data_root"' in text


def test_template_scenarios_are_verified(pack, tmp_path: Path) -> None:
    scenarios = labelled_scenarios(["@casepack_example/scenarios"])
    assert list(scenarios) == ["@casepack_example/scenarios/sst_vessel_custom.yaml"]
    label = next(iter(scenarios))
    chain = document_chain(label)
    assert chain[1] == REPO_ROOT / "src/mcpowersimpy/share/examples/sst_vessel/sst_vessel.yaml"
    run_dir = tmp_path / "custom"
    assert main(["run", label, "--out", str(run_dir)]) == 0
    assert main(["verify", str(run_dir), "--strict"]) == 0
    rec = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    sfoc = [e for e in rec["provenance"] if Path(e["path"]).name == "example_sfoc.csv"]
    assert sfoc and (REPO_ROOT / sfoc[0]["path"]).resolve().is_relative_to(TEMPLATE)
    assert rec["runtime"]["steps"] == 3601

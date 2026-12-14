"""Every scenario of the case pack runs and passes ``mcpowersimpy verify --strict`` (D4.2 Ch. 8
"verified" list) against the installed mcpowersimpy. Install the pack first
(``pip install .``); the scenarios are found through the pack's data root."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mcpowersimpy.cli import main
from mcpowersimpy.config.discovery import labelled_scenarios

SCENARIOS = labelled_scenarios(["@casepack_example/scenarios"])


def test_the_pack_has_scenarios() -> None:
    assert SCENARIOS, "no scenario found below @casepack_example/scenarios"


@pytest.mark.parametrize("label", sorted(SCENARIOS))
def test_scenario_is_verified(label: str, tmp_path: Path) -> None:
    run_dir = tmp_path / Path(label).stem
    assert main(["run", label, "--out", str(run_dir)]) == 0
    assert main(["verify", str(run_dir), "--strict"]) == 0
    verdicts = json.loads((run_dir / "verify.json").read_text(encoding="utf-8"))
    assert verdicts["verified"], {k: v["verdict"] for k, v in verdicts["items"].items()}

"""The generic schema v1 scenarios are the migration of their v0.1 originals (WP1 step 5).

Each file under ``scenarios/generic`` equals ``migrate`` of the file with the same path under
``scenarios/legacy_v01/generic`` (comments aside), except the files edited after migration,
listed here with the reason. Removed with the v0.1 files in WP1 step 7.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from helpers import GENERIC_SCENARIOS, LEGACY_GENERIC_SCENARIOS

from mcpowersimpy.config.migrate_v01 import migrate


def _add_mvdc_source(doc: dict[str, Any]) -> None:
    # MVDC has no balancing unit in v1 (the reverse DAB is a P-mode follower).
    i = next(k for k, u in enumerate(doc["units"]) if u["name"] == "lvdc_source")
    doc["units"].insert(i + 1, {"name": "mvdc_source", "type": "PowerSource",
                                "ports": {"terminal": "MVDC"}, "mode": "Vdc",
                                "params": {"p_max_pu": 0.4}})


def _dab_lv_current(doc: dict[str, Any]) -> None:
    # The v0.1 DAB LV limit of 700 A (560 kW) and the chain of 1 MW units with about 5 % losses
    # could not serve the 1 MW LVDC load.
    units = {u["name"]: u for u in doc["units"]}
    units["dab1"]["params"]["i_lv_max_a"] = 1300.0
    units["lvdc_load"]["params"]["p_w"] = 900.0e3


# stem -> edit made after migration, applied to the migrated document
EDITED_AFTER_MIGRATION: dict[str, Callable[[dict[str, Any]], None]] = {
    "dab_reverse": _add_mvdc_source,
    "genset_transformer_afe_dab": _dab_lv_current,
}

V1_FILES = sorted(GENERIC_SCENARIOS.glob("*/*.yaml"))


def test_every_v01_file_has_a_v1_counterpart() -> None:
    legacy = {
        p.relative_to(LEGACY_GENERIC_SCENARIOS) for p in LEGACY_GENERIC_SCENARIOS.glob("*/*.yaml")
    }
    current = {p.relative_to(GENERIC_SCENARIOS) for p in V1_FILES}
    assert legacy == current


@pytest.mark.parametrize(
    "path", V1_FILES, ids=lambda p: p.relative_to(GENERIC_SCENARIOS).as_posix()
)
def test_v1_file_is_the_migration(path: Path) -> None:
    v1 = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert v1["schema_version"] == 1
    assert v1["meta"]["name"] == path.stem
    legacy = LEGACY_GENERIC_SCENARIOS / path.relative_to(GENERIC_SCENARIOS)
    expected = migrate(yaml.safe_load(legacy.read_text(encoding="utf-8"))).document
    if path.stem in EDITED_AFTER_MIGRATION:
        assert v1 != expected
        EDITED_AFTER_MIGRATION[path.stem](expected)
    assert v1 == expected

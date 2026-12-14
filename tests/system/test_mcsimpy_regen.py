"""WP6: regenerate the committed Gunnerus trace with mcsimpy (skipped when mcsimpy is absent).

The bridge spec is rebuilt from the sidecar alone; every column must equal the committed trace
to 1e-9 relative (absolute floor 1e-9 of the column's largest magnitude) and the energies to
1e-9. A different installed mcsimpy commit gives a warning, not a failure.
"""

from __future__ import annotations

import json
import warnings

import numpy as np
import pytest
from helpers import REPO_ROOT

from mcpowersimpy.io.traces import meta_path, read_trace

pytest.importorskip("mcsimpy")

from mcpowersimpy.loads.mcsimpy_bridge import (  # noqa: E402
    MCSIMPY_COMMIT,
    GunnerusMissionSpec,
    run_gunnerus_mission,
)

TRACE = REPO_ROOT / "src/mcpowersimpy/share/data/generic/load_profiles/mcsimpy_gunnerus_transit.csv"
REL = 1e-9


def test_regenerate_committed_trace() -> None:
    meta = json.loads(meta_path(TRACE).read_text(encoding="utf-8"))
    spec = GunnerusMissionSpec.model_validate(meta["source"]["spec"])
    bt = run_gunnerus_mission(spec)
    mc = bt.source["mcsimpy"]
    if mc["commit"] != MCSIMPY_COMMIT:
        warnings.warn(
            f"installed mcsimpy commit {mc['commit']} differs from {MCSIMPY_COMMIT}", stacklevel=1
        )
    assert mc["config_sha256"] == meta["source"]["mcsimpy"]["config_sha256"]
    tr = read_trace(TRACE, list(meta["columns"]))
    assert np.array_equal(bt.t_s, tr.t_s)
    for col in meta["columns"]:
        ref = tr.columns[col]
        floor = REL * float(np.max(np.abs(ref))) if ref.size else 0.0
        np.testing.assert_allclose(bt.columns[col], ref, rtol=REL, atol=floor, err_msg=col)
    assert bt.energy_j == pytest.approx(meta["source"]["bridge_energy_j"], rel=REL)
    assert bt.energy_j / 3.6e6 == pytest.approx(meta["energy_kwh"]["p_shaft_w"], rel=REL)


def test_cli_trace_mcsimpy(tmp_path, capsys: pytest.CaptureFixture[str]) -> None:
    from mcpowersimpy.cli import main

    spec = REPO_ROOT / "src/mcpowersimpy/share/examples/gunnerus/gunnerus_transit.mission.yaml"
    out = tmp_path / "gunnerus.parquet"
    assert main(["trace", "mcsimpy", str(spec), "--out", str(out)]) == 0
    assert "2101 rows" in capsys.readouterr().out
    tr = read_trace(out, ["p_shaft_w"])
    ref = read_trace(TRACE, ["p_shaft_w"])
    np.testing.assert_allclose(tr.columns["p_shaft_w"], ref.columns["p_shaft_w"], rtol=REL)

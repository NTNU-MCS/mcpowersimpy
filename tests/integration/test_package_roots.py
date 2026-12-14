"""Package data and data roots (WP9): the built-in roots ``@mcpowersimpy/`` and ``@generic/``,
root-qualified ``extends`` from a folder outside the checkout, and the command line with
``@<root>/<path>`` arguments and ``mcpowersimpy examples``."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from helpers import run_in_memory

from mcpowersimpy.cli import main
from mcpowersimpy.config.overlay import OverlayError, document_chain, load_document
from mcpowersimpy.core.resources import data_root, resolve_data_path

SHARE = Path(__file__).resolve().parents[2] / "src" / "mcpowersimpy" / "share"
GFM = "@mcpowersimpy/examples/sst_sequences/sst_gfm_sequence.yaml"


def test_builtin_roots_are_the_package_share_folder() -> None:
    assert data_root("mcpowersimpy") == SHARE
    assert data_root("generic") == SHARE / "data" / "generic"
    for sub in ("examples", "templates", "data/generic", "verification"):
        assert (SHARE / sub).is_dir(), sub
    assert resolve_data_path(GFM, Path(".")) == (
        SHARE / "examples/sst_sequences/sst_gfm_sequence.yaml"
    )
    assert resolve_data_path("@generic/fuels/fuels.csv", Path(".")).is_file()


def test_root_qualified_extends_from_outside_the_checkout(tmp_path: Path) -> None:
    """An overlay in a temporary folder that only extends a packaged example gives the example's
    results exactly: the base's data paths (``@generic/...``) resolve from any folder."""
    overlay = tmp_path / "pack" / "gfm_copy.yaml"
    overlay.parent.mkdir()
    overlay.write_text(f'extends: "{GFM}"\n', encoding="utf-8")
    assert document_chain(overlay) == [
        overlay.resolve(),
        SHARE / "examples/sst_sequences/sst_gfm_sequence.yaml",
    ]
    assert load_document(overlay) == load_document(GFM)
    _, base = run_in_memory(SHARE / "examples/sst_sequences/sst_gfm_sequence.yaml")
    _, copy = run_in_memory(overlay)
    assert copy.summary["kpis"] == base.summary["kpis"]


def test_unknown_root_in_extends(tmp_path: Path) -> None:
    bad = tmp_path / "bad.yaml"
    bad.write_text('extends: "@nope/x.yaml"\n', encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="unknown data root '@nope'"):
        load_document(bad)
    loop = tmp_path / "loop.yaml"
    loop.write_text(f'extends: "{loop.as_posix()}"\n', encoding="utf-8")
    with pytest.raises(OverlayError, match="extends cycle"):
        load_document(loop)


def test_cli_runs_and_verifies_a_packaged_template(tmp_path: Path) -> None:
    out = tmp_path / "unit"
    assert main(["run", "@mcpowersimpy/templates/unit.yaml", "--out", str(out)]) == 0
    rec = json.loads((out / "run.json").read_text(encoding="utf-8"))
    assert rec["scenario"]["name"] == "unit"
    assert main(["verify", str(out), "--strict"]) == 0


def test_cli_examples_lists_and_copies(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    dest = tmp_path / "copy"
    assert main(["examples", "--copy", str(dest)]) == 0
    listed = capsys.readouterr().out
    assert "@mcpowersimpy/examples/sst_vessel/sst_vessel.yaml" in listed
    assert "spec     @mcpowersimpy/templates/load_profile.mission.yaml" in listed
    assert (dest / "README.md").is_file()
    copied = dest / "templates" / "unit.yaml"
    # The copy keeps its @generic data paths, so it runs from the new folder unchanged.
    _, a = run_in_memory(copied)
    _, b = run_in_memory(SHARE / "templates" / "unit.yaml")
    assert a.summary["kpis"] == b.summary["kpis"]


def test_cli_snapshot_capture_and_compare(tmp_path: Path) -> None:
    root = tmp_path / "pack"
    root.mkdir()
    (root / "unit.yaml").write_text(
        (SHARE / "templates" / "unit.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    assert main(["snapshot", "capture", str(root), "--out", str(a), "--jobs", "1"]) == 0
    assert main(["snapshot", "capture", str(root), "--out", str(b), "--jobs", "1"]) == 0
    snap = json.loads(a.read_text(encoding="utf-8"))
    label = f"{root.as_posix()}/unit.yaml"
    assert list(snap["scenarios"]) == [label] and snap["roots"] == [str(root)]
    assert "book.energy.prime_kwh" in snap["scenarios"][label]["kpis"]
    assert main(["snapshot", "compare", str(a), str(b), "--rel", "0"]) == 0


def test_cli_reports_on_a_root(tmp_path: Path) -> None:
    out = tmp_path / "reports"
    page = tmp_path / "page.md"
    rc = main(
        ["reports", "@mcpowersimpy/templates", "--only", "unit", "--out", str(out)]
        + ["--page", str(page)]
    )
    assert rc == 0
    assert "| `@mcpowersimpy/templates/unit.yaml` | 60 | yes |" in page.read_text(encoding="utf-8")
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "`@mcpowersimpy/templates/unit.yaml` | 60 | yes |" in summary
    assert (out / "unit" / "verify.json").is_file()

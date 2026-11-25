"""WP2 acceptance on the local case pack: every vendor curve listed in the local fit manifest is
reproduced within +-0.3 % absolute at its supplied points by its model of record. Skips when the
project data are absent (CI). Messages carry no data values."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from mcpowersimpy.reporting.fit_report import datasets_from_manifest, fit_dataset

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "data" / "STEESMAT" / "fit_manifest.yaml"

if not MANIFEST.exists():
    pytest.skip("local case-pack data absent", allow_module_level=True)

DATASETS = datasets_from_manifest(yaml.safe_load(MANIFEST.read_text(encoding="utf-8")))


@pytest.mark.parametrize("ds", DATASETS, ids=[d.name for d in DATASETS])
def test_vendor_curve_within_target(ds) -> None:
    f = fit_dataset(ds, ROOT)
    assert f.passes(), f"{ds.name}: model of record {f.model_of_record} outside the target"

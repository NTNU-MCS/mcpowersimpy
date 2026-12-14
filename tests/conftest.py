"""Shared pytest configuration.

- Every test runs with the repository root as working directory, so scenario data paths
  such as ``share/data/generic/...`` resolve identically on all platforms.
- Marker (registered in pyproject.toml): ``slow`` (long scenario runs, e.g. 6 h missions).
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _run_from_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)

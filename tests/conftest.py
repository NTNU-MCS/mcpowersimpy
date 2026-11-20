"""Shared pytest configuration.

- Every test runs with the repository root as working directory, so scenario data paths
  such as ``data/generic/...`` resolve identically on all platforms.
- Markers: ``slow`` (long scenario runs, e.g. 6 h missions) and ``case_pack`` (needs the
  git-ignored project folders; skipped when they are absent).
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: long scenario runs (minutes)")
    config.addinivalue_line(
        "markers", "case_pack: needs git-ignored project data; skipped when absent"
    )


@pytest.fixture(autouse=True)
def _run_from_repo_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)

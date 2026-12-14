"""Relative links and images in the documentation resolve (README, CONTRIBUTING, docs/, the READMEs
of the packaged examples and of the case-pack template). Web links and anchors are not checked."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from helpers import REPO_ROOT

PAGES = sorted(
    {
        REPO_ROOT / "README.md",
        REPO_ROOT / "CONTRIBUTING.md",
        *REPO_ROOT.joinpath("docs").rglob("*.md"),
        *REPO_ROOT.joinpath("src", "mcpowersimpy", "share").rglob("*.md"),
        *REPO_ROOT.joinpath("examples").rglob("*.md"),
    }
)
LINK = re.compile(r"\]\(([^)\s]+)\)|<img[^>]*\ssrc=\"([^\"]+)\"")


def _targets(text: str) -> list[str]:
    out = []
    for a, b in LINK.findall(text):
        t = (a or b).split("#", 1)[0]
        if t and not re.match(r"^[a-z][a-z0-9+.-]*:", t):
            out.append(t)
    return out


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.relative_to(REPO_ROOT).as_posix())
def test_relative_links_resolve(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    missing = [t for t in _targets(text) if not (page.parent / t).exists()]
    assert not missing, f"{page.relative_to(REPO_ROOT)}: {missing}"

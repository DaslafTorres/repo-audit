from __future__ import annotations

from pathlib import Path

import pytest

from repo_audit.snapshot import Snapshot
from support.factory import build_minimal


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return build_minimal(tmp_path / "repo")


@pytest.fixture
def snapshot(repo: Path) -> Snapshot:
    return Snapshot(repo)

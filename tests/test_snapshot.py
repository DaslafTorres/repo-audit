from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from repo_audit.errors import (
    BinaryFileError,
    FileTooLargeError,
    PathEscapeError,
    SnapshotLimitError,
)
from repo_audit.snapshot import Snapshot


def test_index_skips_git_directory(repo: Path) -> None:
    (repo / ".git").mkdir()
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")

    snap = Snapshot(repo)
    paths = [entry.path for entry in snap.files]

    assert "README.md" in paths
    assert paths == sorted(paths)
    assert not any(path.startswith(".git/") for path in paths)


def test_index_uses_posix_paths(snapshot: Snapshot) -> None:
    assert "src/app.py" in snapshot
    assert all("\\" not in entry.path for entry in snapshot.files)


def test_read_head_is_bounded_even_above_the_file_cap(tmp_path: Path) -> None:
    (tmp_path / "big.bin").write_bytes(b"a" * 600_000)
    snapshot = Snapshot(tmp_path)

    with pytest.raises(FileTooLargeError):
        snapshot.read_bytes("big.bin")

    assert snapshot.read_head("big.bin", max_bytes=1024) == b"a" * 1024


@pytest.mark.parametrize("bad", ["../outside.txt", "src/../README.md", "src/../../x"])
def test_rejects_parent_traversal(snapshot: Snapshot, bad: str) -> None:
    with pytest.raises(PathEscapeError):
        snapshot.resolve(bad)


@pytest.mark.parametrize(
    "bad", ["/etc/passwd", "C:/Windows/win.ini", "C:\\Windows\\win.ini", "~/secret"]
)
def test_rejects_absolute_paths(snapshot: Snapshot, bad: str) -> None:
    with pytest.raises(PathEscapeError):
        snapshot.resolve(bad)


def test_rejects_symlink_escape(snapshot: Snapshot, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret\n", encoding="utf-8")
    link = snapshot.root / "link.txt"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not supported in this environment")

    with pytest.raises(PathEscapeError):
        snapshot.resolve("link.txt")


def test_missing_file_is_not_found(snapshot: Snapshot) -> None:
    with pytest.raises(FileNotFoundError):
        snapshot.resolve("nope.txt")


def test_binary_file_is_rejected(snapshot: Snapshot) -> None:
    assert snapshot.is_binary("assets/logo.bin") is True
    with pytest.raises(BinaryFileError):
        snapshot.read_text("assets/logo.bin")


def test_large_file_is_rejected(snapshot: Snapshot) -> None:
    (snapshot.root / "big.txt").write_text("x" * (600 * 1024), encoding="utf-8")
    with pytest.raises(FileTooLargeError):
        snapshot.read_text("big.txt")


def test_file_limit_is_enforced(snapshot: Snapshot) -> None:
    with pytest.raises(SnapshotLimitError):
        Snapshot(snapshot.root, max_files=2)


def test_byte_limit_is_enforced(snapshot: Snapshot) -> None:
    with pytest.raises(SnapshotLimitError):
        Snapshot(snapshot.root, max_bytes=100)


def test_sha256_and_line_count(snapshot: Snapshot) -> None:
    data = snapshot.read_bytes("README.md")
    assert snapshot.sha256("README.md") == hashlib.sha256(data).hexdigest()
    assert snapshot.line_count("README.md") == len(snapshot.read_text("README.md").splitlines())

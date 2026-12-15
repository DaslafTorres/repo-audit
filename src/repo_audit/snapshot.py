"""A read-only view of one cloned repository.

The snapshot is the server's source of truth. Every path the agent asks for is
resolved here, and anything that escapes the clone root is rejected before it
is read.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import MAX_FILE_BYTES, MAX_REPO_BYTES, MAX_REPO_FILES
from .errors import BinaryFileError, FileTooLargeError, PathEscapeError, SnapshotLimitError

BINARY_SNIFF_BYTES = 8192
SKIP_DIRS = frozenset({".git"})
GIT_TIMEOUT_SECONDS = 15


@dataclass(frozen=True)
class FileEntry:
    path: str
    size: int


class Snapshot:
    """Index of the files under ``root`` plus safe readers for their content."""

    def __init__(
        self,
        root: Path | str,
        *,
        max_files: int = MAX_REPO_FILES,
        max_bytes: int = MAX_REPO_BYTES,
        tracked_only: bool = False,
    ) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise SnapshotLimitError(f"snapshot root is not a directory: {root}")
        self.max_files = max_files
        self.max_bytes = max_bytes
        self.tracked_only = tracked_only
        self._files: dict[str, FileEntry] = {}
        self._tracked: set[str] | None = None
        self._tracked_loaded = False
        if tracked_only:
            self._tracked = self._read_git_tracked()
            self._tracked_loaded = True
        self._index()

    # -- indexing ---------------------------------------------------------

    def _index(self) -> None:
        total_bytes = 0
        count = 0
        entries: list[FileEntry] = []

        # Local scans index only committed files so .venv/ and caches never
        # count against the limits. Clones have no ignored artifacts, so they
        # index the whole tree.
        tracked = self._tracked if self.tracked_only else None
        if tracked is not None:
            candidates = [(self.root / path, path) for path in sorted(tracked)]
        else:
            candidates = []
            for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
                dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
                for name in sorted(filenames):
                    full = Path(dirpath) / name
                    candidates.append((full, full.relative_to(self.root).as_posix()))

        for full, rel in candidates:
            try:
                stat = full.lstat()
            except OSError:
                continue
            if not full.is_file() and not full.is_symlink():
                continue
            count += 1
            total_bytes += stat.st_size
            if count > self.max_files:
                raise SnapshotLimitError(
                    f"repository has more than {self.max_files} files; "
                    "audit rejected to keep the run bounded"
                )
            if total_bytes > self.max_bytes:
                raise SnapshotLimitError(
                    f"repository is larger than {self.max_bytes} bytes; "
                    "audit rejected to keep the run bounded"
                )
            entries.append(FileEntry(path=rel, size=stat.st_size))

        entries.sort(key=lambda entry: entry.path)
        self._files = {entry.path: entry for entry in entries}

    # -- lookup -----------------------------------------------------------

    @property
    def files(self) -> list[FileEntry]:
        return list(self._files.values())

    def git_tracked_paths(self) -> set[str] | None:
        """Paths tracked by git, or ``None`` when the snapshot is not a repository.

        Scanners prefer this over the filesystem: a local clone has ignored
        artifacts on disk (``.venv/``, ``__pycache__/``) that are not committed
        and must not be reported as hygiene problems.
        """
        if not self._tracked_loaded:
            self._tracked = self._read_git_tracked()
            self._tracked_loaded = True
        return self._tracked

    def _read_git_tracked(self) -> set[str] | None:
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
        try:
            process = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.root),
                    "-c",
                    "safe.directory=*",
                    "ls-files",
                    "-z",
                ],
                capture_output=True,
                timeout=GIT_TIMEOUT_SECONDS,
                env=env,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

        if process.returncode != 0:
            return None

        raw = process.stdout.decode("utf-8", errors="replace")
        return {path for path in raw.split("\0") if path}

    def committed_files(self) -> list[FileEntry]:
        """Files that are actually versioned, falling back to the whole tree."""
        tracked = self.git_tracked_paths()
        if tracked is None:
            return self.files
        return [entry for entry in self.files if entry.path in tracked]

    def get(self, path: str) -> FileEntry | None:
        return self._files.get(self._normalize(path))

    def __len__(self) -> int:
        return len(self._files)

    def __contains__(self, path: object) -> bool:
        return isinstance(path, str) and self._normalize(path) in self._files

    @staticmethod
    def _normalize(path: str) -> str:
        normalized = path.replace("\\", "/").strip()
        while normalized.startswith("./"):
            normalized = normalized[2:]
        return normalized

    def resolve(self, path: str) -> Path:
        """Resolve a repo-relative path, rejecting anything outside the root."""
        raw = path.replace("\\", "/").strip()
        if not raw:
            raise PathEscapeError("empty path")
        if raw.startswith("/") or raw.startswith("~"):
            raise PathEscapeError(f"absolute paths are not allowed: {path}")
        if len(raw) >= 2 and raw[1] == ":":
            raise PathEscapeError(f"drive-letter paths are not allowed: {path}")

        parts = [part for part in raw.split("/") if part not in ("", ".")]
        if not parts or any(part == ".." for part in parts):
            raise PathEscapeError(f"parent traversal is not allowed: {path}")

        candidate = (self.root / Path(*parts)).resolve()
        if candidate == self.root or not candidate.is_relative_to(self.root):
            raise PathEscapeError(f"path escapes the snapshot: {path}")
        if not candidate.is_file():
            raise FileNotFoundError(raw)
        return candidate

    # -- content ----------------------------------------------------------

    def read_bytes(self, path: str, *, max_bytes: int = MAX_FILE_BYTES) -> bytes:
        resolved = self.resolve(path)
        size = resolved.stat().st_size
        if size > max_bytes:
            raise FileTooLargeError(f"{path} is {size} bytes (limit {max_bytes})")
        return resolved.read_bytes()

    def read_head(self, path: str, *, max_bytes: int = 8192) -> bytes:
        """Read at most ``max_bytes`` from the start, even for files above the cap.

        Used to cite a file that is too large to read whole (a committed dump,
        for instance). The caller must treat the result as a prefix, not the
        file.
        """
        resolved = self.resolve(path)
        with resolved.open("rb") as handle:
            return handle.read(max_bytes)

    def is_binary(self, path: str) -> bool:
        resolved = self.resolve(path)
        with resolved.open("rb") as handle:
            head = handle.read(BINARY_SNIFF_BYTES)
        return b"\x00" in head

    def read_text(self, path: str) -> str:
        data = self.read_bytes(path)
        if b"\x00" in data[:BINARY_SNIFF_BYTES]:
            raise BinaryFileError(f"{path} looks binary")
        return data.decode("utf-8", errors="replace")

    def read_lines(self, path: str) -> list[str]:
        return self.read_text(path).splitlines()

    def line_count(self, path: str) -> int:
        text = self.read_text(path)
        if not text:
            return 0
        return text.count("\n") + (0 if text.endswith("\n") else 1)

    def sha256(self, path: str) -> str:
        resolved = self.resolve(path)
        digest = hashlib.sha256()
        with resolved.open("rb") as handle:
            for chunk in iter(lambda: handle.read(64 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

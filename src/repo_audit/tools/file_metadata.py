"""file_metadata: prove a path is real before claiming anything about it."""

from __future__ import annotations

from ..models import ToolResult
from ..snapshot import Snapshot
from .base import ok


def file_metadata(snapshot: Snapshot, *, path: str) -> ToolResult:
    entry = snapshot.get(path)
    if entry is None:
        return ok("file_metadata", {"path": path, "exists": False})

    binary = snapshot.is_binary(path)
    lines: int | None = None
    if not binary:
        try:
            lines = snapshot.line_count(path)
        except Exception:
            lines = None

    return ok(
        "file_metadata",
        {
            "path": entry.path,
            "exists": True,
            "size": entry.size,
            "lines": lines,
            "sha256": snapshot.sha256(path),
            "binary": binary,
        },
    )

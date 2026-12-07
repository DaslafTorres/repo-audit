"""list_tree: breadth first, cheap, and bounded."""

from __future__ import annotations

from ..config import MAX_TREE_ENTRIES
from ..models import ToolResult
from ..snapshot import Snapshot
from .base import ok


def list_tree(
    snapshot: Snapshot,
    *,
    prefix: str = "",
    depth: int = 2,
    limit: int = MAX_TREE_ENTRIES,
) -> ToolResult:
    prefix = prefix.replace("\\", "/").strip().strip("/")
    depth = max(1, depth)
    limit = max(1, min(limit, MAX_TREE_ENTRIES))

    entries: list[dict[str, object]] = []
    truncated = False

    for entry in snapshot.files:
        if prefix and entry.path != prefix and not entry.path.startswith(prefix + "/"):
            continue
        relative = entry.path[len(prefix) :].lstrip("/") if prefix else entry.path
        if relative.count("/") >= depth:
            continue
        if len(entries) >= limit:
            truncated = True
            break
        entries.append({"path": entry.path, "size": entry.size})

    return ok(
        "list_tree",
        {
            "prefix": prefix,
            "depth": depth,
            "entries": entries,
            "returned": len(entries),
            "total_files": len(snapshot),
        },
        truncated=truncated,
    )

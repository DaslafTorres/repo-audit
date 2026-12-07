"""search: regex over text files, with a hard scan budget."""

from __future__ import annotations

import fnmatch
import re

from ..config import MAX_SEARCH_BYTES, MAX_SEARCH_RESULTS
from ..errors import RepoAuditError
from ..models import ToolResult
from ..snapshot import Snapshot
from .base import fail, ok

PREVIEW_CHARS = 200


def search(
    snapshot: Snapshot,
    *,
    pattern: str,
    glob: str | None = None,
    ignore_case: bool = False,
    max_results: int = MAX_SEARCH_RESULTS,
) -> ToolResult:
    try:
        regex = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as exc:
        return fail("search", f"invalid regular expression: {exc}")

    limit = max(1, min(max_results, MAX_SEARCH_RESULTS))
    matches: list[dict[str, object]] = []
    scanned_files = 0
    scanned_bytes = 0
    truncated = False

    for entry in snapshot.files:
        if glob and not fnmatch.fnmatch(entry.path, glob):
            continue
        if scanned_bytes + entry.size > MAX_SEARCH_BYTES:
            truncated = True
            break
        try:
            text = snapshot.read_text(entry.path)
        except (RepoAuditError, OSError):
            continue
        scanned_files += 1
        scanned_bytes += entry.size
        for number, line in enumerate(text.splitlines(), start=1):
            if not regex.search(line):
                continue
            if len(matches) >= limit:
                truncated = True
                break
            preview = line.strip()
            if len(preview) > PREVIEW_CHARS:
                preview = preview[:PREVIEW_CHARS] + "…"
            matches.append({"path": entry.path, "line": number, "text": preview})
        if truncated:
            break

    return ok(
        "search",
        {
            "pattern": pattern,
            "glob": glob,
            "matches": matches,
            "returned": len(matches),
            "files_scanned": scanned_files,
            "bytes_scanned": scanned_bytes,
        },
        truncated=truncated,
    )

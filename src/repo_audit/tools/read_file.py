"""read_file: numbered lines, bounded by lines and bytes."""

from __future__ import annotations

from ..config import MAX_READ_BYTES, MAX_READ_LINES
from ..models import ToolResult
from ..snapshot import Snapshot
from .base import fail, ok

LINE_CHAR_CAP = 2_000


def read_file(
    snapshot: Snapshot,
    *,
    path: str,
    start: int = 1,
    end: int | None = None,
) -> ToolResult:
    lines = snapshot.read_lines(path)
    total = len(lines)

    start = max(1, start)
    if total == 0:
        return ok(
            "read_file",
            {"path": path, "start": 0, "end": 0, "total_lines": 0, "lines": []},
        )
    if start > total:
        return fail("read_file", f"start {start} is beyond the end of the file ({total} lines)")

    requested_end = end if end is not None else start + MAX_READ_LINES - 1
    if requested_end < start:
        return fail("read_file", "end must be greater than or equal to start")

    last = min(requested_end, total)
    truncated = last < total

    payload: list[dict[str, object]] = []
    used_bytes = 0
    for number in range(start, last + 1):
        text = lines[number - 1]
        if len(text) > LINE_CHAR_CAP:
            text = text[:LINE_CHAR_CAP] + "…"
            truncated = True
        cost = len(text.encode("utf-8")) + 12
        if used_bytes + cost > MAX_READ_BYTES:
            truncated = True
            break
        used_bytes += cost
        payload.append({"n": number, "text": text})

    return ok(
        "read_file",
        {
            "path": path,
            "start": payload[0]["n"] if payload else start,
            "end": payload[-1]["n"] if payload else start - 1,
            "total_lines": total,
            "lines": payload,
        },
        truncated=truncated,
    )

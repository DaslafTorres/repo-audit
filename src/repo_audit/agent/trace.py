"""JSONL traces: append-only, redacted, replayable.

One event per line. Timestamps and durations are the only non-deterministic
fields; the sequence of events and the report are reproducible from the same
model responses.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

from ..config import MAX_TRACE_TEXT_CHARS
from ..evidence import redact


class TraceSink(Protocol):
    def write(self, event_type: str, **payload: Any) -> dict[str, Any]: ...

    def close(self) -> None: ...


def new_trace_id() -> str:
    return uuid.uuid4().hex[:10]


def _slug(source: str) -> str:
    parsed = urlsplit(source)
    if parsed.hostname == "github.com":
        parts = [part for part in parsed.path.split("/") if part]
        raw = "__".join(parts[:2]) or "repo"
    else:
        raw = Path(source).resolve().name or "repo"
    return re.sub(r"[^A-Za-z0-9._-]+", "-", raw).strip("-.")[:60] or "repo"


def default_trace_path(
    source: str,
    trace_id: str,
    *,
    directory: Path | str = Path("traces"),
) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return Path(directory) / f"{stamp}-{_slug(source)}-{trace_id}.jsonl"


def redact_obj(value: Any) -> Any:
    """Redact and truncate every string that enters a trace."""
    if isinstance(value, str):
        return redact(value)[:MAX_TRACE_TEXT_CHARS]
    if isinstance(value, dict):
        return {str(key): redact_obj(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_obj(item) for item in value]
    return value


class JsonlTrace:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._handle = self.path.open("w", encoding="utf-8", newline="\n")
        self._seq = 0

    def write(self, event_type: str, **payload: Any) -> dict[str, Any]:
        self._seq += 1
        event = {
            "seq": self._seq,
            "ts": datetime.now(UTC).isoformat(),
            "type": event_type,
            **redact_obj(payload),
        }
        self._handle.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        self._handle.flush()
        return event

    def close(self) -> None:
        if not self._handle.closed:
            self._handle.close()

    def __enter__(self) -> JsonlTrace:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class MemoryTrace:
    """In-memory sink for tests and for callers that only want the report."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self._seq = 0

    def write(self, event_type: str, **payload: Any) -> dict[str, Any]:
        self._seq += 1
        event = {
            "seq": self._seq,
            "ts": datetime.now(UTC).isoformat(),
            "type": event_type,
            **redact_obj(payload),
        }
        self.events.append(event)
        return event

    def close(self) -> None:
        return None


def read_trace(path: Path | str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                events.append(json.loads(line))
    return events

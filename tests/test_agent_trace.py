from __future__ import annotations

from pathlib import Path

from repo_audit.agent.trace import (
    JsonlTrace,
    MemoryTrace,
    default_trace_path,
    new_trace_id,
    read_trace,
    redact_obj,
)
from repo_audit.config import MAX_TRACE_TEXT_CHARS


def test_jsonl_trace_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "trace.jsonl"
    with JsonlTrace(path) as trace:
        trace.write("run_start", source="fixture")
        trace.write("run_end", findings=0)

    events = read_trace(path)

    assert [event["seq"] for event in events] == [1, 2]
    assert [event["type"] for event in events] == ["run_start", "run_end"]
    assert events[0]["source"] == "fixture"


def test_memory_trace_records_events() -> None:
    trace = MemoryTrace()
    trace.write("run_start", source="fixture")
    trace.close()

    assert len(trace.events) == 1
    assert trace.events[0]["type"] == "run_start"


def test_trace_redacts_secrets_and_truncates_strings() -> None:
    redacted = redact_obj(
        {
            "secret": "AKIAIOSFODNN7EXAMPLE",
            "long": "word " * 1_000,
            "nested": ["sk-" + "a" * 40],
        }
    )

    assert redacted["secret"] == "[REDACTED]"
    assert len(redacted["long"]) == MAX_TRACE_TEXT_CHARS
    assert redacted["nested"][0] == "[REDACTED]"


def test_default_trace_path_uses_the_repo_slug(tmp_path: Path) -> None:
    path = default_trace_path(
        "https://github.com/DaslafTorres/repo-audit",
        "abc123",
        directory=tmp_path,
    )

    assert path.parent == tmp_path
    assert "DaslafTorres__repo-audit" in path.name
    assert path.name.endswith("-abc123.jsonl")


def test_default_trace_path_uses_a_local_directory_name(tmp_path: Path) -> None:
    path = default_trace_path(str(tmp_path / "myrepo"), "abc123", directory=tmp_path)

    assert "myrepo" in path.name


def test_trace_ids_are_short_and_unique() -> None:
    first = new_trace_id()
    second = new_trace_id()

    assert len(first) == 10
    assert first != second

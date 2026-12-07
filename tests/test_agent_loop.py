from __future__ import annotations

import json
from pathlib import Path

from repo_audit.agent import MemoryTrace, run_audit
from repo_audit.agent.budget import StopReason
from repo_audit.config import Budget
from repo_audit.snapshot import Snapshot
from support.factory import build_minimal
from support.scripted_llm import FakeClock, ScriptedClient, text, tool_call


def _finding(
    *,
    path: str = "README.md",
    line: int = 1,
    snippet: str = "# demo",
    title: str = "Demo finding",
) -> dict[str, object]:
    return {
        "category": "hygiene",
        "severity": "low",
        "title": title,
        "path": path,
        "line_start": line,
        "line_end": line,
        "snippet": snippet,
        "recommendation": "Fix it.",
    }


def _snapshot(tmp_path: Path) -> Snapshot:
    return Snapshot(build_minimal(tmp_path / "repo"))


def test_accepts_valid_finding_and_writes_trace(tmp_path: Path) -> None:
    trace = MemoryTrace()
    client = ScriptedClient(
        [
            tool_call(
                "read_file",
                {"path": "README.md", "start": 1, "end": 1},
                id="c1",
                prompt_tokens=1_500,
            ),
            tool_call(
                "submit_findings",
                {"findings": [_finding()]},
                id="c2",
                prompt_tokens=1_600,
            ),
        ]
    )

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=trace,
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.COMPLETED
    assert report.partial is False
    assert len(report.findings) == 1
    assert report.findings[0].path == "README.md"
    assert report.submitted == 1
    assert report.rejected_rate == 0.0
    assert report.budget.tool_calls == 2
    assert report.budget.model_calls == 2
    assert report.budget.prompt_tokens == 3_100

    event_types = [event["type"] for event in trace.events]
    assert event_types[0] == "run_start"
    assert event_types[-1] == "run_end"
    assert "scan" in event_types
    assert "model_request" in event_types
    assert "model_response" in event_types
    assert "tool_call" in event_types


def test_submit_ends_audit_without_extra_model_call(tmp_path: Path) -> None:
    client = ScriptedClient([tool_call("submit_findings", {"findings": [_finding()]}, id="c1")])

    report = run_audit(_snapshot(tmp_path), client, source="fixture", clock=FakeClock())

    assert len(client.calls) == 1
    assert report.stop_reason is StopReason.COMPLETED
    assert len(report.findings) == 1


def test_rejected_finding_is_reported(tmp_path: Path) -> None:
    client = ScriptedClient(
        [
            tool_call(
                "submit_findings",
                {"findings": [_finding(path="missing.py")]},
                id="c1",
            )
        ]
    )

    report = run_audit(_snapshot(tmp_path), client, source="fixture", clock=FakeClock())

    assert report.findings == []
    assert len(report.rejected) == 1
    assert report.rejected[0].path == "missing.py"
    assert report.rejected_rate == 1.0
    assert report.stop_reason is StopReason.COMPLETED


def test_duplicate_findings_are_deduplicated(tmp_path: Path) -> None:
    client = ScriptedClient(
        [
            tool_call(
                "submit_findings",
                {"findings": [_finding(), _finding()]},
                id="c1",
            )
        ]
    )

    report = run_audit(_snapshot(tmp_path), client, source="fixture", clock=FakeClock())

    assert len(report.findings) == 1
    assert report.submitted == 2
    assert report.rejected_rate == 0.0


def test_tool_call_budget_stops_and_reports_partial(tmp_path: Path) -> None:
    responses = [
        tool_call("list_tree", {}, id=f"c{index}", prompt_tokens=100) for index in range(9)
    ]
    client = ScriptedClient(responses)

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        budget=Budget(max_tool_calls=8),
        trace=MemoryTrace(),
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.TOOL_CALLS_EXHAUSTED
    assert report.partial is True
    assert report.budget.tool_calls == 8


def test_prompt_token_budget_stops_before_the_next_call(tmp_path: Path) -> None:
    client = ScriptedClient(
        [
            tool_call("list_tree", {}, id="c1", prompt_tokens=11_000),
            tool_call("list_tree", {}, id="c2", prompt_tokens=100),
        ]
    )

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=MemoryTrace(),
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.PROMPT_TOKENS_EXHAUSTED
    assert report.budget.model_calls == 1
    assert report.budget.tool_calls == 1


def test_wall_clock_budget_stops(tmp_path: Path) -> None:
    clock = FakeClock()
    client = ScriptedClient(
        [tool_call("list_tree", {}, id="c1")],
        clock=clock,
        advance=121,
    )

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=MemoryTrace(),
        clock=clock,
    )

    assert report.stop_reason is StopReason.WALL_CLOCK_EXHAUSTED
    assert report.partial is True
    assert report.budget.tool_calls == 0


def test_malformed_arguments_become_a_tool_error_and_the_loop_continues(
    tmp_path: Path,
) -> None:
    trace = MemoryTrace()
    client = ScriptedClient(
        [
            tool_call("list_tree", "{not json", id="c1"),
            tool_call("submit_findings", {"findings": [_finding()]}, id="c2"),
        ]
    )

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=trace,
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.COMPLETED
    assert len(report.findings) == 1
    error_events = [
        event for event in trace.events if event["type"] == "tool_call" and not event["ok"]
    ]
    assert error_events
    assert "invalid JSON" in error_events[0]["error"]


def test_unknown_tool_is_reported_and_the_loop_continues(tmp_path: Path) -> None:
    trace = MemoryTrace()
    client = ScriptedClient([tool_call("nope", {}, id="c1"), text("done")])

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=trace,
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.COMPLETED
    unknown = [event for event in trace.events if event["type"] == "tool_call"]
    assert unknown[0]["ok"] is False
    assert "unknown tool" in unknown[0]["error"]


def test_submit_error_does_not_end_the_audit(tmp_path: Path) -> None:
    client = ScriptedClient(
        [
            tool_call("submit_findings", {"findings": []}, id="c1"),
            text("nothing to report"),
        ]
    )

    report = run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=MemoryTrace(),
        clock=FakeClock(),
    )

    assert report.budget.model_calls == 2
    assert report.stop_reason is StopReason.COMPLETED
    assert report.submitted == 0


def test_trace_redacts_secrets_from_tool_results(tmp_path: Path) -> None:
    trace = MemoryTrace()
    client = ScriptedClient(
        [
            tool_call(
                "read_file",
                {"path": "config.py", "start": 1, "end": 1},
                id="c1",
            ),
            text("done"),
        ]
    )

    run_audit(
        _snapshot(tmp_path),
        client,
        source="fixture",
        trace=trace,
        clock=FakeClock(),
    )

    dumped = json.dumps(trace.events, ensure_ascii=False)
    assert "AKIAIOSFODNN7EXAMPLE" not in dumped
    assert "[REDACTED]" in dumped


def test_model_error_becomes_a_partial_report(tmp_path: Path) -> None:
    class FailingClient:
        def complete(self, messages, tools, *, timeout):
            raise RuntimeError("provider exploded")

    trace = MemoryTrace()
    report = run_audit(
        _snapshot(tmp_path),
        FailingClient(),
        source="fixture",
        trace=trace,
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.MODEL_ERROR
    assert report.partial is True
    assert any(event["type"] == "model_error" for event in trace.events)


def test_context_limit_stops_before_any_model_call(tmp_path: Path) -> None:
    class NeverCalledClient:
        def complete(self, messages, tools, *, timeout):
            raise AssertionError("the model must not be called")

    report = run_audit(
        _snapshot(tmp_path),
        NeverCalledClient(),
        source="fixture",
        budget=Budget(max_context_tokens=100),
        trace=MemoryTrace(),
        clock=FakeClock(),
    )

    assert report.stop_reason is StopReason.CONTEXT_EXCEEDED
    assert report.budget.model_calls == 0


def test_assistant_tool_call_messages_have_matching_results(tmp_path: Path) -> None:
    client = ScriptedClient(
        [
            tool_call("list_tree", {}, id="c1"),
            tool_call("submit_findings", {"findings": [_finding()]}, id="c2"),
        ]
    )

    run_audit(_snapshot(tmp_path), client, source="fixture", clock=FakeClock())

    second_messages = client.calls[1]["messages"]
    assistant_calls = [
        call["id"]
        for message in second_messages
        if message.get("role") == "assistant"
        for call in message.get("tool_calls", [])
    ]
    tool_results = [
        message["tool_call_id"] for message in second_messages if message.get("role") == "tool"
    ]
    assert assistant_calls == tool_results


def test_model_response_content_is_kept_as_unvalidated_summary(tmp_path: Path) -> None:
    client = ScriptedClient([text("The repository looks clean.")])

    report = run_audit(_snapshot(tmp_path), client, source="fixture", clock=FakeClock())

    assert report.summary == "The repository looks clean."
    assert report.findings == []
    assert report.stop_reason is StopReason.COMPLETED

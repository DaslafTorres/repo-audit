from __future__ import annotations

from pathlib import Path

import pytest

from repo_audit.agent import MemoryTrace, run_audit
from repo_audit.agent.budget import StopReason
from repo_audit.agent.prompt import SYSTEM_PROMPT, build_task, system_prompt
from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot
from support.factory import build_minimal
from support.scripted_llm import FakeClock, ScriptedClient, tool_call


def test_default_prompt_stays_v1_and_v2_adds_the_reporting_cap(tmp_path: Path) -> None:
    assert system_prompt() == SYSTEM_PROMPT
    assert system_prompt("v1") == SYSTEM_PROMPT
    assert "v2 reporting budget" not in SYSTEM_PROMPT
    assert "v2 reporting budget" in system_prompt("v2")

    snapshot = Snapshot(build_minimal(tmp_path / "repo"))
    scan = run_all(snapshot)
    common = {
        "source": "fixture",
        "commit": None,
        "files": len(snapshot),
        "scan": scan,
        "model": "scripted",
    }
    task_v1 = build_task(**common)
    task_v2 = build_task(**common, variant="v2")

    assert "v2 reminder" not in task_v1
    assert "v2 reminder" in task_v2
    assert "Scanner candidates" in task_v1
    assert "Scanner candidates" in task_v2
    assert "snippet:" not in task_v1
    assert "snippet:" in task_v2

    with pytest.raises(ValueError):
        system_prompt("v9")


def test_v2_variant_reaches_the_model_only_when_requested(tmp_path: Path) -> None:
    snapshot = Snapshot(build_minimal(tmp_path / "repo"))
    v2_client = ScriptedClient(
        [tool_call("submit_findings", {"findings": []}, id="c1")],
    )
    v1_client = ScriptedClient(
        [tool_call("submit_findings", {"findings": []}, id="c1")],
    )

    run_audit(snapshot, v2_client, source="fixture", clock=FakeClock(), prompt_variant="v2")
    run_audit(snapshot, v1_client, source="fixture", clock=FakeClock())

    v2_messages = v2_client.calls[0]["messages"]
    v1_messages = v1_client.calls[0]["messages"]
    assert "v2 reporting budget" in v2_messages[0]["content"]
    assert "v2 reminder" in v2_messages[1]["content"]
    assert "v2 reporting budget" not in v1_messages[0]["content"]
    assert "v2 reminder" not in v1_messages[1]["content"]


def test_v2_forces_submit_after_three_investigative_calls(tmp_path: Path) -> None:
    snapshot = Snapshot(build_minimal(tmp_path / "repo"))
    scan = run_all(snapshot)
    common = {
        "source": "fixture",
        "commit": None,
        "files": len(snapshot),
        "scan": scan,
        "model": "scripted",
    }
    assert "snippet:" not in build_task(**common)
    assert "snippet:" in build_task(**common, variant="v2")

    finding = {
        "category": "hygiene",
        "severity": "low",
        "title": "Demo finding",
        "path": "README.md",
        "line_start": 1,
        "line_end": 1,
        "snippet": "# demo",
        "recommendation": "Fix it.",
    }
    responses = [
        tool_call(
            "read_file",
            {"path": "README.md", "start": 1, "end": 1},
            id=f"r{index}",
        )
        for index in range(3)
    ]
    responses.append(tool_call("submit_findings", {"findings": [finding]}, id="submit"))
    client = ScriptedClient(responses)
    trace = MemoryTrace()

    report = run_audit(
        snapshot,
        client,
        source="fixture",
        clock=FakeClock(),
        trace=trace,
        prompt_variant="v2",
    )

    assert report.stop_reason is StopReason.COMPLETED
    assert len(report.findings) == 1
    assert len(client.calls) == 4
    assert all(call["tool_choice"] == "auto" for call in client.calls[:3])
    assert client.calls[3]["tool_choice"] == "required"
    assert [tool["function"]["name"] for tool in client.calls[3]["tools"]] == ["submit_findings"]
    requests = [event for event in trace.events if event["type"] == "model_request"]
    assert [event.get("forced_tool") for event in requests] == [
        None,
        None,
        None,
        "submit_findings",
    ]

from __future__ import annotations

from repo_audit.agent.compaction import Turn, build_prompt, compact_turns, truncate_text


def _turn(index: int, *, results: int = 1, chars: int = 100) -> Turn:
    call_ids = [f"call-{index}-{position}" for position in range(results)]
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": "read_file", "arguments": "{}"},
            }
            for call_id in call_ids
        ],
    }
    return Turn(
        assistant=assistant,
        results=[
            {"role": "tool", "tool_call_id": call_id, "content": "x" * chars}
            for call_id in call_ids
        ],
    )


def test_compact_keeps_the_newest_whole_turns() -> None:
    turns = [_turn(index) for index in range(4)]

    kept, dropped, truncated = compact_turns(turns, max_results=3, max_chars=100)

    assert len(kept) == 3
    assert dropped == 1
    assert truncated == 0
    assert [turn.assistant["tool_calls"][0]["id"] for turn in kept] == [
        "call-1-0",
        "call-2-0",
        "call-3-0",
    ]


def test_compact_never_leaves_a_dangling_tool_call() -> None:
    turns = [_turn(index, results=2) for index in range(4)]

    kept, _dropped, _truncated = compact_turns(turns, max_results=3)

    for turn in kept:
        call_ids = {call["id"] for call in turn.assistant["tool_calls"]}
        result_ids = {result["tool_call_id"] for result in turn.results}
        assert call_ids == result_ids


def test_build_prompt_stays_under_the_context_limit() -> None:
    turns = [_turn(index, results=2, chars=2_000) for index in range(5)]

    prompt = build_prompt("system", "task " * 500, turns, max_context_tokens=1_800)

    assert prompt.estimated_tokens <= 1_800
    assert prompt.over_limit is False
    assert prompt.messages[0]["role"] == "system"
    assert prompt.kept_results < 10


def test_build_prompt_trims_the_task_when_no_turns_remain() -> None:
    task = "RULES\n" + ("candidate line " * 1_000)

    prompt = build_prompt("system", task, [], max_context_tokens=1_800)

    assert prompt.estimated_tokens <= 1_800
    assert prompt.messages[1]["content"].startswith("RULES")


def test_truncate_text_marks_the_cut() -> None:
    result = truncate_text("x" * 100, 30)

    assert result.endswith("…[truncated]")
    assert len(result) == 30

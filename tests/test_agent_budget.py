from __future__ import annotations

from repo_audit.agent.budget import BudgetTracker, StopReason
from repo_audit.config import Budget
from support.scripted_llm import FakeClock


def test_model_gate_checks_model_calls_and_prompt_tokens() -> None:
    clock = FakeClock()
    tracker = BudgetTracker(Budget(max_model_calls=1), clock)

    assert tracker.check_model(100) is None
    tracker.record_model_call(100, 120)
    assert tracker.check_model(100) is StopReason.MAX_MODEL_CALLS


def test_prompt_gate_stops_before_the_cap() -> None:
    tracker = BudgetTracker(Budget(max_prompt_tokens=1_000), FakeClock())
    tracker.record_model_call(900, 900)

    assert tracker.check_model(100) is StopReason.PROMPT_TOKENS_EXHAUSTED


def test_tool_gate_checks_tool_calls() -> None:
    tracker = BudgetTracker(Budget(max_tool_calls=2), FakeClock())

    assert tracker.check_tool() is None
    tracker.record_tool_call()
    tracker.record_tool_call()

    assert tracker.check_tool() is StopReason.TOOL_CALLS_EXHAUSTED


def test_wall_clock_gate() -> None:
    clock = FakeClock()
    tracker = BudgetTracker(Budget(max_wall_seconds=10), clock)
    clock.advance(11)

    assert tracker.check_model(100) is StopReason.WALL_CLOCK_EXHAUSTED
    assert tracker.check_tool() is StopReason.WALL_CLOCK_EXHAUSTED


def test_final_reason_does_not_call_an_overshoot_a_success() -> None:
    tracker = BudgetTracker(Budget(max_prompt_tokens=100), FakeClock())
    tracker.record_model_call(150, 150)

    assert tracker.final_reason(StopReason.COMPLETED) is StopReason.PROMPT_TOKENS_EXHAUSTED


def test_final_reason_marks_wall_overshoot() -> None:
    clock = FakeClock()
    tracker = BudgetTracker(Budget(max_wall_seconds=10), clock)
    tracker.record_model_call(100, 100)
    clock.advance(11)
    tracker.record_tool_call()

    assert tracker.final_reason(StopReason.COMPLETED) is StopReason.WALL_CLOCK_EXHAUSTED


def test_usage_has_the_limits_and_the_counters() -> None:
    tracker = BudgetTracker(Budget(max_tool_calls=4), FakeClock())
    tracker.record_model_call(120, 130)
    tracker.record_tool_call()

    usage = tracker.usage()

    assert usage["model_calls"] == 1
    assert usage["tool_calls"] == 1
    assert usage["prompt_tokens"] == 120
    assert usage["context_peak_tokens"] == 130
    assert usage["max_tool_calls"] == 4
    assert usage["max_context_tokens"] == 1_800

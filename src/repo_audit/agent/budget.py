"""Hard budget accounting for one audit.

The budget is checked before every model call and every tool call. When a
limit is reached the loop stops and returns a partial report; it never keeps
calling the model hoping to squeeze one more finding in.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from ..config import PROMPT_TOKEN_RESERVE, TOKEN_ESTIMATE_MARGIN, Budget


class StopReason(StrEnum):
    COMPLETED = "completed"
    TOOL_CALLS_EXHAUSTED = "tool_calls_exhausted"
    PROMPT_TOKENS_EXHAUSTED = "prompt_tokens_exhausted"
    CONTEXT_EXCEEDED = "context_exceeded"
    WALL_CLOCK_EXHAUSTED = "wall_clock_exhausted"
    MODEL_ERROR = "model_error"
    MAX_MODEL_CALLS = "max_model_calls"


@dataclass
class BudgetTracker:
    """Mutable counters for one run, guarded by a frozen ``Budget``."""

    budget: Budget = field(default_factory=Budget)
    clock: Callable[[], float] = time.monotonic
    started_at: float = field(init=False)
    tool_calls: int = 0
    model_calls: int = 0
    prompt_tokens: int = 0
    context_peak_tokens: int = 0
    prompt_exceeded: bool = False
    wall_exceeded: bool = False

    def __post_init__(self) -> None:
        self.started_at = self.clock()

    # -- clocks -----------------------------------------------------------

    def elapsed(self) -> float:
        return max(0.0, self.clock() - self.started_at)

    def remaining_wall(self) -> float:
        return max(0.0, self.budget.max_wall_seconds - self.elapsed())

    def remaining_prompt_tokens(self) -> int:
        return max(0, self.budget.max_prompt_tokens - self.prompt_tokens)

    # -- gates ------------------------------------------------------------

    def check_model(self, estimated_prompt_tokens: int) -> StopReason | None:
        if self.model_calls >= self.budget.max_model_calls:
            return StopReason.MAX_MODEL_CALLS
        if self.remaining_wall() <= 0:
            return StopReason.WALL_CLOCK_EXHAUSTED

        projected = (
            self.prompt_tokens
            + int(estimated_prompt_tokens * TOKEN_ESTIMATE_MARGIN)
            + PROMPT_TOKEN_RESERVE
        )
        if projected > self.budget.max_prompt_tokens:
            return StopReason.PROMPT_TOKENS_EXHAUSTED
        return None

    def check_tool(self) -> StopReason | None:
        if self.tool_calls >= self.budget.max_tool_calls:
            return StopReason.TOOL_CALLS_EXHAUSTED
        if self.remaining_wall() <= 0:
            return StopReason.WALL_CLOCK_EXHAUSTED
        return None

    # -- accounting -------------------------------------------------------

    def record_model_call(self, actual_prompt_tokens: int, context_tokens: int) -> None:
        self.model_calls += 1
        self.prompt_tokens += max(0, actual_prompt_tokens)
        self.context_peak_tokens = max(self.context_peak_tokens, context_tokens)
        if self.prompt_tokens > self.budget.max_prompt_tokens:
            self.prompt_exceeded = True
        if self.elapsed() > self.budget.max_wall_seconds:
            self.wall_exceeded = True

    def record_tool_call(self) -> None:
        self.tool_calls += 1
        if self.elapsed() > self.budget.max_wall_seconds:
            self.wall_exceeded = True

    def final_reason(self, reason: StopReason) -> StopReason:
        """Keep an explicit stop, but never call an overshoot a success."""
        if reason is not StopReason.COMPLETED:
            return reason
        if self.prompt_exceeded:
            return StopReason.PROMPT_TOKENS_EXHAUSTED
        if self.wall_exceeded:
            return StopReason.WALL_CLOCK_EXHAUSTED
        return StopReason.COMPLETED

    def usage(self) -> dict[str, float | int]:
        return {
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
            "prompt_tokens": self.prompt_tokens,
            "context_peak_tokens": self.context_peak_tokens,
            "wall_seconds": round(self.elapsed(), 3),
            "max_model_calls": self.budget.max_model_calls,
            "max_tool_calls": self.budget.max_tool_calls,
            "max_prompt_tokens": self.budget.max_prompt_tokens,
            "max_context_tokens": self.budget.max_context_tokens,
            "max_wall_seconds": self.budget.max_wall_seconds,
        }

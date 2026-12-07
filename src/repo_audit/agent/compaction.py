"""History compaction: a stable digest plus the newest tool results.

OpenAI-style tool calling requires every tool call in an assistant message to
have a matching tool result. Compaction therefore keeps whole turns, never a
dangling call, and drops the oldest turns first.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config import MAX_PROMPT_TOOL_CHARS, MAX_RECENT_TOOL_RESULTS, TOOL_SCHEMA_TOKENS
from .prompt import estimate_messages_tokens


@dataclass
class Turn:
    assistant: dict[str, Any]
    results: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Prompt:
    messages: list[dict[str, Any]]
    estimated_tokens: int
    kept_results: int
    dropped_results: int
    truncated_results: int

    @property
    def over_limit(self) -> bool:
        return self.estimated_tokens > 0 and self.estimated_tokens > self._limit

    _limit: int = field(default=0, repr=False)


def truncate_text(text: str, max_chars: int, *, marker: str = "…[truncated]") -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    return text[: max(0, max_chars - len(marker))].rstrip() + marker


def _copy_turn(turn: Turn, max_chars: int) -> tuple[Turn, int]:
    truncated = 0
    results: list[dict[str, Any]] = []
    for message in turn.results:
        content = str(message.get("content") or "")
        if len(content) > max_chars:
            content = truncate_text(content, max_chars)
            truncated += 1
        copied = dict(message)
        copied["content"] = content
        results.append(copied)
    return Turn(assistant=dict(turn.assistant), results=results), truncated


def compact_turns(
    turns: list[Turn],
    *,
    max_results: int = MAX_RECENT_TOOL_RESULTS,
    max_chars: int = MAX_PROMPT_TOOL_CHARS,
) -> tuple[list[Turn], int, int]:
    """Keep the newest whole turns, up to ``max_results`` results.

    Returns ``(kept_turns, dropped_results, truncated_results)``.
    """
    kept_reversed: list[Turn] = []
    result_count = 0
    truncated_total = 0

    for turn in reversed(turns):
        if kept_reversed and result_count >= max_results:
            break
        copied, truncated = _copy_turn(turn, max_chars)
        kept_reversed.append(copied)
        result_count += len(copied.results)
        truncated_total += truncated

    kept = list(reversed(kept_reversed))
    dropped = sum(len(turn.results) for turn in turns) - result_count
    return kept, dropped, truncated_total


def build_prompt(
    system: str,
    task: str,
    turns: list[Turn],
    *,
    max_context_tokens: int,
) -> Prompt:
    """Assemble the prompt and shrink it until it fits the per-call cap."""
    system_message = {"role": "system", "content": system}
    task_message = {"role": "user", "content": task}

    kept, dropped, truncated = compact_turns(turns)
    while True:
        messages = [system_message, task_message]
        for turn in kept:
            messages.append(turn.assistant)
            messages.extend(turn.results)

        estimated = estimate_messages_tokens(messages, extra_tokens=TOOL_SCHEMA_TOKENS)
        if estimated <= max_context_tokens:
            return Prompt(
                messages=messages,
                estimated_tokens=estimated,
                kept_results=sum(len(turn.results) for turn in kept),
                dropped_results=dropped,
                truncated_results=truncated,
                _limit=max_context_tokens,
            )
        if kept:
            removed = kept.pop(0)
            dropped += len(removed.results)
            continue

        # Last resort: trim the digest tail (candidates) but keep the rules at
        # the top of the task message intact.
        available = (
            max_context_tokens
            - estimate_messages_tokens([system_message], extra_tokens=TOOL_SCHEMA_TOKENS)
            - 32
        )
        chars = max(0, available * 4)
        trimmed = dict(task_message)
        trimmed["content"] = truncate_text(task, chars)
        messages = [system_message, trimmed]
        estimated = estimate_messages_tokens(messages, extra_tokens=TOOL_SCHEMA_TOKENS)
        return Prompt(
            messages=messages,
            estimated_tokens=estimated,
            kept_results=0,
            dropped_results=dropped,
            truncated_results=truncated + 1,
            _limit=max_context_tokens,
        )

"""Deterministic model client for the loop tests: no network, no API key."""

from __future__ import annotations

import json
from typing import Any

from repo_audit.agent.llm import ModelResponse, ToolCall


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ScriptedClient:
    def __init__(
        self,
        responses: list[ModelResponse],
        *,
        clock: FakeClock | None = None,
        advance: float = 0.0,
    ) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.clock = clock
        self.advance = advance

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        timeout: float,
        tool_choice: str | dict[str, Any] = "auto",
    ) -> ModelResponse:
        self.calls.append(
            {
                "messages": messages,
                "tools": tools,
                "timeout": timeout,
                "tool_choice": tool_choice,
            }
        )
        if self.clock is not None and self.advance:
            self.clock.advance(self.advance)
        if not self.responses:
            raise RuntimeError("scripted client has no response left")
        return self.responses.pop(0)


def tool_call(
    name: str,
    arguments: dict[str, Any] | str,
    *,
    id: str = "call_1",
    prompt_tokens: int = 1_200,
    completion_tokens: int = 20,
) -> ModelResponse:
    raw = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return ModelResponse(
        content="",
        tool_calls=(ToolCall(id=id, name=name, arguments=raw),),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        finish_reason="tool_calls",
        model="scripted",
    )


def text(
    content: str,
    *,
    prompt_tokens: int = 1_200,
    completion_tokens: int = 20,
) -> ModelResponse:
    return ModelResponse(
        content=content,
        tool_calls=(),
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        finish_reason="stop",
        model="scripted",
    )

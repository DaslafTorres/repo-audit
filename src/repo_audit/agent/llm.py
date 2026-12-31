"""Model client boundary.

The loop talks to ``LLMClient``, never to Groq directly. Tests use a scripted
client, so the suite never needs an API key or the network. Only ``GroqClient``
imports the SDK.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

from ..config import DEFAULT_MODEL


class LLMError(RuntimeError):
    """A model call failed in a way the loop cannot repair."""


@dataclass(frozen=True)
class ToolCall:
    """One native tool call, before arguments are parsed."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ModelResponse:
    content: str
    tool_calls: tuple[ToolCall, ...]
    prompt_tokens: int | None
    completion_tokens: int | None
    finish_reason: str | None
    model: str


class LLMClient(Protocol):
    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        timeout: float,
        tool_choice: str | dict[str, Any] = "auto",
    ) -> ModelResponse: ...


class GroqClient:
    """Thin, bounded wrapper around the Groq chat-completions API."""

    def __init__(
        self,
        api_key: str,
        *,
        model: str = DEFAULT_MODEL,
        temperature: float = 0.1,
        # A terminal ``submit_findings`` call carries every finding at once, so
        # the completion cap has to fit a full report. Truncation here shows up
        # as a provider 400 (unparseable tool arguments), not as a short answer.
        max_tokens: int = 2048,
        max_retries: int = 2,
    ) -> None:
        if not api_key:
            raise LLMError("GROQ_API_KEY is empty")
        from groq import Groq

        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.max_retries = max(0, max_retries)
        # Retries are handled here so they also count against the wall clock.
        self._client = Groq(api_key=api_key, max_retries=0)

    def complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        *,
        timeout: float,
        tool_choice: str | dict[str, Any] = "auto",
    ) -> ModelResponse:
        import groq

        retryable = (
            groq.APIConnectionError,
            groq.APITimeoutError,
            groq.RateLimitError,
            groq.InternalServerError,
        )
        deadline = time.monotonic() + max(0.0, timeout)
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LLMError("model call exceeded the wall-clock budget")

            try:
                response = self._client.chat.completions.create(
                    model=self.model,
                    messages=messages,  # type: ignore[arg-type]
                    tools=tools,  # type: ignore[arg-type]
                    tool_choice=tool_choice,  # type: ignore[arg-type]
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                    timeout=max(0.1, remaining),
                )
                return _to_model_response(response, self.model)
            except retryable as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                delay = _retry_delay(exc)
                remaining = deadline - time.monotonic()
                if remaining <= delay:
                    break
                time.sleep(delay)
            except Exception as exc:
                raise LLMError(f"{type(exc).__name__}: {exc}") from exc

        detail = f"{type(last_error).__name__}: {last_error}" if last_error else "unknown error"
        raise LLMError(f"model call failed after retries: {detail}")


_RETRY_AFTER = re.compile(r"try again in ([\d.]+)\s*s", re.IGNORECASE)


def _retry_delay(exc: Exception) -> float:
    """Honour the provider's own backoff hint when it gives one.

    Groq's free tier is bounded by tokens per minute, so a 429 usually asks for
    a few seconds. Sleeping less just burns the retry budget and then fails the
    whole audit; sleeping more than ten seconds would eat the wall-clock budget.
    """
    match = _RETRY_AFTER.search(str(exc))
    if match:
        try:
            return min(10.0, max(0.5, float(match.group(1)) + 0.25))
        except ValueError:
            pass
    return 2.0


def _to_model_response(response: Any, requested_model: str) -> ModelResponse:
    message = response.choices[0].message
    calls = message.tool_calls or []
    usage = getattr(response, "usage", None)
    return ModelResponse(
        content=message.content or "",
        tool_calls=tuple(
            ToolCall(
                id=call.id,
                name=call.function.name,
                arguments=call.function.arguments,
            )
            for call in calls
        ),
        prompt_tokens=getattr(usage, "prompt_tokens", None),
        completion_tokens=getattr(usage, "completion_tokens", None),
        finish_reason=getattr(response.choices[0], "finish_reason", None),
        model=getattr(response, "model", requested_model) or requested_model,
    )

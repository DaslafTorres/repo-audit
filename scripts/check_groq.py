"""M0 check: does the configured Groq model return native tool calls?

Run manually (it uses the network and the free tier):

    uv run python scripts/check_groq.py

It reads ``GROQ_API_KEY`` from ``.env`` or the environment and never prints the
key. The loop itself always runs with a mocked client in the test suite.
"""

from __future__ import annotations

import os
import sys
import time

from dotenv import load_dotenv
from groq import Groq

# Llama 3.1/3.3 are enterprise-only on Groq now. These are the free-plan
# models that returned native tool calls during M0.
MODELS = (
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "qwen/qwen3.8-27b",
)

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "file_metadata",
            "description": "Return size and line count for one repository file.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    }
]

MESSAGES = [
    {
        "role": "system",
        "content": (
            "You are a read-only repository auditor. Use the tool to check "
            "README.md before answering. Do not guess."
        ),
    },
    {"role": "user", "content": "Check the metadata for README.md."},
]


def check(model: str, client: Groq) -> bool:
    started = time.monotonic()
    response = client.chat.completions.create(
        model=model,
        messages=MESSAGES,
        tools=TOOLS,
        tool_choice="auto",
        temperature=0,
        max_tokens=200,
        timeout=30,
    )
    elapsed = time.monotonic() - started
    message = response.choices[0].message
    calls = message.tool_calls or []
    usage = response.usage

    print(f"model: {model}")
    print(f"finish_reason: {response.choices[0].finish_reason}")
    print(f"latency_s: {elapsed:.2f}")
    print(f"tool_calls: {len(calls)}")
    for call in calls:
        print(f"  {call.function.name}({call.function.arguments})")
    print(f"prompt_tokens: {getattr(usage, 'prompt_tokens', None)}")
    print(f"completion_tokens: {getattr(usage, 'completion_tokens', None)}")
    if not calls:
        print(f"content: {(message.content or '')[:300]}")
    return bool(calls)


def main() -> int:
    load_dotenv()
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        print(
            "GROQ_API_KEY is not set. Copy .env.example to .env and fill it.",
            file=sys.stderr,
        )
        return 2

    client = Groq(api_key=api_key, max_retries=1)
    for model in MODELS:
        try:
            if check(model, client):
                print(f"OK: {model} returned a native tool call")
                return 0
        except Exception as exc:
            print(f"FAIL: {model}: {type(exc).__name__}: {exc}", file=sys.stderr)

    print("No model returned a native tool call.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())

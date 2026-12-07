"""HTTP surface. Day 1 only exposes health and the access model."""

from __future__ import annotations

from fastapi import FastAPI

from . import __version__
from .config import Budget

app = FastAPI(title="repo-audit", version=__version__)

budget = Budget()


@app.get("/health")
def health() -> dict[str, object]:
    return {"status": "ok", "service": "repo-audit", "version": __version__}


@app.get("/")
def root() -> dict[str, object]:
    return {
        "service": "repo-audit",
        "version": __version__,
        "thesis": "The LLM judges, the code supplies the facts.",
        "mode": "read-only",
        "budget": {
            "tool_calls": budget.max_tool_calls,
            "prompt_tokens": budget.max_prompt_tokens,
            "wall_seconds": budget.max_wall_seconds,
        },
        "access": "recorded replay is public; live audits require an invitation code",
        "status": "day 1: tools and evidence contract",
    }

"""Hard limits for the auditor.

Every number here is a budget, not a suggestion: the agent loop checks them
before each model call and stops cleanly when any of them is exhausted.

There is a single profile on purpose. The demo and the benchmark run with the
same limits, so the published numbers describe exactly what a visitor sees.
"""

from __future__ import annotations

from dataclasses import dataclass

# --- agent budget (free tier) ------------------------------------------------
MAX_TOOL_CALLS = 8
MAX_PROMPT_TOKENS = 12_000
MAX_CONTEXT_TOKENS = 1_800
MAX_WALL_SECONDS = 120

# --- tool output limits ------------------------------------------------------
MAX_READ_LINES = 200
MAX_READ_BYTES = 20_000
MAX_SEARCH_RESULTS = 50
MAX_SEARCH_BYTES = 8 * 1024 * 1024
MAX_TREE_ENTRIES = 500
MAX_SNIPPET_CHARS = 400

# --- snapshot limits ---------------------------------------------------------
MAX_REPO_BYTES = 20 * 1024 * 1024
MAX_REPO_FILES = 2_000
MAX_FILE_BYTES = 512 * 1024

# --- clone limits ------------------------------------------------------------
CLONE_TIMEOUT_SECONDS = 60

# --- evidence ----------------------------------------------------------------
MAX_FINDINGS_PER_SUBMIT = 20


@dataclass(frozen=True)
class Budget:
    """A frozen view of the budget, so a run cannot mutate its own limits."""

    max_tool_calls: int = MAX_TOOL_CALLS
    max_prompt_tokens: int = MAX_PROMPT_TOKENS
    max_context_tokens: int = MAX_CONTEXT_TOKENS
    max_wall_seconds: int = MAX_WALL_SECONDS

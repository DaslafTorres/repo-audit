"""Hard limits for the auditor.

Every number here is a budget, not a suggestion: the agent loop checks them
before each model call and stops cleanly when any of them is exhausted.

There is a single profile on purpose. The demo and the benchmark run with the
same limits, so the published numbers describe exactly what a visitor sees.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

# --- agent budget (free tier) ------------------------------------------------
MAX_TOOL_CALLS = 8
MAX_PROMPT_TOKENS = 12_000
MAX_CONTEXT_TOKENS = 1_800
MAX_WALL_SECONDS = 120
MAX_MODEL_CALLS = 10

# --- model -------------------------------------------------------------------
# Llama 3.1/3.3 are enterprise-only on Groq now: the free plan exposes the
# gpt-oss and qwen models. M0 verified native tool calls on all three.
DEFAULT_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODELS = ("openai/gpt-oss-20b", "qwen/qwen3.8-27b")

# --- prompt compaction -------------------------------------------------------
MAX_RECENT_TOOL_RESULTS = 3
MAX_PROMPT_TOOL_CHARS = 400
MAX_CANDIDATES_IN_PROMPT = 20
MAX_CANDIDATE_DETAILS = 8
# The token estimate is approximate (chars / 4). The API's usage is the final
# authority; this small margin plus a reserve keeps the cumulative cap honest.
TOKEN_ESTIMATE_MARGIN = 1.02
PROMPT_TOKEN_RESERVE = 128
# Measured on openai/gpt-oss-120b with the exact TOOL_SCHEMAS: 602 prompt
# tokens for a 72-token message plus tools, i.e. ~530 tokens of tool schemas.
# Re-measure with scripts/check_groq.py if TOOL_SPECS changes materially.
TOOL_SCHEMA_TOKENS = 560

# --- traces ------------------------------------------------------------------
MAX_TRACE_TEXT_CHARS = 4_000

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
    max_model_calls: int = MAX_MODEL_CALLS


# --- web / access ------------------------------------------------------------
# The SQLite file holds invite hashes, the usage log and the rate-limit counters.
# On Modal it lives on a persistent Volume; locally it is gitignored.
AUDIT_DB_PATH = os.environ.get("AUDIT_DB_PATH", "data/audit.db")
TRACE_DIR = os.environ.get("TRACE_DIR", "runs")
CURATED_TRACE_DIR = os.environ.get("CURATED_TRACE_DIR", "traces")
COOKIE_NAME = "repo_audit_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600
PLAN_TTL_SECONDS = 15 * 60
APPROVAL_TIMEOUT_SECONDS = 10 * 60

# The daily request bucket is the binding Groq limit (100 requests/day). Ten
# audits at ~5 calls each fit; the extra model-call cap leaves room for retries.
MAX_AUDITS_PER_IP_HOUR = 3
MAX_AUDITS_PER_DAY = 10
MAX_DAILY_MODEL_CALLS = 60
MIN_MODEL_CALLS_PER_AUDIT = 3

# Modal volume shared by the web app and the admin script.
MODAL_VOLUME_NAME = "repo-audit-data"
MODAL_MOUNT = "/data"

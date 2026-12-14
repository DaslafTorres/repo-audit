"""The validated output of one audit."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..models import Finding
from .budget import StopReason


class BudgetUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_calls: int
    tool_calls: int
    prompt_tokens: int
    context_peak_tokens: int
    wall_seconds: float
    max_model_calls: int
    max_tool_calls: int
    max_prompt_tokens: int
    max_context_tokens: int
    max_wall_seconds: int


class ScanSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: int
    checks_passed: int
    checks_total: int
    by_severity: dict[str, int] = Field(default_factory=dict)


class RejectedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int | None = None
    path: str | None = None
    reason: str


class AuditReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trace_id: str
    mode: Literal["live", "replay"] = "live"
    source: str
    commit: str | None = None
    files: int
    model: str
    stop_reason: StopReason
    partial: bool
    findings: list[Finding] = Field(default_factory=list)
    rejected: list[RejectedFinding] = Field(default_factory=list)
    submitted: int = 0
    rejected_rate: float = 0.0
    budget: BudgetUsage
    scan: ScanSummary
    summary: str = ""
    duration_seconds: float
    trace_path: str | None = None

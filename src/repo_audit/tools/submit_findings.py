"""submit_findings: the only way a claim becomes a finding."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from ..config import MAX_FINDINGS_PER_SUBMIT
from ..evidence import check_evidence, redact
from ..models import Finding, ToolResult
from ..snapshot import Snapshot
from .base import fail, ok


def _schema_reason(exc: ValidationError) -> str:
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first.get("loc", ())) or "finding"
    message = first.get("msg", "invalid value")
    invalid = first.get("input")
    if invalid is not None and not isinstance(invalid, (dict, list)):
        message = f"{message} (got {invalid!r})"
    return f"{location}: {message}"


def submit_findings(snapshot: Snapshot, *, findings: list[dict[str, Any]]) -> ToolResult:
    if not isinstance(findings, list):
        return fail("submit_findings", "findings must be a list")
    if not findings:
        return fail("submit_findings", "findings must not be empty")
    if len(findings) > MAX_FINDINGS_PER_SUBMIT:
        return fail(
            "submit_findings",
            f"too many findings in one call (max {MAX_FINDINGS_PER_SUBMIT})",
        )

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for index, raw in enumerate(findings):
        try:
            finding = Finding.model_validate(raw)
        except ValidationError as exc:
            rejected.append({"index": index, "reason": _schema_reason(exc)})
            continue

        check = check_evidence(finding, snapshot)
        if not check.ok:
            rejected.append(
                {
                    "index": index,
                    "path": finding.path,
                    "reason": check.reason,
                }
            )
            continue

        reported = finding.model_dump(mode="json")
        reported["snippet"] = redact(finding.snippet)
        accepted.append(
            {
                "index": index,
                "finding": reported,
                "cited_text": check.cited_text,
            }
        )

    return ok(
        "submit_findings",
        {
            "accepted": accepted,
            "rejected": rejected,
            "accepted_count": len(accepted),
            "rejected_count": len(rejected),
        },
    )

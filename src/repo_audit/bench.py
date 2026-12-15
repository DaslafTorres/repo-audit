"""Benchmark arithmetic: ground truth, matching and aggregation.

Pure functions so the benchmark is testable without a model, a network or a
checkout. The matching rule is deliberately mechanical: same file and an
overlapping line range. Anything else (title wording, severity, category) is
reported separately instead of being folded into recall.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Defect:
    """One seeded defect, at a concrete place in one repository."""

    id: str
    repo: str
    kind: str
    category: str
    path: str
    line_start: int
    line_end: int
    snippet: str = ""


@dataclass(frozen=True)
class FindingRef:
    """A finding reduced to what the benchmark compares."""

    repo: str
    category: str
    path: str
    line_start: int
    line_end: int


@dataclass(frozen=True)
class RepoResult:
    """One audit, scanner-only or agent, flattened for aggregation."""

    repo: str
    kind: str
    arm: str
    ok: bool
    stop_reason: str | None = None
    findings: tuple[FindingRef, ...] = ()
    rejected: int = 0
    submitted: int = 0
    model_calls: int = 0
    prompt_tokens: int = 0
    wall_seconds: float = 0.0
    candidates: int = 0
    error: str | None = None
    reported: bool = True
    """True when the audit called ``submit_findings`` at least once.

    An audit that never reported is excluded from the recall denominator and
    published apart: it measures an execution failure, not detection ability.
    """


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start <= b_end and b_start <= a_end


def matches(defect: Defect, finding: FindingRef) -> bool:
    return (
        defect.repo == finding.repo
        and defect.path == finding.path
        and overlaps(defect.line_start, defect.line_end, finding.line_start, finding.line_end)
    )


def finding_key(finding: FindingRef) -> str:
    """Stable key for the adjudication sheet."""
    return (
        f"{finding.repo}|{finding.path}|{finding.line_start}|{finding.line_end}|{finding.category}"
    )


def coverage(defects: Sequence[Defect], findings: Sequence[FindingRef]) -> dict[str, list[int]]:
    """Map each defect id to the indexes of the findings that cite it."""
    result: dict[str, list[int]] = {defect.id: [] for defect in defects}
    for index, finding in enumerate(findings):
        for defect in defects:
            if matches(defect, finding):
                result[defect.id].append(index)
    return result


def evaluate(
    defects: Sequence[Defect],
    results: Sequence[RepoResult],
    *,
    labels: Mapping[str, str] | None = None,
    defect_links: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Aggregate one arm into recall, precision, rejection and cost numbers.

    ``labels`` are the human decisions for findings that did not match the
    ground truth mechanically. ``defect_links`` map such a finding to the
    seeded defect it really is, which is what the post-hoc anchor-adjusted
    recall is computed from. The headline recall never uses them.
    """
    labels = labels or {}
    defect_links = defect_links or {}
    agent_results = [result for result in results if result.arm == "agent"]
    agent_arm = bool(agent_results)
    reported = [result for result in agent_results if result.reported]
    unreported = [result for result in agent_results if not result.reported]

    # Only the repositories whose audit reported enter the recall denominator.
    scope = {result.repo for result in reported} if agent_arm else None
    scoped_defects = [defect for defect in defects if scope is None or defect.repo in scope]
    excluded_defects = [
        defect for defect in defects if scope is not None and defect.repo not in scope
    ]

    findings = [finding for result in results for finding in result.findings]
    covered = coverage(scoped_defects, findings)

    matched_findings = {index for indexes in covered.values() for index in indexes}
    detected = [defect for defect in scoped_defects if covered[defect.id]]

    by_category: dict[str, dict[str, Any]] = {}
    for defect in scoped_defects:
        bucket = by_category.setdefault(defect.category, {"defects": 0, "detected": 0, "kinds": []})
        bucket["defects"] += 1
        bucket["kinds"].append(defect.kind)
        if covered[defect.id]:
            bucket["detected"] += 1
    for bucket in by_category.values():
        bucket["recall"] = _ratio(bucket["detected"], bucket["defects"])

    seeded_findings = [finding for finding in findings if finding.repo in _seeded_repos(defects)]
    matched_seeded = [i for i in matched_findings if findings[i].repo in _seeded_repos(defects)]
    duplicates = max(0, len(matched_seeded) - len(detected))

    category_matches = 0
    for index, finding in enumerate(findings):
        if index not in matched_findings:
            continue
        if any(
            defect.category == finding.category and matches(defect, finding)
            for defect in scoped_defects
        ):
            category_matches += 1

    adjudicable = _adjudicable(defects, findings, matched_findings)
    tp = len(matched_seeded) + sum(1 for key in adjudicable if labels.get(key) == "tp")
    fp = sum(1 for key in adjudicable if labels.get(key) == "fp")
    uncertain = sum(1 for key in adjudicable if labels.get(key) == "uncertain")
    unlabelled = sum(1 for key in adjudicable if key not in labels)

    # Post-hoc, clearly separate from the headline: a finding that the
    # mechanical rule could not match because it cited another line of the
    # same file still detects the defect a human linked it to.
    linked_defects = {
        defect_id
        for key, defect_id in defect_links.items()
        if labels.get(key) == "tp" and defect_id
    }
    anchor_adjusted = sorted({defect.id for defect in detected} | linked_defects)
    anchor_adjusted_scoped = [
        defect for defect in scoped_defects if defect.id in set(anchor_adjusted)
    ]

    submitted = sum(result.submitted for result in results)
    rejected = sum(result.rejected for result in results)
    calls = [result.model_calls for result in agent_results]
    tokens = [result.prompt_tokens for result in agent_results]
    walls = [result.wall_seconds for result in agent_results]

    stop_reasons: dict[str, int] = defaultdict(int)
    for result in agent_results:
        stop_reasons[result.stop_reason or "error"] += 1

    return {
        "runs": {
            "total": len(results),
            "ok": sum(1 for result in results if result.ok),
            "failed": sum(1 for result in results if not result.ok),
            "reported": len(reported),
            "unreported": len(unreported),
        },
        "repos": {
            kind: sum(1 for result in results if result.kind == kind)
            for kind in sorted({result.kind for result in results})
        },
        "recall": {
            "defects": len(scoped_defects),
            "detected": len(detected),
            "value": _ratio(len(detected), len(scoped_defects)),
            "by_category": by_category,
            "excluded_defects": len(excluded_defects),
            "missed": [
                {"id": defect.id, "category": defect.category, "path": defect.path}
                for defect in scoped_defects
                if not covered[defect.id]
            ],
            "anchor_adjusted": {
                "detected": len(anchor_adjusted_scoped),
                "value": _ratio(len(anchor_adjusted_scoped), len(scoped_defects)),
                "note": (
                    "post-hoc: counts defects whose finding the human adjudicated "
                    "as the same defect cited on a different line"
                ),
            },
        },
        "excluded_audits": [
            {
                "repo": result.repo,
                "kind": result.kind,
                "stop_reason": result.stop_reason,
                "model_calls": result.model_calls,
                "prompt_tokens": result.prompt_tokens,
                "wall_seconds": result.wall_seconds,
                "error": result.error,
            }
            for result in sorted(unreported, key=lambda item: item.repo)
        ],
        "findings": {
            "accepted": len(findings),
            "on_seeded": len(seeded_findings),
            "matched": len(matched_seeded),
            "duplicates": duplicates,
            "unmatched": len(seeded_findings) - len(matched_seeded),
            "category_matches": category_matches,
            "category_rate": _ratio(category_matches, len(matched_seeded)),
        },
        "precision": {
            "applicable": agent_arm,
            "adjudicable": len(adjudicable),
            "true_positives": tp,
            "false_positives": fp,
            "uncertain": uncertain,
            "unlabelled": unlabelled,
            "value": _ratio(tp, tp + fp) if agent_arm else None,
        },
        "rejection": {
            "submitted": submitted,
            "rejected": rejected,
            "rate": _ratio(rejected, submitted),
        },
        "cost": {
            "model_calls": sum(calls),
            "prompt_tokens": sum(tokens),
            "wall_seconds": {
                "total": round(sum(walls), 2),
                "p50": _percentile(walls, 50),
                "p95": _percentile(walls, 95),
            },
            "calls": {
                "p50": _percentile(calls, 50),
                "p95": _percentile(calls, 95),
                "max": max(calls) if calls else 0,
            },
            "tokens": {
                "p50": _percentile(tokens, 50),
                "p95": _percentile(tokens, 95),
                "max": max(tokens) if tokens else 0,
            },
        },
        "stop_reasons": dict(sorted(stop_reasons.items())),
        "errors": [
            {"repo": result.repo, "error": result.error} for result in results if not result.ok
        ],
    }


def adjudication_rows(
    defects: Sequence[Defect], results: Sequence[RepoResult]
) -> list[dict[str, Any]]:
    """Every finding a human has to judge: unmatched seeded, and all clean/real."""
    findings = [finding for result in results for finding in result.findings]
    covered = coverage(defects, findings)
    matched = {index for indexes in covered.values() for index in indexes}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, finding in enumerate(findings):
        key = finding_key(finding)
        if key in seen:
            continue
        if index in matched and finding.repo in _seeded_repos(defects):
            continue
        seen.add(key)
        rows.append(
            {
                "key": key,
                "repo": finding.repo,
                "category": finding.category,
                "path": finding.path,
                "line_start": finding.line_start,
                "line_end": finding.line_end,
                "decision": "",
                "reason": "",
            }
        )
    return rows


def _seeded_repos(defects: Sequence[Defect]) -> set[str]:
    return {defect.repo for defect in defects}


def _adjudicable(
    defects: Sequence[Defect],
    findings: Sequence[FindingRef],
    matched: Iterable[int],
) -> list[str]:
    matched_set = set(matched)
    seeded = _seeded_repos(defects)
    keys: list[str] = []
    for index, finding in enumerate(findings):
        if index in matched_set and finding.repo in seeded:
            continue
        keys.append(finding_key(finding))
    return keys


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 4)


def _percentile(values: Sequence[float], percentile: int) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(float(ordered[0]), 2)
    rank = (len(ordered) - 1) * (percentile / 100)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return round(float(ordered[low]), 2)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 2)

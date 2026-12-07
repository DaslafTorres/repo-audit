"""Deterministic scanners: breadth is free, the LLM only goes deep.

Each scanner returns candidates with evidence already attached and checks that
passed. Nothing here calls a model or touches the network.
"""

from __future__ import annotations

from ..models import SEVERITY_ORDER, Severity
from ..snapshot import Snapshot
from . import ci, dependencies, docker, hygiene, license, lockfile, secrets, tests
from .base import Candidate, Check, ScanReport

SCANNERS = (secrets, ci, tests, lockfile, docker, license, hygiene, dependencies)


def run_all(snapshot: Snapshot) -> ScanReport:
    """Run every scanner and merge the results deterministically."""
    merged = ScanReport(scanner="all")
    for module in SCANNERS:
        report = module.scan(snapshot)
        merged.candidates.extend(report.candidates)
        merged.checks.extend(report.checks)

    deduped: dict[tuple[str, str, int], Candidate] = {}
    for candidate in merged.candidates:
        key = (candidate.rule, candidate.path, candidate.line_start)
        deduped.setdefault(key, candidate)

    merged.candidates = sorted(
        deduped.values(),
        key=lambda item: (
            -SEVERITY_ORDER[item.severity_hint],
            item.category.value,
            item.path,
            item.line_start,
        ),
    )
    return merged


def count_by_severity(report: ScanReport) -> dict[str, int]:
    counts = {severity.value: 0 for severity in Severity}
    for candidate in report.candidates:
        counts[candidate.severity_hint.value] += 1
    return counts


__all__ = [
    "SCANNERS",
    "Candidate",
    "Check",
    "ScanReport",
    "count_by_severity",
    "run_all",
]

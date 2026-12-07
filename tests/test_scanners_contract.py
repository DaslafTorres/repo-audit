"""Contract tests that every scanner must satisfy.

These are the guardrails for the thesis: a scanner may be wrong about what
matters, but it may never emit evidence the server cannot verify.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from repo_audit.evidence import check_evidence
from repo_audit.models import SEVERITY_ORDER
from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot
from support.factory import build_clean_repo, build_dirty_repo


@pytest.mark.parametrize("builder", [build_clean_repo, build_dirty_repo])
def test_every_candidate_has_valid_evidence(tmp_path: Path, builder) -> None:
    snapshot = Snapshot(builder(tmp_path / "repo"))
    report = run_all(snapshot)

    for candidate in report.candidates:
        outcome = check_evidence(candidate.to_finding(), snapshot)
        assert outcome.ok, f"{candidate.rule} @ {candidate.path}: {outcome.reason}"


def test_findings_are_sorted_by_severity(tmp_path: Path) -> None:
    report = run_all(Snapshot(build_dirty_repo(tmp_path / "dirty")))
    ranks = [SEVERITY_ORDER[candidate.severity_hint] for candidate in report.candidates]
    assert ranks == sorted(ranks, reverse=True)


def test_scan_is_deterministic(tmp_path: Path) -> None:
    snapshot = Snapshot(build_dirty_repo(tmp_path / "dirty"))
    first = run_all(snapshot).model_dump(mode="json")
    second = run_all(snapshot).model_dump(mode="json")
    assert first == second


def test_no_duplicate_rule_path_line(tmp_path: Path) -> None:
    report = run_all(Snapshot(build_dirty_repo(tmp_path / "dirty")))
    keys = [
        (candidate.rule, candidate.path, candidate.line_start) for candidate in report.candidates
    ]
    assert len(keys) == len(set(keys))

"""Tests for the benchmark aggregation layer.

The numbers in the README come from ``eval/metrics.py``. These tests pin the
parts that would silently change the published result: the adjudication sheet
must survive a regeneration, the summary must publish the excluded audits and
the post-hoc anchor-adjusted recall apart from the headline, and the scanner
arm must never claim an adjudicated precision.
"""

from __future__ import annotations

import csv
from pathlib import Path

from eval import metrics

from repo_audit.bench import Defect, FindingRef, RepoResult

DEFECT = Defect(
    id="seed-01-missing_lock",
    repo="seed-01",
    kind="seeded",
    category="lockfile",
    path="pyproject.toml",
    line_start=1,
    line_end=1,
    snippet="[project]",
)


def _finding(repo: str, path: str, start: int, end: int, category: str) -> FindingRef:
    return FindingRef(
        repo=repo,
        category=category,
        path=path,
        line_start=start,
        line_end=end,
    )


def _agent_result(
    repo: str,
    kind: str,
    findings: tuple[FindingRef, ...],
    *,
    reported: bool = True,
    stop_reason: str = "completed",
) -> RepoResult:
    return RepoResult(
        repo=repo,
        kind=kind,
        arm="agent",
        ok=True,
        stop_reason=stop_reason,
        findings=findings,
        submitted=len(findings) if reported else 0,
        model_calls=3,
        prompt_tokens=1000,
        wall_seconds=1.5,
        reported=reported,
    )


def test_adjudication_decisions_survive_a_regeneration(tmp_path: Path, monkeypatch) -> None:
    sheet = tmp_path / "adjudication.csv"
    monkeypatch.setattr(metrics, "SHEET", sheet)

    results = [
        _agent_result(
            "seed-01",
            "seeded",
            (_finding("seed-01", "pyproject.toml", 7, 10, "lockfile"),),
        ),
        _agent_result(
            "clean-01",
            "clean",
            (_finding("clean-01", ".gitignore", 1, 8, "hygiene"),),
        ),
    ]
    assert metrics.write_sheet(results, [DEFECT]) == 2

    # The human fills the sheet in.
    with sheet.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    for row in rows:
        row["decision"] = "tp"
    with sheet.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=metrics.SHEET_FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    # Regenerating the sheet must not lose the decisions.
    metrics.write_sheet(results, [DEFECT])
    labels = metrics.load_labels()

    assert len(labels) == 2
    assert set(labels.values()) == {"tp"}


def test_summary_publishes_excluded_audits_and_the_post_hoc_recall() -> None:
    results = [
        _agent_result(
            "seed-01",
            "seeded",
            (_finding("seed-01", "pyproject.toml", 7, 10, "lockfile"),),
        ),
        _agent_result(
            "seed-03",
            "seeded",
            (),
            reported=False,
            stop_reason="prompt_tokens_exhausted",
        ),
    ]
    labels = {
        "seed-01|pyproject.toml|7|10|lockfile": "tp",
    }
    links = {
        "seed-01|pyproject.toml|7|10|lockfile": "seed-01-missing_lock",
    }
    summary = metrics.build_summary(results, [DEFECT], labels, links)
    markdown = metrics.render_markdown(summary)
    agent = summary["arms"]["agent"]

    # The headline rule does not match: the finding cites another line.
    assert agent["recall"]["value"] == 0.0
    # The adjudicated link does, and it is published apart, labelled post-hoc.
    assert agent["recall"]["anchor_adjusted"]["value"] == 1.0
    assert "Anchor-adjusted recall (post-hoc" in markdown
    assert "72.2" not in markdown

    # An audit that never reported is excluded and published with its reason.
    assert agent["runs"]["unreported"] == 1
    assert "seed-03" in markdown
    assert "prompt_tokens_exhausted" in markdown
    assert "excluded from the recall denominator" in markdown


def test_scanner_arm_never_claims_an_adjudicated_precision() -> None:
    scanner = RepoResult(
        repo="seed-01",
        kind="seeded",
        arm="scanners",
        ok=True,
        findings=(_finding("seed-01", "pyproject.toml", 1, 1, "lockfile"),),
        candidates=1,
    )
    summary = metrics.build_summary([scanner], [DEFECT], {}, {})
    markdown = metrics.render_markdown(summary)

    assert summary["arms"]["scanners"]["precision"]["applicable"] is False
    assert "not adjudicated (scanner arm)" in markdown


def test_rejection_rate_is_published_even_when_it_is_zero() -> None:
    results = [
        _agent_result(
            "seed-01",
            "seeded",
            (_finding("seed-01", "pyproject.toml", 1, 1, "lockfile"),),
        ),
    ]
    summary = metrics.build_summary(results, [DEFECT], {}, {})
    markdown = metrics.render_markdown(summary)

    assert summary["arms"]["agent"]["rejection"]["rate"] == 0.0
    assert "0.0% (0/1)" in markdown

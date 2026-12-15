from __future__ import annotations

from repo_audit.bench import (
    Defect,
    FindingRef,
    RepoResult,
    adjudication_rows,
    coverage,
    evaluate,
    finding_key,
    matches,
    overlaps,
)


def make_defect(**overrides) -> Defect:
    data = {
        "id": "seed-01-secret",
        "repo": "seed-01",
        "kind": "secret_openai",
        "category": "secrets",
        "path": "src/app/config.py",
        "line_start": 10,
        "line_end": 10,
        "snippet": "OPENAI_API_KEY = ...",
    }
    data.update(overrides)
    return Defect(**data)


def make_finding(**overrides) -> FindingRef:
    data = {
        "repo": "seed-01",
        "category": "secrets",
        "path": "src/app/config.py",
        "line_start": 10,
        "line_end": 10,
    }
    data.update(overrides)
    return FindingRef(**data)


def test_overlap_includes_touching_lines() -> None:
    assert overlaps(5, 6, 6, 7)
    assert overlaps(10, 10, 10, 10)
    assert not overlaps(5, 5, 6, 6)


def test_match_requires_the_same_repo_and_path() -> None:
    defect = make_defect()
    assert matches(defect, make_finding())
    assert not matches(defect, make_finding(path="src/app/main.py"))
    assert not matches(defect, make_finding(repo="clean-01"))
    assert not matches(defect, make_finding(line_start=11, line_end=12))


def test_coverage_maps_every_cited_finding() -> None:
    first = make_defect()
    second = make_defect(
        id="seed-01-docker",
        category="docker",
        path="Dockerfile",
        line_start=1,
        line_end=1,
    )
    findings = [
        make_finding(),
        make_finding(),  # duplicate claim on the same defect
        make_finding(
            repo="seed-01", category="docker", path="Dockerfile", line_start=1, line_end=1
        ),
    ]

    covered = coverage([first, second], findings)

    assert covered[first.id] == [0, 1]
    assert covered[second.id] == [2]


def test_evaluate_counts_a_defect_once_and_flags_duplicates() -> None:
    first = make_defect()
    second = make_defect(
        id="seed-01-docker",
        category="docker",
        path="Dockerfile",
        line_start=1,
        line_end=1,
    )
    findings = [
        make_finding(),
        make_finding(),
        make_finding(category="docker", path="Dockerfile", line_start=1, line_end=1),
    ]
    result = RepoResult(
        repo="seed-01", kind="seeded", arm="agent", ok=True, findings=tuple(findings)
    )

    summary = evaluate([first, second], [result])

    assert summary["recall"]["detected"] == 2
    assert summary["recall"]["value"] == 1.0
    assert summary["findings"]["matched"] == 3
    assert summary["findings"]["duplicates"] == 1
    assert summary["findings"]["category_rate"] == 1.0


def test_evaluate_uses_labels_for_unmatched_findings() -> None:
    defect = make_defect()
    results = [
        RepoResult(
            repo="seed-01",
            kind="seeded",
            arm="agent",
            ok=True,
            findings=(
                make_finding(),
                make_finding(path="README.md", line_start=1, line_end=1),
                make_finding(path="pyproject.toml", line_start=3, line_end=3),
            ),
        )
    ]
    labels = {
        finding_key(make_finding(path="README.md", line_start=1, line_end=1)): "tp",
        finding_key(make_finding(path="pyproject.toml", line_start=3, line_end=3)): "fp",
    }

    summary = evaluate([defect], results, labels=labels)

    assert summary["precision"]["true_positives"] == 2
    assert summary["precision"]["false_positives"] == 1
    assert summary["precision"]["value"] == 0.6667
    assert summary["precision"]["unlabelled"] == 0


def test_uncertain_labels_are_reported_but_not_in_precision() -> None:
    results = [
        RepoResult(
            repo="clean-01",
            kind="clean",
            arm="agent",
            ok=True,
            findings=(make_finding(repo="clean-01"),),
        )
    ]
    labels = {finding_key(make_finding(repo="clean-01")): "uncertain"}

    summary = evaluate([], results, labels=labels)

    assert summary["precision"]["uncertain"] == 1
    assert summary["precision"]["value"] is None
    assert summary["precision"]["unlabelled"] == 0


def test_clean_repo_findings_always_need_a_label() -> None:
    defect = make_defect()
    results = [
        RepoResult(
            repo="clean-01",
            kind="clean",
            arm="agent",
            ok=True,
            findings=(make_finding(repo="clean-01"),),
        )
    ]

    summary = evaluate([defect], results)

    assert summary["findings"]["matched"] == 0
    assert summary["precision"]["adjudicable"] == 1
    assert summary["precision"]["unlabelled"] == 1


def test_adjudication_rows_skip_matched_seeded_findings() -> None:
    defect = make_defect()
    matched = make_finding()
    stray = make_finding(path="README.md", line_start=1, line_end=1)
    results = [
        RepoResult(
            repo="seed-01",
            kind="seeded",
            arm="agent",
            ok=True,
            findings=(matched, stray),
        )
    ]

    rows = adjudication_rows([defect], results)

    assert [row["path"] for row in rows] == ["README.md"]
    assert rows[0]["decision"] == ""


def test_finding_key_is_stable_and_complete() -> None:
    finding = make_finding()
    assert finding_key(finding) == "seed-01|src/app/config.py|10|10|secrets"


def test_failed_runs_are_reported_separately() -> None:
    results = [
        RepoResult(repo="seed-01", kind="seeded", arm="agent", ok=False, error="quota"),
        RepoResult(repo="seed-02", kind="seeded", arm="agent", ok=True),
    ]

    summary = evaluate([], results)

    assert summary["runs"]["total"] == 2
    assert summary["runs"]["ok"] == 1
    assert summary["runs"]["failed"] == 1
    assert summary["errors"] == [{"repo": "seed-01", "error": "quota"}]


def test_audit_without_submit_is_excluded_from_the_denominator() -> None:
    detected = make_defect()
    missed = make_defect(
        id="seed-02-secret",
        repo="seed-02",
        category="secrets",
        path="src/app/config.py",
        line_start=4,
        line_end=4,
    )
    results = [
        RepoResult(
            repo="seed-01",
            kind="seeded",
            arm="agent",
            ok=True,
            stop_reason="completed",
            findings=(make_finding(),),
            submitted=1,
            reported=True,
        ),
        RepoResult(
            repo="seed-02",
            kind="seeded",
            arm="agent",
            ok=True,
            stop_reason="prompt_tokens_exhausted",
            model_calls=7,
            prompt_tokens=10_561,
            reported=False,
        ),
    ]

    summary = evaluate([detected, missed], results)

    assert summary["recall"]["defects"] == 1
    assert summary["recall"]["detected"] == 1
    assert summary["recall"]["value"] == 1.0
    assert summary["recall"]["excluded_defects"] == 1
    assert summary["runs"]["reported"] == 1
    assert summary["runs"]["unreported"] == 1
    assert summary["excluded_audits"] == [
        {
            "repo": "seed-02",
            "kind": "seeded",
            "stop_reason": "prompt_tokens_exhausted",
            "model_calls": 7,
            "prompt_tokens": 10_561,
            "wall_seconds": 0.0,
            "error": None,
        }
    ]


def test_scanner_arm_keeps_every_defect_in_scope() -> None:
    defect = make_defect()
    results = [
        RepoResult(
            repo="seed-01",
            kind="seeded",
            arm="scanners",
            ok=True,
            findings=(make_finding(),),
        )
    ]

    summary = evaluate([defect], results)

    assert summary["recall"]["defects"] == 1
    assert summary["recall"]["excluded_defects"] == 0
    assert summary["excluded_audits"] == []


def test_anchor_adjusted_recall_is_reported_apart() -> None:
    detected = make_defect()
    other_anchor = make_defect(
        id="seed-02-secret",
        repo="seed-02",
        category="secrets",
        path="src/app/config.py",
        line_start=4,
        line_end=4,
    )
    stray = make_finding(path="pyproject.toml", line_start=7, line_end=10)
    results = [
        RepoResult(
            repo="seed-01",
            kind="seeded",
            arm="agent",
            ok=True,
            stop_reason="completed",
            findings=(make_finding(),),
            submitted=1,
        ),
        RepoResult(
            repo="seed-02",
            kind="seeded",
            arm="agent",
            ok=True,
            stop_reason="completed",
            findings=(stray,),
            submitted=1,
        ),
    ]
    labels = {finding_key(stray): "tp"}
    links = {finding_key(stray): "seed-02-secret"}

    summary = evaluate([detected, other_anchor], results, labels=labels, defect_links=links)

    assert summary["recall"]["value"] == 0.5
    assert summary["recall"]["anchor_adjusted"]["detected"] == 2
    assert summary["recall"]["anchor_adjusted"]["value"] == 1.0


def test_anchor_adjusted_ignores_unlabelled_links() -> None:
    defect = make_defect(id="seed-02-secret", repo="seed-02")
    stray = make_finding(repo="seed-02", path="pyproject.toml", line_start=7, line_end=10)
    results = [
        RepoResult(
            repo="seed-02",
            kind="seeded",
            arm="agent",
            ok=True,
            stop_reason="completed",
            findings=(stray,),
            submitted=1,
        )
    ]

    summary = evaluate(
        [defect],
        results,
        defect_links={finding_key(stray): "seed-02-secret"},
    )

    assert summary["recall"]["anchor_adjusted"]["detected"] == 0

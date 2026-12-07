"""CI: does a workflow exist, does it run on pull requests, does it run tests,
and are its actions pinned?"""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Candidate,
    Check,
    ScanReport,
    absence_candidate,
    glob_paths,
    line_candidate,
    read_lines,
)

WORKFLOW_GLOBS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
USES_RE = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)")
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REF_RE = re.compile(r"^(?P<action>[^@]+)@(?P<ref>.+)$")
MAJOR_RE = re.compile(r"^v(?P<major>\d+)(?:\.\d+)*$")
TEST_COMMAND_RE = re.compile(
    r"\b(pytest|unittest|tox|nox|npm (?:run )?test|yarn test|pnpm test|"
    r"go test|cargo test|mvn test|gradle test|make test)\b",
    re.IGNORECASE,
)
PR_TRIGGER_RE = re.compile(r"^\s*pull_request\s*:", re.IGNORECASE)
PR_TARGET_RE = re.compile(r"^\s*pull_request_target\s*:", re.IGNORECASE)

# Only actions whose latest major version has been verified.
LATEST_MAJOR = {
    "actions/checkout": 7,
    "astral-sh/setup-uv": 10,
}


def scan(snapshot: Snapshot) -> ScanReport:
    paths = glob_paths(snapshot, *WORKFLOW_GLOBS)
    if not paths:
        candidate = absence_candidate(
            snapshot,
            rule="ci.no_workflow",
            category=Category.CI,
            severity=Severity.MEDIUM,
            title="No CI workflow",
            why="There is no .github/workflows file, so nothing runs automatically on changes.",
            recommendation="Add a workflow that runs lint and tests on pull requests.",
        )
        return ScanReport(
            scanner="ci",
            candidates=[candidate] if candidate else [],
            checks=[
                Check(rule="ci.workflow_present", passed=False, detail="no workflow files"),
                Check(rule="ci.runs_on_pr", passed=False, detail="not applicable"),
                Check(rule="ci.runs_tests", passed=False, detail="not applicable"),
            ],
        )

    candidates: list[Candidate] = []
    runs_on_pr = False
    runs_tests = False
    unpinned: dict[str, tuple[str, int]] = {}
    outdated: set[str] = set()

    for path in paths:
        lines = read_lines(snapshot, path) or []
        for number, line in enumerate(lines, start=1):
            if PR_TRIGGER_RE.match(line):
                runs_on_pr = True

            if PR_TARGET_RE.match(line):
                candidate = line_candidate(
                    snapshot,
                    path,
                    number,
                    rule="ci.pull_request_target",
                    category=Category.CI,
                    severity=Severity.HIGH,
                    title="Workflow uses pull_request_target",
                    why=(
                        "This trigger runs with repository secrets. Combined with checking out "
                        "the pull request head it allows code from a fork to execute privileged."
                    ),
                    recommendation=(
                        "Use pull_request, or never check out fork code under pull_request_target."
                    ),
                )
                if candidate is not None:
                    candidates.append(candidate)

            if TEST_COMMAND_RE.search(line):
                runs_tests = True

            uses = USES_RE.match(line)
            if uses is None:
                continue
            reference = uses.group(1)
            parsed = REF_RE.match(reference)
            if parsed is None:
                continue
            action, ref = parsed.group("action"), parsed.group("ref")
            if SHA_RE.match(ref):
                continue

            if action not in unpinned:
                unpinned[action] = (path, number)

            major = MAJOR_RE.match(ref)
            latest = LATEST_MAJOR.get(action)
            is_outdated = (
                major is not None
                and latest is not None
                and int(major.group("major")) < latest
                and action not in outdated
            )
            if is_outdated:
                outdated.add(action)
                candidate = line_candidate(
                    snapshot,
                    path,
                    number,
                    rule="ci.outdated_action",
                    category=Category.CI,
                    severity=Severity.MEDIUM,
                    title=f"Outdated action major version: {action}@{ref}",
                    why=f"The current major version is v{latest}.",
                    recommendation=f"Upgrade to {action}@v{latest} and pin it by commit SHA.",
                )
                if candidate is not None:
                    candidates.append(candidate)

    for action, (path, number) in sorted(unpinned.items()):
        candidate = line_candidate(
            snapshot,
            path,
            number,
            rule="ci.action_not_pinned",
            category=Category.CI,
            severity=Severity.LOW,
            title=f"Action not pinned by commit SHA: {action}",
            why="A mutable tag can be retargeted; a commit SHA cannot.",
            recommendation="Pin the action to a full 40-character commit SHA.",
            confidence=0.9,
        )
        if candidate is not None:
            candidates.append(candidate)

    if not runs_on_pr:
        first = paths[0]
        candidate = line_candidate(
            snapshot,
            first,
            1,
            rule="ci.no_pull_request_trigger",
            category=Category.CI,
            severity=Severity.LOW,
            title="CI does not run on pull requests",
            why="Without a pull_request trigger, changes are merged without automated checks.",
            recommendation="Add 'pull_request:' to the workflow triggers.",
        )
        if candidate is not None:
            candidates.append(candidate)

    if not runs_tests:
        first = paths[0]
        candidate = line_candidate(
            snapshot,
            first,
            1,
            rule="ci.no_test_step",
            category=Category.CI,
            severity=Severity.MEDIUM,
            title="CI does not appear to run tests",
            why=(
                "No test command (pytest, npm test, go test, cargo test...) "
                "was found in the workflows."
            ),
            recommendation="Add a step that runs the test suite.",
        )
        if candidate is not None:
            candidates.append(candidate)

    checks = [
        Check(rule="ci.workflow_present", passed=True, detail=f"{len(paths)} workflow file(s)"),
        Check(rule="ci.runs_on_pr", passed=runs_on_pr, detail="pull_request trigger present"),
        Check(rule="ci.runs_tests", passed=runs_tests, detail="test command found"),
        Check(
            rule="ci.actions_pinned_by_sha",
            passed=not unpinned,
            detail=f"{len(unpinned)} action(s) use tags instead of SHAs",
        ),
    ]
    return ScanReport(scanner="ci", candidates=candidates, checks=checks)

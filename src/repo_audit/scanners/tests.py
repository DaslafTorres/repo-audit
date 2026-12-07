"""Tests: is there a suite, and does anything declare how to run it?"""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Check,
    ScanReport,
    absence_candidate,
    line_candidate,
    read_text,
)

TEST_PATH_RE = re.compile(
    r"(^|/)(tests?|__tests__|spec)/"
    r"|(^|/)test_[^/]+\.py$"
    r"|_test\.(py|go|rb)$"
    r"|\.(test|spec)\.(js|jsx|ts|tsx)$"
    r"|(^|/)conftest\.py$"
)
SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".rb", ".java", ".kt"}
TEST_COMMAND_RE = re.compile(
    r"\b(pytest|unittest|tox|nox|npm (?:run )?test|yarn test|pnpm test|"
    r"go test|cargo test|mvn test|gradle test|make test)\b",
    re.IGNORECASE,
)
MANIFESTS = ("pyproject.toml", "package.json", "Makefile", "tox.ini", "setup.cfg", "justfile")


def _suffix(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return f".{name.rsplit('.', 1)[-1]}" if "." in name else ""


def _declared_test_command(snapshot: Snapshot) -> bool:
    for manifest in MANIFESTS:
        text = read_text(snapshot, manifest)
        if text and TEST_COMMAND_RE.search(text):
            return True
    return False


def scan(snapshot: Snapshot) -> ScanReport:
    committed = [entry.path for entry in snapshot.committed_files()]
    test_files = [path for path in committed if TEST_PATH_RE.search(path)]
    source_files = [
        path
        for path in committed
        if _suffix(path) in SOURCE_SUFFIXES and not TEST_PATH_RE.search(path)
    ]
    has_command = _declared_test_command(snapshot)

    candidates = []

    if source_files and not test_files:
        candidate = absence_candidate(
            snapshot,
            rule="tests.none",
            category=Category.TESTS,
            severity=Severity.HIGH,
            title="No tests",
            why=(
                f"{len(source_files)} source file(s) and no test file or test directory. "
                "There is nothing to catch a regression."
            ),
            recommendation="Add a test suite and a command that runs it in CI.",
        )
        if candidate is not None:
            candidates.append(candidate)
    elif test_files and not has_command:
        candidate = line_candidate(
            snapshot,
            test_files[0],
            1,
            rule="tests.no_command",
            category=Category.TESTS,
            severity=Severity.LOW,
            title="Tests exist but no test command is declared",
            why="Nothing documents how to run the suite, which makes CI and contributors guess.",
            recommendation=(
                "Declare the test command in the manifest (pytest, npm test, make test)."
            ),
        )
        if candidate is not None:
            candidates.append(candidate)
    elif source_files and test_files:
        ratio = len(test_files) / len(source_files)
        if ratio < 0.1:
            candidate = line_candidate(
                snapshot,
                test_files[0],
                1,
                rule="tests.low_ratio",
                category=Category.TESTS,
                severity=Severity.LOW,
                title="Very few test files for the size of the codebase",
                why=f"{len(test_files)} test file(s) for {len(source_files)} source file(s).",
                recommendation="Add tests around the highest-risk modules first.",
                confidence=0.6,
            )
            if candidate is not None:
                candidates.append(candidate)

    checks = [
        Check(
            rule="tests.present", passed=bool(test_files), detail=f"{len(test_files)} test file(s)"
        ),
        Check(
            rule="tests.command_declared",
            passed=has_command,
            detail="test command found in a manifest" if has_command else "no test command found",
        ),
    ]
    return ScanReport(scanner="tests", candidates=candidates, checks=checks)

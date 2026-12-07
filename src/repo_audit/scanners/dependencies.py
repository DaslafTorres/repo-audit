"""Dependencies: unbounded ranges and unversioned sources.

A lockfile makes ranges reproducible, so ranges are only reported when nothing
pins them.
"""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Check,
    ScanReport,
    line_candidate,
    read_lines,
    read_text,
)
from .lockfile import locked_manifests

DEP_LINE = re.compile(r"^\s*[\"']([^\"']+)[\"']\s*,?\s*$")
DEPS_OPEN = re.compile(r"^\s*dependencies\s*=\s*\[")
GIT_DEP = re.compile(r"(git\+|github:|git@|git://|https?://)")


def _pyproject_dependencies(lines: list[str]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    inside = False
    for number, line in enumerate(lines, start=1):
        if DEPS_OPEN.match(line):
            inside = True
            continue
        if not inside:
            continue
        if line.strip().startswith("]"):
            break
        match = DEP_LINE.match(line)
        if match:
            found.append((number, match.group(1)))
    return found


def _has_upper_bound(spec: str) -> bool:
    body = spec.split(";", 1)[0]
    if "==" in body or "~=" in body:
        return True
    return "<" in body


def _is_unbounded(spec: str) -> bool:
    body = spec.split(";", 1)[0].strip()
    if "==" in body or "~=" in body:
        return False
    if "@" in body:
        return False
    return ">=" in body or ">" in body


def scan(snapshot: Snapshot) -> ScanReport:
    manifests = locked_manifests(snapshot)
    locked = any(lock is not None for lock in manifests.values())
    candidates = []
    checks = []

    pyproject = read_lines(snapshot, "pyproject.toml")
    if pyproject is not None:
        deps = _pyproject_dependencies(pyproject)
        risky = [(number, spec) for number, spec in deps if _is_unbounded(spec)]
        checks.append(
            Check(
                rule="dependencies.pyproject_parsed",
                passed=True,
                detail=f"{len(deps)} direct dependency line(s)",
            )
        )
        if locked:
            checks.append(
                Check(
                    rule="dependencies.pyproject_reproducible",
                    passed=True,
                    detail="a lockfile pins the resolved versions",
                )
            )
        else:
            checks.append(
                Check(
                    rule="dependencies.pyproject_reproducible",
                    passed=not risky,
                    detail=f"{len(risky)} range(s) without an upper bound",
                )
            )
            for number, spec in risky[:3]:
                candidate = line_candidate(
                    snapshot,
                    "pyproject.toml",
                    number,
                    rule="dependencies.unbounded_range",
                    category=Category.DEPENDENCIES,
                    severity=Severity.LOW,
                    title="Dependency without an upper bound",
                    why=f"'{spec}' can resolve to a breaking major version on the next install.",
                    recommendation="Add an upper bound, or commit a lockfile that pins it.",
                )
                if candidate is not None:
                    candidates.append(candidate)

    requirements = read_lines(snapshot, "requirements.txt")
    if requirements is not None:
        unpinned = [
            number
            for number, line in enumerate(requirements, start=1)
            if line.strip()
            and not line.strip().startswith(("#", "-"))
            and "==" not in line
            and not GIT_DEP.search(line)
        ]
        checks.append(
            Check(
                rule="dependencies.requirements_pinned",
                passed=not unpinned,
                detail=f"{len(unpinned)} unpinned requirement(s)",
            )
        )
        for number in unpinned[:3]:
            candidate = line_candidate(
                snapshot,
                "requirements.txt",
                number,
                rule="dependencies.requirements_unpinned",
                category=Category.DEPENDENCIES,
                severity=Severity.MEDIUM,
                title="Requirement is not pinned",
                why="An unpinned requirement in requirements.txt is resolved at install time.",
                recommendation="Pin it with '==' or generate a lockfile.",
            )
            if candidate is not None:
                candidates.append(candidate)

    package = read_text(snapshot, "package.json")
    if package is not None and not any(
        snapshot.get(name) for name in ("package-lock.json", "yarn.lock", "pnpm-lock.yaml")
    ):
        matches = list(re.finditer(r"\"([^\"]+)\"\s*:\s*\"(\^|~)([^\"]+)\"", package))
        checks.append(
            Check(
                rule="dependencies.npm_ranges",
                passed=not matches,
                detail=f"{len(matches)} range(s) without a lockfile",
            )
        )
        line_count = len(package.splitlines())
        for match in matches[:3]:
            line_number = package.count("\n", 0, match.start()) + 1
            if line_number > line_count:
                continue
            candidate = line_candidate(
                snapshot,
                "package.json",
                line_number,
                rule="dependencies.npm_range_without_lock",
                category=Category.DEPENDENCIES,
                severity=Severity.LOW,
                title="npm dependency range without a lockfile",
                why=f"'{match.group(1)}' uses a range and nothing pins the resolved version.",
                recommendation="Commit package-lock.json, yarn.lock or pnpm-lock.yaml.",
            )
            if candidate is not None:
                candidates.append(candidate)

    # Only dependency lines count, not arbitrary URLs in metadata or docs.
    dependency_lines: list[tuple[str, int, str]] = []
    pyproject_lines = read_lines(snapshot, "pyproject.toml")
    if pyproject_lines is not None:
        dependency_lines.extend(
            ("pyproject.toml", number, spec)
            for number, spec in _pyproject_dependencies(pyproject_lines)
        )
    requirements_lines = read_lines(snapshot, "requirements.txt")
    if requirements_lines is not None:
        dependency_lines.extend(
            ("requirements.txt", number, line)
            for number, line in enumerate(requirements_lines, start=1)
            if line.strip() and not line.strip().startswith(("#", "-"))
        )
    package_lines = read_lines(snapshot, "package.json")
    if package_lines is not None:
        dependency_lines.extend(
            ("package.json", number, line)
            for number, line in enumerate(package_lines, start=1)
            if '"' in line and ":" in line
        )

    for manifest, number, line in dependency_lines:
        if not GIT_DEP.search(line):
            continue
        candidate = line_candidate(
            snapshot,
            manifest,
            number,
            rule="dependencies.unversioned_source",
            category=Category.DEPENDENCIES,
            severity=Severity.MEDIUM,
            title="Dependency installed from a URL or git reference",
            why=("A branch or URL can change under the project; the build is not reproducible."),
            recommendation="Pin the dependency to a release or a commit SHA.",
            confidence=0.8,
        )
        if candidate is not None:
            candidates.append(candidate)

    if not checks:
        checks.append(
            Check(
                rule="dependencies.manifest_present", passed=False, detail="no recognised manifest"
            )
        )

    return ScanReport(scanner="dependencies", candidates=candidates, checks=checks)

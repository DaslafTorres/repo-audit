"""Lockfiles: a manifest without a lock is an unpinned build."""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import Check, ScanReport, line_candidate, read_lines

LOCK_MAP: dict[str, tuple[str, ...]] = {
    "pyproject.toml": ("uv.lock", "poetry.lock", "Pipfile.lock"),
    "package.json": ("package-lock.json", "yarn.lock", "pnpm-lock.yaml"),
    "Cargo.toml": ("Cargo.lock",),
    "go.mod": ("go.sum",),
    "Gemfile": ("Gemfile.lock",),
    "composer.json": ("composer.lock",),
}

INTERESTING = re.compile(
    r"(?i)^\s*(dependencies|devDependencies|\[project\]|\[tool\.poetry|require\b|\"dependencies\")"
)


def locked_manifests(snapshot: Snapshot) -> dict[str, str | None]:
    """Map each manifest present at the root to the lockfile that covers it, if any."""
    result: dict[str, str | None] = {}
    for manifest, locks in LOCK_MAP.items():
        if snapshot.get(manifest) is None:
            continue
        found = next((lock for lock in locks if snapshot.get(lock) is not None), None)
        result[manifest] = found
    return result


def _manifest_anchor_line(lines: list[str]) -> int:
    for number, line in enumerate(lines, start=1):
        if INTERESTING.search(line):
            return number
    return 1


def scan(snapshot: Snapshot) -> ScanReport:
    manifests = locked_manifests(snapshot)
    candidates = []
    checks = []

    if not manifests:
        orphan = next(
            (name for locks in LOCK_MAP.values() for name in locks if snapshot.get(name)),
            None,
        )
        if orphan is None:
            return ScanReport(
                scanner="lockfile",
                checks=[
                    Check(
                        rule="lockfile.manifest_present",
                        passed=False,
                        detail="no known manifest",
                    )
                ],
            )
        candidate = line_candidate(
            snapshot,
            orphan,
            1,
            rule="lockfile.orphan",
            category=Category.LOCKFILE,
            severity=Severity.LOW,
            title=f"Lockfile without a manifest: {orphan}",
            why="A lockfile with no manifest is usually a leftover and can mislead tooling.",
            recommendation="Remove the orphan lockfile or restore the manifest it belongs to.",
            confidence=0.6,
        )
        return ScanReport(
            scanner="lockfile",
            candidates=[candidate] if candidate else [],
            checks=[Check(rule="lockfile.orphan", passed=bool(candidate), detail=orphan)],
        )

    for manifest, lock in manifests.items():
        if lock is not None:
            checks.append(
                Check(rule=f"lockfile.{manifest}", passed=True, detail=f"locked by {lock}")
            )
            continue

        lines = read_lines(snapshot, manifest) or []
        number = _manifest_anchor_line(lines)
        options = ", ".join(LOCK_MAP[manifest])
        candidate = line_candidate(
            snapshot,
            manifest,
            number,
            rule=f"lockfile.{manifest}.unlocked",
            category=Category.LOCKFILE,
            severity=Severity.MEDIUM,
            title=f"{manifest} has no lockfile",
            why=(
                "The manifest declares dependencies but no lockfile pins their resolved "
                f"versions ({options}). Builds are not reproducible."
            ),
            recommendation=f"Commit one of: {options}.",
        )
        if candidate is not None:
            candidates.append(candidate)
        checks.append(
            Check(rule=f"lockfile.{manifest}", passed=False, detail="no matching lockfile")
        )

    # If the repository has no manifest at all but does have a lockfile, it was
    # handled above; nothing left to check here.

    return ScanReport(scanner="lockfile", candidates=candidates, checks=checks)

"""Hygiene: files that should not be in version control, and files that must be."""

from __future__ import annotations

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Candidate,
    Check,
    ScanReport,
    absence_candidate,
    has_file,
    head_candidate,
    line_candidate,
    read_text,
)

ENV_SUFFIXES = (".example", ".sample", ".template", ".dist", ".test")
GENERATED_DIRS = (
    "__pycache__/",
    ".pytest_cache/",
    ".ruff_cache/",
    ".mypy_cache/",
    ".tox/",
    ".venv/",
    "node_modules/",
    "coverage/",
    ".idea/",
)
OS_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
LOCKFILE_NAMES = {
    "uv.lock",
    "poetry.lock",
    "Pipfile.lock",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "go.sum",
    "composer.lock",
    "Gemfile.lock",
}
LARGE_FILE_BYTES = 1024 * 1024


def _is_env_file(path: str) -> bool:
    name = path.rsplit("/", 1)[-1]
    if not name.startswith(".env"):
        return False
    return not name.endswith(ENV_SUFFIXES)


def scan(snapshot: Snapshot) -> ScanReport:
    candidates: list[Candidate] = []
    committed = snapshot.committed_files()
    committed_paths = {entry.path for entry in committed}

    env_files = sorted(path for path in committed_paths if _is_env_file(path))
    for path in env_files:
        candidate = line_candidate(
            snapshot,
            path,
            1,
            rule="hygiene.env_committed",
            category=Category.HYGIENE,
            severity=Severity.CRITICAL,
            title="Environment file committed to the repository",
            why="A .env file is versioned; it usually contains live credentials.",
            recommendation=(
                "Remove it from history, rotate every value, and keep only a .env.example."
            ),
        )
        if candidate is not None:
            candidates.append(candidate)

    gitignore = read_text(snapshot, ".gitignore")
    if gitignore is None:
        candidate = absence_candidate(
            snapshot,
            rule="hygiene.no_gitignore",
            category=Category.HYGIENE,
            severity=Severity.MEDIUM,
            title="No .gitignore",
            why="Without a .gitignore, local artifacts and secrets are easy to commit by accident.",
            recommendation="Add a .gitignore that covers .env, virtualenvs and caches.",
        )
        if candidate is not None:
            candidates.append(candidate)
    elif ".env" not in gitignore:
        candidate = line_candidate(
            snapshot,
            ".gitignore",
            1,
            rule="hygiene.env_not_ignored",
            category=Category.HYGIENE,
            severity=Severity.MEDIUM,
            title=".gitignore does not ignore .env",
            why=(
                "The ignore file exists but does not mention .env, "
                "so a local secrets file can be committed."
            ),
            recommendation="Add '.env' and '.env.*' (keeping '!.env.example') to .gitignore.",
        )
        if candidate is not None:
            candidates.append(candidate)

    if not has_file(snapshot, "README", "README.*", "README.md", "*/README.md"):
        candidate = absence_candidate(
            snapshot,
            rule="hygiene.no_readme",
            category=Category.HYGIENE,
            severity=Severity.MEDIUM,
            title="No README",
            why="A repository without a README has no documented purpose, setup or usage.",
            recommendation="Add a README with what the project does and how to run it.",
        )
        if candidate is not None:
            candidates.append(candidate)

    for directory in GENERATED_DIRS:
        matches = sorted(path for path in committed_paths if directory in f"/{path}")
        if not matches:
            continue
        candidate = line_candidate(
            snapshot,
            matches[0],
            1,
            rule="hygiene.generated_dir_committed",
            category=Category.HYGIENE,
            severity=Severity.MEDIUM,
            title=f"Generated directory committed: {directory.rstrip('/')}",
            why=f"{len(matches)} file(s) under {directory} are versioned.",
            recommendation="Remove the directory from git and add it to .gitignore.",
        )
        if candidate is not None:
            candidates.append(candidate)

    for path in sorted(committed_paths):
        name = path.rsplit("/", 1)[-1]
        if name not in OS_FILES:
            continue
        candidate = line_candidate(
            snapshot,
            path,
            1,
            rule="hygiene.os_file_committed",
            category=Category.HYGIENE,
            severity=Severity.LOW,
            title=f"Editor or OS file committed: {name}",
            why="Local editor and operating-system files do not belong in the repository.",
            recommendation="Remove the file and add it to .gitignore.",
        )
        if candidate is not None:
            candidates.append(candidate)

    large = [
        entry
        for entry in committed
        if entry.size > LARGE_FILE_BYTES and entry.path.rsplit("/", 1)[-1] not in LOCKFILE_NAMES
    ]
    for entry in sorted(large, key=lambda item: item.size, reverse=True)[:3]:
        candidate = head_candidate(
            snapshot,
            entry.path,
            rule="hygiene.large_file",
            category=Category.HYGIENE,
            severity=Severity.LOW,
            title=f"Large file committed ({entry.size // 1024} KB)",
            why="Large binary or generated files bloat the repository and slow every clone.",
            recommendation="Move the file to release artifacts or Git LFS, or remove it.",
            confidence=0.8,
        )
        if candidate is not None:
            candidates.append(candidate)

    checks = [
        Check(
            rule="hygiene.no_env_committed",
            passed=not env_files,
            detail="no .env file is versioned"
            if not env_files
            else f"{len(env_files)} env file(s)",
        ),
        Check(
            rule="hygiene.gitignore_present",
            passed=gitignore is not None,
            detail=".gitignore present" if gitignore is not None else "no .gitignore",
        ),
        Check(
            rule="hygiene.readme_present",
            passed=has_file(snapshot, "README", "README.*", "README.md", "*/README.md"),
            detail="README present",
        ),
    ]
    return ScanReport(scanner="hygiene", candidates=candidates, checks=checks)

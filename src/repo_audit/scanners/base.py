"""Shared vocabulary for the deterministic scanners.

A scanner never decides. It emits ``Candidate`` objects whose evidence already
matches the snapshot, plus ``Check`` objects recording what passed. The agent
triages; the server still validates every accepted finding.

Invariant: for every candidate, ``candidate.to_finding()`` must pass
``check_evidence()``. Tests enforce this across all fixtures.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Iterator

from pydantic import BaseModel, ConfigDict, Field

from ..config import MAX_FILE_BYTES, MAX_SNIPPET_CHARS
from ..errors import RepoAuditError
from ..models import Category, Finding, Severity
from ..snapshot import Snapshot

ANCHOR_CANDIDATES = (
    "README.md",
    "README.rst",
    "README",
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "composer.json",
    "Gemfile",
)


class Candidate(BaseModel):
    """A suspicion with evidence, not a verdict."""

    model_config = ConfigDict(frozen=True)

    rule: str
    category: Category
    severity_hint: Severity
    title: str
    path: str
    line_start: int
    line_end: int
    snippet: str
    why: str
    recommendation: str
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)

    def to_finding(self) -> Finding:
        return Finding(
            category=self.category,
            severity=self.severity_hint,
            title=self.title,
            path=self.path,
            line_start=self.line_start,
            line_end=self.line_end,
            snippet=self.snippet,
            recommendation=self.recommendation,
        )


class Check(BaseModel):
    """Something the scanner looked for and either found or not."""

    model_config = ConfigDict(frozen=True)

    rule: str
    passed: bool
    detail: str


class ScanReport(BaseModel):
    scanner: str
    candidates: list[Candidate] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)


# -- reading helpers ---------------------------------------------------------


def read_text(snapshot: Snapshot, path: str) -> str | None:
    try:
        return snapshot.read_text(path)
    except (RepoAuditError, OSError):
        return None


def read_lines(snapshot: Snapshot, path: str) -> list[str] | None:
    text = read_text(snapshot, path)
    return None if text is None else text.splitlines()


def glob_paths(snapshot: Snapshot, *patterns: str) -> list[str]:
    return [
        entry.path
        for entry in snapshot.files
        if any(fnmatch.fnmatch(entry.path, p) for p in patterns)
    ]


def has_file(snapshot: Snapshot, *patterns: str) -> bool:
    return bool(glob_paths(snapshot, *patterns))


def iter_text(
    snapshot: Snapshot,
    *,
    paths: Iterable[str] | None = None,
) -> Iterator[tuple[str, str]]:
    """Yield (path, text) for readable text files, skipping binary and huge ones."""
    source = snapshot.files
    if paths is not None:
        wanted = set(paths)
        source = [entry for entry in source if entry.path in wanted]
    for entry in source:
        text = read_text(snapshot, entry.path)
        if text is not None:
            yield entry.path, text


def first_content_line(text: str) -> tuple[int, str] | None:
    for number, line in enumerate(text.splitlines(), start=1):
        if line.strip():
            return number, line
    return None


def anchor(
    snapshot: Snapshot, preferred: Iterable[str] = ANCHOR_CANDIDATES
) -> tuple[str, int, str] | None:
    """Pick a real file and line to cite when the finding is about an absence."""
    for path in preferred:
        # The index is case-sensitive even when the filesystem is not. Citing
        # "README.md" for a repository that ships "readme.md" produces a path
        # the evidence validator cannot resolve, so use the indexed spelling.
        if path not in snapshot:
            continue
        lines = read_lines(snapshot, path)
        if lines is None:
            continue
        found = first_content_line("\n".join(lines))
        if found is not None:
            return path, found[0], found[1]
    for entry in snapshot.files:
        lines = read_lines(snapshot, entry.path)
        if lines is None:
            continue
        found = first_content_line("\n".join(lines))
        if found is not None:
            return entry.path, found[0], found[1]
    return None


# -- candidate builders ------------------------------------------------------


def line_candidate(
    snapshot: Snapshot,
    path: str,
    line_number: int,
    *,
    rule: str,
    category: Category,
    severity: Severity,
    title: str,
    why: str,
    recommendation: str,
    confidence: float = 1.0,
) -> Candidate | None:
    """Build a candidate citing exactly one real line."""
    lines = read_lines(snapshot, path)
    if lines is None or not 1 <= line_number <= len(lines):
        return None
    text = lines[line_number - 1].strip()
    if not text:
        return None
    return Candidate(
        rule=rule,
        category=category,
        severity_hint=severity,
        title=title,
        path=path,
        line_start=line_number,
        line_end=line_number,
        snippet=text[:MAX_SNIPPET_CHARS],
        why=why,
        recommendation=recommendation,
        confidence=confidence,
    )


def block_candidate(
    snapshot: Snapshot,
    path: str,
    start: int,
    end: int,
    *,
    rule: str,
    category: Category,
    severity: Severity,
    title: str,
    why: str,
    recommendation: str,
    confidence: float = 1.0,
) -> Candidate | None:
    """Build a candidate citing a real multi-line block."""
    lines = read_lines(snapshot, path)
    if lines is None:
        return None
    start = max(1, start)
    end = min(end, len(lines))
    if start > end:
        return None
    block = "\n".join(lines[start - 1 : end]).strip()
    if not block:
        return None
    return Candidate(
        rule=rule,
        category=category,
        severity_hint=severity,
        title=title,
        path=path,
        line_start=start,
        line_end=end,
        snippet=block[:MAX_SNIPPET_CHARS],
        why=why,
        recommendation=recommendation,
        confidence=confidence,
    )


def head_candidate(
    snapshot: Snapshot,
    path: str,
    *,
    rule: str,
    category: Category,
    severity: Severity,
    title: str,
    why: str,
    recommendation: str,
    confidence: float = 1.0,
) -> Candidate | None:
    """Cite the first content line of a file that is too large to read whole.

    Some findings (a committed dump, a huge log) are about the file itself, and
    the file exceeds the read cap. The evidence contract still applies: the
    snippet comes from the readable prefix, and ``check_evidence`` validates
    against the same prefix.
    """
    try:
        data = snapshot.read_head(path, max_bytes=MAX_FILE_BYTES)
    except (RepoAuditError, OSError):
        return None
    text = data.decode("utf-8", errors="replace")
    found = first_content_line(text)
    if found is None:
        return None
    number, line = found
    return Candidate(
        rule=rule,
        category=category,
        severity_hint=severity,
        title=title,
        path=path,
        line_start=number,
        line_end=number,
        snippet=line.strip()[:MAX_SNIPPET_CHARS],
        why=why,
        recommendation=recommendation,
        confidence=confidence,
    )


def absence_candidate(
    snapshot: Snapshot,
    *,
    rule: str,
    category: Category,
    severity: Severity,
    title: str,
    why: str,
    recommendation: str,
    preferred: Iterable[str] = ANCHOR_CANDIDATES,
) -> Candidate | None:
    """Cite a real file that makes the expectation visible, then state the absence."""
    picked = anchor(snapshot, preferred)
    if picked is None:
        return None
    path, number, text = picked
    return Candidate(
        rule=rule,
        category=category,
        severity_hint=severity,
        title=title,
        path=path,
        line_start=number,
        line_end=number,
        snippet=text.strip()[:MAX_SNIPPET_CHARS],
        why=why,
        recommendation=recommendation,
    )

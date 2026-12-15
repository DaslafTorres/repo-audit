"""Server-side evidence validation.

The model is not trusted. A finding exists only if its path resolves inside the
snapshot, its line range is real, and its snippet appears verbatim in those
lines. Secrets are redacted before anything is stored or displayed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .config import MAX_FILE_BYTES
from .errors import BinaryFileError, FileTooLargeError, PathEscapeError
from .models import Finding
from .snapshot import Snapshot

_WHITESPACE = re.compile(r"\s+")

_SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

_HIGH_ENTROPY = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/=])")

_URL_CREDENTIALS = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://[^\s:/@]{1,64}):([^\s@/]{4,})@")


@dataclass(frozen=True)
class EvidenceCheck:
    ok: bool
    reason: str | None = None
    cited_text: str | None = None


def normalize_whitespace(text: str) -> str:
    """Collapse whitespace so formatting differences do not create false rejections."""
    return _WHITESPACE.sub(" ", text).strip()


def _redact_high_entropy(match: re.Match[str]) -> str:
    token = match.group(0)
    # Hex digests (git SHAs, lockfile hashes) are evidence, not secrets.
    if re.fullmatch(r"[0-9a-fA-F]+", token) or token.isdigit():
        return token
    return "[REDACTED]"


def redact(text: str) -> str:
    """Remove credential-shaped strings from anything that leaves the server."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    text = _URL_CREDENTIALS.sub(r"\1:[REDACTED]@", text)
    return _HIGH_ENTROPY.sub(_redact_high_entropy, text)


def check_evidence(finding: Finding, snapshot: Snapshot) -> EvidenceCheck:
    """Validate one finding against the snapshot and return the cited text."""
    bounded = False
    try:
        if snapshot.get(finding.path) is None:
            return EvidenceCheck(False, f"path not found in snapshot: {finding.path}")
        try:
            lines = snapshot.read_lines(finding.path)
        except FileTooLargeError:
            # A finding about the file itself (a committed dump) can still be
            # cited from the readable prefix. The snippet must appear there.
            data = snapshot.read_head(finding.path, max_bytes=MAX_FILE_BYTES)
            lines = data.decode("utf-8", errors="replace").splitlines()
            bounded = True
    except PathEscapeError:
        return EvidenceCheck(False, f"path rejected: {finding.path}")
    except FileNotFoundError:
        return EvidenceCheck(False, f"path not found in snapshot: {finding.path}")
    except BinaryFileError as exc:
        return EvidenceCheck(False, f"cannot read {finding.path}: {exc}")

    total_lines = len(lines)
    if finding.line_end > total_lines:
        where = "the readable prefix" if bounded else "the file"
        return EvidenceCheck(
            False,
            f"line range {finding.line_start}-{finding.line_end} is outside {where} "
            f"({total_lines} lines)",
        )

    block = "\n".join(lines[finding.line_start - 1 : finding.line_end])
    if normalize_whitespace(finding.snippet) not in normalize_whitespace(block):
        return EvidenceCheck(False, "snippet does not appear in the cited lines")

    return EvidenceCheck(True, None, redact(block))

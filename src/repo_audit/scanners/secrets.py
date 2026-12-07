"""Secrets: credential-shaped strings in committed files.

High precision on purpose. Only well-known token formats and high-entropy
assignments are reported; placeholders, examples, fixtures and lockfiles are
excluded because they generate noise without value.
"""

from __future__ import annotations

import math
import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import Candidate, Check, ScanReport, iter_text, line_candidate

SKIP_BASENAMES = {
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
    ".env.test",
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
SKIP_SUBSTRINGS = ("node_modules/",)
# Test and fixture directories hold synthetic credentials on purpose. Reporting
# them as leaks is the classic false positive that makes a secret scanner
# useless, so they are skipped and the tradeoff is documented in the README.
SKIP_SEGMENTS = {"tests", "test", "__tests__", "spec", "fixtures", "testdata", "test_data"}
PLACEHOLDER_HINTS = (
    "example",
    "sample",
    "changeme",
    "change_me",
    "your_",
    "your-",
    "dummy",
    "fake",
    "placeholder",
    "xxxx",
    "<",
    "${",
    "redacted",
    "notreal",
)

KNOWN_TOKENS = (
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), Severity.CRITICAL, "AWS access key ID"),
    (
        "openai_key",
        re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
        Severity.CRITICAL,
        "OpenAI-style API key",
    ),
    (
        "github_token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
        Severity.CRITICAL,
        "GitHub token",
    ),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), Severity.HIGH, "Slack token"),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), Severity.HIGH, "Google API key"),
    (
        "private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
        Severity.CRITICAL,
        "private key block",
    ),
)

QUOTED_ASSIGNMENT = re.compile(
    r"""(?i)\b(?:api[_-]?key|apikey|secret|token|password|passwd|pwd)\b\s*[:=]\s*['"]([^'"]{16,})['"]"""
)
ENV_ASSIGNMENT = re.compile(
    r"(?i)^\s*[A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD)\s*=\s*([A-Za-z0-9_\-+/=]{20,})\s*$"
)

MIN_ENTROPY = 3.2


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    length = len(value)
    return -sum((count / length) * math.log2(count / length) for count in counts.values())


def _skipped(path: str) -> bool:
    parts = path.split("/")
    if parts[-1] in SKIP_BASENAMES:
        return True
    if any(part in SKIP_SEGMENTS for part in parts[:-1]):
        return True
    return any(part in path for part in SKIP_SUBSTRINGS)


def _looks_like_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(hint in lowered for hint in PLACEHOLDER_HINTS)


def _is_random(value: str) -> bool:
    return len(value) >= 16 and shannon_entropy(value) >= MIN_ENTROPY


def scan(snapshot: Snapshot) -> ScanReport:
    candidates: list[Candidate] = []
    scanned_files = 0
    seen: set[tuple[str, int, str]] = set()

    for path, text in iter_text(snapshot):
        if _skipped(path):
            continue
        scanned_files += 1
        for number, line in enumerate(text.splitlines(), start=1):
            for rule, pattern, severity, label in KNOWN_TOKENS:
                if (path, number, rule) in seen:
                    continue
                match = pattern.search(line)
                if match is None or _looks_like_placeholder(match.group(0)):
                    continue
                candidate = line_candidate(
                    snapshot,
                    path,
                    number,
                    rule=f"secrets.{rule}",
                    category=Category.SECRETS,
                    severity=severity,
                    title=f"Possible {label} committed to the repository",
                    why=f"The line matches the {label} format and is not a known placeholder.",
                    recommendation=(
                        "Remove the secret from history, rotate it, "
                        "and load it from the environment."
                    ),
                )
                if candidate is not None:
                    candidates.append(candidate)
                    seen.add((path, number, rule))

            for rule, pattern in (
                ("secrets.quoted_assignment", QUOTED_ASSIGNMENT),
                ("secrets.env_assignment", ENV_ASSIGNMENT),
            ):
                if (path, number, rule) in seen:
                    continue
                match = pattern.search(line)
                if match is None:
                    continue
                value = match.group(1)
                if _looks_like_placeholder(value) or not _is_random(value):
                    continue
                candidate = line_candidate(
                    snapshot,
                    path,
                    number,
                    rule=rule,
                    category=Category.SECRETS,
                    severity=Severity.HIGH,
                    title="Possible hardcoded credential",
                    why=(
                        f"A secret-like variable is assigned a high-entropy value "
                        f"(entropy {shannon_entropy(value):.1f} bits/char)."
                    ),
                    recommendation=(
                        "Move the value to an environment variable or secret store and rotate it."
                    ),
                    confidence=0.7,
                )
                if candidate is not None:
                    candidates.append(candidate)
                    seen.add((path, number, rule))

    checks = [
        Check(
            rule="secrets.none_committed",
            passed=not candidates,
            detail=(
                "no credential-shaped strings found"
                if not candidates
                else f"{len(candidates)} candidate(s) across {scanned_files} text files"
            ),
        )
    ]
    return ScanReport(scanner="secrets", candidates=candidates, checks=checks)

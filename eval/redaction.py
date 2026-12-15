"""Snippets that are safe to commit.

The benchmark regenerates its fixtures locally and commits the evidence. A
fixture that injects a credential-shaped string must not turn the repository
into something a secret scanner blocks on push, and the evidence files must not
carry credential-shaped text either. The product already redacts what leaves
the server; the benchmark applies the same rule to the files it publishes.

The fixtures themselves keep their synthetic values: they are generated into
``eval/_generated/`` (gitignored) and reproduced byte for byte from the
generator, so the audited content does not change.
"""

from __future__ import annotations

from repo_audit.evidence import redact

REDACTED = "[REDACTED]"


def safe_snippet(category: str, path: str, snippet: str, limit: int = 400) -> str:
    """Return a snippet that can be published."""
    if category == "secrets" or path.endswith(".env"):
        return REDACTED
    return redact(snippet)[:limit]

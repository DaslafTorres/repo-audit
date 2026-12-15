"""Content hashes that do not depend on the line endings of the checkout.

A frozen dataset is only useful if its hash is the same on every machine. Git
may check the same file out with LF or CRLF depending on the platform, so the
hash is always taken over the normalised bytes.
"""

from __future__ import annotations

import hashlib
from pathlib import Path


def sha256_file(path: Path) -> str:
    """SHA-256 of a file with its line endings normalised to LF."""
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()

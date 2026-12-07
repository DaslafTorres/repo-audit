"""Deterministic fixture repositories.

Fixtures are generated, never committed: no nested ``.git`` directories in the
main repository, and every benchmark repo is reproducible from code.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "Repo Audit Tests",
    "GIT_AUTHOR_EMAIL": "tests@example.invalid",
    "GIT_COMMITTER_NAME": "Repo Audit Tests",
    "GIT_COMMITTER_EMAIL": "tests@example.invalid",
    "GIT_TERMINAL_PROMPT": "0",
}


def write_file(root: Path, relative: str, content: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def build_minimal(root: Path) -> Path:
    """Small mixed repository: source, tests, a fake secret and a binary file."""
    root.mkdir(parents=True, exist_ok=True)
    write_file(root, "README.md", "# demo\n\nA tiny fixture repo.\n")
    write_file(root, "src/app.py", "def main():\n    return 42\n")
    write_file(root, "src/util.py", "def add(a, b):\n    return a + b\n")
    write_file(
        root,
        "tests/test_app.py",
        "from src.app import main\n\ndef test_main():\n    assert main() == 42\n",
    )
    write_file(root, ".env.example", "API_KEY=changeme\n")
    write_file(root, "config.py", 'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"\n')
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / "logo.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00binary payload")
    return root


def build_numbered_file(root: Path, relative: str, count: int, width: int = 80) -> Path:
    return write_file(
        root, relative, "\n".join(f"line {i}".ljust(width) for i in range(1, count + 1))
    )


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **_GIT_ENV},
    )


def init_git_repo(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", "main", str(root)],
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, **_GIT_ENV},
    )
    _git(root, "add", "-A")
    _git(root, "commit", "--no-gpg-sign", "-m", "fixture")

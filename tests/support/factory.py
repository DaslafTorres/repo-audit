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


MIT_LICENSE = (
    "MIT License\n\n"
    "Copyright (c) 2026 Daslaf Torres\n\n"
    "Permission is hereby granted, free of charge, to any person obtaining a copy\n"
    'of this software and associated documentation files (the "Software"), to deal\n'
    "in the Software without restriction.\n"
)

GPL_LICENSE = (
    "GNU GENERAL PUBLIC LICENSE\n"
    "Version 3, 29 June 2007\n\n"
    "This program is free software: you can redistribute it and/or modify it\n"
    "under the terms of the GNU General Public License.\n"
)

CLEAN_PYPROJECT = """\
[project]
name = "clean-fixture"
version = "0.1.0"
license = { text = "MIT" }
dependencies = [
  "pydantic==2.14.4",
]

[dependency-groups]
dev = ["pytest==9.2.0"]

[tool.pytest.ini_options]
testpaths = ["tests"]
"""

CLEAN_DOCKERFILE = """\
FROM python:3.12-slim@sha256:0000000000000000000000000000000000000000000000000000000000000000
WORKDIR /app
COPY src ./src
RUN pip install --no-cache-dir .
USER app
HEALTHCHECK --interval=30s CMD python -c "print('ok')"
CMD ["python", "-m", "app"]
"""

CLEAN_CI = """\
name: ci
on:
  pull_request:
  push:
    branches: [main]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
      - run: pytest
"""

CLEAN_GITIGNORE = ".env\n.env.*\n!.env.example\n.venv/\n__pycache__/\n"

DIRTY_PYPROJECT = """\
[project]
name = "dirty-fixture"
version = "0.1.0"
license = { text = "MIT" }
dependencies = [
  "requests>=2.0",
]
"""

DIRTY_DOCKERFILE = """\
FROM python:3.12-slim
COPY . .
CMD ["python", "-m", "app"]
"""

DIRTY_CI = """\
name: ci
on: [push]
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: echo hello
"""


def build_clean_repo(root: Path) -> Path:
    """A repository that should produce zero candidates."""
    root.mkdir(parents=True, exist_ok=True)
    write_file(root, "README.md", "# clean fixture\n\nA repository with no findings.\n")
    write_file(root, "LICENSE", MIT_LICENSE)
    write_file(root, "pyproject.toml", CLEAN_PYPROJECT)
    write_file(root, "uv.lock", "version = 1\n")
    write_file(root, "src/app.py", "def main():\n    return 1\n")
    write_file(
        root,
        "tests/test_app.py",
        "from src.app import main\n\ndef test_main():\n    assert main() == 1\n",
    )
    write_file(root, ".gitignore", CLEAN_GITIGNORE)
    write_file(root, ".dockerignore", ".git\n.venv\n.env\n")
    write_file(root, "Dockerfile", CLEAN_DOCKERFILE)
    write_file(root, ".github/workflows/ci.yml", CLEAN_CI)
    return root


def build_dirty_repo(root: Path) -> Path:
    """A repository that trips every scanner at least once."""
    root.mkdir(parents=True, exist_ok=True)
    write_file(root, "README.md", "# dirty fixture\n")
    write_file(root, "config.py", 'AWS_ACCESS_KEY = "AKIAQWERTYUIOPASDFGH"\n')
    write_file(root, ".env", "SECRET_KEY=9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c\n")
    write_file(root, "pyproject.toml", DIRTY_PYPROJECT)
    write_file(root, "LICENSE", GPL_LICENSE)
    write_file(root, "Dockerfile", DIRTY_DOCKERFILE)
    write_file(root, ".github/workflows/ci.yml", DIRTY_CI)
    write_file(root, "src/app.py", "def main():\n    return 1\n")
    write_file(root, ".pytest_cache/v/cache/nodeids", "[]\n")
    return root

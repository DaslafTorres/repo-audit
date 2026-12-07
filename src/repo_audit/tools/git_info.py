"""git_info: provenance for the snapshot, read with git plumbing only."""

from __future__ import annotations

import os
import subprocess

from ..models import ToolResult
from ..snapshot import Snapshot
from .base import fail, ok

GIT_TIMEOUT_SECONDS = 10


def _git(snapshot: Snapshot, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": ""}
    return subprocess.run(
        ["git", "-C", str(snapshot.root), "-c", "safe.directory=*", *args],
        capture_output=True,
        text=True,
        timeout=GIT_TIMEOUT_SECONDS,
        env=env,
        check=False,
    )


def git_info(snapshot: Snapshot) -> ToolResult:
    try:
        head = _git(snapshot, "rev-parse", "HEAD")
    except (OSError, subprocess.TimeoutExpired):
        return fail("git_info", "git is not available in this environment")

    if head.returncode != 0:
        return fail("git_info", "snapshot is not a git repository")

    commit = head.stdout.strip()
    date = _git(snapshot, "log", "-1", "--format=%cI").stdout.strip()
    branch = _git(snapshot, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    tracked = _git(snapshot, "ls-files")
    tracked_files = [line for line in tracked.stdout.splitlines() if line.strip()]

    return ok(
        "git_info",
        {
            "head": commit,
            "commit_date": date or None,
            "branch": branch or None,
            "tracked_files": len(tracked_files),
            "detached": branch == "HEAD",
        },
    )

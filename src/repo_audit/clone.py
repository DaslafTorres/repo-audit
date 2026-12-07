"""Bounded, shallow, read-only cloning of public GitHub repositories."""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .config import CLONE_TIMEOUT_SECONDS
from .errors import CloneError, CloneRejectedError, SnapshotLimitError
from .snapshot import Snapshot

ALLOWED_HOST = "github.com"

_OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,38})$")
_REPO_RE = re.compile(r"^[A-Za-z0-9._-]{1,100}$")


def remove_tree(path: Path) -> None:
    """Remove a directory tree, including git objects that are read-only on Windows."""
    if not path.exists():
        return

    def _onexc(func: object, target: str, _exc: object) -> None:
        try:
            os.chmod(target, stat.S_IWRITE)
            func(target)  # type: ignore[operator]
        except OSError:
            pass

    shutil.rmtree(path, onexc=_onexc)


@dataclass(frozen=True)
class CloneResult:
    snapshot: Snapshot
    directory: Path
    url: str
    owner: str | None
    repo: str | None


def parse_repo_url(url: str) -> tuple[str, str]:
    """Return ``(owner, repo)`` for a public GitHub HTTPS URL."""
    raw = (url or "").strip()
    if not raw:
        raise CloneRejectedError("empty repository URL")
    if raw.startswith("git@") or raw.startswith("ssh://"):
        raise CloneRejectedError("only https://github.com URLs are allowed")

    parsed = urlsplit(raw)
    if parsed.scheme != "https":
        raise CloneRejectedError("only https:// URLs are allowed")
    if parsed.hostname != ALLOWED_HOST:
        raise CloneRejectedError(f"only {ALLOWED_HOST} repositories are allowed")
    if parsed.username or parsed.password:
        raise CloneRejectedError("credentials in the URL are not allowed")
    if parsed.query or parsed.fragment:
        raise CloneRejectedError("query strings and fragments are not allowed")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2:
        raise CloneRejectedError("expected https://github.com/<owner>/<repo>")

    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[: -len(".git")]
    if not _OWNER_RE.match(owner):
        raise CloneRejectedError(f"invalid owner name: {owner}")
    if not _REPO_RE.match(repo) or repo in {".", ".."} or repo.endswith("."):
        raise CloneRejectedError(f"invalid repository name: {repo}")
    return owner, repo


def _local_source(url: str, allow_local: bool) -> Path | None:
    if not allow_local:
        return None
    candidate = Path(url).expanduser()
    if candidate.is_dir():
        return candidate.resolve()
    return None


def _strip_git_hooks(directory: Path) -> None:
    hooks = directory / ".git" / "hooks"
    if not hooks.is_dir():
        return
    for child in hooks.iterdir():
        if child.is_file():
            child.unlink(missing_ok=True)
        elif child.is_dir():
            remove_tree(child)


def clone_repo(
    url: str,
    *,
    workdir: Path | str | None = None,
    timeout: int = CLONE_TIMEOUT_SECONDS,
    allow_local: bool = False,
) -> CloneResult:
    """Shallow-clone a public repo into a temp directory and index it."""
    local = _local_source(url, allow_local)
    if local is not None:
        owner: str | None = None
        repo: str | None = None
        source = local.as_uri()
        name = f"local__{local.name or 'repo'}"
    else:
        owner, repo = parse_repo_url(url)
        source = f"https://github.com/{owner}/{repo}.git"
        name = f"{owner}__{repo}"

    base = Path(workdir) if workdir is not None else Path(tempfile.mkdtemp(prefix="repo-audit-"))
    base.mkdir(parents=True, exist_ok=True)
    destination = base / name
    if destination.exists():
        remove_tree(destination)

    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "GIT_LFS_SKIP_SMUDGE": "1",
    }
    command = [
        "git",
        "clone",
        "--depth",
        "1",
        "--single-branch",
        "--no-tags",
        "--no-recurse-submodules",
        "--config",
        "submodule.recurse=false",
        source,
        str(destination),
    ]

    try:
        process = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        remove_tree(destination)
        raise CloneError(f"git clone timed out after {timeout}s") from exc
    except OSError as exc:
        remove_tree(destination)
        raise CloneError("git is not available in this environment") from exc

    if process.returncode != 0:
        remove_tree(destination)
        lines = [line for line in (process.stderr or process.stdout or "").splitlines() if line]
        reason = lines[-1].strip() if lines else "git clone failed"
        raise CloneError(reason)

    _strip_git_hooks(destination)

    try:
        snapshot = Snapshot(destination)
    except SnapshotLimitError:
        remove_tree(destination)
        raise

    return CloneResult(
        snapshot=snapshot,
        directory=destination,
        url=url,
        owner=owner,
        repo=repo,
    )


@contextmanager
def temporary_clone(
    url: str,
    *,
    workdir: Path | str | None = None,
    timeout: int = CLONE_TIMEOUT_SECONDS,
    allow_local: bool = False,
) -> Iterator[CloneResult]:
    """Clone, yield, and always remove the working directory afterwards."""
    result = clone_repo(url, workdir=workdir, timeout=timeout, allow_local=allow_local)
    try:
        yield result
    finally:
        remove_tree(result.directory)

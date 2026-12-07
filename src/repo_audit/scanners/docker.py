"""Docker: base image pinning, runtime user, healthcheck and build context."""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Candidate,
    Check,
    ScanReport,
    glob_paths,
    line_candidate,
    read_lines,
)

FROM_RE = re.compile(
    r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?\s*$",
    re.IGNORECASE,
)
USER_RE = re.compile(r"^\s*USER\s+(\S+)\s*$", re.IGNORECASE)
HEALTHCHECK_RE = re.compile(r"^\s*HEALTHCHECK\s+(?!NONE\b)\S+", re.IGNORECASE)
COPY_ALL_RE = re.compile(r"^\s*COPY\s+\.\s+\.\s*$", re.IGNORECASE)
CMD_RE = re.compile(r"^\s*(?:CMD|ENTRYPOINT)\s+", re.IGNORECASE)

ROOT_USERS = {"root", "0", "0:0", "root:root"}


def find_dockerfile(snapshot: Snapshot) -> str | None:
    paths = glob_paths(
        snapshot,
        "Dockerfile",
        "Dockerfile.*",
        "*.Dockerfile",
        "*/Dockerfile",
        "*/Dockerfile.*",
    )
    if not paths:
        return None
    if "Dockerfile" in paths:
        return "Dockerfile"
    return sorted(paths)[0]


def _dockerignore_present(snapshot: Snapshot) -> bool:
    return any(entry.path.rsplit("/", 1)[-1] in {".dockerignore"} for entry in snapshot.files)


def scan(snapshot: Snapshot) -> ScanReport:
    path = find_dockerfile(snapshot)
    if path is None:
        return ScanReport(
            scanner="docker",
            checks=[
                Check(
                    rule="docker.dockerfile_present",
                    passed=False,
                    detail="no Dockerfile in the repository (not applicable)",
                )
            ],
        )

    lines = read_lines(snapshot, path) or []
    candidates: list[Candidate] = []

    aliases: set[str] = set()
    froms: list[tuple[int, str]] = []
    user_lines: list[tuple[int, str]] = []
    healthcheck = False
    cmd_line: int | None = None

    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        match = FROM_RE.match(line)
        if match:
            image, alias = match.group(1), match.group(2)
            if image.lower() not in aliases:
                froms.append((number, image))
            if alias:
                aliases.add(alias.lower())
            continue

        match = USER_RE.match(line)
        if match:
            user_lines.append((number, match.group(1)))
            continue

        if HEALTHCHECK_RE.match(line):
            healthcheck = True
        if CMD_RE.match(line):
            cmd_line = number

    for number, image in froms:
        if "@sha256:" in image:
            continue
        floating = image.endswith(":latest") or ":" not in image
        candidate = line_candidate(
            snapshot,
            path,
            number,
            rule="docker.base_not_pinned",
            category=Category.DOCKER,
            severity=Severity.HIGH if floating else Severity.MEDIUM,
            title="Container base image is not pinned by digest",
            why=(f"'{image}' can change without notice; a tag is mutable, a digest is not."),
            recommendation=(
                "Pin the image as name:tag@sha256:<digest> and update it deliberately."
            ),
        )
        if candidate is not None:
            candidates.append(candidate)

    anchor_line = froms[0][0] if froms else 1

    if not user_lines:
        candidate = line_candidate(
            snapshot,
            path,
            cmd_line or anchor_line,
            rule="docker.no_user",
            category=Category.DOCKER,
            severity=Severity.HIGH,
            title="Container runs as root",
            why="No USER instruction: the process keeps the default root user inside the image.",
            recommendation="Create a non-root user and switch to it before CMD/ENTRYPOINT.",
        )
        if candidate is not None:
            candidates.append(candidate)
    else:
        for number, user in user_lines:
            if user.lower() not in ROOT_USERS:
                continue
            candidate = line_candidate(
                snapshot,
                path,
                number,
                rule="docker.root_user",
                category=Category.DOCKER,
                severity=Severity.HIGH,
                title="Container explicitly runs as root",
                why=f"USER {user} keeps full privileges inside the container.",
                recommendation="Switch to a dedicated non-root user.",
            )
            if candidate is not None:
                candidates.append(candidate)

    if not healthcheck:
        candidate = line_candidate(
            snapshot,
            path,
            cmd_line or anchor_line,
            rule="docker.no_healthcheck",
            category=Category.DOCKER,
            severity=Severity.LOW,
            title="No HEALTHCHECK",
            why=(
                "Without a healthcheck the orchestrator cannot tell a hung process "
                "from a healthy one."
            ),
            recommendation="Add a HEALTHCHECK that hits a cheap local endpoint.",
        )
        if candidate is not None:
            candidates.append(candidate)

    if not _dockerignore_present(snapshot):
        candidate = line_candidate(
            snapshot,
            path,
            1,
            rule="docker.no_dockerignore",
            category=Category.DOCKER,
            severity=Severity.LOW,
            title="No .dockerignore",
            why="The build context includes .git, virtualenvs and local secrets.",
            recommendation="Add a .dockerignore covering .git, .venv, caches and .env.",
        )
        if candidate is not None:
            candidates.append(candidate)

    for number, line in enumerate(lines, start=1):
        if not COPY_ALL_RE.match(line):
            continue
        candidate = line_candidate(
            snapshot,
            path,
            number,
            rule="docker.copy_all",
            category=Category.DOCKER,
            severity=Severity.LOW,
            title="COPY . . copies the entire build context",
            why=(
                "Every source change invalidates the cache and local files can leak into the image."
            ),
            recommendation="Copy only what is needed, or rely on .dockerignore.",
            confidence=0.7,
        )
        if candidate is not None:
            candidates.append(candidate)

    checks = [
        Check(
            rule="docker.base_pinned",
            passed=all("@sha256:" in image for _, image in froms),
            detail=f"{len(froms)} FROM instruction(s) inspected",
        ),
        Check(
            rule="docker.non_root",
            passed=bool(user_lines)
            and all(user.lower() not in ROOT_USERS for _, user in user_lines),
            detail="non-root user configured" if user_lines else "no USER instruction",
        ),
        Check(
            rule="docker.healthcheck",
            passed=healthcheck,
            detail="HEALTHCHECK present" if healthcheck else "no HEALTHCHECK",
        ),
        Check(
            rule="docker.dockerignore",
            passed=_dockerignore_present(snapshot),
            detail=".dockerignore present",
        ),
    ]
    return ScanReport(scanner="docker", candidates=candidates, checks=checks)

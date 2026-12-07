"""License: a file exists, and it says the same thing the manifest declares."""

from __future__ import annotations

import re

from ..models import Category, Severity
from ..snapshot import Snapshot
from .base import (
    Check,
    ScanReport,
    absence_candidate,
    glob_paths,
    line_candidate,
    read_text,
)

LICENSE_GLOBS = ("LICENSE", "LICENSE.*", "LICENCE", "LICENCE.*", "COPYING", "COPYING.*")

PYPROJECT_LICENSE = re.compile(
    r"^\s*license\s*=\s*(?:\{\s*text\s*=\s*)?[\"']([^\"']+)[\"']",
    re.MULTILINE,
)
PACKAGE_LICENSE = re.compile(r"\"license\"\s*:\s*\"([^\"]+)\"")


def declared_license(snapshot: Snapshot) -> str | None:
    for manifest, pattern in (
        ("pyproject.toml", PYPROJECT_LICENSE),
        ("package.json", PACKAGE_LICENSE),
    ):
        text = read_text(snapshot, manifest)
        if text is None:
            continue
        match = pattern.search(text)
        if match:
            return match.group(1).strip()
    return None


def family_of(value: str) -> str | None:
    upper = value.upper()
    if "GPL" in upper:
        return "GPL"
    if "APACHE" in upper:
        return "APACHE"
    if "MPL" in upper:
        return "MPL"
    if "MIT" in upper:
        return "MIT"
    if "BSD" in upper:
        return "BSD"
    if "ISC" in upper:
        return "ISC"
    if "UNLICENSE" in upper:
        return "UNLICENSE"
    return None


def detect_family(text: str) -> str | None:
    lowered = text.lower()
    if "gnu general public license" in lowered or "gnu affero" in lowered:
        return "GPL"
    if "apache license" in lowered:
        return "APACHE"
    if "mozilla public license" in lowered:
        return "MPL"
    if "mit license" in lowered or "permission is hereby granted, free of charge" in lowered:
        return "MIT"
    if "redistribution and use in source and binary forms" in lowered:
        return "BSD"
    if "isc license" in lowered:
        return "ISC"
    if "this is free and unencumbered software released into the public domain" in lowered:
        return "UNLICENSE"
    return None


def scan(snapshot: Snapshot) -> ScanReport:
    paths = glob_paths(snapshot, *LICENSE_GLOBS)
    declared = declared_license(snapshot)
    declared_family = family_of(declared) if declared else None

    candidates = []

    if not paths:
        candidate = absence_candidate(
            snapshot,
            rule="license.no_file",
            category=Category.LICENSE,
            severity=Severity.MEDIUM,
            title="No license file",
            why="Without a license, the code is not legally usable by anyone else.",
            recommendation="Add a LICENSE file and declare the same license in the manifest.",
        )
        if candidate is not None:
            candidates.append(candidate)
        return ScanReport(
            scanner="license",
            candidates=candidates,
            checks=[
                Check(
                    rule="license.file_present", passed=False, detail="no LICENSE or COPYING file"
                ),
                Check(rule="license.declared", passed=declared is not None, detail=str(declared)),
            ],
        )

    path = sorted(paths)[0]
    text = read_text(snapshot, path) or ""
    detected = detect_family(text)

    if detected and declared_family and detected != declared_family:
        candidate = line_candidate(
            snapshot,
            path,
            1,
            rule="license.mismatch",
            category=Category.LICENSE,
            severity=Severity.HIGH,
            title=f"Declared license ({declared}) does not match the license file ({detected})",
            why="Users will rely on the manifest; a mismatch creates legal ambiguity.",
            recommendation="Make the manifest and the license file say the same thing.",
        )
        if candidate is not None:
            candidates.append(candidate)

    if declared is None:
        candidate = line_candidate(
            snapshot,
            path,
            1,
            rule="license.not_declared",
            category=Category.LICENSE,
            severity=Severity.LOW,
            title="License file present but not declared in the manifest",
            why="Tools and package registries read the declared license, not the file.",
            recommendation="Declare the license in pyproject.toml or package.json.",
        )
        if candidate is not None:
            candidates.append(candidate)

    checks = [
        Check(rule="license.file_present", passed=True, detail=path),
        Check(
            rule="license.declared",
            passed=declared is not None,
            detail=f"declared: {declared}" if declared else "no declared license",
        ),
        Check(
            rule="license.matches_declaration",
            passed=not (detected and declared_family and detected != declared_family),
            detail=f"file: {detected}, declared: {declared_family}",
        ),
    ]
    return ScanReport(scanner="license", candidates=candidates, checks=checks)

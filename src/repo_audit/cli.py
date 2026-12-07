"""Command line entry point: ``repo-audit scan <path-or-url>``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .clone import temporary_clone
from .evidence import check_evidence
from .scanners import count_by_severity, run_all
from .snapshot import Snapshot


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="repo-audit")
    subparsers = parser.add_subparsers(dest="command", required=True)
    scan = subparsers.add_parser(
        "scan", help="scan a local directory or a public GitHub repository"
    )
    scan.add_argument("target", help="local path or https://github.com/<owner>/<repo>")
    scan.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


def _scan(target: str, as_json: bool) -> int:
    if target.startswith(("https://", "http://", "git@")):
        with temporary_clone(target) as cloned:
            return _report(cloned.snapshot, as_json, cloned.url)
    path = Path(target)
    if not path.is_dir():
        print(f"not a directory: {path}", file=sys.stderr)
        return 2
    return _report(Snapshot(path, tracked_only=True), as_json, str(path))


def _report(snapshot: Snapshot, as_json: bool, source: str) -> int:
    report = run_all(snapshot)

    invalid = []
    for candidate in report.candidates:
        outcome = check_evidence(candidate.to_finding(), snapshot)
        if not outcome.ok:
            invalid.append(
                {"rule": candidate.rule, "path": candidate.path, "reason": outcome.reason}
            )

    if as_json:
        payload = {
            "source": source,
            "files": len(snapshot),
            "candidates": [candidate.model_dump(mode="json") for candidate in report.candidates],
            "checks": [check.model_dump(mode="json") for check in report.checks],
            "invalid_evidence": invalid,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    passed = sum(1 for check in report.checks if check.passed)
    print(f"repo-audit · {source}")
    print(
        f"{len(snapshot)} files · {len(report.candidates)} candidates · "
        f"{passed}/{len(report.checks)} checks passed"
    )
    counts = count_by_severity(report)
    non_zero = [f"{name}={value}" for name, value in counts.items() if value]
    print("severity: " + (" · ".join(non_zero) if non_zero else "none"))

    if report.candidates:
        print("\nCANDIDATES")
        for candidate in report.candidates:
            label = candidate.severity_hint.value.upper().ljust(8)
            print(f"[{label}] {candidate.rule}")
            print(f"  {candidate.path}:{candidate.line_start}  {candidate.title}")
            print(f"  why: {candidate.why}")
            print(f"  fix: {candidate.recommendation}")

    print("\nCHECKS")
    for check in sorted(report.checks, key=lambda item: (item.passed, item.rule)):
        status = "OK  " if check.passed else "FAIL"
        print(f"  {status} {check.rule}: {check.detail}")

    if invalid:
        print(f"\n{len(invalid)} candidate(s) failed evidence validation (bug)", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    args = _build_parser().parse_args(argv)
    if args.command == "scan":
        return _scan(args.target, args.json)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Command line entry point: ``repo-audit scan`` and ``repo-audit audit``."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from .agent import (
    AuditSession,
    GroqClient,
    JsonlTrace,
    default_trace_path,
    new_trace_id,
)
from .clone import temporary_clone
from .config import DEFAULT_MODEL
from .errors import RepoAuditError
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

    audit = subparsers.add_parser(
        "audit", help="run the bounded LLM audit over a local path or public GitHub repo"
    )
    audit.add_argument("target", help="local path or https://github.com/<owner>/<repo>")
    audit.add_argument("--json", action="store_true", help="emit the report as JSON")
    audit.add_argument("--trace", help="write the JSONL trace to this path")
    audit.add_argument("--model", default=DEFAULT_MODEL, help="Groq model id")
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


def _build_client(model: str) -> GroqClient | None:
    load_dotenv()
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        print(
            "GROQ_API_KEY is not set. Copy .env.example to .env and fill it, "
            "or set it in the environment.",
            file=sys.stderr,
        )
        return None
    return GroqClient(api_key=api_key, model=model)


def _audit(target: str, as_json: bool, trace_arg: str | None, model: str) -> int:
    if target.startswith(("https://", "http://", "git@")):
        with temporary_clone(target) as cloned:
            return _run_audit(cloned.snapshot, cloned.url, as_json, trace_arg, model)

    path = Path(target)
    if not path.is_dir():
        print(f"not a directory: {path}", file=sys.stderr)
        return 2
    return _run_audit(Snapshot(path, tracked_only=True), str(path), as_json, trace_arg, model)


def _run_audit(
    snapshot: Snapshot,
    source: str,
    as_json: bool,
    trace_arg: str | None,
    model: str,
) -> int:
    client = _build_client(model)
    if client is None:
        return 2

    trace_id = new_trace_id()
    trace_path = Path(trace_arg) if trace_arg else default_trace_path(source, trace_id)
    trace = JsonlTrace(trace_path)
    session = AuditSession(
        snapshot=snapshot,
        client=client,
        source=source,
        model=model,
        trace=trace,
        trace_id=trace_id,
    )
    report = session.run()

    if as_json:
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        _print_audit(report)
    return 0


def _print_audit(report) -> None:
    budget = report.budget
    print(f"repo-audit audit · {report.source}")
    print(
        f"model: {report.model} · stop: {report.stop_reason.value} · {report.duration_seconds:.1f}s"
    )
    print(
        f"files: {report.files} · candidates: {report.scan.candidates} · "
        f"checks: {report.scan.checks_passed}/{report.scan.checks_total}"
    )
    print(
        f"budget: {budget.tool_calls}/{budget.max_tool_calls} tool calls · "
        f"{budget.prompt_tokens:,}/{budget.max_prompt_tokens:,} prompt tokens · "
        f"peak context {budget.context_peak_tokens}/{budget.max_context_tokens}"
    )
    print(
        f"submitted: {report.submitted} · rejected: {len(report.rejected)} "
        f"({report.rejected_rate:.1%})"
    )
    if report.partial:
        print("PARTIAL REPORT")

    if report.findings:
        print("\nFINDINGS")
        for finding in report.findings:
            label = finding.severity.value.upper().ljust(8)
            print(
                f"[{label}] {finding.category.value} · "
                f"{finding.path}:{finding.line_start}-{finding.line_end}"
            )
            print(f"  {finding.title}")
            print(f"  snippet: {finding.snippet}")
            print(f"  fix: {finding.recommendation}")
    else:
        print("\nNo validated findings.")

    if report.rejected:
        print("\nREJECTED")
        for rejected in report.rejected:
            where = rejected.path or "unknown path"
            print(f"  {where} — {rejected.reason}")

    print(f"\nsummary: {report.summary}")
    if report.trace_path:
        print(f"trace: {report.trace_path}")


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

    try:
        args = _build_parser().parse_args(argv)
        if args.command == "scan":
            return _scan(args.target, args.json)
        if args.command == "audit":
            return _audit(args.target, args.json, args.trace, args.model)
    except RepoAuditError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Run one benchmark arm over the dataset.

    python -m eval.run --arm scanners
    python -m eval.run --arm agent --batch 1 --max-calls 80
    python -m eval.run --arm agent --only seed-13,clean-03 --force

The harness is resumable: a successful result for the same dataset hash is not
repeated. A model error (including a 429) is retried on the next invocation, so
a benchmark that runs out of quota does not have to start over.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from eval.hashing import sha256_file
from eval.redaction import safe_snippet
from eval.seed import GENERATED, load_dataset, write_repo
from repo_audit.agent import AuditSession, GroqClient, JsonlTrace, new_trace_id
from repo_audit.clone import clone_repo, remove_tree
from repo_audit.config import (
    DEFAULT_MODEL,
    MAX_MODEL_CALLS,
    MIN_MODEL_CALLS_PER_AUDIT,
    TRACE_DIR,
    Budget,
)
from repo_audit.evidence import check_evidence
from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot
from repo_audit.tools.git_info import git_info

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
CLONES = EVAL / "_clones"
RESULTS = EVAL / "results"
TRACES = ROOT / TRACE_DIR / "bench"
DATASET = EVAL / "dataset.json"
TRUTH = EVAL / "ground_truth.json"

# Every result records the harness that produced it. If the harness changes
# mid-benchmark the numbers stop being comparable, and the file says so.
HARNESS_VERSION = "day5-v1"
HARNESS_VERSIONS = {"v1": HARNESS_VERSION, "v2": "day6-v2"}
COMPLETION_TOKENS = 2048
MAX_RETRIES = 2


def _sha256(path: Path) -> str:
    return sha256_file(path)


def _repos(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    repos: list[dict[str, Any]] = []
    for kind in ("seeded", "clean", "real"):
        for repo in dataset[kind]:
            repos.append({**repo, "kind": kind})
    return repos


def _selected(
    repos: list[dict[str, Any]],
    *,
    kinds: set[str],
    batch: int | None,
    only: set[str],
) -> list[dict[str, Any]]:
    selected = []
    for repo in repos:
        if kinds and repo["kind"] not in kinds:
            continue
        if batch is not None and repo.get("batch") != batch:
            continue
        if only and repo["id"] not in only:
            continue
        selected.append(repo)
    return selected


def _commit(snapshot: Snapshot) -> str | None:
    try:
        info = git_info(snapshot)
    except Exception:
        return None
    if info.ok:
        head = info.data.get("head")
        return str(head) if head else None
    return None


def _results_dir(prompt_variant: str) -> Path:
    # v2 is a separate experiment and never overwrites or feeds v1 metrics.
    return RESULTS / "v2" if prompt_variant == "v2" else RESULTS


def _result_path(repo_id: str, arm: str, prompt_variant: str = "v1") -> Path:
    return _results_dir(prompt_variant) / f"{arm}-{repo_id}.json"


def _write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _already_done(
    repo_id: str,
    arm: str,
    dataset_sha: str,
    force: bool,
    prompt_variant: str = "v1",
) -> bool:
    if force:
        return False
    path = _result_path(repo_id, arm, prompt_variant)
    if not path.exists():
        return False
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    return bool(record.get("ok")) and record.get("dataset_sha256") == dataset_sha


def _open_repo(repo: dict[str, Any]) -> tuple[Snapshot, str, Path | None]:
    if repo["kind"] == "seeded":
        target = GENERATED / repo["id"]
        if not (target / ".git").is_dir():
            write_repo(repo)
        return Snapshot(target, tracked_only=True), f"eval/_generated/{repo['id']}", None
    cloned = clone_repo(repo["url"], workdir=CLONES)
    return cloned.snapshot, repo["url"], cloned.directory


def _harness_block(
    *,
    model: str,
    max_calls: int,
    pause_seconds: int,
    version: str = HARNESS_VERSION,
) -> dict[str, Any]:
    return {
        "version": version,
        "model": model,
        "max_completion_tokens": COMPLETION_TOKENS,
        "max_retries": MAX_RETRIES,
        "max_model_calls": max_calls,
        "pause_seconds": pause_seconds,
    }


def _scan_record(
    repo: dict[str, Any], snapshot: Snapshot, source: str, dataset_sha: str, truth_sha: str
) -> dict[str, Any]:
    report = run_all(snapshot)
    invalid = []
    candidates = []
    for candidate in report.candidates:
        outcome = check_evidence(candidate.to_finding(), snapshot)
        if not outcome.ok:
            invalid.append(
                {"rule": candidate.rule, "path": candidate.path, "reason": outcome.reason}
            )
        payload = candidate.model_dump(mode="json")
        # The published evidence carries a redacted snippet: the fixtures hold
        # synthetic credential-shaped strings and the repository must not look
        # like it leaks one.
        payload["snippet"] = safe_snippet(
            str(payload.get("category")),
            str(payload.get("path")),
            str(payload.get("snippet", "")),
        )
        candidates.append(payload)
    return {
        "ok": True,
        "arm": "scanners",
        "repo": repo["id"],
        "kind": repo["kind"],
        "source": source,
        "commit": _commit(snapshot),
        "files": len(snapshot),
        "dataset_sha256": dataset_sha,
        "ground_truth_sha256": truth_sha,
        "harness": _harness_block(model="none", max_calls=0, pause_seconds=0),
        "candidates": candidates,
        "checks": [check.model_dump(mode="json") for check in report.checks],
        "invalid_evidence": invalid,
    }


def _agent_record(
    repo: dict[str, Any],
    snapshot: Snapshot,
    source: str,
    dataset_sha: str,
    truth_sha: str,
    *,
    client: GroqClient,
    max_calls: int,
    harness: dict[str, Any],
    prompt_variant: str = "v1",
) -> dict[str, Any]:
    trace_id = new_trace_id()
    trace_dir = TRACES / "v2" if prompt_variant == "v2" else TRACES
    trace_path = trace_dir / f"{repo['id']}-{trace_id}.jsonl"
    trace = JsonlTrace(trace_path)
    session = AuditSession(
        snapshot=snapshot,
        client=client,
        source=source,
        budget=Budget(max_model_calls=max_calls),
        trace=trace,
        trace_id=trace_id,
        prompt_variant=prompt_variant,
    )
    base = {
        "arm": "agent",
        "repo": repo["id"],
        "kind": repo["kind"],
        "source": source,
        "commit": _commit(snapshot),
        "files": len(snapshot),
        "dataset_sha256": dataset_sha,
        "ground_truth_sha256": truth_sha,
        "harness": harness,
        "prompt_variant": prompt_variant,
        "trace": str(trace_path.relative_to(ROOT)).replace("\\", "/"),
    }
    try:
        report = session.run()
    except Exception as exc:  # model error, quota, crash: not a usable result
        return {
            **base,
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "model_calls": 0,
        }
    return {
        **base,
        "ok": report.stop_reason.value != "model_error",
        "error": None if report.stop_reason.value != "model_error" else "model_error",
        "report": report.model_dump(mode="json"),
        "model_calls": report.budget.model_calls,
        "prompt_tokens": report.budget.prompt_tokens,
        "wall_seconds": report.duration_seconds,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.run")
    parser.add_argument("--arm", choices=("scanners", "agent"), required=True)
    parser.add_argument("--kind", action="append", choices=("seeded", "clean", "real"))
    parser.add_argument("--batch", type=int, choices=(1, 2))
    parser.add_argument("--only", default="", help="comma-separated repository ids")
    parser.add_argument("--max-calls", type=int, default=80)
    parser.add_argument(
        "--pause-seconds",
        type=int,
        default=65,
        help="minimum seconds between agent audits (tokens-per-minute pacing)",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--prompt-variant",
        choices=("v1", "v2"),
        default="v1",
        help="v1 is the frozen benchmark; v2 is a separate labelled tuning run",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    dataset = load_dataset()
    repo_list = _selected(
        _repos(dataset),
        kinds=set(args.kind or []),
        batch=args.batch,
        only={item.strip() for item in args.only.split(",") if item.strip()},
    )
    if not repo_list:
        print("no repositories selected", file=sys.stderr)
        return 2

    dataset_sha = _sha256(DATASET)
    truth_sha = _sha256(TRUTH)

    pending = [
        repo
        for repo in repo_list
        if not _already_done(
            repo["id"],
            args.arm,
            dataset_sha,
            args.force,
            prompt_variant=args.prompt_variant,
        )
    ]
    skipped = len(repo_list) - len(pending)
    print(
        f"arm={args.arm} selected={len(repo_list)} pending={len(pending)} "
        f"skipped={skipped} dataset={dataset_sha[:12]}"
    )
    if args.dry_run:
        for repo in pending:
            print(f"  {repo['id']} ({repo['kind']})")
        return 0

    if args.arm == "agent":
        load_dotenv()
        api_key = os.environ.get("GROQ_API_KEY")
        if not api_key:
            print("GROQ_API_KEY is not set; the agent arm needs it.", file=sys.stderr)
            return 2
        client = GroqClient(
            api_key=api_key,
            model=DEFAULT_MODEL,
            max_tokens=COMPLETION_TOKENS,
            max_retries=MAX_RETRIES,
        )
        used = 0
        results_dir = _results_dir(args.prompt_variant)
        for path in results_dir.glob("*.json") if results_dir.is_dir() else []:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record.get("arm") == "agent":
                used += int(record.get("model_calls") or 0)
        print(f"model calls already used by {args.prompt_variant} arm: {used}/{args.max_calls}")
    else:
        client = None
        used = 0

    totals = {"calls": 0, "tokens": 0, "seconds": 0.0, "findings": 0, "errors": 0}
    last_started: float | None = None
    for repo in pending:
        if client is not None:
            remaining = args.max_calls - used
            if remaining < MIN_MODEL_CALLS_PER_AUDIT:
                print(
                    f"stopping: {remaining} model call(s) left, "
                    f"below the {MIN_MODEL_CALLS_PER_AUDIT}-call floor"
                )
                break
            budget = min(MAX_MODEL_CALLS, remaining)
            if last_started is not None and args.pause_seconds > 0:
                wait = args.pause_seconds - (time.monotonic() - last_started)
                if wait > 0:
                    print(f"pacing: {wait:.0f}s to stay inside the tokens-per-minute limit")
                    time.sleep(wait)
            last_started = time.monotonic()
        else:
            budget = 0

        snapshot, source, directory = _open_repo(repo)
        try:
            if client is None:
                record = _scan_record(repo, snapshot, source, dataset_sha, truth_sha)
                line = (
                    f"{repo['id']:<9} {repo['kind']:<7} candidates="
                    f"{len(record['candidates']):<2} invalid={len(record['invalid_evidence'])}"
                )
            else:
                record = _agent_record(
                    repo,
                    snapshot,
                    source,
                    dataset_sha,
                    truth_sha,
                    client=client,
                    max_calls=budget,
                    harness=_harness_block(
                        model=DEFAULT_MODEL,
                        max_calls=budget,
                        pause_seconds=args.pause_seconds,
                        version=HARNESS_VERSIONS[args.prompt_variant],
                    ),
                    prompt_variant=args.prompt_variant,
                )
                calls = int(record.get("model_calls") or 0)
                used += calls
                totals["calls"] += calls
                totals["tokens"] += int(record.get("prompt_tokens") or 0)
                totals["seconds"] += float(record.get("wall_seconds") or 0)
                report = record.get("report") or {}
                totals["findings"] += len(report.get("findings") or [])
                if not record["ok"]:
                    totals["errors"] += 1
                line = (
                    f"{repo['id']:<9} {repo['kind']:<7} calls={calls:<2} "
                    f"tokens={report.get('budget', {}).get('prompt_tokens', 0):<6} "
                    f"stop={report.get('stop_reason', 'error'):<24} "
                    f"findings={len(report.get('findings') or []):<2} "
                    f"rejected={len(report.get('rejected') or [])}"
                )
                if not record["ok"]:
                    line += f" error={record.get('error')}"
                failed = not record["ok"]
        finally:
            if directory is not None:
                remove_tree(directory)

        _write(_result_path(repo["id"], args.arm, args.prompt_variant), record)
        print(line)
        if client is not None and failed:
            print("stopping: the audit ended in model_error; rerun later to resume")
            break

    if client is not None:
        print(
            f"session: calls={totals['calls']} tokens={totals['tokens']} "
            f"seconds={totals['seconds']:.1f} findings={totals['findings']} "
            f"errors={totals['errors']}"
        )
        session = {
            "arm": args.arm,
            "finished_at": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
            "dataset_sha256": dataset_sha,
            "max_calls": args.max_calls,
            "totals": totals,
        }
        suffix = "-v2" if args.prompt_variant == "v2" else ""
        _write(
            RESULTS / "sessions" / f"{session['finished_at']}-{args.arm}{suffix}.json",
            session,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

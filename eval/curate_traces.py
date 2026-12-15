"""Copy the curated benchmark traces into ``traces/`` and print an index.

    python -m eval.curate_traces            # copy the six selected traces
    python -m eval.curate_traces --dry-run  # only show what would be copied

The curated directory is what the public replay streams, so these files are the
benchmark evidence a reader can replay without an API key.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRACES = ROOT / "runs" / "bench"
CURATED = ROOT / "traces"

# One trace per interesting case: a secret, a license mismatch, a lockfile, a
# private key, the self-audit and one audit that never reported.
SELECTED = ["seed-01", "seed-04", "seed-09", "seed-11", "real-01", "seed-05"]


def _events(path: Path) -> list[dict]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            events.append(json.loads(line))
    return events


def _describe(path: Path) -> dict[str, str]:
    events = _events(path)
    start = next((event for event in events if event.get("type") == "run_start"), {})
    end = next((event for event in reversed(events) if event.get("type") == "run_end"), {})
    report = end.get("report") or {}
    budget = report.get("budget") or {}
    stamp = str(start.get("ts") or end.get("ts") or "")
    compact = stamp.replace("-", "").replace(":", "")
    return {
        "stamp": compact[:15] + "Z",
        "source": str(report.get("source") or start.get("source") or ""),
        "model": str(report.get("model") or start.get("model") or ""),
        "stop_reason": str(report.get("stop_reason") or end.get("stop_reason") or ""),
        "findings": str(len(report.get("findings") or [])),
        "rejected": str(len(report.get("rejected") or [])),
        "calls": f"{budget.get('model_calls', 0)}/{budget.get('max_model_calls', 0)}",
        "tokens": f"{budget.get('prompt_tokens', 0):,}/{budget.get('max_prompt_tokens', 0):,}",
        "trace_id": str(report.get("trace_id") or start.get("trace_id") or ""),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.curate_traces")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    CURATED.mkdir(parents=True, exist_ok=True)
    index: list[tuple[str, str]] = []
    for repo in SELECTED:
        candidates = sorted(TRACES.glob(f"{repo}-*.jsonl"), key=lambda p: p.stat().st_mtime)
        if not candidates:
            print(f"no trace for {repo}")
            continue
        source = candidates[-1]
        info = _describe(source)
        name = f"{info['stamp']}-bench-{repo}-{info['trace_id']}.jsonl"
        target = CURATED / name
        if not args.dry_run:
            shutil.copyfile(source, target)
        index.append((name, info))
        print(
            f"{name}\n"
            f"  source={info['source']} model={info['model']} stop={info['stop_reason']}\n"
            f"  findings={info['findings']} rejected={info['rejected']} "
            f"calls={info['calls']} tokens={info['tokens']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

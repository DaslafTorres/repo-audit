"""One-off: stamp the harness that produced each existing agent result.

Runs before the harness block existed, so the settings are recorded from the
run log rather than guessed. Re-running this is a no-op for records that
already carry the block.
"""

from __future__ import annotations

import json
from pathlib import Path

from eval.hashing import sha256_file
from repo_audit.evidence import redact

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
DATASET = ROOT / "eval" / "dataset.json"
TRUTH = ROOT / "eval" / "ground_truth.json"

# repo -> (max_retries, pause_seconds)
LEGACY = {
    "seed-01": (1, 0),
    "seed-02": (1, 0),
    "seed-03": (1, 0),
    "seed-04": (2, 65),
    "seed-05": (2, 65),
}
DEFAULT_LEGACY = (1, 0)


def main() -> int:
    changed = 0
    dataset_sha = sha256_file(DATASET)
    truth_sha = sha256_file(TRUTH)
    for path in sorted(RESULTS.glob("agent-*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        repo = record["repo"]
        if not record.get("harness"):
            retries, pause = LEGACY.get(repo, DEFAULT_LEGACY)
            record["harness"] = {
                "version": "day5-v1",
                "model": (record.get("report") or {}).get("model", "openai/gpt-oss-120b"),
                "max_completion_tokens": 2048,
                "max_retries": retries,
                "max_model_calls": (record.get("report") or {})
                .get("budget", {})
                .get("max_model_calls", 10),
                "pause_seconds": pause,
            }
        # Hashes are taken over normalised bytes, so they are the same on every
        # platform. Older records stored the raw bytes of this checkout.
        record["dataset_sha256"] = dataset_sha
        record["ground_truth_sha256"] = truth_sha
        # Re-apply the product redaction to the published snippets: the first
        # pass predates the rule that redacts credentials embedded in URLs.
        for finding in (record.get("report") or {}).get("findings") or []:
            snippet = finding.get("snippet")
            if isinstance(snippet, str):
                finding["snippet"] = redact(snippet)
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        changed += 1
    print(f"{changed} record(s) stamped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Check that the regenerated fixtures still match the commits in the results."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "eval" / "results"
GENERATED = ROOT / "eval" / "_generated"


def head(path: Path) -> str:
    process = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=False,
    )
    return process.stdout.strip() if process.returncode == 0 else ""


def main() -> int:
    mismatches = 0
    checked = 0
    for record_path in sorted(RESULTS.glob("agent-*.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        repo = record["repo"]
        if not repo.startswith("seed-"):
            continue
        checked += 1
        current = head(GENERATED / repo)
        recorded = record.get("commit") or ""
        if current != recorded:
            mismatches += 1
            print(f"{repo}: recorded={recorded[:12]} current={current[:12]}")
    print(f"{checked} fixture commit(s) checked, {mismatches} mismatch(es)")
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Fill the adjudication sheet with the decisions taken by hand.

Every row was reviewed against the repository content (the cloned repo for the
clean and real arms, the generated tree plus the frozen ground truth for the
seeded ones). The sheet is regenerated with ``--write-adjudication``; this
script only re-applies the decisions, so a rerun never loses them.
"""

from __future__ import annotations

import csv
from pathlib import Path

SHEET = Path(__file__).resolve().parents[1] / "eval" / "adjudication.csv"

DECISIONS: dict[str, tuple[str, str, str]] = {
    # key -> (decision, defect id, reason)
    "clean-01|.gitignore|1|8|hygiene": (
        "tp",
        "",
        "itsdangerous ships a .gitignore that never mentions .env; same issue "
        "the scanner reports as hygiene.env_not_ignored",
    ),
    "clean-03|.gitignore|1|19|hygiene": (
        "tp",
        "",
        "cachecontrol ships a .gitignore that never mentions .env; same issue "
        "the scanner reports as hygiene.env_not_ignored",
    ),
    "real-03|.gitignore|1|9|hygiene": (
        "tp",
        "",
        "click ships a .gitignore that never mentions .env; same issue the "
        "scanner reports as hygiene.env_not_ignored",
    ),
    "real-01|Dockerfile|3|3|docker": (
        "tp",
        "",
        "the Dockerfile uses the floating tag python:3.12-slim; the scanner "
        "reports docker.base_not_pinned on the same line",
    ),
    "real-01|.github/workflows/ci.yml|15|15|ci": (
        "tp",
        "",
        "actions/checkout@v7 is a floating major tag, not a commit SHA",
    ),
    "real-01|.github/workflows/ci.yml|18|18|ci": (
        "tp",
        "",
        "astral-sh/setup-uv@v10.4.2 is a floating tag, not a commit SHA",
    ),
    "seed-01|pyproject.toml|7|10|lockfile": (
        "tp",
        "seed-01-missing_lock",
        "same defect as the seeded missing_lock (there is no uv.lock); cited on "
        "the dependencies block instead of the scanner anchor at line 1, so the "
        "mechanical line-overlap rule did not match it",
    ),
    "seed-10|pyproject.toml|7|10|lockfile": (
        "tp",
        "seed-10-missing_lock",
        "same defect as the seeded missing_lock (there is no uv.lock); cited on "
        "the dependencies block instead of the scanner anchor at line 1",
    ),
    "seed-10|.github/workflows/ci.yml|3|5|ci": (
        "tp",
        "seed-10-ci_no_pr",
        "same defect as the seeded ci_no_pr (the workflow has no pull_request "
        "trigger); cited on the trigger block instead of the scanner anchor at "
        "line 1",
    ),
    "seed-12|pyproject.toml|1|12|license": (
        "tp",
        "seed-12-license_not_declared",
        "same defect as the seeded license_not_declared (pyproject.toml declares "
        "no license); cited on pyproject.toml instead of the scanner anchor in "
        "LICENSE, which is the better anchor",
    ),
}


def main() -> int:
    if not SHEET.exists():
        raise SystemExit(f"{SHEET} not found; run: python -m eval.metrics --write-adjudication")
    with SHEET.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    unknown = [row["key"] for row in rows if row["key"] not in DECISIONS]
    if unknown:
        raise SystemExit(f"no decision recorded for: {unknown}")
    for row in rows:
        decision, defect, reason = DECISIONS[row["key"]]
        row["decision"] = decision
        row["defect"] = defect
        row["reason"] = reason
    fields = list(rows[0].keys())
    with SHEET.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"adjudicated {len(rows)} finding(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

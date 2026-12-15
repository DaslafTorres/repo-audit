"""Print every accepted agent finding so a human can adjudicate it.

python -m eval.inspect_findings            # all reported audits
python -m eval.inspect_findings --repo real-01
python -m eval.inspect_findings --unmatched-only
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from eval.metrics import RESULTS, load_defects
from repo_audit.bench import FindingRef, matches

SEEDED = Path(__file__).resolve().parents[1] / "eval" / "_generated"


def _load_findings(repo_filter: str | None) -> list[tuple[str, dict[str, Any]]]:
    rows: list[tuple[str, dict[str, Any]]] = []
    for path in sorted(RESULTS.glob("agent-*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        if repo_filter and record["repo"] != repo_filter:
            continue
        report = record.get("report") or {}
        if int(report.get("submitted") or 0) == 0:
            continue
        for finding in report.get("findings") or []:
            rows.append((record["repo"], finding))
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.inspect_findings")
    parser.add_argument("--repo", default=None)
    parser.add_argument("--unmatched-only", action="store_true")
    parser.add_argument("--map", action="store_true", dest="show_map")
    args = parser.parse_args(argv)

    defects = load_defects()
    rows = _load_findings(args.repo)

    if args.show_map:
        for repo, finding in rows:
            ref = FindingRef(
                repo=repo,
                category=finding["category"],
                path=finding["path"],
                line_start=finding["line_start"],
                line_end=finding["line_end"],
            )
            hits = [defect for defect in defects if defect.repo == repo and matches(defect, ref)]
            if hits:
                defect = hits[0]
                mark = "OK " if defect.category == finding["category"] else "CAT"
                print(
                    f"{mark} {repo:9} {defect.kind:22} truth={defect.category:12} "
                    f"agent={finding['category']:12} {finding['path']}:{finding['line_start']}"
                )
            else:
                print(
                    f"--  {repo:9} {'(no seeded defect)':22} "
                    f"agent={finding['category']:12} {finding['path']}:{finding['line_start']}"
                )
        return 0

    for repo, finding in rows:
        hit = [
            defect
            for defect in defects
            if defect.repo == repo
            and matches(
                defect,
                FindingRef(
                    repo=repo,
                    category=finding["category"],
                    path=finding["path"],
                    line_start=finding["line_start"],
                    line_end=finding["line_end"],
                ),
            )
        ]
        if args.unmatched_only and hit:
            continue
        state = "MATCHED " + hit[0].kind if hit else "UNMATCHED"
        print(f"[{state}] {repo} | {finding['category']} | {finding['severity']}")
        print(f"  {finding['path']}:{finding['line_start']}-{finding['line_end']}")
        print(f"  title: {finding['title']}")
        snippet = " / ".join(finding["snippet"].splitlines())
        print(f"  snippet: {snippet[:220]}")
        print(f"  why: {finding.get('why', '')[:200]}")
        print("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

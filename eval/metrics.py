"""Aggregate benchmark results into metrics and a markdown table.

python -m eval.metrics --write-adjudication   # refresh the human sheet
python -m eval.metrics                        # summary.json + summary.md
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.hashing import sha256_file
from repo_audit.bench import (
    Defect,
    FindingRef,
    RepoResult,
    adjudication_rows,
    evaluate,
)

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
RESULTS = EVAL / "results"
TRUTH = EVAL / "ground_truth.json"
DATASET = EVAL / "dataset.json"
SHEET = EVAL / "adjudication.csv"
SUMMARY_JSON = RESULTS / "summary.json"
SUMMARY_MD = RESULTS / "summary.md"

SHEET_FIELDS = [
    "key",
    "repo",
    "category",
    "path",
    "line_start",
    "line_end",
    "decision",
    "defect",
    "reason",
]


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def load_defects() -> list[Defect]:
    return [Defect(**item) for item in _load(TRUTH)["defects"]]


def load_results() -> list[RepoResult]:
    results: list[RepoResult] = []
    for path in sorted(RESULTS.glob("*.json")):
        record = _load(path)
        if record.get("arm") == "scanners":
            findings = tuple(
                FindingRef(
                    repo=record["repo"],
                    category=candidate["category"],
                    path=candidate["path"],
                    line_start=candidate["line_start"],
                    line_end=candidate["line_end"],
                )
                for candidate in record.get("candidates", [])
            )
            results.append(
                RepoResult(
                    repo=record["repo"],
                    kind=record["kind"],
                    arm="scanners",
                    ok=bool(record.get("ok")),
                    findings=findings,
                    candidates=len(findings),
                )
            )
            continue
        if record.get("arm") != "agent":
            continue
        report = record.get("report") or {}
        findings = tuple(
            FindingRef(
                repo=record["repo"],
                category=finding["category"],
                path=finding["path"],
                line_start=finding["line_start"],
                line_end=finding["line_end"],
            )
            for finding in report.get("findings", [])
        )
        results.append(
            RepoResult(
                repo=record["repo"],
                kind=record["kind"],
                arm="agent",
                ok=bool(record.get("ok")),
                stop_reason=report.get("stop_reason"),
                findings=findings,
                rejected=len(report.get("rejected") or []),
                submitted=int(report.get("submitted") or 0),
                model_calls=int(record.get("model_calls") or 0),
                prompt_tokens=int(record.get("prompt_tokens") or 0),
                wall_seconds=float(record.get("wall_seconds") or 0.0),
                candidates=int((report.get("scan") or {}).get("candidates") or 0),
                error=record.get("error"),
                reported=int(report.get("submitted") or 0) > 0,
            )
        )
    return results


def load_labels() -> dict[str, str]:
    if not SHEET.exists():
        return {}
    with SHEET.open(encoding="utf-8", newline="") as handle:
        return {
            row["key"]: row["decision"].strip()
            for row in csv.DictReader(handle)
            if row.get("decision", "").strip()
        }


def load_defect_links() -> dict[str, str]:
    """Findings the human linked to a seeded defect they cite on another line."""
    if not SHEET.exists():
        return {}
    with SHEET.open(encoding="utf-8", newline="") as handle:
        return {
            row["key"]: row["defect"].strip()
            for row in csv.DictReader(handle)
            if row.get("defect", "").strip()
        }


def write_sheet(results: list[RepoResult], defects: list[Defect]) -> int:
    labels = load_labels()
    links = load_defect_links()
    rows = adjudication_rows(defects, [r for r in results if r.arm == "agent"])
    SHEET.parent.mkdir(parents=True, exist_ok=True)
    with SHEET.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SHEET_FIELDS)
        writer.writeheader()
        for row in rows:
            row["decision"] = labels.get(row["key"], "")
            row["defect"] = links.get(row["key"], "")
            writer.writerow(row)
    return len(rows)


def build_summary(
    results: list[RepoResult],
    defects: list[Defect],
    labels: dict[str, str],
    defect_links: dict[str, str] | None = None,
):
    summary: dict[str, Any] = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_sha256": _sha(DATASET),
        "ground_truth_sha256": _sha(TRUTH),
        "defects": len(defects),
        "arms": {},
    }
    for arm in ("agent", "scanners"):
        arm_results = [result for result in results if result.arm == arm]
        if arm_results:
            data = evaluate(
                defects,
                arm_results,
                labels=labels,
                defect_links=defect_links if arm == "agent" else None,
            )
            # The markdown table flattens the per-category recall; the JSON
            # keeps it under the recall block. The split happens here so any
            # summary built by this function can be rendered.
            data["rows_by_category"] = data["recall"].pop("by_category")
            summary["arms"][arm] = data
    return summary


def render_markdown(summary: dict[str, Any]) -> str:
    lines = [
        "# Benchmark summary",
        "",
        f"- dataset: `{summary['dataset_sha256'][:16]}`",
        f"- ground truth: `{summary['ground_truth_sha256'][:16]}`",
        f"- defects: {summary['defects']}",
        f"- generated: {summary['generated_at']}",
        "",
    ]
    for arm, data in summary["arms"].items():
        lines += [
            f"## {arm}",
            "",
            "| metric | value |",
            "|---|---|",
            f"| runs | {data['runs']['ok']} ok / {data['runs']['total']} |",
        ]
        if arm == "agent":
            lines.append(
                f"| reported audits | {data['runs']['reported']} reported, "
                f"{data['runs']['unreported']} never called submit_findings |"
            )
        lines += [
            f"| recall | {_pct(data['recall']['value'])} "
            f"({data['recall']['detected']}/{data['recall']['defects']}) |",
        ]
        precision = data["precision"]
        if precision.get("applicable", True):
            lines.append(
                f"| precision | {_pct(precision['value'])} "
                f"(TP {precision['true_positives']}, "
                f"FP {precision['false_positives']}, "
                f"uncertain {precision['uncertain']}, "
                f"unlabelled {precision['unlabelled']}) |"
            )
            lines.append(
                f"| adjudicated by hand | {precision['adjudicable']} findings "
                "(see `eval/adjudication.csv`) |"
            )
        else:
            lines.append("| precision | not adjudicated (scanner arm) |")
        lines += [
            f"| rejected rate | {_pct(data['rejection']['rate'])} "
            f"({data['rejection']['rejected']}/{data['rejection']['submitted']}) |",
            f"| findings | {data['findings']['accepted']} accepted, "
            f"{data['findings']['duplicates']} duplicate, "
            f"{data['findings']['unmatched']} unmatched "
            "(no ground-truth match under the pre-registered rule) |",
            f"| model calls | {data['cost']['model_calls']} total, "
            f"p50 {data['cost']['calls']['p50']}, p95 {data['cost']['calls']['p95']} |",
            f"| prompt tokens | {data['cost']['prompt_tokens']} total, "
            f"p50 {data['cost']['tokens']['p50']}, p95 {data['cost']['tokens']['p95']} |",
            f"| wall seconds | {data['cost']['wall_seconds']['total']} total, "
            f"p50 {data['cost']['wall_seconds']['p50']}, "
            f"p95 {data['cost']['wall_seconds']['p95']} |",
            "",
        ]
        if data["rows_by_category"]:
            lines += ["| category | detected | defects | recall |", "|---|---|---|---|"]
            for category, bucket in sorted(data["rows_by_category"].items()):
                lines.append(
                    f"| {category} | {bucket['detected']} | {bucket['defects']} | "
                    f"{_pct(bucket['recall'])} |"
                )
            lines.append("")
        if data["stop_reasons"]:
            lines.append(
                "stop reasons: "
                + ", ".join(f"{key}={value}" for key, value in data["stop_reasons"].items())
            )
            lines.append("")
        excluded = data.get("excluded_audits") or []
        if excluded:
            lines += [
                "Audits excluded from the recall denominator (never called `submit_findings`):",
                "",
                "| repo | kind | stop reason | calls | prompt tokens |",
                "|---|---|---|---|---|",
            ]
            for item in excluded:
                lines.append(
                    f"| {item['repo']} | {item['kind']} | {item['stop_reason']} | "
                    f"{item['model_calls']} | {item['prompt_tokens']} |"
                )
            lines.append("")
            lines.append(
                f"Defects excluded from the denominator: {data['recall']['excluded_defects']}."
            )
            lines.append("")
        adjusted = data["recall"].get("anchor_adjusted")
        if adjusted:
            lines.append(
                f"Anchor-adjusted recall (post-hoc, not the headline): "
                f"{_pct(adjusted['value'])} "
                f"({adjusted['detected']}/{data['recall']['defects']}). "
                "A finding the human adjudicated as a seeded defect cited on "
                "another line of the same file counts as detected."
            )
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:.1f}%"


def _sha(path: Path) -> str:
    return sha256_file(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.metrics")
    parser.add_argument("--write-adjudication", action="store_true")
    args = parser.parse_args(argv)

    defects = load_defects()
    results = load_results()
    if not results:
        print("no results in eval/results; run an arm first")
        return 2

    if args.write_adjudication:
        count = write_sheet(results, defects)
        print(f"wrote {SHEET} with {count} finding(s) to adjudicate")

    labels = load_labels()
    defect_links = load_defect_links()
    summary = build_summary(results, defects, labels, defect_links)

    SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_JSON.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    SUMMARY_MD.write_text(render_markdown(summary), encoding="utf-8")

    agent = summary["arms"].get("agent")
    if agent:
        adjusted = agent["recall"].get("anchor_adjusted") or {}
        print(
            f"agent: recall {_pct(agent['recall']['value'])} · "
            f"anchor-adjusted {_pct(adjusted.get('value'))} · "
            f"precision {_pct(agent['precision']['value'])} · "
            f"rejected {_pct(agent['rejection']['rate'])} · "
            f"calls {agent['cost']['model_calls']}"
        )
    scanners = summary["arms"].get("scanners")
    if scanners:
        print(
            f"scanners: candidate recall {_pct(scanners['recall']['value'])} · "
            f"candidates {scanners['findings']['accepted']}"
        )
    print(f"wrote {SUMMARY_JSON} and {SUMMARY_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

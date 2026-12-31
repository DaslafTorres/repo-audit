"""The bounded audit loop.

Flow: deterministic scanners -> digest -> model -> tool calls -> validated
findings -> report. Every model call and tool call is gated by the budget. A
run that hits a limit returns a partial report instead of an exception.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from ..config import DEFAULT_MODEL, Budget
from ..evidence import redact
from ..models import SEVERITY_ORDER, Finding
from ..scanners import count_by_severity, run_all
from ..snapshot import Snapshot
from ..tools import TOOL_SCHEMAS, fail, run_tool
from ..tools.git_info import git_info
from .budget import BudgetTracker, StopReason
from .compaction import Turn, build_prompt
from .llm import LLMClient
from .prompt import V2_MAX_INVESTIGATIVE_CALLS, build_task, prompt_content, system_prompt
from .report import AuditReport, BudgetUsage, RejectedFinding, ScanSummary
from .trace import JsonlTrace, MemoryTrace, TraceSink, new_trace_id


@dataclass
class AuditSession:
    """One audit. ``events()`` streams; ``run()`` consumes and returns the report."""

    snapshot: Snapshot
    client: LLMClient
    source: str
    model: str = DEFAULT_MODEL
    budget: Budget = field(default_factory=Budget)
    trace: TraceSink | None = None
    clock: Callable[[], float] = time.monotonic
    trace_id: str = field(default_factory=new_trace_id)
    prompt_variant: str = "v1"
    report: AuditReport | None = field(default=None, init=False)
    _tracker: BudgetTracker = field(init=False, repr=False)
    _trace: TraceSink = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._tracker = BudgetTracker(self.budget, self.clock)
        self._trace = self.trace or MemoryTrace()

    def run(self) -> AuditReport:
        try:
            for _event in self.events():
                pass
        finally:
            self._trace.close()
        if self.report is None:
            raise RuntimeError("audit did not produce a report")
        return self.report

    def events(self) -> Iterator[dict[str, Any]]:
        """Yield every trace event as it happens. The caller closes the trace."""
        tracker = self._tracker
        trace = self._trace
        started = self.clock()
        commit = self._commit()

        yield trace.write(
            "run_start",
            trace_id=self.trace_id,
            mode="live",
            source=self.source,
            commit=commit,
            files=len(self.snapshot),
            model=self.model,
            budget={
                "max_model_calls": self.budget.max_model_calls,
                "max_tool_calls": self.budget.max_tool_calls,
                "max_prompt_tokens": self.budget.max_prompt_tokens,
                "max_context_tokens": self.budget.max_context_tokens,
                "max_wall_seconds": self.budget.max_wall_seconds,
            },
        )

        try:
            scan = run_all(self.snapshot)
            by_severity = count_by_severity(scan)
            failed_checks = [
                {"rule": check.rule, "detail": check.detail}
                for check in scan.checks
                if not check.passed
            ]
            checks_passed = sum(1 for check in scan.checks if check.passed)
            yield trace.write(
                "scan",
                candidates=[
                    {
                        "rule": candidate.rule,
                        "category": candidate.category.value,
                        "severity": candidate.severity_hint.value,
                        "path": candidate.path,
                        "line_start": candidate.line_start,
                        "line_end": candidate.line_end,
                        "title": candidate.title,
                        "why": candidate.why,
                        "snippet": candidate.snippet,
                    }
                    for candidate in scan.candidates
                ],
                checks_passed=checks_passed,
                checks_total=len(scan.checks),
                failed_checks=failed_checks,
                by_severity=by_severity,
            )

            turns: list[Turn] = []
            accepted: dict[tuple[str, str, int, int, str], Finding] = {}
            rejected: list[RejectedFinding] = []
            submitted = 0
            final_text = ""
            stop_reason = StopReason.COMPLETED

            while True:
                progress = (
                    f"{tracker.tool_calls}/{self.budget.max_tool_calls} tool calls used; "
                    f"{len(accepted)} accepted, {len(rejected)} rejected."
                )
                task = build_task(
                    source=self.source,
                    commit=commit,
                    files=len(self.snapshot),
                    scan=scan,
                    model=self.model,
                    budget=self.budget,
                    progress=progress,
                    variant=self.prompt_variant,
                )
                prompt = build_prompt(
                    system_prompt(self.prompt_variant),
                    task,
                    turns,
                    max_context_tokens=self.budget.max_context_tokens,
                )

                if prompt.dropped_results or prompt.truncated_results or prompt.over_limit:
                    yield trace.write(
                        "compaction",
                        estimated_tokens=prompt.estimated_tokens,
                        context_limit=self.budget.max_context_tokens,
                        kept_results=prompt.kept_results,
                        dropped_results=prompt.dropped_results,
                        truncated_results=prompt.truncated_results,
                        over_limit=prompt.over_limit,
                    )
                if prompt.over_limit:
                    stop_reason = StopReason.CONTEXT_EXCEEDED
                    break

                gate = tracker.check_model(prompt.estimated_tokens)
                if gate is not None:
                    stop_reason = gate
                    break

                forced_tool = (
                    "submit_findings"
                    if self.prompt_variant == "v2"
                    and tracker.tool_calls >= V2_MAX_INVESTIGATIVE_CALLS
                    else None
                )
                request_event: dict[str, Any] = {
                    "call": tracker.model_calls + 1,
                    "estimated_tokens": prompt.estimated_tokens,
                    "context_limit": self.budget.max_context_tokens,
                    "remaining_prompt_tokens": tracker.remaining_prompt_tokens(),
                    "remaining_wall_seconds": round(tracker.remaining_wall(), 3),
                }
                if forced_tool is not None:
                    request_event["forced_tool"] = forced_tool
                yield trace.write("model_request", **request_event)

                call_started = self.clock()
                try:
                    if forced_tool is not None:
                        forced_schemas = [
                            schema
                            for schema in TOOL_SCHEMAS
                            if schema["function"]["name"] == forced_tool
                        ]
                        response = self.client.complete(
                            prompt.messages,
                            forced_schemas,
                            timeout=tracker.remaining_wall(),
                            tool_choice="required",
                        )
                    else:
                        response = self.client.complete(
                            prompt.messages,
                            TOOL_SCHEMAS,
                            timeout=tracker.remaining_wall(),
                        )
                except Exception as exc:
                    yield trace.write(
                        "model_error",
                        call=tracker.model_calls + 1,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                    stop_reason = StopReason.MODEL_ERROR
                    break

                duration_ms = round((self.clock() - call_started) * 1000, 1)
                actual_tokens = (
                    response.prompt_tokens
                    if response.prompt_tokens is not None
                    else prompt.estimated_tokens
                )
                tracker.record_model_call(actual_tokens, prompt.estimated_tokens)
                yield trace.write(
                    "model_response",
                    call=tracker.model_calls,
                    content=response.content,
                    tool_calls=[
                        {"id": call.id, "name": call.name, "arguments": call.arguments}
                        for call in response.tool_calls
                    ],
                    prompt_tokens=response.prompt_tokens,
                    completion_tokens=response.completion_tokens,
                    finish_reason=response.finish_reason,
                    model=response.model,
                    duration_ms=duration_ms,
                )

                if not response.tool_calls:
                    final_text = response.content
                    stop_reason = StopReason.COMPLETED
                    break

                assistant = {
                    "role": "assistant",
                    "content": response.content or None,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": call.arguments},
                        }
                        for call in response.tool_calls
                    ],
                }
                turn = Turn(assistant=assistant)
                stopped = False
                submitted_now = False

                for call in response.tool_calls:
                    gate = tracker.check_tool()
                    if gate is not None:
                        stop_reason = gate
                        stopped = True
                        break

                    arguments, parse_error = _parse_arguments(call.arguments)
                    tool_started = self.clock()
                    if parse_error is not None:
                        result = fail(call.name, f"invalid JSON arguments: {parse_error}")
                    else:
                        try:
                            result = run_tool(self.snapshot, call.name, arguments)
                        except Exception as exc:
                            result = fail(
                                call.name,
                                f"tool crashed: {type(exc).__name__}: {exc}",
                            )
                    tracker.record_tool_call()
                    content = prompt_content(result)
                    yield trace.write(
                        "tool_call",
                        call=tracker.tool_calls,
                        name=call.name,
                        arguments=arguments if parse_error is None else call.arguments,
                        ok=result.ok,
                        error=result.error,
                        truncated=result.truncated,
                        result=content,
                        duration_ms=round((self.clock() - tool_started) * 1000, 1),
                    )
                    turn.results.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": content,
                        }
                    )
                    if result.ok and call.name == "submit_findings":
                        submitted += _collect_findings(result, accepted, rejected)
                        submitted_now = True

                turns.append(turn)
                if submitted_now:
                    # submit_findings is the terminal action: it saves the final
                    # model call and keeps eight tool calls inside 12k tokens.
                    stop_reason = StopReason.COMPLETED
                    break
                if stopped:
                    break

            stop_reason = tracker.final_reason(stop_reason)
            findings = sorted(
                accepted.values(),
                key=lambda item: (
                    -SEVERITY_ORDER[item.severity],
                    item.path,
                    item.line_start,
                ),
            )
            summary = redact(final_text).strip()[:2_000]
            if not summary:
                summary = _default_summary(stop_reason, len(findings))

            report = AuditReport(
                trace_id=self.trace_id,
                source=self.source,
                commit=commit,
                files=len(self.snapshot),
                model=self.model,
                stop_reason=stop_reason,
                partial=stop_reason is not StopReason.COMPLETED,
                findings=findings,
                rejected=rejected,
                submitted=submitted,
                rejected_rate=round(len(rejected) / submitted, 4) if submitted else 0.0,
                budget=BudgetUsage(**tracker.usage()),  # type: ignore[arg-type]
                scan=ScanSummary(
                    candidates=len(scan.candidates),
                    checks_passed=checks_passed,
                    checks_total=len(scan.checks),
                    by_severity=by_severity,
                ),
                summary=summary,
                duration_seconds=round(self.clock() - started, 3),
                trace_path=str(self._trace.path) if isinstance(self._trace, JsonlTrace) else None,
            )
            self.report = report

            yield trace.write(
                "run_end",
                stop_reason=stop_reason,
                partial=report.partial,
                findings=len(findings),
                rejected=len(rejected),
                submitted=submitted,
                rejected_rate=report.rejected_rate,
                duration_seconds=report.duration_seconds,
                budget=report.budget.model_dump(mode="json"),
                report=report.model_dump(mode="json"),
            )
        except Exception as exc:
            yield trace.write(
                "run_error",
                error=f"{type(exc).__name__}: {exc}",
            )
            raise

    def _commit(self) -> str | None:
        try:
            info = git_info(self.snapshot)
        except Exception:
            return None
        if info.ok:
            head = info.data.get("head")
            return str(head) if head else None
        return None


def run_audit(
    snapshot: Snapshot,
    client: LLMClient,
    *,
    source: str,
    model: str = DEFAULT_MODEL,
    budget: Budget | None = None,
    trace: TraceSink | None = None,
    clock: Callable[[], float] = time.monotonic,
    trace_id: str | None = None,
    prompt_variant: str = "v1",
) -> AuditReport:
    session = AuditSession(
        snapshot=snapshot,
        client=client,
        source=source,
        model=model,
        budget=budget or Budget(),
        trace=trace,
        clock=clock,
        trace_id=trace_id or new_trace_id(),
        prompt_variant=prompt_variant,
    )
    return session.run()


def _parse_arguments(raw: str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        parsed = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        return None, str(exc)
    if not isinstance(parsed, dict):
        return None, "arguments must be a JSON object"
    return parsed, None


def _collect_findings(
    result: Any,
    accepted: dict[tuple[str, str, int, int, str], Finding],
    rejected: list[RejectedFinding],
) -> int:
    data = result.data or {}
    accepted_items = data.get("accepted") or []
    rejected_items = data.get("rejected") or []

    for item in accepted_items:
        raw = item.get("finding")
        if not isinstance(raw, dict):
            continue
        try:
            finding = Finding.model_validate(raw)
        except ValidationError:
            continue
        key = (
            finding.category.value,
            finding.path,
            finding.line_start,
            finding.line_end,
            finding.title.lower(),
        )
        accepted.setdefault(key, finding)

    for item in rejected_items:
        rejected.append(
            RejectedFinding(
                index=item.get("index"),
                path=item.get("path"),
                reason=str(item.get("reason") or "rejected"),
            )
        )

    return len(accepted_items) + len(rejected_items)


def _default_summary(stop_reason: StopReason, findings: int) -> str:
    if stop_reason is StopReason.COMPLETED:
        if findings:
            return f"Audit complete with {findings} validated finding(s)."
        return "Audit complete; the model submitted no findings."
    return f"Partial report: the run stopped because of {stop_reason.value}."

"""HTTP API: access, the approval-gated SSE audit and the public replay.

The live flow spends zero model tokens until ``/approve`` is called. The clone
happens once, in ``POST /api/audit``; the SSE stream reuses that snapshot, so the
approved commit is exactly the audited commit. Replay streams a stored trace and
never builds a model client.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from . import __version__, access, ratelimit
from .agent import AuditSession, GroqClient, JsonlTrace, default_trace_path, new_trace_id
from .agent.trace import read_trace
from .clone import clone_repo, remove_tree
from .config import (
    APPROVAL_TIMEOUT_SECONDS,
    AUDIT_DB_PATH,
    COOKIE_NAME,
    CURATED_TRACE_DIR,
    MAX_AUDITS_PER_DAY,
    MAX_AUDITS_PER_IP_HOUR,
    MAX_DAILY_MODEL_CALLS,
    MIN_MODEL_CALLS_PER_AUDIT,
    PLAN_TTL_SECONDS,
    SESSION_TTL_SECONDS,
    TRACE_DIR,
    Budget,
)
from .errors import RepoAuditError
from .plans import AuditGate, Plan, PlanStore
from .scanners import count_by_severity, run_all
from .scanners.base import Candidate, ScanReport
from .snapshot import Snapshot
from .tools.git_info import git_info

_TRACE_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass
class Settings:
    db_path: Path = field(default_factory=lambda: Path(AUDIT_DB_PATH))
    trace_dir: Path = field(default_factory=lambda: Path(TRACE_DIR))
    curated_dir: Path = field(default_factory=lambda: Path(CURATED_TRACE_DIR))
    cookie_secret: str = field(default_factory=lambda: os.environ.get("AUDIT_COOKIE_SECRET", ""))
    cookie_secure: bool = field(
        default_factory=lambda: os.environ.get("AUDIT_COOKIE_SECURE", "0") == "1"
    )
    # Only trust X-Forwarded-For behind a proxy that overwrites it (Modal).
    trust_forwarded_for: bool = field(
        default_factory=lambda: os.environ.get("AUDIT_TRUST_PROXY", "0") == "1"
    )
    session_ttl: int = SESSION_TTL_SECONDS
    plan_ttl: int = PLAN_TTL_SECONDS
    approval_timeout: float = APPROVAL_TIMEOUT_SECONDS
    replay_delay: float = 0.0
    max_per_ip_hour: int = MAX_AUDITS_PER_IP_HOUR
    max_per_day: int = MAX_AUDITS_PER_DAY
    max_daily_model_calls: int = MAX_DAILY_MODEL_CALLS
    min_model_calls: int = MIN_MODEL_CALLS_PER_AUDIT


class AuditRequest(BaseModel):
    url: str = Field(min_length=1, max_length=500)


def build_client() -> GroqClient | None:
    """The live client, or None when the environment has no key. Tests override."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        return None
    return GroqClient(api_key=api_key)


# --- helpers -----------------------------------------------------------------


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _plans(request: Request) -> PlanStore:
    return request.app.state.plans


def client_ip(request: Request) -> str:
    if _settings(request).trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def sse(event: dict[str, Any]) -> str:
    payload = json.dumps(event, ensure_ascii=False)
    return f"event: {event.get('type', 'message')}\ndata: {payload}\n\n"


def _http_status(reason: str) -> int:
    """A revoked or expired code is forbidden; an exhausted quota is too many."""
    return 429 if reason == "exhausted" else 403


def _reason_message(reason: str) -> str:
    return {
        "unknown": "that invitation code is not valid",
        "expired": "that invitation code has expired",
        "revoked": "that invitation code has been revoked",
        "exhausted": "that invitation code has no audits left",
        "no_session": "a valid invitation code is required",
    }.get(reason, "that invitation code is not valid")


def _candidate_summary(candidate: Candidate) -> dict[str, Any]:
    return {
        "rule": candidate.rule,
        "category": candidate.category.value,
        "severity": candidate.severity_hint.value,
        "path": candidate.path,
        "line_start": candidate.line_start,
        "line_end": candidate.line_end,
        "title": candidate.title,
    }


def _scope(snapshot: Snapshot, scan: ScanReport) -> dict[str, Any]:
    budget = Budget()
    checks_passed = sum(1 for check in scan.checks if check.passed)
    return {
        "files": len(snapshot),
        "bytes": sum(entry.size for entry in snapshot.files),
        "candidates": len(scan.candidates),
        "by_severity": count_by_severity(scan),
        "checks_passed": checks_passed,
        "checks_total": len(scan.checks),
        "budget": {
            "max_tool_calls": budget.max_tool_calls,
            "max_prompt_tokens": budget.max_prompt_tokens,
            "max_wall_seconds": budget.max_wall_seconds,
        },
    }


def _commit(snapshot: Snapshot) -> str | None:
    try:
        info = git_info(snapshot)
    except Exception:
        return None
    if info.ok:
        head = info.data.get("head")
        return str(head) if head else None
    return None


def _safe_trace_path(directory: Path, trace_id: str) -> Path | None:
    if not _TRACE_ID_RE.match(trace_id):
        return None
    root = directory.resolve()
    candidate = (root / f"{trace_id}.jsonl").resolve()
    if not candidate.is_file() or not candidate.is_relative_to(root):
        return None
    return candidate


def _as_replay(event: dict[str, Any]) -> dict[str, Any]:
    copied = dict(event)
    if copied.get("type") == "run_start":
        copied["mode"] = "replay"
        copied["replay"] = True
    elif copied.get("type") == "run_end":
        report = dict(copied.get("report") or {})
        report["mode"] = "replay"
        copied["report"] = report
    return copied


# --- dependencies ------------------------------------------------------------


def current_session(request: Request) -> dict[str, Any] | None:
    settings = _settings(request)
    token = request.cookies.get(COOKIE_NAME)
    payload = access.verify_session(settings.cookie_secret, token)
    if payload is None:
        return None
    return access.session_status(settings.db_path, str(payload["sub"]))


def require_session(
    status: Annotated[dict[str, Any] | None, Depends(current_session)],
) -> dict[str, Any]:
    if status is None:
        raise HTTPException(status_code=401, detail=_reason_message("no_session"))
    if not status.get("authenticated"):
        reason = str(status.get("reason", "unknown"))
        raise HTTPException(status_code=_http_status(reason), detail=_reason_message(reason))
    return status


# --- routes ------------------------------------------------------------------

router = APIRouter()


@router.get("/api/config")
def get_config(request: Request) -> dict[str, Any]:
    settings = _settings(request)
    budget = Budget()
    return {
        "service": "repo-audit",
        "version": __version__,
        "mode": "read-only",
        "thesis": "The LLM judges, the code supplies the facts.",
        "budget": {
            "max_tool_calls": budget.max_tool_calls,
            "max_prompt_tokens": budget.max_prompt_tokens,
            "max_context_tokens": budget.max_context_tokens,
            "max_wall_seconds": budget.max_wall_seconds,
        },
        "limits": {
            "audits_per_ip_hour": settings.max_per_ip_hour,
            "audits_per_day": settings.max_per_day,
            "model_calls_per_day": settings.max_daily_model_calls,
            "approval_timeout_seconds": settings.approval_timeout,
        },
        "access": "recorded replay is public; live audits require an invitation code",
    }


@router.post("/api/access")
def redeem(request: Request, response: Response, code: str = Form(...)) -> dict[str, Any]:
    settings = _settings(request)
    invite_id, reason = access.verify_code(settings.db_path, code)
    if invite_id is None or reason != "ok":
        raise HTTPException(status_code=_http_status(reason), detail=_reason_message(reason))
    token = access.sign_session(settings.cookie_secret, invite_id, ttl=settings.session_ttl)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=settings.session_ttl,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return access.session_status(settings.db_path, invite_id)


@router.delete("/api/access")
def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/api/access/status")
def access_status(
    status: Annotated[dict[str, Any] | None, Depends(current_session)],
) -> dict[str, Any]:
    if status is None:
        return {"authenticated": False, "reason": "no_session"}
    return status


@router.post("/api/audit")
def start_audit(
    payload: AuditRequest,
    request: Request,
    status: Annotated[dict[str, Any], Depends(require_session)],
) -> dict[str, Any]:
    settings = _settings(request)
    allowed, reason = ratelimit.check_audit(
        settings.db_path,
        ip=client_ip(request),
        max_per_ip_hour=settings.max_per_ip_hour,
        max_per_day=settings.max_per_day,
        max_daily_model_calls=settings.max_daily_model_calls,
        min_model_calls=settings.min_model_calls,
    )
    if not allowed:
        raise HTTPException(status_code=429, detail=ratelimit.describe_limit(reason))

    url = payload.url.strip()
    try:
        cloned = clone_repo(url)
    except RepoAuditError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        scan = run_all(cloned.snapshot)
    except Exception as exc:
        remove_tree(cloned.directory)
        raise HTTPException(status_code=500, detail=f"scan failed: {exc}") from exc

    scope = _scope(cloned.snapshot, scan)
    candidates = [_candidate_summary(candidate) for candidate in scan.candidates]
    commit = _commit(cloned.snapshot)
    plan = _plans(request).create(
        invite_id=str(status["invite_id"]),
        source=url,
        commit=commit,
        snapshot=cloned.snapshot,
        scan=scan,
        scope=scope,
        candidates=candidates,
        directory=cloned.directory,
    )
    return {
        "plan_id": plan.plan_id,
        "source": url,
        "commit": commit,
        "scope": scope,
        "candidates": candidates,
    }


@router.post("/api/audit/{plan_id}/approve")
async def approve(
    plan_id: str,
    request: Request,
    status: Annotated[dict[str, Any], Depends(require_session)],
) -> dict[str, Any]:
    settings = _settings(request)
    plans = _plans(request)
    plan = plans.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="unknown or expired plan")
    if plan.invite_id != status.get("invite_id"):
        raise HTTPException(status_code=403, detail="this plan belongs to another session")
    if plan.approved:
        # Double-clicking approve must not spend a second use.
        return {"approved": True, "plan_id": plan_id}
    if plan.rejected:
        raise HTTPException(status_code=409, detail="this plan was already rejected")
    if build_client() is None:
        plans.remove(plan_id)
        raise HTTPException(status_code=503, detail="live audits are not configured on this server")

    invite_status = access.session_status(settings.db_path, plan.invite_id)
    if not invite_status.get("authenticated"):
        plans.remove(plan_id)
        reason = str(invite_status.get("reason", "unknown"))
        raise HTTPException(status_code=_http_status(reason), detail=_reason_message(reason))

    allowed, reason = ratelimit.consume_audit(
        settings.db_path,
        ip=client_ip(request),
        max_per_ip_hour=settings.max_per_ip_hour,
        max_per_day=settings.max_per_day,
        max_daily_model_calls=settings.max_daily_model_calls,
        min_model_calls=settings.min_model_calls,
    )
    if not allowed:
        plans.remove(plan_id)
        raise HTTPException(status_code=429, detail=ratelimit.describe_limit(reason))

    invite_reason = access.consume_invite(settings.db_path, plan.invite_id)
    if invite_reason != "ok":
        plans.remove(plan_id)
        raise HTTPException(
            status_code=_http_status(invite_reason), detail=_reason_message(invite_reason)
        )

    plan.approved = True
    plan.approval.set()
    return {"approved": True, "plan_id": plan_id}


@router.post("/api/audit/{plan_id}/reject")
async def reject(
    plan_id: str,
    request: Request,
    status: Annotated[dict[str, Any], Depends(require_session)],
) -> dict[str, Any]:
    plan = _plans(request).get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="unknown or expired plan")
    if plan.invite_id != status.get("invite_id"):
        raise HTTPException(status_code=403, detail="this plan belongs to another session")
    if plan.approved:
        raise HTTPException(status_code=409, detail="this plan was already approved")
    plan.rejected = True
    plan.approval.set()
    return {"rejected": True, "plan_id": plan_id}


@router.get("/api/audit/{plan_id}/events")
async def audit_events(
    plan_id: str,
    request: Request,
    status: Annotated[dict[str, Any], Depends(require_session)],
) -> StreamingResponse:
    settings = _settings(request)
    plans = _plans(request)
    plan = plans.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="unknown or expired plan")
    if plan.invite_id != status.get("invite_id"):
        raise HTTPException(status_code=403, detail="this plan belongs to another session")
    return StreamingResponse(
        _stream_plan(plan, settings, plans, request.app.state.audit_gate),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _stream_plan(plan: Plan, settings: Settings, plans: PlanStore, gate: AuditGate):
    acquired = False
    try:
        yield sse(
            {
                "type": "plan",
                "plan_id": plan.plan_id,
                "source": plan.source,
                "commit": plan.commit,
                "scope": plan.scope,
                "candidates": plan.candidates,
                "approval_timeout_seconds": settings.approval_timeout,
            }
        )
        try:
            await asyncio.wait_for(plan.approval.wait(), timeout=settings.approval_timeout)
        except TimeoutError:
            yield sse({"type": "plan_expired", "plan_id": plan.plan_id})
            return

        if plan.rejected or not plan.approved:
            yield sse({"type": "plan_rejected", "plan_id": plan.plan_id})
            return

        if gate.busy:
            yield sse(
                {
                    "type": "queued",
                    "position": gate.waiting + 1,
                    "message": "waiting for the current audit to finish",
                }
            )
        await gate.acquire()
        acquired = True

        remaining_calls = settings.max_daily_model_calls - ratelimit.model_calls_used(
            settings.db_path
        )
        if remaining_calls < 1:
            yield sse(
                {
                    "type": "run_error",
                    "error": "the daily model-call budget is exhausted; try again tomorrow",
                }
            )
            return

        client = build_client()
        if client is None:
            yield sse({"type": "run_error", "error": "GROQ_API_KEY is not configured"})
            return

        default_budget = Budget()
        run_budget = Budget(max_model_calls=min(default_budget.max_model_calls, remaining_calls))
        trace_id = new_trace_id()
        trace_path = default_trace_path(plan.source, trace_id, directory=settings.trace_dir)
        trace = JsonlTrace(trace_path)
        session = AuditSession(
            snapshot=plan.snapshot,
            client=client,
            source=plan.source,
            budget=run_budget,
            trace=trace,
            trace_id=trace_id,
        )

        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        def worker() -> None:
            try:
                for event in session.events():
                    loop.call_soon_threadsafe(queue.put_nowait, ("event", event))
            except Exception as exc:
                loop.call_soon_threadsafe(
                    queue.put_nowait, ("error", f"{type(exc).__name__}: {exc}")
                )
            finally:
                trace.close()
                loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

        threading.Thread(target=worker, name=f"audit-{plan.plan_id}", daemon=True).start()

        try:
            while True:
                kind, payload = await queue.get()
                if kind == "event":
                    yield sse(payload)
                elif kind == "error":
                    yield sse({"type": "run_error", "error": payload})
                    break
                else:
                    break
        finally:
            report = session.report
            if report is not None:
                access.log_usage(
                    settings.db_path,
                    plan.invite_id,
                    source=report.source,
                    stop_reason=report.stop_reason.value,
                    prompt_tokens=report.budget.prompt_tokens,
                    tool_calls=report.budget.tool_calls,
                    trace_id=report.trace_id,
                )
                ratelimit.record_model_calls(
                    settings.db_path,
                    report.budget.model_calls,
                    max_daily_model_calls=settings.max_daily_model_calls,
                )
    finally:
        plans.remove(plan.plan_id)
        if acquired:
            gate.release()


@router.get("/api/traces")
def list_traces(request: Request) -> dict[str, Any]:
    settings = _settings(request)
    items: list[dict[str, Any]] = []
    if settings.curated_dir.is_dir():
        for path in sorted(settings.curated_dir.glob("*.jsonl")):
            item = _trace_summary(path)
            if item is not None:
                items.append(item)
    return {"count": len(items), "traces": items}


def _trace_summary(path: Path) -> dict[str, Any] | None:
    try:
        events = read_trace(path)
    except (OSError, ValueError):
        return None
    if not events:
        return None
    start = next((event for event in events if event.get("type") == "run_start"), {})
    end = next((event for event in reversed(events) if event.get("type") == "run_end"), {})
    report = end.get("report") or {}
    return {
        "id": path.stem,
        "source": report.get("source") or start.get("source"),
        "model": report.get("model") or start.get("model"),
        "stop_reason": report.get("stop_reason") or end.get("stop_reason"),
        "findings": len(report.get("findings") or []),
        "rejected": len(report.get("rejected") or []),
        "submitted": report.get("submitted"),
        "rejected_rate": report.get("rejected_rate"),
        "duration_seconds": report.get("duration_seconds") or end.get("duration_seconds"),
        "trace_id": report.get("trace_id") or start.get("trace_id"),
        "events": len(events),
    }


@router.get("/api/traces/{trace_id}/events")
async def replay_events(trace_id: str, request: Request) -> StreamingResponse:
    settings = _settings(request)
    path = _safe_trace_path(settings.curated_dir, trace_id)
    if path is None:
        raise HTTPException(status_code=404, detail="unknown trace")
    events = read_trace(path)
    return StreamingResponse(
        _stream_replay(events, settings.replay_delay),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _stream_replay(events: list[dict[str, Any]], delay: float):
    for event in events:
        yield sse(_as_replay(event))
        if delay:
            await asyncio.sleep(delay)


def build_router() -> APIRouter:
    return router


__all__ = ["AuditRequest", "Settings", "build_client", "build_router", "client_ip", "sse"]

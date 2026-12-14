"""In-process store for plans awaiting approval.

A plan holds the one clone the user is about to audit. It exists so the scope
can be shown before any model token is spent, and it is removed as soon as the
run starts, is rejected or expires. The store is deliberately per-process: the
Modal deployment runs a single container so the SSE stream and the approval
request always meet the same snapshot.
"""

from __future__ import annotations

import asyncio
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .clone import remove_tree
from .config import PLAN_TTL_SECONDS
from .scanners.base import ScanReport
from .snapshot import Snapshot


class AuditGate:
    """Allow one live audit at a time; later streams wait instead of failing.

    Two concurrent audits would double the request rate against Groq's free
    tier. The gate is per process, like the plan store, and only held while a
    model is running; waiting for approval does not occupy it.
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._waiting = 0

    @property
    def busy(self) -> bool:
        return self._lock.locked()

    @property
    def waiting(self) -> int:
        return self._waiting

    async def acquire(self) -> None:
        self._waiting += 1
        try:
            await self._lock.acquire()
        finally:
            self._waiting -= 1

    def release(self) -> None:
        self._lock.release()


@dataclass
class Plan:
    plan_id: str
    invite_id: str
    source: str
    commit: str | None
    snapshot: Snapshot
    scan: ScanReport
    scope: dict[str, Any]
    candidates: list[dict[str, Any]]
    directory: Path | None
    created_at: float = field(default_factory=time.monotonic)
    approval: asyncio.Event = field(default_factory=asyncio.Event)
    approved: bool = False
    rejected: bool = False

    def cleanup(self) -> None:
        if self.directory is not None:
            remove_tree(self.directory)
            self.directory = None


class PlanStore:
    def __init__(self, *, ttl: float = PLAN_TTL_SECONDS) -> None:
        self._plans: dict[str, Plan] = {}
        self._ttl = ttl
        self._lock = threading.Lock()

    def create(
        self,
        *,
        invite_id: str,
        source: str,
        commit: str | None,
        snapshot: Snapshot,
        scan: ScanReport,
        scope: dict[str, Any],
        candidates: list[dict[str, Any]],
        directory: Path | None,
    ) -> Plan:
        with self._lock:
            self._sweep_locked(time.monotonic())
            plan = Plan(
                plan_id=secrets.token_urlsafe(9),
                invite_id=invite_id,
                source=source,
                commit=commit,
                snapshot=snapshot,
                scan=scan,
                scope=scope,
                candidates=candidates,
                directory=directory,
            )
            self._plans[plan.plan_id] = plan
            return plan

    def get(self, plan_id: str) -> Plan | None:
        with self._lock:
            plan = self._plans.get(plan_id)
            if plan is None:
                return None
            if time.monotonic() - plan.created_at > self._ttl:
                self._plans.pop(plan_id, None)
                plan.cleanup()
                return None
            return plan

    def remove(self, plan_id: str) -> None:
        with self._lock:
            plan = self._plans.pop(plan_id, None)
        if plan is not None:
            plan.cleanup()

    def sweep(self, now: float | None = None) -> int:
        with self._lock:
            return self._sweep_locked(time.monotonic() if now is None else now)

    def _sweep_locked(self, now: float) -> int:
        expired = [
            plan_id for plan_id, plan in self._plans.items() if now - plan.created_at > self._ttl
        ]
        for plan_id in expired:
            self._plans.pop(plan_id).cleanup()
        return len(expired)

    def __len__(self) -> int:
        return len(self._plans)


__all__ = ["AuditGate", "Plan", "PlanStore"]

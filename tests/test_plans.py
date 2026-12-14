from __future__ import annotations

import asyncio
from pathlib import Path

from repo_audit.plans import AuditGate, PlanStore
from repo_audit.scanners.base import ScanReport
from repo_audit.snapshot import Snapshot


def _plan(store: PlanStore, tmp_path: Path, *, directory: Path | None = None):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    return store.create(
        invite_id="inv_test",
        source="https://github.com/owner/repo",
        commit=None,
        snapshot=Snapshot(repo),
        scan=ScanReport(scanner="all"),
        scope={"files": 0},
        candidates=[],
        directory=directory,
    )


def test_plan_store_remove_cleans_the_clone(tmp_path: Path) -> None:
    store = PlanStore(ttl=60)
    directory = tmp_path / "clone"
    directory.mkdir()
    (directory / "file.txt").write_text("data", encoding="utf-8")

    plan = _plan(store, tmp_path, directory=directory)
    assert store.get(plan.plan_id) is plan
    assert len(store) == 1

    store.remove(plan.plan_id)

    assert store.get(plan.plan_id) is None
    assert not directory.exists()
    assert len(store) == 0


def test_plan_store_expires_and_cleans_up(tmp_path: Path) -> None:
    store = PlanStore(ttl=60)
    directory = tmp_path / "clone"
    directory.mkdir()
    plan = _plan(store, tmp_path, directory=directory)
    plan.created_at -= 120

    assert store.get(plan.plan_id) is None
    assert not directory.exists()
    assert len(store) == 0


def test_plan_store_sweep_removes_only_expired(tmp_path: Path) -> None:
    store = PlanStore(ttl=60)
    old = _plan(store, tmp_path)
    fresh = _plan(store, tmp_path)
    old.created_at -= 120

    assert store.sweep() == 1
    assert store.get(old.plan_id) is None
    assert store.get(fresh.plan_id) is fresh


def test_gate_runs_one_audit_at_a_time() -> None:
    async def scenario() -> list[str]:
        gate = AuditGate()
        order: list[str] = []

        async def job(name: str) -> None:
            await gate.acquire()
            try:
                order.append(f"{name}:start")
                await asyncio.sleep(0)
                order.append(f"{name}:end")
            finally:
                gate.release()

        await asyncio.gather(job("a"), job("b"))
        return order

    order = asyncio.run(scenario())

    assert order in (
        ["a:start", "a:end", "b:start", "b:end"],
        ["b:start", "b:end", "a:start", "a:end"],
    )


def test_gate_reports_busy_and_waiting() -> None:
    async def scenario() -> tuple[bool, int, int]:
        gate = AuditGate()
        await gate.acquire()
        waiting = asyncio.create_task(gate.acquire())
        await asyncio.sleep(0)
        busy, pending = gate.busy, gate.waiting
        gate.release()
        await waiting
        still_waiting = gate.waiting
        gate.release()
        return busy, pending, still_waiting

    busy, pending, still_waiting = asyncio.run(scenario())

    assert busy is True
    assert pending == 1
    assert still_waiting == 0

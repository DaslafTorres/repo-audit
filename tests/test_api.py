from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from repo_audit import access, ratelimit
from repo_audit.api import Settings, client_ip
from repo_audit.clone import CloneResult
from repo_audit.config import COOKIE_NAME
from repo_audit.main import create_app
from repo_audit.snapshot import Snapshot
from support.factory import build_minimal, init_git_repo
from support.scripted_llm import ScriptedClient, tool_call

FINDING = {
    "category": "hygiene",
    "severity": "low",
    "title": "Demo finding",
    "path": "README.md",
    "line_start": 1,
    "line_end": 1,
    "snippet": "# demo",
    "recommendation": "Fix it.",
}
CODE = "RA-ABCD-EFGH"


def _settings(tmp_path: Path, **overrides) -> Settings:
    settings = Settings(
        db_path=tmp_path / "audit.db",
        trace_dir=tmp_path / "runs",
        curated_dir=tmp_path / "traces",
        cookie_secret="test-secret",
        cookie_secure=False,
        approval_timeout=5.0,
        plan_ttl=60.0,
        replay_delay=0.0,
        max_per_ip_hour=3,
        max_per_day=10,
        max_daily_model_calls=60,
        min_model_calls=3,
    )
    return replace(settings, **overrides) if overrides else settings


def _add_invite(
    db_path: Path,
    *,
    code: str = CODE,
    quota: int = 5,
    expires_at: int | None = None,
    revoked_at: int | None = None,
) -> str:
    access.init_db(db_path)
    invite_id = access.new_invite_id()
    now = int(datetime.now(UTC).timestamp())
    with access.db_connection(db_path) as connection:
        connection.execute(
            "INSERT INTO invites (id, code_hash, created_at, expires_at, quota, revoked_at, "
            "label) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                invite_id,
                access.hash_code(code),
                now,
                expires_at if expires_at is not None else now + 3600,
                quota,
                revoked_at,
                "test",
            ),
        )
    return invite_id


def _redeem(client: TestClient, code: str = CODE) -> None:
    response = client.post("/api/access", data={"code": code})
    assert response.status_code == 200, response.text


def _fake_clone(monkeypatch, repo_root: Path, work_root: Path, calls: list[str] | None = None):
    counter = {"n": 0}

    def clone(url: str, **_kwargs) -> CloneResult:
        counter["n"] += 1
        if calls is not None:
            calls.append(url)
        directory = work_root / f"clone-{counter['n']}"
        directory.mkdir(parents=True, exist_ok=True)
        return CloneResult(
            snapshot=Snapshot(repo_root),
            directory=directory,
            url=url,
            owner="owner",
            repo="repo",
        )

    monkeypatch.setattr("repo_audit.api.clone_repo", clone)


def _use_client(monkeypatch, responses) -> ScriptedClient:
    client = ScriptedClient(responses)
    monkeypatch.setattr("repo_audit.api.build_client", lambda: client)
    return client


def _read_sse(response) -> list[dict]:
    events: list[dict] = []
    current: dict = {}
    for line in response.iter_lines():
        if line.startswith("event: "):
            current = {"event": line[len("event: ") :]}
        elif line.startswith("data: "):
            current["data"] = json.loads(line[len("data: ") :])
        elif not line and current:
            events.append(current)
            current = {}
    if current:
        events.append(current)
    return events


def _types(events: list[dict]) -> list[str]:
    return [event["event"] for event in events]


@pytest.fixture
def repo_root(tmp_path: Path) -> Path:
    root = build_minimal(tmp_path / "fixture")
    init_git_repo(root)
    return root


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return _settings(tmp_path)


@pytest.fixture
def client(settings: Settings) -> TestClient:
    return TestClient(create_app(settings))


def test_health_and_index(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    index = client.get("/")
    assert index.status_code == 200
    assert "repo-audit" in index.text


def test_config_exposes_budget_and_limits(client: TestClient) -> None:
    payload = client.get("/api/config").json()

    assert payload["mode"] == "read-only"
    assert payload["budget"]["max_tool_calls"] == 8
    assert payload["budget"]["max_prompt_tokens"] == 12_000
    assert payload["limits"]["audits_per_ip_hour"] == 3
    assert payload["limits"]["audits_per_day"] == 10
    assert "replay" in payload["access"]


def _request(app, forwarded: str | None = None) -> Request:
    headers = []
    if forwarded is not None:
        headers.append((b"x-forwarded-for", forwarded.encode()))
    return Request({"type": "http", "app": app, "headers": headers, "client": ("10.0.0.1", 1234)})


def test_forwarded_for_is_only_trusted_behind_a_proxy(settings: Settings) -> None:
    direct = create_app(settings)
    assert client_ip(_request(direct, "203.0.113.9")) == "10.0.0.1"

    proxied = create_app(replace(settings, trust_forwarded_for=True))
    assert client_ip(_request(proxied, "203.0.113.9, 10.0.0.1")) == "203.0.113.9"


def test_redeem_unknown_code_does_not_set_cookie(client: TestClient) -> None:
    response = client.post("/api/access", data={"code": "RA-NOPE-NOPE"})

    assert response.status_code == 403
    assert "not valid" in response.json()["detail"]
    assert COOKIE_NAME not in client.cookies


def test_codes_are_not_accepted_from_the_query_string(client: TestClient) -> None:
    response = client.post(f"/api/access?code={CODE}")

    assert response.status_code == 422
    assert COOKIE_NAME not in client.cookies


def test_redeem_expired_and_revoked_codes(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    now = int(time.time())
    _add_invite(settings.db_path, code="RA-EXPR-EXPR", expires_at=now - 10)
    _add_invite(settings.db_path, code="RA-REVO-REVO", revoked_at=now - 10)

    expired = client.post("/api/access", data={"code": "RA-EXPR-EXPR"})
    revoked = client.post("/api/access", data={"code": "RA-REVO-REVO"})

    assert expired.status_code == 403
    assert "expired" in expired.json()["detail"]
    assert revoked.status_code == 403
    assert "revoked" in revoked.json()["detail"]


def test_session_lifecycle(client: TestClient, settings: Settings) -> None:
    invite_id = _add_invite(settings.db_path, quota=2)

    status = client.get("/api/access/status").json()
    assert status == {"authenticated": False, "reason": "no_session"}

    _redeem(client)
    status = client.get("/api/access/status").json()
    assert status["authenticated"] is True
    assert status["invite_id"] == invite_id
    assert status["remaining"] == 2

    assert client.delete("/api/access").status_code == 200
    assert client.get("/api/access/status").json()["reason"] == "no_session"


def test_audit_requires_session(client: TestClient) -> None:
    response = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})

    assert response.status_code == 401
    assert "invitation code" in response.json()["detail"]


def test_revoked_session_is_rejected(client: TestClient, settings: Settings) -> None:
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    with access.db_connection(settings.db_path) as connection:
        connection.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ?",
            (int(time.time()), invite_id),
        )

    response = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})

    assert response.status_code == 403
    assert "revoked" in response.json()["detail"]
    assert client.get("/api/access/status").json()["authenticated"] is False


def test_plan_shows_scope_without_spending_tokens(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    client_spy = _use_client(monkeypatch, [])

    response = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})

    assert response.status_code == 200, response.text
    plan = response.json()
    assert plan["plan_id"]
    assert plan["source"] == "https://github.com/owner/repo"
    assert plan["commit"]
    assert plan["scope"]["files"] > 0
    assert plan["scope"]["budget"]["max_tool_calls"] == 8
    assert plan["candidates"]
    assert all("rule" in candidate for candidate in plan["candidates"])
    assert client_spy.calls == []
    assert ratelimit.model_calls_used(settings.db_path) == 0
    assert access.session_status(settings.db_path, invite_id)["remaining"] == 5


def test_approve_streams_live_audit_and_logs_usage(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    invite_id = _add_invite(settings.db_path, quota=2)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    scripted = _use_client(
        monkeypatch,
        [tool_call("submit_findings", {"findings": [FINDING]}, prompt_tokens=1_500)],
    )

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    approved = client.post(f"/api/audit/{plan['plan_id']}/approve")
    assert approved.status_code == 200

    # A double click must not spend a second use or cancel the run.
    assert client.post(f"/api/audit/{plan['plan_id']}/approve").status_code == 200
    assert client.post(f"/api/audit/{plan['plan_id']}/reject").status_code == 409

    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        assert response.status_code == 200
        events = _read_sse(response)

    types = _types(events)
    assert types[0] == "plan"
    assert "run_start" in types
    assert "scan" in types
    assert "tool_call" in types
    assert types[-1] == "run_end"
    assert "run_error" not in types

    start = next(event["data"] for event in events if event["event"] == "run_start")
    assert start["mode"] == "live"
    assert start["source"] == "https://github.com/owner/repo"

    report = next(event["data"] for event in events if event["event"] == "run_end")["report"]
    assert report["mode"] == "live"
    assert report["stop_reason"] == "completed"
    assert len(report["findings"]) == 1
    assert report["rejected_rate"] == 0.0
    assert report["budget"]["model_calls"] == 1
    assert len(scripted.calls) == 1

    usage = access.usage_for(settings.db_path, invite_id)
    assert len(usage) == 1
    assert usage[0]["stop_reason"] == "completed"
    assert usage[0]["prompt_tokens"] == 1_500
    assert usage[0]["trace_id"] == report["trace_id"]
    assert ratelimit.model_calls_used(settings.db_path) == 1
    assert access.session_status(settings.db_path, invite_id)["remaining"] == 1

    assert client.get(f"/api/audit/{plan['plan_id']}/events").status_code == 404


def test_reject_never_builds_a_model_client(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")

    def explode():
        raise AssertionError("reject must not build a model client")

    monkeypatch.setattr("repo_audit.api.build_client", explode)

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    assert client.post(f"/api/audit/{plan['plan_id']}/reject").status_code == 200

    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        events = _read_sse(response)

    assert _types(events) == ["plan", "plan_rejected"]
    assert access.usage_for(settings.db_path, invite_id) == []
    assert ratelimit.model_calls_used(settings.db_path) == 0
    assert access.session_status(settings.db_path, invite_id)["remaining"] == 5
    assert client.get(f"/api/audit/{plan['plan_id']}/events").status_code == 404


def test_approve_without_key_does_not_spend_quota(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    monkeypatch.setattr("repo_audit.api.build_client", lambda: None)

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    response = client.post(f"/api/audit/{plan['plan_id']}/approve")

    assert response.status_code == 503
    assert "not configured" in response.json()["detail"]
    assert access.session_status(settings.db_path, invite_id)["remaining"] == 5
    assert ratelimit.model_calls_used(settings.db_path) == 0
    assert client.get(f"/api/audit/{plan['plan_id']}/events").status_code == 404


def test_approval_window_expires_without_model_calls(
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    settings = replace(settings, approval_timeout=0.05)
    client = TestClient(create_app(settings))
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")

    def explode():
        raise AssertionError("expired plan must not build a model client")

    monkeypatch.setattr("repo_audit.api.build_client", explode)

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        events = _read_sse(response)

    assert _types(events) == ["plan", "plan_expired"]
    assert access.usage_for(settings.db_path, invite_id) == []
    assert ratelimit.model_calls_used(settings.db_path) == 0
    assert client.get(f"/api/audit/{plan['plan_id']}/events").status_code == 404


def test_plan_belongs_to_the_session_that_created_it(
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _add_invite(settings.db_path, code=CODE, quota=5)
    _add_invite(settings.db_path, code="RA-ZZZZ-ZZZZ", quota=5)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")

    app = create_app(settings)
    owner = TestClient(app)
    other = TestClient(app)
    _redeem(owner, CODE)
    _redeem(other, "RA-ZZZZ-ZZZZ")

    plan = owner.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    plan_id = plan["plan_id"]

    assert other.post(f"/api/audit/{plan_id}/approve").status_code == 403
    assert other.post(f"/api/audit/{plan_id}/reject").status_code == 403
    assert other.get(f"/api/audit/{plan_id}/events").status_code == 403
    assert owner.post(f"/api/audit/{plan_id}/reject").status_code == 200


def test_revocation_after_plan_blocks_approval(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    invite_id = _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()

    with access.db_connection(settings.db_path) as connection:
        connection.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ?",
            (int(time.time()), invite_id),
        )

    response = client.post(f"/api/audit/{plan['plan_id']}/approve")
    assert response.status_code == 403
    assert "revoked" in response.json()["detail"]
    assert ratelimit.model_calls_used(settings.db_path) == 0


def test_exhausted_invite_cannot_start_another_audit(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _add_invite(settings.db_path, quota=1)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    _use_client(monkeypatch, [tool_call("submit_findings", {"findings": []})])

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    assert client.post(f"/api/audit/{plan['plan_id']}/approve").status_code == 200
    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        _read_sse(response)

    response = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})

    assert response.status_code == 429
    assert "no audits left" in response.json()["detail"]


def test_daily_model_cap_clamps_the_run_budget(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _add_invite(settings.db_path, quota=5)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    _use_client(
        monkeypatch,
        [
            tool_call("read_file", {"path": "README.md", "start": 1, "end": 1}, id=f"c{i}")
            for i in range(4)
        ],
    )

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    ratelimit.record_model_calls(settings.db_path, 57)
    assert client.post(f"/api/audit/{plan['plan_id']}/approve").status_code == 200

    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        events = _read_sse(response)

    report = next(event["data"] for event in events if event["event"] == "run_end")["report"]
    assert report["stop_reason"] == "max_model_calls"
    assert report["partial"] is True
    assert report["budget"]["model_calls"] == 3
    assert report["budget"]["max_model_calls"] == 3
    assert ratelimit.model_calls_used(settings.db_path) == 60

    blocked = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})
    assert blocked.status_code == 429
    assert "model-call budget" in blocked.json()["detail"]


def test_per_ip_limit_returns_429(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _add_invite(settings.db_path, quota=10)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    _use_client(monkeypatch, [tool_call("submit_findings", {"findings": []})])

    for _ in range(3):
        plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
        assert client.post(f"/api/audit/{plan['plan_id']}/approve").status_code == 200
        with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
            _read_sse(response)

    response = client.post("/api/audit", json={"url": "https://github.com/owner/repo"})

    assert response.status_code == 429
    assert "too many audits" in response.json()["detail"]


def test_unknown_plan_is_404(client: TestClient, settings: Settings) -> None:
    _add_invite(settings.db_path)
    _redeem(client)

    assert client.post("/api/audit/nope/approve").status_code == 404
    assert client.post("/api/audit/nope/reject").status_code == 404
    assert client.get("/api/audit/nope/events").status_code == 404


def test_rejected_findings_rate_is_published(
    client: TestClient,
    settings: Settings,
    repo_root: Path,
    tmp_path: Path,
    monkeypatch,
) -> None:
    _add_invite(settings.db_path)
    _redeem(client)
    _fake_clone(monkeypatch, repo_root, tmp_path / "work")
    bad = dict(FINDING, path="missing.py")
    _use_client(
        monkeypatch,
        [tool_call("submit_findings", {"findings": [FINDING, bad]})],
    )

    plan = client.post("/api/audit", json={"url": "https://github.com/owner/repo"}).json()
    client.post(f"/api/audit/{plan['plan_id']}/approve")
    with client.stream("GET", f"/api/audit/{plan['plan_id']}/events") as response:
        events = _read_sse(response)

    report = next(event["data"] for event in events if event["event"] == "run_end")["report"]
    assert report["submitted"] == 2
    assert len(report["findings"]) == 1
    assert len(report["rejected"]) == 1
    assert report["rejected_rate"] == 0.5

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from repo_audit import access

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _stamp(moment: datetime) -> int:
    return int(moment.timestamp())


def _insert(
    db_path: Path,
    *,
    code: str = "RA-ABCD-EFGH",
    invite_id: str = "inv_test000001",
    quota: int = 3,
    uses: int = 0,
    expires_at: int | None = None,
    revoked_at: int | None = None,
) -> str:
    access.init_db(db_path)
    with access.db_connection(db_path) as connection:
        connection.execute(
            "INSERT INTO invites (id, code_hash, created_at, expires_at, quota, uses, "
            "revoked_at, label) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                invite_id,
                access.hash_code(code),
                _stamp(NOW) - 60,
                expires_at if expires_at is not None else _stamp(NOW) + 3600,
                quota,
                uses,
                revoked_at,
                "test",
            ),
        )
    return invite_id


def test_hash_code_normalizes_and_never_stores_plaintext(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, code="RA-ABCD-EFGH")

    assert access.normalize_code("ra-abcd-efgh") == "RAABCDEFGH"
    assert access.hash_code("ra-abcd-efgh") == access.hash_code("RA-ABCD-EFGH")
    row = access.get_invite(db_path, invite_id)
    assert row is not None
    assert row["code_hash"] != "RAABCDEFGH"
    assert len(str(row["code_hash"])) == 64
    raw = db_path.read_bytes()
    assert b"ABCD" not in raw


def test_verify_code_accepts_case_and_separators(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, code="RA-ABCD-EFGH")

    found, reason = access.verify_code(db_path, "  raabcd efgh ", now=NOW)

    assert found == invite_id
    assert reason == "ok"


def test_verify_code_unknown(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    access.init_db(db_path)

    assert access.verify_code(db_path, "RA-NOPE-NOPE", now=NOW) == (None, "unknown")


def test_verify_does_not_spend_quota(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, quota=2)

    for _ in range(5):
        assert access.verify_code(db_path, "RA-ABCD-EFGH", now=NOW) == (invite_id, "ok")

    status = access.session_status(db_path, invite_id, now=NOW)
    assert status["uses"] == 0
    assert status["remaining"] == 2


def test_consume_code_exhausts_quota(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, quota=2)

    assert access.consume_code(db_path, "RA-ABCD-EFGH", now=NOW) == "ok"
    assert access.consume_code(db_path, "raabcdefgh", now=NOW) == "ok"
    assert access.consume_code(db_path, "RA-ABCD-EFGH", now=NOW) == "exhausted"
    assert access.verify_code(db_path, "RA-ABCD-EFGH", now=NOW) == (invite_id, "exhausted")

    status = access.session_status(db_path, invite_id, now=NOW)
    assert status["uses"] == 2
    assert status["remaining"] == 0
    assert status["authenticated"] is False


def test_expired_code_is_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, expires_at=_stamp(NOW) - 1)

    assert access.verify_code(db_path, "RA-ABCD-EFGH", now=NOW) == (invite_id, "expired")
    assert access.consume_code(db_path, "RA-ABCD-EFGH", now=NOW) == "expired"
    status = access.session_status(db_path, invite_id, now=NOW)
    assert status["authenticated"] is False
    assert status["reason"] == "expired"


def test_revoked_code_is_rejected(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path, revoked_at=_stamp(NOW) - 1)

    assert access.consume_code(db_path, "RA-ABCD-EFGH", now=NOW) == "revoked"
    status = access.session_status(db_path, invite_id, now=NOW)
    assert status["authenticated"] is False
    assert status["reason"] == "revoked"


def test_revocation_after_session_still_wins(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path)
    assert access.session_status(db_path, invite_id, now=NOW)["authenticated"] is True

    with access.db_connection(db_path) as connection:
        connection.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ?", (_stamp(NOW), invite_id)
        )

    status = access.session_status(db_path, invite_id, now=NOW)
    assert status["authenticated"] is False
    assert status["reason"] == "revoked"


def test_session_status_unknown_invite(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    access.init_db(db_path)

    status = access.session_status(db_path, "inv_missing", now=NOW)
    assert status["authenticated"] is False
    assert status["reason"] == "unknown"


def test_usage_log_roundtrip(tmp_path: Path) -> None:
    db_path = tmp_path / "audit.db"
    invite_id = _insert(db_path)

    access.log_usage(
        db_path,
        invite_id,
        source="https://github.com/owner/repo",
        stop_reason="completed",
        prompt_tokens=4100,
        tool_calls=3,
        trace_id="abc123",
        now=NOW,
    )
    access.log_usage(
        db_path,
        invite_id,
        source="https://github.com/owner/other",
        stop_reason="max_wall_seconds",
        prompt_tokens=12000,
        tool_calls=8,
        trace_id="def456",
        now=NOW + timedelta(seconds=10),
    )

    rows = access.usage_for(db_path, invite_id)
    assert len(rows) == 2
    assert rows[0]["trace_id"] == "def456"
    assert rows[0]["invite_id"] == invite_id
    assert rows[1]["prompt_tokens"] == 4100


def test_session_cookie_roundtrip_and_tamper(tmp_path: Path) -> None:
    secret = "s3cret"
    token = access.sign_session(secret, "inv_abc", now=NOW, ttl=60)

    payload = access.verify_session(secret, token, now=NOW)
    assert payload is not None
    assert payload["sub"] == "inv_abc"

    assert access.verify_session(secret, token, now=NOW + timedelta(seconds=61)) is None
    assert access.verify_session("other", token, now=NOW) is None
    assert access.verify_session(secret, token + "x", now=NOW) is None
    assert access.verify_session(secret, "garbage", now=NOW) is None
    assert access.verify_session("", token, now=NOW) is None
    assert access.verify_session(secret, None, now=NOW) is None


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "audit.db"
    access.init_db(db_path)
    access.init_db(db_path)

    with sqlite3.connect(db_path) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"invites", "usage"} <= tables

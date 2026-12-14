"""Invitation codes and signed sessions for the invite-only live mode.

The web server can verify and consume codes; it cannot create them. Code
generation lives in ``scripts/invites.py``, which is excluded from the wheel
and from the web image. That separation is the point: anyone who can run the
app still cannot mint an invitation.

Codes are stored as SHA-256 hashes. A signed cookie proves that a browser
redeemed a code; the database is still re-checked on every audit, because a
cookie is not a quota.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from .config import AUDIT_DB_PATH, SESSION_TTL_SECONDS

# Unambiguous alphabet: no 0/O, no 1/I.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_PREFIX = "RA"
CODE_GROUPS = 2
CODE_GROUP_SIZE = 4

SCHEMA = """
CREATE TABLE IF NOT EXISTS invites (
    id          TEXT PRIMARY KEY,
    code_hash   TEXT NOT NULL UNIQUE,
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    quota       INTEGER NOT NULL,
    uses        INTEGER NOT NULL DEFAULT 0,
    revoked_at  INTEGER,
    label       TEXT
);
CREATE TABLE IF NOT EXISTS usage (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    invite_id     TEXT NOT NULL,
    ts            INTEGER NOT NULL,
    source        TEXT,
    stop_reason   TEXT,
    prompt_tokens INTEGER,
    tool_calls    INTEGER,
    trace_id      TEXT
);
CREATE INDEX IF NOT EXISTS usage_invite ON usage (invite_id);
"""


def connect(db_path: Path | str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    return connection


@contextmanager
def db_connection(db_path: Path | str) -> Iterator[sqlite3.Connection]:
    connection = connect(db_path)
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db(db_path: Path | str = AUDIT_DB_PATH) -> None:
    with db_connection(db_path) as connection:
        connection.executescript(SCHEMA)


def normalize_code(code: str) -> str:
    """Canonical form: uppercase alphanumerics, so RA-ABCD-EFGH == raabcdefgh."""
    return "".join(character for character in (code or "").upper() if character.isalnum())


def hash_code(code: str) -> str:
    return hashlib.sha256(normalize_code(code).encode("utf-8")).hexdigest()


def _now_seconds(now: datetime | None) -> int:
    return int((now or datetime.now(UTC)).timestamp())


def _reason(row: sqlite3.Row, now: int) -> str:
    if row["revoked_at"] is not None:
        return "revoked"
    if int(row["expires_at"]) <= now:
        return "expired"
    if int(row["uses"]) >= int(row["quota"]):
        return "exhausted"
    return "ok"


def verify_code(
    db_path: Path | str, code: str, *, now: datetime | None = None
) -> tuple[str | None, str]:
    """Return ``(invite_id, reason)`` without mutating anything."""
    stamp = _now_seconds(now)
    with db_connection(db_path) as connection:
        row = connection.execute(
            "SELECT * FROM invites WHERE code_hash = ?", (hash_code(code),)
        ).fetchone()
    if row is None:
        return None, "unknown"
    return str(row["id"]), _reason(row, stamp)


def consume_invite(db_path: Path | str, invite_id: str, *, now: datetime | None = None) -> str:
    """Atomically spend one use of an invitation. Returns the reason."""
    stamp = _now_seconds(now)
    with db_connection(db_path) as connection:
        row = connection.execute("SELECT * FROM invites WHERE id = ?", (invite_id,)).fetchone()
        if row is None:
            return "unknown"
        reason = _reason(row, stamp)
        if reason != "ok":
            return reason
        cursor = connection.execute(
            "UPDATE invites SET uses = uses + 1 "
            "WHERE id = ? AND uses < quota AND revoked_at IS NULL AND expires_at > ?",
            (invite_id, stamp),
        )
        if cursor.rowcount == 1:
            return "ok"
        refreshed = connection.execute(
            "SELECT * FROM invites WHERE id = ?", (invite_id,)
        ).fetchone()
        return _reason(refreshed, stamp) if refreshed is not None else "unknown"


def consume_code(db_path: Path | str, code: str, *, now: datetime | None = None) -> str:
    """Resolve a plaintext code and spend one use. Returns the reason."""
    invite_id, reason = verify_code(db_path, code, now=now)
    if invite_id is None or reason != "ok":
        return reason
    return consume_invite(db_path, invite_id, now=now)


def get_invite(db_path: Path | str, invite_id: str) -> dict[str, object] | None:
    with db_connection(db_path) as connection:
        row = connection.execute("SELECT * FROM invites WHERE id = ?", (invite_id,)).fetchone()
    return dict(row) if row is not None else None


def session_status(
    db_path: Path | str, invite_id: str, *, now: datetime | None = None
) -> dict[str, object]:
    stamp = _now_seconds(now)
    row = get_invite(db_path, invite_id)
    if row is None:
        return {"authenticated": False, "reason": "unknown"}
    reason = _reason_from_dict(row, stamp)
    quota = int(row["quota"])
    uses = int(row["uses"])
    return {
        "authenticated": reason == "ok",
        "reason": reason,
        "invite_id": invite_id,
        "quota": quota,
        "uses": uses,
        "remaining": max(0, quota - uses),
        "expires_at": int(row["expires_at"]),
        "label": row.get("label"),
    }


def _reason_from_dict(row: dict[str, object], now: int) -> str:
    if row.get("revoked_at") is not None:
        return "revoked"
    if int(row["expires_at"]) <= now:  # type: ignore[arg-type]
        return "expired"
    if int(row["uses"]) >= int(row["quota"]):  # type: ignore[arg-type]
        return "exhausted"
    return "ok"


def log_usage(
    db_path: Path | str,
    invite_id: str,
    *,
    source: str | None,
    stop_reason: str | None,
    prompt_tokens: int | None,
    tool_calls: int | None,
    trace_id: str | None,
    now: datetime | None = None,
) -> None:
    with db_connection(db_path) as connection:
        connection.execute(
            "INSERT INTO usage (invite_id, ts, source, stop_reason, prompt_tokens, tool_calls, "
            "trace_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                invite_id,
                _now_seconds(now),
                source,
                stop_reason,
                prompt_tokens,
                tool_calls,
                trace_id,
            ),
        )


def usage_for(db_path: Path | str, invite_id: str) -> list[dict[str, object]]:
    with db_connection(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM usage WHERE invite_id = ? ORDER BY ts DESC", (invite_id,)
        ).fetchall()
    return [dict(row) for row in rows]


# --- signed session cookie ---------------------------------------------------


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _signature(secret: str, body: str) -> str:
    return hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()


def sign_session(
    secret: str,
    invite_id: str,
    *,
    now: datetime | None = None,
    ttl: int = SESSION_TTL_SECONDS,
) -> str:
    stamp = _now_seconds(now)
    payload = {"sub": invite_id, "iat": stamp, "exp": stamp + ttl}
    body = _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    return f"{body}.{_signature(secret, body)}"


def verify_session(
    secret: str, token: str | None, *, now: datetime | None = None
) -> dict[str, object] | None:
    if not secret or not token or "." not in token:
        return None
    body, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature, _signature(secret, body)):
        return None
    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict):
        return None
    subject = payload.get("sub")
    expires = payload.get("exp")
    if not isinstance(subject, str) or not isinstance(expires, int):
        return None
    if expires <= _now_seconds(now):
        return None
    return payload


def new_invite_id() -> str:
    """Only the admin script should call this; kept here so ids stay consistent."""
    return f"inv_{secrets.token_hex(6)}"


__all__ = [
    "CODE_ALPHABET",
    "CODE_GROUPS",
    "CODE_GROUP_SIZE",
    "CODE_PREFIX",
    "SCHEMA",
    "consume_code",
    "consume_invite",
    "db_connection",
    "get_invite",
    "hash_code",
    "init_db",
    "log_usage",
    "new_invite_id",
    "normalize_code",
    "session_status",
    "sign_session",
    "usage_for",
    "verify_code",
    "verify_session",
]

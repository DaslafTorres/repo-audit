"""Three-layer rate limiting backed by the same SQLite file as the invites.

The binding limit is Groq's daily request bucket (100 requests/day as of
2026-12-14). Ten audits at ~5 model calls each fit; the model-call cap leaves
headroom for retries so a bad day cannot burn the whole bucket in one run.

Counters live in SQLite so a container restart does not reset the day.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from .access import db_connection
from .config import (
    MAX_AUDITS_PER_DAY,
    MAX_AUDITS_PER_IP_HOUR,
    MAX_DAILY_MODEL_CALLS,
    MIN_MODEL_CALLS_PER_AUDIT,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS ratelimit (
    bucket     TEXT NOT NULL,
    kind       TEXT NOT NULL,
    count      INTEGER NOT NULL DEFAULT 0,
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (bucket, kind)
);
"""


def init_db(db_path: Path | str) -> None:
    with db_connection(db_path) as connection:
        connection.executescript(SCHEMA)


def _stamp(now: datetime | None) -> int:
    return int((now or datetime.now(UTC)).timestamp())


def _day(now: datetime) -> str:
    return now.strftime("%Y%m%d")


def _hour(now: datetime) -> str:
    return now.strftime("%Y%m%d%H")


def _count(bucket: str, kind: str, db_path: Path | str) -> int:
    with db_connection(db_path) as connection:
        row = connection.execute(
            "SELECT count FROM ratelimit WHERE bucket = ? AND kind = ?", (bucket, kind)
        ).fetchone()
    return int(row["count"]) if row is not None else 0


def _increment(connection, bucket: str, kind: str, limit: int, stamp: int) -> bool:
    """Increment only while under ``limit``; returns False when already at it."""
    connection.execute(
        "INSERT OR IGNORE INTO ratelimit (bucket, kind, count, updated_at) VALUES (?, ?, 0, ?)",
        (bucket, kind, stamp),
    )
    cursor = connection.execute(
        "UPDATE ratelimit SET count = count + 1, updated_at = ? "
        "WHERE bucket = ? AND kind = ? AND count < ?",
        (stamp, bucket, kind, limit),
    )
    return cursor.rowcount == 1


def check_audit(
    db_path: Path | str,
    *,
    ip: str,
    now: datetime | None = None,
    max_per_ip_hour: int = MAX_AUDITS_PER_IP_HOUR,
    max_per_day: int = MAX_AUDITS_PER_DAY,
    max_daily_model_calls: int = MAX_DAILY_MODEL_CALLS,
    min_model_calls: int = MIN_MODEL_CALLS_PER_AUDIT,
) -> tuple[bool, str]:
    """Read-only check used before cloning, so a refused run costs nothing."""
    moment = now or datetime.now(UTC)
    if _count(f"ip:{ip}", f"audit:{_hour(moment)}", db_path) >= max_per_ip_hour:
        return False, "ip_hour"
    if _count("global", f"audit:{_day(moment)}", db_path) >= max_per_day:
        return False, "daily_audits"
    used = _count("global", f"model:{_day(moment)}", db_path)
    if used + min_model_calls > max_daily_model_calls:
        return False, "daily_model_calls"
    return True, "ok"


def consume_audit(
    db_path: Path | str,
    *,
    ip: str,
    now: datetime | None = None,
    max_per_ip_hour: int = MAX_AUDITS_PER_IP_HOUR,
    max_per_day: int = MAX_AUDITS_PER_DAY,
    max_daily_model_calls: int = MAX_DAILY_MODEL_CALLS,
    min_model_calls: int = MIN_MODEL_CALLS_PER_AUDIT,
) -> tuple[bool, str]:
    """Atomically spend one audit across the per-IP and global buckets."""
    moment = now or datetime.now(UTC)
    stamp = _stamp(moment)
    hour_kind = f"audit:{_hour(moment)}"
    day_kind = f"audit:{_day(moment)}"
    with db_connection(db_path) as connection:
        ip_count = connection.execute(
            "SELECT count FROM ratelimit WHERE bucket = ? AND kind = ?",
            (f"ip:{ip}", hour_kind),
        ).fetchone()
        if ip_count is not None and int(ip_count["count"]) >= max_per_ip_hour:
            connection.rollback()
            return False, "ip_hour"
        day_count = connection.execute(
            "SELECT count FROM ratelimit WHERE bucket = 'global' AND kind = ?", (day_kind,)
        ).fetchone()
        if day_count is not None and int(day_count["count"]) >= max_per_day:
            connection.rollback()
            return False, "daily_audits"
        model_count = connection.execute(
            "SELECT count FROM ratelimit WHERE bucket = 'global' AND kind = ?",
            (f"model:{_day(moment)}",),
        ).fetchone()
        used = int(model_count["count"]) if model_count is not None else 0
        if used + min_model_calls > max_daily_model_calls:
            connection.rollback()
            return False, "daily_model_calls"

        if not _increment(connection, "global", day_kind, max_per_day, stamp):
            connection.rollback()
            return False, "daily_audits"
        if not _increment(connection, f"ip:{ip}", hour_kind, max_per_ip_hour, stamp):
            # Do not leak the global increment when the per-IP bucket is full.
            connection.rollback()
            return False, "ip_hour"
    return True, "ok"


def record_model_calls(
    db_path: Path | str,
    count: int,
    *,
    now: datetime | None = None,
    max_daily_model_calls: int = MAX_DAILY_MODEL_CALLS,
) -> int:
    """Add the model calls a finished audit actually used. Returns the day total."""
    if count <= 0:
        return model_calls_used(db_path, now=now)
    moment = now or datetime.now(UTC)
    stamp = _stamp(moment)
    kind = f"model:{_day(moment)}"
    with db_connection(db_path) as connection:
        connection.execute(
            "INSERT OR IGNORE INTO ratelimit (bucket, kind, count, updated_at) "
            "VALUES ('global', ?, 0, ?)",
            (kind, stamp),
        )
        connection.execute(
            "UPDATE ratelimit SET count = count + ?, updated_at = ? "
            "WHERE bucket = 'global' AND kind = ?",
            (count, stamp, kind),
        )
    return model_calls_used(db_path, now=moment)


def model_calls_used(db_path: Path | str, *, now: datetime | None = None) -> int:
    moment = now or datetime.now(UTC)
    return _count("global", f"model:{_day(moment)}", db_path)


def describe_limit(reason: str) -> str:
    return {
        "ip_hour": "too many audits from this address; try again in an hour",
        "daily_audits": "the daily audit quota is exhausted; try again tomorrow",
        "daily_model_calls": "the daily model-call budget is exhausted; try again tomorrow",
    }.get(reason, "audit quota exhausted")


__all__ = [
    "SCHEMA",
    "check_audit",
    "consume_audit",
    "describe_limit",
    "init_db",
    "model_calls_used",
    "record_model_calls",
]

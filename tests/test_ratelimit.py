from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from repo_audit import access, ratelimit

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def _init(tmp_path: Path) -> Path:
    db_path = tmp_path / "audit.db"
    access.init_db(db_path)
    ratelimit.init_db(db_path)
    return db_path


def test_per_ip_limit_is_three_per_hour(tmp_path: Path) -> None:
    db_path = _init(tmp_path)

    for _ in range(3):
        allowed, reason = ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW)
        assert (allowed, reason) == (True, "ok")

    assert ratelimit.check_audit(db_path, ip="1.2.3.4", now=NOW) == (False, "ip_hour")
    assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW) == (False, "ip_hour")

    # Another address is unaffected.
    assert ratelimit.consume_audit(db_path, ip="5.6.7.8", now=NOW) == (True, "ok")


def test_per_ip_limit_resets_next_hour(tmp_path: Path) -> None:
    db_path = _init(tmp_path)
    for _ in range(3):
        assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW)[0]

    later = NOW + timedelta(hours=1)
    assert ratelimit.check_audit(db_path, ip="1.2.3.4", now=later) == (True, "ok")
    assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=later) == (True, "ok")


def test_global_daily_limit_is_ten(tmp_path: Path) -> None:
    db_path = _init(tmp_path)
    accepted = 0
    for index in range(12):
        ip = f"10.0.0.{index}"
        allowed, reason = ratelimit.consume_audit(db_path, ip=ip, now=NOW)
        if allowed:
            accepted += 1
        else:
            assert reason == "daily_audits"
    assert accepted == 10
    assert ratelimit.check_audit(db_path, ip="192.168.0.1", now=NOW) == (False, "daily_audits")


def test_global_daily_limit_resets_next_day(tmp_path: Path) -> None:
    db_path = _init(tmp_path)
    for index in range(10):
        assert ratelimit.consume_audit(db_path, ip=f"10.0.0.{index}", now=NOW)[0]
    assert ratelimit.check_audit(db_path, ip="192.168.0.1", now=NOW) == (False, "daily_audits")

    tomorrow = NOW + timedelta(days=1)
    assert ratelimit.check_audit(db_path, ip="192.168.0.1", now=tomorrow) == (True, "ok")


def test_failed_per_ip_does_not_leak_global_count(tmp_path: Path) -> None:
    db_path = _init(tmp_path)
    for _ in range(3):
        assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW)[0]

    assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW) == (False, "ip_hour")

    # Seven global slots must remain, not six.
    for index in range(7):
        allowed, reason = ratelimit.consume_audit(db_path, ip=f"10.0.0.{index}", now=NOW)
        assert (allowed, reason) == (True, "ok")
    assert ratelimit.consume_audit(db_path, ip="10.0.0.99", now=NOW) == (False, "daily_audits")


def test_model_call_cap_refuses_when_reserve_does_not_fit(tmp_path: Path) -> None:
    db_path = _init(tmp_path)

    used = ratelimit.record_model_calls(db_path, 57, now=NOW)
    assert used == 57
    assert ratelimit.check_audit(db_path, ip="1.2.3.4", now=NOW) == (True, "ok")

    ratelimit.record_model_calls(db_path, 1, now=NOW)
    assert ratelimit.model_calls_used(db_path, now=NOW) == 58
    assert ratelimit.check_audit(db_path, ip="1.2.3.4", now=NOW) == (
        False,
        "daily_model_calls",
    )
    assert ratelimit.consume_audit(db_path, ip="1.2.3.4", now=NOW) == (
        False,
        "daily_model_calls",
    )


def test_record_model_calls_ignores_zero_and_accumulates(tmp_path: Path) -> None:
    db_path = _init(tmp_path)

    assert ratelimit.record_model_calls(db_path, 0, now=NOW) == 0
    assert ratelimit.record_model_calls(db_path, 4, now=NOW) == 4
    assert ratelimit.record_model_calls(db_path, 3, now=NOW) == 7
    assert ratelimit.model_calls_used(db_path, now=NOW + timedelta(days=1)) == 0


def test_describe_limit_is_human_readable() -> None:
    for reason in ("ip_hour", "daily_audits", "daily_model_calls", "other"):
        assert ratelimit.describe_limit(reason)

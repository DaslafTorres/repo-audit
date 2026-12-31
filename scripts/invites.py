"""Admin CLI for invitation codes.

Not part of the package, the Dockerfile or the web image. The server can only
verify and consume codes; this script is the only thing that creates them.
Codes are shown once and stored only as SHA-256 hashes.

Local use:      uv run python scripts/invites.py create --count 3
Production use: modal run scripts/invites.py -- create --count 3
"""

from __future__ import annotations

import argparse
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

# Works from a source checkout without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from repo_audit.access import (
    CODE_ALPHABET,
    CODE_GROUP_SIZE,
    CODE_GROUPS,
    CODE_PREFIX,
    db_connection,
    hash_code,
    init_db,
    new_invite_id,
)
from repo_audit.config import AUDIT_DB_PATH


def generate_code() -> str:
    groups = [
        "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_GROUP_SIZE))
        for _ in range(CODE_GROUPS)
    ]
    return f"{CODE_PREFIX}-" + "-".join(groups)


def _now() -> int:
    return int(datetime.now(UTC).timestamp())


def _format(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, UTC).strftime("%Y-%m-%d %H:%M UTC")


def _status(row, now: int) -> str:
    if row["revoked_at"] is not None:
        return "revoked"
    if int(row["expires_at"]) <= now:
        return "expired"
    if int(row["uses"]) >= int(row["quota"]):
        return "exhausted"
    return "active"


def create(
    db_path: str,
    *,
    count: int,
    quota: int,
    days: int,
    label: str | None,
) -> int:
    if count < 1 or quota < 1 or days < 1:
        print("count, quota and days must be positive", file=sys.stderr)
        return 2

    init_db(db_path)
    now = _now()
    expires = now + days * 86400
    created: list[tuple[str, str]] = []
    with db_connection(db_path) as connection:
        for _ in range(count):
            code = generate_code()
            invite_id = new_invite_id()
            connection.execute(
                "INSERT INTO invites (id, code_hash, created_at, expires_at, quota, label) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (invite_id, hash_code(code), now, expires, quota, label),
            )
            created.append((invite_id, code))

    for invite_id, code in created:
        print(f"{invite_id}  {code}")
    print()
    print(f"{len(created)} code(s) created. They are shown once; only SHA-256 hashes are stored.")
    print(f"Expires: {_format(expires)} · quota: {quota} audit(s) each.")
    return 0


def list_codes(db_path: str) -> int:
    init_db(db_path)
    with db_connection(db_path) as connection:
        rows = connection.execute("SELECT * FROM invites ORDER BY created_at DESC").fetchall()
    if not rows:
        print("no invitation codes")
        return 0

    now = _now()
    print(f"{'id':<16} {'hash':<10} {'status':<10} {'uses':<7} {'expires':<20} label")
    for row in rows:
        print(
            f"{row['id']:<16} {row['code_hash'][:8]:<10} {_status(row, now):<10} "
            f"{row['uses']}/{row['quota']:<5} {_format(int(row['expires_at'])):<20} "
            f"{row['label'] or ''}"
        )
    return 0


def revoke(db_path: str, invite_id: str) -> int:
    init_db(db_path)
    with db_connection(db_path) as connection:
        cursor = connection.execute(
            "UPDATE invites SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
            (_now(), invite_id),
        )
        changed = cursor.rowcount
    if changed == 0:
        print(f"no active code with id {invite_id}", file=sys.stderr)
        return 1
    print(f"revoked {invite_id}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="invites", description=__doc__)
    parser.add_argument("--db", default=AUDIT_DB_PATH, help="SQLite path (default: %(default)s)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser("create", help="create invitation codes")
    create_parser.add_argument("--count", type=int, default=1)
    create_parser.add_argument("--quota", type=int, default=5, help="audits per code")
    create_parser.add_argument("--days", type=int, default=7, help="days until expiry")
    create_parser.add_argument("--label", default=None)

    subparsers.add_parser("list", help="list codes (hashes only)")

    revoke_parser = subparsers.add_parser("revoke", help="revoke a code")
    revoke_parser.add_argument("invite_id")

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "create":
        return create(
            args.db,
            count=args.count,
            quota=args.quota,
            days=args.days,
            label=args.label,
        )
    if args.command == "list":
        return list_codes(args.db)
    if args.command == "revoke":
        return revoke(args.db, args.invite_id)
    return 2


def _modal_image(modal_module):
    root = Path(__file__).resolve().parents[1]
    image = (
        modal_module.Image.debian_slim(python_version="3.12")
        .pip_install("pydantic>=2.7")
        .env({"PYTHONPATH": "/root/src", "AUDIT_DB_PATH": "/data/audit.db"})
    )
    # This module is imported again inside the container, where the checkout is
    # absent; attach the source tree only when running from the local repo.
    if (root / "src").is_dir():
        image = image.add_local_dir(str(root / "src"), remote_path="/root/src")
    return image


# Optional Modal wrapper so production codes are minted next to the volume.
# The module is not part of the package or the web image. ``modal run
# scripts/invites.py -- create`` mounts this file only for that invocation and
# copies ``src/`` into an admin image, so the running web app still cannot
# create invitations. The decorated functions must stay at module scope: Modal
# rejects nested functions unless they are serialized, and ``local_entrypoint``
# does not support serialization.
try:
    import modal
except ImportError:  # local CLI use without the optional admin dependency
    modal = None

if modal is not None:
    _volume = modal.Volume.from_name("repo-audit-data", create_if_missing=True)
    app = modal.App("repo-audit-admin")

    @app.function(image=_modal_image(modal), volumes={"/data": _volume}, timeout=300)
    def run(argv: list[str]) -> int:
        return main(argv)

    @app.local_entrypoint()
    def cli(*argv: str) -> None:
        raise SystemExit(run.remote(list(argv)))
else:
    app = None


if __name__ == "__main__":
    raise SystemExit(main())

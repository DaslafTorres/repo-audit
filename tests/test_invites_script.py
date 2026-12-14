from __future__ import annotations

import importlib.util
from pathlib import Path

from repo_audit import access

ROOT = Path(__file__).resolve().parents[1]


def _load_invites():
    path = ROOT / "scripts" / "invites.py"
    spec = importlib.util.spec_from_file_location("invites_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_create_prints_codes_once_and_stores_hashes_only(tmp_path: Path, capsys) -> None:
    invites = _load_invites()
    db_path = tmp_path / "audit.db"

    assert (
        invites.main(
            ["--db", str(db_path), "create", "--count", "2", "--quota", "4", "--days", "3"]
        )
        == 0
    )
    output = capsys.readouterr().out
    lines = [line for line in output.splitlines() if line.strip()]
    codes = [line.split()[-1] for line in lines[:2]]
    assert len(codes) == 2
    assert all(code.startswith("RA-") and len(code) == 12 for code in codes)
    assert "shown once" in output

    raw = db_path.read_bytes()
    for code in codes:
        assert code.encode() not in raw
        assert access.verify_code(db_path, code)[1] == "ok"

    assert access.consume_code(db_path, codes[0]) == "ok"


def test_list_shows_hashes_not_codes(tmp_path: Path, capsys) -> None:
    invites = _load_invites()
    db_path = tmp_path / "audit.db"
    invites.main(["--db", str(db_path), "create", "--count", "1", "--label", "demo"])
    capsys.readouterr()
    with access.db_connection(db_path) as connection:
        row = connection.execute("SELECT * FROM invites").fetchone()
    assert row is not None
    assert row["label"] == "demo"
    assert row["quota"] == 5

    assert invites.main(["--db", str(db_path), "list"]) == 0
    output = capsys.readouterr().out
    assert str(row["id"]) in output
    assert str(row["code_hash"])[:8] in output
    assert "RA-" not in output


def test_revoke_blocks_code(tmp_path: Path, capsys) -> None:
    invites = _load_invites()
    db_path = tmp_path / "audit.db"
    invites.main(["--db", str(db_path), "create", "--count", "1"])
    output = capsys.readouterr().out
    invite_id = output.splitlines()[0].split()[0]
    code = output.splitlines()[0].split()[1]
    assert access.verify_code(db_path, code)[1] == "ok"

    assert invites.main(["--db", str(db_path), "revoke", invite_id]) == 0
    assert "revoked" in capsys.readouterr().out
    assert access.verify_code(db_path, code)[1] == "revoked"
    assert invites.main(["--db", str(db_path), "revoke", invite_id]) == 1


def test_create_rejects_non_positive_values(tmp_path: Path, capsys) -> None:
    invites = _load_invites()
    db_path = tmp_path / "audit.db"

    assert invites.main(["--db", str(db_path), "create", "--count", "0"]) == 2
    assert "must be positive" in capsys.readouterr().err
    assert capsys.readouterr().out == ""


def test_admin_script_is_outside_the_installable_package() -> None:
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'packages = ["src/repo_audit"]' in pyproject

    script = ROOT / "scripts" / "invites.py"
    assert script.is_file()
    assert not script.is_relative_to(ROOT / "src" / "repo_audit")

    package_sources = " ".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "src" / "repo_audit").rglob("*.py")
    )
    # The server can consume codes but never contains the generator.
    assert "def generate_code" not in package_sources
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "scripts" not in dockerfile

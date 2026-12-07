from __future__ import annotations

import json
from pathlib import Path

from repo_audit.cli import main
from support.factory import build_clean_repo, build_dirty_repo
from support.scripted_llm import ScriptedClient, text


def test_json_scan_has_no_invalid_evidence(tmp_path: Path, capsys) -> None:
    root = build_dirty_repo(tmp_path / "dirty")
    assert main(["scan", str(root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["invalid_evidence"] == []
    assert payload["candidates"]


def test_text_scan_exits_zero(tmp_path: Path, capsys) -> None:
    root = build_clean_repo(tmp_path / "clean")
    assert main(["scan", str(root)]) == 0
    output = capsys.readouterr().out
    assert "0 candidates" in output
    assert "CHECKS" in output


def test_missing_directory_exits_two(tmp_path: Path, capsys) -> None:
    assert main(["scan", str(tmp_path / "nope")]) == 2
    assert "not a directory" in capsys.readouterr().err


def test_audit_json_with_scripted_client(tmp_path: Path, capsys, monkeypatch) -> None:
    root = build_clean_repo(tmp_path / "clean")
    client = ScriptedClient([text("The repository looks clean.")])
    monkeypatch.setattr("repo_audit.cli._build_client", lambda model: client)
    trace_path = tmp_path / "trace.jsonl"

    assert main(["audit", str(root), "--json", "--trace", str(trace_path)]) == 0

    payload = json.loads(capsys.readouterr().out)
    assert payload["stop_reason"] == "completed"
    assert payload["partial"] is False
    assert payload["findings"] == []
    assert payload["scan"]["candidates"] == 0
    assert trace_path.exists()


def test_audit_without_key_exits_two(tmp_path: Path, capsys, monkeypatch) -> None:
    root = build_clean_repo(tmp_path / "clean")
    monkeypatch.setattr("repo_audit.cli.load_dotenv", lambda: None)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert main(["audit", str(root)]) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err


def test_audit_missing_directory_exits_two(tmp_path: Path, capsys) -> None:
    assert main(["audit", str(tmp_path / "nope")]) == 2
    assert "not a directory" in capsys.readouterr().err

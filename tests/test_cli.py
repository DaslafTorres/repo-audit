from __future__ import annotations

import json
from pathlib import Path

from repo_audit.cli import main
from support.factory import build_clean_repo, build_dirty_repo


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

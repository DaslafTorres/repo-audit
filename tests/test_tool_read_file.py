from __future__ import annotations

from repo_audit.snapshot import Snapshot
from repo_audit.tools import run_tool


def test_returns_numbered_lines(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "src/app.py"})
    assert result.ok
    assert result.data["total_lines"] == 2
    assert result.data["lines"][0] == {"n": 1, "text": "def main():"}


def test_respects_line_range(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "src/app.py", "start": 2, "end": 2})
    assert [line["n"] for line in result.data["lines"]] == [2]
    assert result.truncated is False


def test_truncates_by_line_count(snapshot: Snapshot) -> None:
    (snapshot.root / "many.txt").write_text(
        "\n".join(f"line {i}" for i in range(1, 301)), encoding="utf-8"
    )
    result = run_tool(snapshot, "read_file", {"path": "many.txt"})
    assert result.truncated is True
    assert len(result.data["lines"]) == 200
    assert result.data["total_lines"] == 300


def test_truncates_by_byte_budget(snapshot: Snapshot) -> None:
    (snapshot.root / "wide.txt").write_text(
        "\n".join("x" * 400 for _ in range(200)), encoding="utf-8"
    )
    result = run_tool(snapshot, "read_file", {"path": "wide.txt"})
    assert result.truncated is True
    assert len(result.data["lines"]) < 200


def test_caps_a_single_huge_line(snapshot: Snapshot) -> None:
    (snapshot.root / "long.txt").write_text("y" * 5_000, encoding="utf-8")
    result = run_tool(snapshot, "read_file", {"path": "long.txt"})
    assert result.truncated is True
    assert len(result.data["lines"][0]["text"]) <= 2_001


def test_missing_file_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "nope.py"})
    assert result.ok is False
    assert "file not found" in result.error


def test_binary_file_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "assets/logo.bin"})
    assert result.ok is False
    assert "binary" in result.error


def test_start_beyond_eof_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "src/app.py", "start": 99})
    assert result.ok is False
    assert "beyond the end" in result.error


def test_path_escape_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "../secret.txt"})
    assert result.ok is False
    assert "not allowed" in result.error


def test_unknown_tool_is_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "run_shell", {"command": "ls"})
    assert result.ok is False
    assert "unknown tool" in result.error


def test_bad_arguments_are_a_failed_result(snapshot: Snapshot) -> None:
    result = run_tool(snapshot, "read_file", {"path": "src/app.py", "depth": 3})
    assert result.ok is False
    assert "invalid arguments" in result.error


def test_empty_file_has_no_lines(snapshot: Snapshot) -> None:
    (snapshot.root / "empty.txt").write_text("", encoding="utf-8")
    result = run_tool(snapshot, "read_file", {"path": "empty.txt"})
    assert result.ok
    assert result.data["total_lines"] == 0
    assert result.data["lines"] == []

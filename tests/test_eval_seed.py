from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from eval import seed
from eval.hashing import sha256_file

from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot


def repo(identifier: str, defects: list[str]) -> dict:
    return {"id": identifier, "batch": 1, "defects": defects}


def tree_hashes(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            hashes[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return hashes


def test_base_skeleton_passes_every_scanner(tmp_path: Path) -> None:
    entry = repo("seed-test", [])
    seed.write_repo(entry, tmp_path)

    report = run_all(Snapshot(tmp_path / "seed-test", tracked_only=True))

    assert report.candidates == []
    assert [check for check in report.checks if not check.passed] == []


def test_injected_defects_resolve_to_real_lines(tmp_path: Path) -> None:
    entry = repo("seed-test", ["secret_openai", "missing_lock", "docker_unpinned"])
    seed.write_repo(entry, tmp_path)

    defects = seed.resolve(entry, tmp_path)

    assert {defect.kind for defect in defects} == {
        "secret_openai",
        "missing_lock",
        "docker_unpinned",
    }
    for defect in defects:
        assert (tmp_path / "seed-test" / defect.path).is_file()
        assert defect.line_start >= 1
        assert defect.line_end >= defect.line_start
    assert seed.validate(entry, defects, tmp_path) == []


def test_generation_is_deterministic(tmp_path: Path) -> None:
    entry = repo("seed-det", ["env_committed", "ci_outdated", "low_ratio"])
    seed.write_repo(entry, tmp_path / "one")
    seed.write_repo(entry, tmp_path / "two")

    first = tree_hashes(tmp_path / "one" / "seed-det")
    second = tree_hashes(tmp_path / "two" / "seed-det")

    assert first == second


def test_absence_defect_is_cited_on_a_real_anchor(tmp_path: Path) -> None:
    entry = repo("seed-test", ["missing_license"])
    seed.write_repo(entry, tmp_path)

    defects = seed.resolve(entry, tmp_path)

    assert len(defects) == 1
    assert defects[0].path == "README.md"
    assert defects[0].line_start == 1


def test_ambiguous_defects_are_rejected(tmp_path: Path) -> None:
    entry = repo("seed-test", ["docker_root", "docker_no_healthcheck"])
    seed.write_repo(entry, tmp_path)
    defects = seed.resolve(entry, tmp_path)

    problems = seed.validate(entry, defects, tmp_path)

    assert any("covers 2 defects" in problem or "overlaps" in problem for problem in problems)


def test_unknown_defect_kind_fails_loudly() -> None:
    with pytest.raises(seed.SeedError):
        seed.render(repo("seed-x", ["not_a_defect"]))


def test_frozen_ground_truth_matches_the_dataset_hash() -> None:
    dataset = seed.load_dataset()
    truth = json.loads(seed.TRUTH.read_text(encoding="utf-8"))
    digest = sha256_file(seed.DATASET)
    assert truth["dataset_sha256"] == digest
    seeded = {entry["id"] for entry in dataset["seeded"]}
    assert {defect["repo"] for defect in truth["defects"]} == seeded
    assert len(dataset["seeded"]) == 20
    assert len(dataset["clean"]) == 5
    assert len(dataset["real"]) == 5


def test_hash_does_not_depend_on_line_endings(tmp_path: Path) -> None:
    unix = tmp_path / "unix.txt"
    windows = tmp_path / "windows.txt"
    unix.write_bytes(b"one\ntwo\n")
    windows.write_bytes(b"one\r\ntwo\r\n")

    assert sha256_file(unix) == sha256_file(windows)
    assert sha256_file(unix) == hashlib.sha256(b"one\ntwo\n").hexdigest()

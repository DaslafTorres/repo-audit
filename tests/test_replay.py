from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from repo_audit.api import Settings
from repo_audit.main import create_app

ROOT = Path(__file__).resolve().parents[1]
# The self-audit trace is the one the public replay shows. The curated
# directory also holds the benchmark traces, so the file is named explicitly
# instead of taken from a glob.
REAL_TRACE = ROOT / "traces" / "20261207T021322Z-repo-audit-e4500234b3.jsonl"
BENCH_TRACES = sorted((ROOT / "traces").glob("*bench*.jsonl"))


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "audit.db",
        trace_dir=tmp_path / "runs",
        curated_dir=tmp_path / "traces",
        cookie_secret="test-secret",
        cookie_secure=False,
    )


def _client_with_traces(tmp_path: Path, monkeypatch) -> tuple[TestClient, Path]:
    curated = tmp_path / "traces"
    curated.mkdir(parents=True, exist_ok=True)
    shutil.copy(REAL_TRACE, curated / REAL_TRACE.name)
    monkeypatch.setattr(
        "repo_audit.api.build_client",
        lambda: (_ for _ in ()).throw(AssertionError("replay must not build a client")),
    )
    return TestClient(create_app(_settings(tmp_path))), curated


def _read_sse(response) -> list[dict]:
    events: list[dict] = []
    current: dict = {}
    for line in response.iter_lines():
        if line.startswith("event: "):
            current = {"event": line[len("event: ") :]}
        elif line.startswith("data: "):
            current["data"] = json.loads(line[len("data: ") :])
        elif not line and current:
            events.append(current)
            current = {}
    if current:
        events.append(current)
    return events


def test_traces_are_listed_with_their_numbers(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client_with_traces(tmp_path, monkeypatch)

    payload = client.get("/api/traces").json()

    assert payload["count"] == 1
    trace = payload["traces"][0]
    assert trace["id"] == REAL_TRACE.stem
    assert trace["model"] == "openai/gpt-oss-120b"
    assert trace["stop_reason"] == "completed"
    assert trace["findings"] == 3
    assert trace["rejected"] == 0
    assert trace["rejected_rate"] == 0.0
    assert trace["events"] == 22
    assert trace["duration_seconds"] > 0


def test_replay_needs_no_session_and_is_labelled(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client_with_traces(tmp_path, monkeypatch)

    with client.stream("GET", f"/api/traces/{REAL_TRACE.stem}/events") as response:
        assert response.status_code == 200
        events = _read_sse(response)

    types = [event["event"] for event in events]
    assert types[0] == "run_start"
    assert types[-1] == "run_end"
    assert "run_error" not in types

    start = events[0]["data"]
    assert start["mode"] == "replay"
    assert start["replay"] is True

    report = events[-1]["data"]["report"]
    assert report["mode"] == "replay"
    assert report["trace_id"] == REAL_TRACE.stem.split("-")[-1]
    assert len(report["findings"]) == 3


def test_unknown_and_traversal_trace_ids_are_404(tmp_path: Path, monkeypatch) -> None:
    client, curated = _client_with_traces(tmp_path, monkeypatch)
    (curated / "secret.txt").write_text("do not serve me", encoding="utf-8")

    assert client.get("/api/traces/nope/events").status_code == 404
    assert client.get("/api/traces/..%2Fsecret.txt/events").status_code == 404
    assert client.get("/api/traces/..%5Csecret.txt/events").status_code == 404
    assert client.get("/api/traces/%2E%2E/events").status_code == 404


def test_empty_curated_directory_lists_nothing(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    client = TestClient(create_app(settings))

    payload = client.get("/api/traces").json()

    assert payload == {"count": 0, "traces": []}


def test_listing_publishes_a_non_zero_rejected_rate(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    curated = tmp_path / "traces"
    curated.mkdir(parents=True, exist_ok=True)
    events = [
        {
            "seq": 1,
            "type": "run_start",
            "trace_id": "synthetic01",
            "mode": "live",
            "source": "https://github.com/owner/repo",
            "model": "openai/gpt-oss-120b",
            "files": 4,
        },
        {
            "seq": 2,
            "type": "run_end",
            "stop_reason": "completed",
            "duration_seconds": 1.5,
            "report": {
                "trace_id": "synthetic01",
                "source": "https://github.com/owner/repo",
                "model": "openai/gpt-oss-120b",
                "stop_reason": "completed",
                "findings": [{"title": "ok"}],
                "rejected": [{"reason": "path not found"}],
                "submitted": 2,
                "rejected_rate": 0.5,
                "duration_seconds": 1.5,
            },
        },
    ]
    (curated / "synthetic01.jsonl").write_text(
        "\n".join(json.dumps(event) for event in events) + "\n",
        encoding="utf-8",
    )
    client = TestClient(create_app(settings))

    trace = client.get("/api/traces").json()["traces"][0]

    assert trace["submitted"] == 2
    assert trace["rejected"] == 1
    assert trace["rejected_rate"] == 0.5


def test_the_six_benchmark_traces_are_published() -> None:
    assert len(BENCH_TRACES) == 6
    assert all(trace.stat().st_size > 0 for trace in BENCH_TRACES)

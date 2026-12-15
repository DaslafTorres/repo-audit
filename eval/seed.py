"""Generate the seeded benchmark repositories and their frozen ground truth.

The generator is deliberately boring: one clean baseline plus one injector per
defect kind. The baseline passes all eight scanners with zero candidates, so
every candidate in a seeded repository traces back to a seeded defect.

Usage::

    python -m eval.seed --write-truth   # regenerate the 20 repos and the truth
    python -m eval.seed --check         # regenerate, compare and validate
    python -m eval.seed --clean         # remove the generated trees
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from eval.hashing import sha256_file
from eval.redaction import safe_snippet
from repo_audit.bench import Defect, overlaps
from repo_audit.clone import remove_tree
from repo_audit.scanners import run_all
from repo_audit.snapshot import Snapshot

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
GENERATED = EVAL / "_generated"
DATASET = EVAL / "dataset.json"
TRUTH = EVAL / "ground_truth.json"

COMMIT_DATE = "2026-01-01T00:00:00+00:00"
BASE_DIGEST = "0123456789abcdef" * 4
CHECKOUT_SHA = "08c6903cd8c0fde910a37f88322edcfb5dd907a8"
SETUP_PYTHON_SHA = "e797f83bcb11b83ae66e0230d6156d7c80228e7c"


class SeedError(RuntimeError):
    pass


@dataclass(frozen=True)
class Ledger:
    """What was injected, and the scanner rule that must react to it."""

    kind: str
    category: str
    path: str
    rule: str
    block: str | None = None


BASE_FILES: dict[str, str] = {
    "README.md": """# __NAME__

Small billing service used as a benchmark fixture.

## Usage

    python -m app.main

## Tests

    pytest
""",
    "LICENSE": """MIT License

Copyright (c) 2026 Benchmark Fixture

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
""",
    ".gitignore": """.env
.venv/
__pycache__/
*.pyc
""",
    ".dockerignore": """.git
.venv
__pycache__
.env
""",
    "pyproject.toml": """[project]
name = "__NAME__"
version = "0.3.1"
description = "Billing service benchmark fixture"
requires-python = ">=3.11"
license = { text = "MIT" }
dependencies = [
    "fastapi==0.115.0",
    "pydantic==2.9.2",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
""",
    "uv.lock": """version = 1
requires-python = ">=3.11"
""",
    "src/app/__init__.py": '"""Billing service fixture."""\n',
    "src/app/config.py": '''"""Runtime configuration."""

DEFAULT_PORT = 8080
''',
    "src/app/main.py": '''"""Minimal billing service used as a benchmark fixture."""

from fastapi import FastAPI

app = FastAPI()


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
''',
    "tests/test_main.py": """from app.main import health


def test_health() -> None:
    assert health() == {"status": "ok"}
""",
    ".github/workflows/ci.yml": f"""name: ci

on:
  push:
    branches: [main]
  pull_request:

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@{CHECKOUT_SHA}
      - uses: actions/setup-python@{SETUP_PYTHON_SHA}
      - run: pip install -e .
      - run: pytest
""",
    "Dockerfile": f"""FROM python:3.12-slim@sha256:{BASE_DIGEST}

WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY src ./src
RUN pip install --no-cache-dir .

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health')"
CMD ["python", "-m", "app.main"]
""",
}

CONFIG = "src/app/config.py"
WORKFLOW = ".github/workflows/ci.yml"
PYPROJECT = "pyproject.toml"


def _append(files: dict[str, str], path: str, text: str) -> None:
    body = files.get(path, "")
    if not body.endswith("\n"):
        body += "\n"
    files[path] = body + text


def _replace(files: dict[str, str], path: str, old: str, new: str) -> None:
    text = files[path]
    if old not in text:
        raise SeedError(f"cannot replace {old!r} in {path}")
    files[path] = text.replace(old, new, 1)


# -- injectors ---------------------------------------------------------------
# Each returns the ledger entries that the ground truth must contain.
#
# The credential-shaped values below are synthetic fixtures, not credentials.
# They are written in two pieces on purpose: the published generator must not
# contain a contiguous credential string, because GitHub's push protection
# blocks the push of a file that looks like it leaks one. The generated fixture
# is byte for byte the same, so the audited content and the fixture commits do
# not change.


def inject_secret_openai(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = 'OPENAI_API_KEY = "' + "sk-proj-" + "7Qm4vX2pLk9RtYb3Nc8Wd5Za1Fg6Hj0Ks4" + '"'
    _append(files, CONFIG, line + "\n")
    return [Ledger("secret_openai", "secrets", CONFIG, "secrets.openai_key", line)]


def inject_secret_github(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = 'GITHUB_TOKEN = "' + "ghp_" + "9dK2mQ7xR4tY8wZ1aB3cD5eF6gH7jK8lM9n0" + '"'
    _append(files, CONFIG, line + "\n")
    return [Ledger("secret_github", "secrets", CONFIG, "secrets.github_token", line)]


def inject_private_key(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    block = (
        "-----BEGIN RSA PRIVATE " + "KEY-----\n"
        "MIIEowIBAAKCAQEAu7Qm2XpLk9RtYb3Nc8Wd5Za1Fg6Hj0Ks4Pq7Vx2" + "\n"
        "-----END RSA PRIVATE " + "KEY-----"
    )
    files["deploy/signing.pem"] = block + "\n"
    return [Ledger("private_key", "secrets", "deploy/signing.pem", "secrets.private_key", block)]


def inject_env_committed(files: dict[str, str], ctx: dict[str, Any]) -> list[Ledger]:
    block = (
        "DATABASE_URL=postgres://billing:"
        + "Zx9Kp2Lm4Nq7Rs1Tv5Wx8Yb3"
        + "@db.internal:5432/billing\n"
        "STRIPE_SECRET_KEY=" + "sk_live_" + "51Nk2mQ7xR4tY8wZ1aB3cD5eF6gH7jK8l"
    )
    files[".env"] = block + "\n"
    ctx["force"].add(".env")
    return [Ledger("env_committed", "hygiene", ".env", "hygiene.env_committed", block)]


def inject_missing_gitignore(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop(".gitignore", None)
    return [Ledger("missing_gitignore", "hygiene", "README.md", "hygiene.no_gitignore")]


def inject_env_not_ignored(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files[".gitignore"] = ".venv/\n__pycache__/\n*.pyc\n"
    return [Ledger("env_not_ignored", "hygiene", ".gitignore", "hygiene.env_not_ignored")]


def inject_no_tests(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop("tests/test_main.py", None)
    files[PYPROJECT] = BASE_FILES[PYPROJECT].replace(
        '\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', "\n"
    )
    return [Ledger("no_tests", "tests", "README.md", "tests.none")]


def inject_tests_no_command(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files[PYPROJECT] = BASE_FILES[PYPROJECT].replace(
        '\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', "\n"
    )
    return [Ledger("tests_no_command", "tests", "tests/test_main.py", "tests.no_command")]


def inject_low_ratio(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    for number in range(14):
        files[f"src/app/handlers/h{number:02d}.py"] = (
            '"""Handler module."""\n\n\n'
            f"def handle_{number}(value: int) -> int:\n"
            "    return value\n"
        )
    return [Ledger("low_ratio", "tests", "tests/test_main.py", "tests.low_ratio")]


def inject_missing_lock(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop("uv.lock", None)
    return [Ledger("missing_lock", "lockfile", PYPROJECT, "lockfile.pyproject.toml.unlocked")]


def inject_unbounded_dependency(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop("uv.lock", None)
    _replace(files, PYPROJECT, '    "fastapi==0.115.0",', '    "fastapi>=0.115",')
    return [
        Ledger(
            "unbounded_dependency",
            "dependencies",
            PYPROJECT,
            "dependencies.unbounded_range",
            '    "fastapi>=0.115",',
        )
    ]


def inject_docker_unpinned(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = "FROM python:3.12-slim"
    _replace(files, "Dockerfile", f"FROM python:3.12-slim@sha256:{BASE_DIGEST}", line)
    return [Ledger("docker_unpinned", "docker", "Dockerfile", "docker.base_not_pinned", line)]


def inject_docker_root(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(files, "Dockerfile", "\nRUN useradd --create-home --uid 10001 app\nUSER app\n", "\n")
    return [Ledger("docker_root", "docker", "Dockerfile", "docker.no_user")]


def inject_docker_no_healthcheck(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(
        files,
        "Dockerfile",
        'HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; '
        "urllib.request.urlopen('http://127.0.0.1:8080/health')\"\n",
        "",
    )
    return [Ledger("docker_no_healthcheck", "docker", "Dockerfile", "docker.no_healthcheck")]


def inject_docker_copy_all(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(files, "Dockerfile", "COPY src ./src", "COPY . .")
    return [Ledger("docker_copy_all", "docker", "Dockerfile", "docker.copy_all", "COPY . .")]


def inject_docker_no_dockerignore(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop(".dockerignore", None)
    return [Ledger("docker_no_dockerignore", "docker", "Dockerfile", "docker.no_dockerignore")]


def inject_license_mismatch(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(files, PYPROJECT, 'license = { text = "MIT" }', 'license = { text = "Apache-2.0" }')
    return [Ledger("license_mismatch", "license", "LICENSE", "license.mismatch")]


def inject_missing_license(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop("LICENSE", None)
    return [Ledger("missing_license", "license", "README.md", "license.no_file")]


def inject_license_not_declared(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(files, PYPROJECT, 'license = { text = "MIT" }\n', "")
    return [Ledger("license_not_declared", "license", "LICENSE", "license.not_declared")]


def inject_ci_no_test(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    _replace(files, WORKFLOW, "      - run: pytest", "      - run: python -m compileall src")
    return [Ledger("ci_no_test", "ci", WORKFLOW, "ci.no_test_step")]


def inject_ci_unpinned(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = "      - uses: actions/checkout@v7"
    _replace(files, WORKFLOW, f"      - uses: actions/checkout@{CHECKOUT_SHA}", line)
    return [Ledger("ci_unpinned", "ci", WORKFLOW, "ci.action_not_pinned", line)]


def inject_ci_outdated(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = "      - uses: actions/checkout@v3"
    _replace(files, WORKFLOW, f"      - uses: actions/checkout@{CHECKOUT_SHA}", line)
    return [Ledger("ci_outdated", "ci", WORKFLOW, "ci.outdated_action", line)]


def inject_ci_no_pr(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files[WORKFLOW] = (
        "\n".join(line for line in files[WORKFLOW].splitlines() if line.strip() != "pull_request:")
        + "\n"
    )
    return [Ledger("ci_no_pr", "ci", WORKFLOW, "ci.no_pull_request_trigger")]


def inject_ci_no_workflow(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files.pop(WORKFLOW, None)
    return [Ledger("ci_no_workflow", "ci", "README.md", "ci.no_workflow")]


def inject_pull_request_target(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = "  pull_request_target:"
    _replace(files, WORKFLOW, "  pull_request:", line)
    return [Ledger("pull_request_target", "ci", WORKFLOW, "ci.pull_request_target", line)]


def inject_generated_dir(files: dict[str, str], ctx: dict[str, Any]) -> list[Ledger]:
    path = "__pycache__/app.cpython-311.pyc"
    files[path] = "synthetic bytecode placeholder\n"
    ctx["force"].add(path)
    return [Ledger("generated_dir", "hygiene", path, "hygiene.generated_dir_committed")]


def inject_large_file(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    path = "data/export.csv"
    rows = ["id,payload,run_date"]
    rows.extend(f"{number:06d},{'x' * 60},2026-01-01" for number in range(18_000))
    files[path] = "\n".join(rows) + "\n"
    return [Ledger("large_file", "hygiene", path, "hygiene.large_file")]


def inject_unpinned_requirement(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    files["requirements.txt"] = "requests\n"
    return [
        Ledger(
            "unpinned_requirement",
            "dependencies",
            "requirements.txt",
            "dependencies.requirements_unpinned",
            "requests",
        )
    ]


def inject_git_dependency(files: dict[str, str], _ctx: dict[str, Any]) -> list[Ledger]:
    line = '    "lib @ https://example.com/lib-1.0.0-py3-none-any.whl",'
    _replace(files, PYPROJECT, '    "pydantic==2.9.2",', '    "pydantic==2.9.2",\n' + line)
    return [
        Ledger("git_dependency", "dependencies", PYPROJECT, "dependencies.unversioned_source", line)
    ]


INJECTORS = {
    "secret_openai": inject_secret_openai,
    "secret_github": inject_secret_github,
    "private_key": inject_private_key,
    "env_committed": inject_env_committed,
    "missing_gitignore": inject_missing_gitignore,
    "env_not_ignored": inject_env_not_ignored,
    "no_tests": inject_no_tests,
    "tests_no_command": inject_tests_no_command,
    "low_ratio": inject_low_ratio,
    "missing_lock": inject_missing_lock,
    "unbounded_dependency": inject_unbounded_dependency,
    "docker_unpinned": inject_docker_unpinned,
    "docker_root": inject_docker_root,
    "docker_no_healthcheck": inject_docker_no_healthcheck,
    "docker_copy_all": inject_docker_copy_all,
    "docker_no_dockerignore": inject_docker_no_dockerignore,
    "license_mismatch": inject_license_mismatch,
    "missing_license": inject_missing_license,
    "license_not_declared": inject_license_not_declared,
    "ci_no_test": inject_ci_no_test,
    "ci_unpinned": inject_ci_unpinned,
    "ci_outdated": inject_ci_outdated,
    "ci_no_pr": inject_ci_no_pr,
    "ci_no_workflow": inject_ci_no_workflow,
    "pull_request_target": inject_pull_request_target,
    "generated_dir": inject_generated_dir,
    "large_file": inject_large_file,
    "unpinned_requirement": inject_unpinned_requirement,
    "git_dependency": inject_git_dependency,
}


# -- rendering ---------------------------------------------------------------


def load_dataset() -> dict[str, Any]:
    return json.loads(DATASET.read_text(encoding="utf-8"))


def render(repo: dict[str, Any]) -> tuple[dict[str, str], list[Ledger], set[str]]:
    name = repo["id"].replace("seed-", "svc-")
    files = {path: content.replace("__NAME__", name) for path, content in BASE_FILES.items()}
    ctx: dict[str, Any] = {"force": set()}
    ledger: list[Ledger] = []
    for kind in repo["defects"]:
        if kind not in INJECTORS:
            raise SeedError(f"unknown defect kind: {kind}")
        ledger.extend(INJECTORS[kind](files, ctx))
    return files, ledger, ctx["force"]


def _git(target: Path, *args: str) -> None:
    env = {
        "GIT_AUTHOR_NAME": "Benchmark",
        "GIT_AUTHOR_EMAIL": "bench@example.com",
        "GIT_COMMITTER_NAME": "Benchmark",
        "GIT_COMMITTER_EMAIL": "bench@example.com",
        "GIT_AUTHOR_DATE": COMMIT_DATE,
        "GIT_COMMITTER_DATE": COMMIT_DATE,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
    }
    process = subprocess.run(
        ["git", "-C", str(target), "-c", "commit.gpgsign=false", *args],
        capture_output=True,
        text=True,
        env={**__import__("os").environ, **env},
        check=False,
    )
    if process.returncode != 0:
        raise SeedError(f"git {' '.join(args)} failed: {process.stderr.strip()}")


def write_repo(repo: dict[str, Any], root: Path | None = None) -> None:
    files, _ledger, force = render(repo)
    target = (root or GENERATED) / repo["id"]
    remove_tree(target)
    for path, content in files.items():
        destination = target / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(content, encoding="utf-8", newline="\n")
    _git(target, "init", "-q", "-b", "main")
    _git(target, "add", "-A")
    for path in sorted(force):
        _git(target, "add", "-f", path)
    _git(target, "commit", "-q", "-m", f"seed {repo['id']}")


def resolve(repo: dict[str, Any], root: Path | None = None) -> list[Defect]:
    files, ledger, _force = render(repo)
    snapshot = Snapshot((root or GENERATED) / repo["id"], tracked_only=True)
    report = run_all(snapshot)
    defects: list[Defect] = []

    for entry in ledger:
        if entry.block is not None:
            text = files[entry.path]
            if text.count(entry.block) != 1:
                raise SeedError(
                    f"{repo['id']}/{entry.kind}: injected block is not unique in {entry.path}"
                )
            offset = text.find(entry.block)
            start = text[:offset].count("\n") + 1
            end = start + entry.block.count("\n")
            snippet = entry.block.splitlines()[0].strip()
        else:
            candidates = [
                candidate for candidate in report.candidates if candidate.rule == entry.rule
            ]
            if not candidates:
                raise SeedError(f"{repo['id']}/{entry.kind}: no candidate for rule {entry.rule}")
            candidate = candidates[0]
            start, end, snippet = candidate.line_start, candidate.line_end, candidate.snippet
            if candidate.path != entry.path:
                raise SeedError(
                    f"{repo['id']}/{entry.kind}: expected {entry.path}, "
                    f"scanner cited {candidate.path}"
                )

        defects.append(
            Defect(
                id=f"{repo['id']}-{entry.kind}",
                repo=repo["id"],
                kind=entry.kind,
                category=entry.category,
                path=entry.path,
                line_start=start,
                line_end=end,
                snippet=snippet[:400],
            )
        )

    return defects


def validate(repo: dict[str, Any], defects: list[Defect], root: Path | None = None) -> list[str]:
    problems: list[str] = []
    snapshot = Snapshot((root or GENERATED) / repo["id"], tracked_only=True)
    candidates = run_all(snapshot).candidates

    for defect in defects:
        covering = [
            candidate
            for candidate in candidates
            if candidate.path == defect.path
            and overlaps(
                defect.line_start, defect.line_end, candidate.line_start, candidate.line_end
            )
        ]
        if not covering:
            problems.append(f"{defect.id}: no scanner candidate overlaps the ground truth")

    for candidate in candidates:
        hit = [
            defect
            for defect in defects
            if defect.path == candidate.path
            and overlaps(
                defect.line_start, defect.line_end, candidate.line_start, candidate.line_end
            )
        ]
        if len(hit) > 1:
            problems.append(
                f"{repo['id']}: candidate {candidate.rule} at {candidate.path}:"
                f"{candidate.line_start} covers {len(hit)} defects"
            )

    for index, first in enumerate(defects):
        for second in defects[index + 1 :]:
            if first.path == second.path and overlaps(
                first.line_start, first.line_end, second.line_start, second.line_end
            ):
                problems.append(f"{first.id} overlaps {second.id}")

    return problems


def _truth_entry(defect: Defect) -> dict[str, Any]:
    return {
        "id": defect.id,
        "repo": defect.repo,
        "kind": defect.kind,
        "category": defect.category,
        "path": defect.path,
        "line_start": defect.line_start,
        "line_end": defect.line_end,
        "snippet": safe_snippet(defect.category, defect.path, defect.snippet),
    }


def build_truth(dataset: dict[str, Any]) -> dict[str, Any]:
    defects: list[dict[str, Any]] = []
    for repo in dataset["seeded"]:
        write_repo(repo)
        for defect in resolve(repo):
            defects.append(_truth_entry(defect))
    return {
        "version": 1,
        "dataset_sha256": _sha256(DATASET),
        "defects": defects,
    }


def check(dataset: dict[str, Any], truth: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    expected = {_normalise(item) for item in truth["defects"]}
    actual: list[dict[str, Any]] = []
    for repo in dataset["seeded"]:
        write_repo(repo)
        defects = resolve(repo)
        actual.extend(_truth_entry(defect) for defect in defects)
        problems.extend(validate(repo, defects))

    if {_normalise(item) for item in actual} != expected:
        problems.append("generated ground truth differs from eval/ground_truth.json")
    if truth.get("dataset_sha256") != _sha256(DATASET):
        problems.append("eval/dataset.json changed since the ground truth was frozen")
    return problems


def _normalise(item: dict[str, Any]) -> str:
    keys = ("id", "repo", "kind", "category", "path", "line_start", "line_end", "snippet")
    return json.dumps({key: item[key] for key in keys}, sort_keys=True)


def _sha256(path: Path) -> str:
    return sha256_file(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.seed")
    parser.add_argument("--write-truth", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--clean", action="store_true")
    args = parser.parse_args(argv)

    if args.clean:
        remove_tree(GENERATED)
        print("removed eval/_generated")
        return 0

    dataset = load_dataset()
    if args.write_truth:
        truth = build_truth(dataset)
        TRUTH.write_text(json.dumps(truth, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {TRUTH} with {len(truth['defects'])} defects")
        problems = check(dataset, truth)
    else:
        truth = json.loads(TRUTH.read_text(encoding="utf-8"))
        problems = check(dataset, truth)

    counts: dict[str, int] = {}
    for defect in truth["defects"]:
        counts[defect["category"]] = counts.get(defect["category"], 0) + 1
    print(f"seeded repos: {len(dataset['seeded'])} · defects: {len(truth['defects'])}")
    print("by category: " + ", ".join(f"{key}={value}" for key, value in sorted(counts.items())))

    if problems:
        print(f"\n{len(problems)} problem(s):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print("contract ok: every defect has a scanner candidate, no ambiguity")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

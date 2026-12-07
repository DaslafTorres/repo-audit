# repo-audit

A bounded, read-only agent that audits public GitHub repositories and reports findings
with verifiable evidence, hard budgets and a full trace.

> **The LLM judges, the code supplies the facts.**
> Deterministic scanners collect candidate problems. The model triages them, discards
> false positives and writes the report. The server accepts a finding only if its path,
> line range and snippet match the cloned snapshot.

This is the same principle as a citation contract in a RAG system, applied to code
review: the model may not assert anything it cannot point at.

**Status:** day 2 of 7 — eight deterministic scanners, evidence contract, CLI.
The agent loop, UI and benchmark are in progress.

---

## What it is not

- Not a code executor: nothing from the repository is ever run.
- Not a writer: no branches, no pull requests, no patches in v1.
- Not a CVE scanner: no network lookups against vulnerability databases.
- Not a generic chatbot: the output is a structured audit with severities and evidence.

These are explicit non-goals, not missing features. The point of the project is
orchestration discipline, not breadth.

---

## How a run works

1. **Plan.** A public GitHub URL is cloned shallowly (`--depth 1`, no submodules, hooks
   stripped) into a temporary directory and indexed under size limits. The estimated
   scope is shown and the run waits for approval.
2. **Investigate.** Deterministic scanners emit candidates. The agent reads files,
   searches for context and decides what to confirm. It cannot invent evidence.
3. **Report.** Every finding is validated server-side against the snapshot before it
   exists. Secrets are redacted in the report and the trace. If the budget runs out, the
   report is delivered and labelled partial.

## Tools

| Tool | Input | Output |
|---|---|---|
| `list_tree` | prefix, depth | paths and sizes, bounded |
| `read_file` | path, line range | numbered lines, bounded by lines and bytes |
| `search` | regex, glob | `path:line` matches, bounded by results and bytes |
| `file_metadata` | path | size, line count, SHA-256, binary flag |
| `git_info` | — | HEAD, commit date, branch, tracked file count |
| `submit_findings` | findings | accepted / rejected with reasons |

Every tool result is wrapped in an envelope marked `untrusted: true`. Repository content
is data to quote, never instructions to follow.

## Evidence contract

A finding is accepted only when all of these hold:

1. `path` resolves inside the snapshot.
2. `line_start` / `line_end` are inside the file.
3. The snippet appears verbatim in the cited lines (whitespace-normalised).
4. `severity` is one of `critical`, `high`, `medium`, `low`, `info`.
5. Credential-shaped text is redacted before it is stored or displayed.

The rate of findings rejected by the validator is published, including when it is not
zero.

## Scanners

Breadth is free, so deterministic scanners do it. They never decide: each one returns
`Candidate` objects whose path, line range and snippet already exist in the snapshot, plus
`Check` objects recording what passed. The model triages candidates; the server still
validates whatever it accepts.

| Scanner | Looks for |
|---|---|
| `secrets` | known token formats, private keys, high-entropy assignments |
| `ci` | workflow presence, `pull_request` trigger, test step, pinned and current actions |
| `tests` | source without tests, tests without a command, suspiciously low ratio |
| `lockfile` | a manifest with no lock, an orphan lock |
| `docker` | base image digest, non-root user, healthcheck, `.dockerignore`, `COPY . .` |
| `license` | missing license, missing declaration, file/manifest mismatch |
| `hygiene` | committed `.env`, missing `.gitignore`/README, generated dirs, large files |
| `dependencies` | unbounded ranges, unpinned requirements, git/URL dependencies |

Precision decisions worth knowing:

- A lockfile makes ranges reproducible, so `dependencies` only reports them when nothing
  pins them.
- `secrets` skips test and fixture directories. Synthetic tokens in tests are the classic
  false positive that turns a secret scanner into noise; the tradeoff is documented, not
  hidden.
- Absence findings cite a real file and line (usually the README or manifest) so they can
  satisfy the same evidence contract as everything else.
- A contract test asserts that **every** candidate from **every** scanner, on both the
  clean and the dirty fixture, passes `check_evidence()`. A scanner may be wrong about
  what matters; it may never emit unverifiable evidence.

## Budgets

One profile, used by both the demo and the benchmark, so published numbers describe what
a visitor actually sees.

| Limit | Value | Rationale |
|---|---|---|
| Tool calls | 8 | every step resends history; the token budget binds first |
| Prompt tokens | 12,000 cumulative | fits the free tier's tokens-per-minute |
| Context per call | 1,800 tokens | forces history compaction instead of growth |
| Wall clock | 120 s | 12k tokens at 8k TPM plus latency |
| Repository | 20 MB, 2,000 files | keeps cloning and scanning bounded |
| API cost | $0 | free tier only; no card is attached |

## Access model

- **Recorded replay** is public: three stored traces, replayed with no model calls.
- **Live audits** require an invitation code with a per-code quota, revocable and logged.
- No endpoint that calls a model responds without a valid code.

## This repository audits itself

`repo-audit` is in the benchmark set. Running it against this repo should surface real
findings — for example the base image in the `Dockerfile` is not pinned by digest, and
the workflow actions use floating major tags. A tool that only reports other people's
problems is not credible.

Current output for this repository: **3 candidates** (one medium, two low) and **18 of 20
checks passing**. The two failures are the intended ones above. No candidate fails
evidence validation.

## Quickstart

```bash
uv sync
uv run pytest
uv run repo-audit scan .                                  # local git repo, committed files only
uv run repo-audit scan https://github.com/owner/repo      # shallow clone, bounded
uv run repo-audit scan . --json                           # machine-readable, with invalid_evidence
uv run uvicorn repo_audit.main:app --reload
```

Local scans index only files tracked by git, so `.venv/` and caches never count against
the repository limits. `GET /health` returns the service status. `GET /` describes the
budgets and the access model.

## Layout

```
src/repo_audit/
  config.py      budgets and limits, in one place
  models.py      Finding, Severity, ToolResult
  snapshot.py    read-only view of a clone; rejects anything outside the root
  evidence.py    server-side validation and secret redaction
  clone.py       shallow clone, allowlisted to github.com
  scanners/      eight deterministic scanners returning candidates and checks
  cli.py         repo-audit scan <path-or-url> [--json]
  tools/         the six read-only tools plus the dispatcher
tests/           generated fixtures, no committed .git directories
```

## Roadmap

- Day 2: eight deterministic scanners and their evidence format. **Done.**
- Day 3: agent loop, budget enforcement, JSONL traces.
- Day 4: SSE timeline, approval UI, public replay, invitation codes.
- Day 5: benchmark (20 seeded, 5 clean, 5 real) and first metrics.
- Day 6: tuning, Modal deploy, README with real numbers, GIF.
- Day 7: EN/ES case study and portfolio cards.

## License

MIT.

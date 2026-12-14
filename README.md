# repo-audit

A bounded, read-only agent that audits public GitHub repositories and reports findings
with verifiable evidence, hard budgets and a full trace.

> **The LLM judges, the code supplies the facts.**
> Deterministic scanners collect candidate problems. The model triages them, discards
> false positives and writes the report. The server accepts a finding only if its path,
> line range and snippet match the cloned snapshot.

This is the same principle as a citation contract in a RAG system, applied to code
review: the model may not assert anything it cannot point at.

**Status:** day 4 of 7 — API/SSE, approval UI, public replay and invitation codes. The
benchmark and the portfolio case study are next.

---

## What it is not

- Not a code executor: nothing from the repository is ever run.
- Not a writer: no branches, no pull requests, no patches in v1.
- Not a CVE scanner: no network lookups against vulnerability databases.
- Not a generic chatbot: the output is a structured audit with severities and evidence.
- Not an open LLM endpoint: the public demo is a recorded replay; live runs need a code.

These are explicit non-goals, not missing features. The point of the project is
orchestration discipline, not breadth.

---

## How a run works

1. **Plan.** A public GitHub URL is cloned shallowly (`--depth 1`, no submodules, hooks
   stripped) into a temporary directory and indexed under size limits. Scanners run
   immediately. The clone and the scan cost no model tokens.
2. **Approve.** The UI shows the scope: file count, bytes, candidates, failed checks and
   the budget. The audit starts only when the visitor approves, and it uses the snapshot
   from the plan, so the approved commit is the audited commit. If nobody approves within
   ten minutes, the plan expires and the snapshot is deleted.
3. **Investigate.** The agent reads files, searches for context and decides what to
   confirm. It cannot invent evidence.
4. **Report.** Every finding is validated server-side against the snapshot before it
   exists. Secrets are redacted in the report and the trace. If the budget runs out, the
   report is delivered and labelled partial.

## Agent loop

The loop is a small state machine, not a framework. Before every model call and every
tool call it checks five hard limits (model calls, tool calls, cumulative prompt tokens,
context per call, wall clock); when one is exhausted it emits a partial report instead of
an exception. The stop reason is always published: `completed`, `tool_calls_exhausted`,
`prompt_tokens_exhausted`, `wall_clock_exhausted`, `context_exceeded`, `model_error` or
`max_model_calls`.

History is compacted on every turn: a stable system prompt, a digest of the scanner
candidates and progress, and at most the last three tool results. Older results are
dropped whole, so an assistant tool call never loses its matching tool result. That is
what keeps eight calls under 12k prompt tokens. Token counts are estimated with a
conservative chars/4 rule before each call and reconciled with the provider's `usage`
after it.

`submit_findings` is terminal. The model investigates, submits every confirmed finding in
one call, and the loop stops. If it finds nothing, it answers with text and no tool calls.
That saves the extra final call and keeps the run inside the published budget.

Each run writes a JSONL trace: `run_start`, `scan`, `model_request`, `model_response`,
`tool_call`, `compaction`, `model_error`, `run_end`. Every string is redacted before it is
written. The public replay streams curated traces from `traces/` with no model calls.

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
zero. The live and replay screens show the accepted and rejected counts and the rate.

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

## Budgets and quotas

One agent profile, used by both the demo and the benchmark, so published numbers describe
what a visitor actually sees.

| Limit | Value | Rationale |
|---|---|---|
| Model | `openai/gpt-oss-120b` | free plan; M0 verified native tool calls |
| Model calls | 10 | retries and tool turns fit in one daily bucket |
| Tool calls | 8 | every step resends history; the token budget binds first |
| Prompt tokens | 12,000 cumulative | 90 s at 8k TPM; the wall clock includes latency |
| Context per call | 1,800 tokens | forces history compaction instead of growth |
| Wall clock | 120 s | 12k tokens at 8k TPM plus latency |
| Repository | 20 MB, 2,000 files | keeps cloning and scanning bounded |
| API cost | $0 | free tier only; no card is attached |

The six tool schemas cost about 560 prompt tokens; the per-call estimate includes them.
Groq's free plan no longer exposes Llama 3.1/3.3 (enterprise-only), so the model is the
free `gpt-oss-120b`, with `gpt-oss-20b` and `qwen3.8-27b` as fallbacks. All three returned
native tool calls during M0.

The web tier is capped independently of the agent budget:

| Quota | Value | Where |
|---|---|---|
| Live audits per IP | 3 / hour | SQLite counters |
| Live audits globally | 10 / day | SQLite counters |
| Model calls globally | 60 / day | safety cap under Groq's 100 requests/day |
| Concurrent live audits | 1 | in-process gate; later streams see `queued` |
| Approval window | 10 min | then the plan and its clone are deleted |

The binding limit is Groq's daily request bucket (100 requests/day on 2026-12-14, refilled
at one request every 14m24s), not the per-minute token limit. Ten audits at five model
calls each fit; the 60-call cap stops retries from spending the whole day in one run.

## Access model

- **Recorded replay is public.** `GET /api/traces` lists the curated traces and
  `GET /api/traces/{id}/events` streams one in the same SSE format as a live run. The
  badge, `run_start.mode` and `run_end.report.mode` all say `replay`. No model client is
  built and `GROQ_API_KEY` is not required.
- **Live audits require an invitation code.** The code is submitted in a form body, never
  in a query string, never logged and never written to a trace. The server stores only a
  SHA-256 hash, enforces a per-code quota, and re-checks code status against SQLite on
  every audit. Revocation takes effect immediately.
- **The server cannot mint codes.** Code generation lives in `scripts/invites.py`, which
  is outside the wheel, the Docker image and the Modal web image. Anyone who can run the
  web app still cannot create an invitation.
- **The cookie is not the quota.** A signed HMAC cookie proves that a browser redeemed a
  code; the quota, expiry and revocation are read from the database every time.

## HTTP surface

| Method | Route | Auth | Purpose |
|---|---|---|---|
| GET | `/` | public | UI |
| GET | `/health` | public | health |
| GET | `/api/config` | public | budgets, quotas and access mode |
| POST | `/api/access` | public | redeem a code (form body) → HMAC cookie |
| DELETE | `/api/access` | public | clear the cookie |
| GET | `/api/access/status` | public | authenticated, remaining quota, expiry |
| POST | `/api/audit` | session | clone + scan + create a plan |
| GET | `/api/audit/{plan_id}/events` | session | SSE: plan → approval → agent → report |
| POST | `/api/audit/{plan_id}/approve` | session | spend one audit and start the model |
| POST | `/api/audit/{plan_id}/reject` | session | discard the plan; zero model calls |
| GET | `/api/traces` | public | curated traces available for replay |
| GET | `/api/traces/{id}/events` | public | replay SSE, labelled `replay` |

Errors are actionable: `401` without a session, `403` for an unknown, expired or revoked
code, `404` for an unknown plan or trace, `429` for an exhausted quota or rate limit, and
`400` for a rejected repository URL.

## UI

`src/repo_audit/static/` contains `index.html`, `app.js` and `styles.css`: no build step,
no framework, no CDN. It renders the plan, the approval buttons, the SSE timeline, the
validated findings, the rejected rate and the budget usage. Repository content is inserted
with `textContent`, never as HTML.

The replay uses the same timeline and the same renderer as the live run. The only visual
difference is the label: **“Recorded replay — not a live audit.”** A replay presented as
live would be a lie about the whole product.

## Quickstart

```bash
uv sync
cp .env.example .env          # fill GROQ_API_KEY and AUDIT_COOKIE_SECRET
uv run pytest
uv run repo-audit scan .                                  # deterministic, no model, no key
uv run repo-audit scan https://github.com/owner/repo      # shallow clone, bounded
uv run repo-audit scan . --json                           # machine-readable
uv run repo-audit audit .                                 # bounded LLM audit, writes a trace
uv run repo-audit audit . --json                          # report as JSON
```

Create an invitation locally and start the web app:

```bash
uv run python scripts/invites.py create --count 1 --quota 5 --days 7
uv run uvicorn repo_audit.main:app --reload
```

Open `http://127.0.0.1:8000`, enter the code, submit a public GitHub URL, review the plan
and approve it. Local scans index only files tracked by git, so `.venv/` and caches never
count against the repository limits.

Extra admin commands:

```bash
uv run python scripts/invites.py list
uv run python scripts/invites.py revoke <invite-id>
```

## Deploy

The Modal web image copies `src/` and `traces/`; it does not copy `scripts/`. The admin
script carries its own optional Modal wrapper so it can mint codes against the same volume.

```bash
modal secret create repo-audit GROQ_API_KEY=... AUDIT_COOKIE_SECRET=...
modal deploy deploy/modal_app.py
modal run scripts/invites.py -- create --count 3 --quota 5 --days 7
```

SQLite (invites, usage log, rate-limit counters) lives on the `repo-audit-data` Volume.
The plan store and the single-audit gate are in-process, so the web function runs with
`min_containers=1` and `max_containers=1`. That is a documented v1 limitation: the SSE
stream and the approval request must meet the same container.

## Known limitations

- One web container. Scaling out would split the in-process plan store and audit gate.
- SQLite on one Volume. Fine for ten audits a day; not a multi-writer design.
- The public replay serves curated traces, not arbitrary live runs. Curated is the point:
  a replay is a recording of a real run, not a second execution.
- Groq's free tier allows roughly ten agent audits per day. The quota is published instead
  of hidden behind a queue that never drains.
- No code execution and no patches in v1. The agent diagnoses; a human fixes.

## This repository audits itself

`repo-audit` is in the benchmark set. Running it against this repo should surface real
findings — the base image in the `Dockerfile` is not pinned by digest, and the workflow
actions use floating major tags. A tool that only reports other people's problems is not
credible.

The committed self-audit trace reports **3 candidates** (one medium, two low), **18 of 20**
checks passing, **3 validated findings** and **0 rejected**. It is the trace the public
replay uses.

## Layout

```
src/repo_audit/
  config.py      budgets, quotas and limits, in one place
  models.py      Finding, Severity, ToolResult
  snapshot.py    read-only view of a clone; rejects anything outside the root
  evidence.py    server-side validation and secret redaction
  clone.py       shallow clone, allowlisted to github.com
  scanners/      eight deterministic scanners returning candidates and checks
  agent/         loop, budget, compaction, Groq client, report and JSONL trace
  access.py      invitation hashes, quota, usage log, HMAC session cookie
  ratelimit.py   per-IP, daily-audit and daily-model-call counters in SQLite
  plans.py       in-process plan store and single-audit gate
  api.py         HTTP routes, approval flow and SSE (live + replay)
  static/        HTML, vanilla JS and CSS, served by FastAPI
  cli.py         repo-audit scan|audit <path-or-url> [--json]
  tools/         the six read-only tools plus the dispatcher
traces/          curated real traces, used by the public replay
scripts/         admin invitation script and manual diagnostics (not packaged)
deploy/          Modal web deployment
tests/           generated fixtures, no committed .git directories
```

## Roadmap

- Day 2: eight deterministic scanners and their evidence format. **Done.**
- Day 3: agent loop, budget enforcement, JSONL traces. **Done.**
- Day 4: SSE timeline, approval UI, public replay, invitation codes. **Done.**
- Day 5: benchmark (20 seeded, 5 clean, 5 real) and first metrics.
- Day 6: tuning, public deploy, README with real numbers, GIF.
- Day 7: EN/ES case study and portfolio cards.

## Tests

`uv run pytest` runs 229 tests without network or an API key: 228 pass and 1 is skipped
when the host cannot create symlinks. The API tests use `TestClient`, a scripted model
client and SQLite in `tmp_path`; the replay tests stream the committed trace.

## License

MIT.

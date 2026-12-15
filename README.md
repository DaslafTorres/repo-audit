# repo-audit

A bounded, read-only agent that audits public GitHub repositories and reports findings
with verifiable evidence, hard budgets and a full trace.

> **The LLM judges, the code supplies the facts.**
> Deterministic scanners collect candidate problems. The model triages them, discards
> false positives and writes the report. The server accepts a finding only if its path,
> line range and snippet match the cloned snapshot.

This is the same principle as a citation contract in a RAG system, applied to code
review: the model may not assert anything it cannot point at.

**Status:** day 5 of 7 — the benchmark is measured: 30 repositories, two arms, one frozen
ground truth. Public deploy and the portfolio case study are next.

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
- Groq's free tier allows roughly ten agent audits per day — 100 requests a day and 8,000
  tokens per minute. The quota is published instead of hidden behind a queue that never
  drains, and the benchmark paces itself inside it instead of buying more.
- Five of the sixteen benchmark audits never called `submit_findings`: the model explored
  until the prompt budget ran out. Those audits are excluded from the recall denominator
  and published apart; fixing the behaviour is day 6 work, labelled v2.
- No code execution and no patches in v1. The agent diagnoses; a human fixes.

## Benchmark

Thirty repositories, two arms, one frozen ground truth, $0 of API spend. The numbers below
come from `eval/results/summary.json`; the dataset and the ground truth are hashed, so the
result can be checked against the commit that produced it.

| Arm | Repos | What it does |
|---|---|---|
| Seeded | 20 | Generated fixtures: a clean baseline that passes all eight scanners with zero candidates, plus 2–3 injected defects (41 in total) |
| Clean | 5 | Small public repositories with no known defect |
| Real | 5 | Public repositories, including this one |

### Agent vs. scanners (16 audited repositories)

| Metric | Value |
|---|---|
| Recall (pre-registered rule: same path, overlapping lines) | **72.2%** (13/18) |
| Recall, anchor-adjusted (post-hoc, labelled as such) | **94.4%** (17/18) |
| Classification rate (right category on a matched finding) | 92.9% (13/14) |
| Precision after manual adjudication | **100%** (22 TP, 0 FP, 0 uncertain) |
| Rejection rate (evidence contract) | **0.0%** (0 of 22 submitted) |
| Model calls per audit | p50 5, p95 8 (86 calls in total) |
| Prompt tokens per audit | p50 7,735, p95 11,634 (128,316 in total) |
| Wall clock per audit | p50 6.2 s, p95 9.5 s |
| Stop reasons | completed 11, `prompt_tokens_exhausted` 4, `max_model_calls` 1 |

Five of the sixteen audits never called `submit_findings`; they are **excluded from the
recall denominator and published apart** in `eval/results/summary.md`, with their stop
reason, calls and tokens. That is a decision, not an accident: an audit that never reported
measures an execution failure, not the ability to detect a defect.

The difference between 72.2% and 94.4% is not the model guessing better. Four of the five
mechanical misses are findings the model **did** report, cited on a different line of the
same file — the absence-type defects ("there is no lockfile", "the workflow has no
`pull_request` trigger") have no natural line, and the ground truth uses the scanner's
anchor. The headline number stays the pre-registered one; the adjusted one is published next
to it, labelled post-hoc.

The scanner arm covers all 30 repositories for free: 125 candidates, 100% recall on the
seeded set, **0 candidates with invalid evidence**. Its recall is 100% *by construction* —
the ground truth is scanner-anchored and `eval/seed.py --check` fails unless every seeded
defect has a scanner candidate — so the scanners arm is a control, not a result. Its
precision on the clean and real repositories is not adjudicated and is not claimed.

Every accepted finding that did not match the ground truth was adjudicated by hand in
`eval/adjudication.csv` with a decision (`tp`/`fp`/`uncertain`) and a reason. All eight were
true positives: four are the seeded defects cited on another anchor, and four are real
issues in public repositories (a `.gitignore` that never mentions `.env`, a base image
without a digest, two workflow actions pinned to floating tags).

### Reproducing it

```bash
python -m eval.seed --check              # regenerate, compare with the frozen truth
python -m eval.run --arm scanners        # free, 30 repositories
python -m eval.run --arm agent --batch 1 --max-calls 95 --pause-seconds 65
python -m eval.metrics --write-adjudication
python -m eval.metrics
```

The agent arm is resumable: a completed result for the same dataset hash is not repeated, a
run that ends in `model_error` is retried, and every result records the harness that
produced it. Groq's free tier is the binding constraint — 100 requests a day and 8,000
tokens per minute, so audits are paced at least 65 seconds apart. That is why 30 agent
audits take two days, and why the benchmark does not buy quota.

## This repository audits itself

`repo-audit` is in the benchmark set. Running it against this repo should surface real
findings — the base image in the `Dockerfile` is not pinned by digest, and the workflow
actions use floating major tags. A tool that only reports other people's problems is not
credible.

The committed self-audit trace reports **3 candidates** (one medium, two low), **18 of 20**
checks passing, **3 validated findings** and **0 rejected**. It is the trace the public
replay uses. The benchmark reproduced it: the agent audit of this repository found the same
three issues — the unpinned base image and the two workflow actions on floating tags — in
5 model calls and 8,116 prompt tokens, with nothing rejected and nothing invented.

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
  bench.py       benchmark arithmetic: matching, recall, precision, percentiles
traces/          curated real traces, used by the public replay
eval/            benchmark harness: dataset, runs, metrics, adjudication (not packaged)
scripts/         admin invitation script and manual diagnostics (not packaged)
deploy/          Modal web deployment
tests/           generated fixtures, no committed .git directories
```

## Roadmap

- Day 2: eight deterministic scanners and their evidence format. **Done.**
- Day 3: agent loop, budget enforcement, JSONL traces. **Done.**
- Day 4: SSE timeline, approval UI, public replay, invitation codes. **Done.**
- Day 5: benchmark (20 seeded, 5 clean, 5 real) and first metrics. **Done** — 16 agent
  audits measured, 30/30 scanner audits, numbers in the section above.
- Day 6: tuning (the agent that never reports), public deploy, GIF.
- Day 7: EN/ES case study and portfolio cards.

## Tests

`uv run pytest` runs 258 tests without network or an API key: 257 pass and 1 is skipped
when the host cannot create symlinks. The API tests use `TestClient`, a scripted model
client and SQLite in `tmp_path`; the replay tests stream the committed trace; the benchmark
tests cover the matching rules, the dataset contract and the metric aggregation.

## License

MIT.

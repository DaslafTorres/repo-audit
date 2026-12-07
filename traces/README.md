# Traces

Curated real traces, one JSON event per line. The public replay streams these files and
never calls a model.

| Trace | Run |
|---|---|
| `20261207T021322Z-repo-audit-e4500234b3.jsonl` | Self-audit of this repository: `openai/gpt-oss-120b`, `completed`, 5/8 tool calls, 8,057/12,000 prompt tokens, peak context 1,723/1,800, 3 validated findings, 0 rejected. |

## Schema

Every line is `{seq, ts, type, ...}`. Event types:

- `run_start` — source, commit, file count, model, budget.
- `scan` — scanner candidates, failed checks and severity counts.
- `model_request` — call index, estimated prompt tokens, remaining budget.
- `model_response` — text, native tool calls, provider usage, duration.
- `tool_call` — tool name, arguments, result summary, duration.
- `compaction` — tokens and results kept/dropped/truncated.
- `model_error` — provider failure that became a stop reason.
- `run_end` — stop reason, budget usage and the full validated report.

`run_end.report` is the final report, so a replayer only needs the trace. Every string is
redacted before it is written; the trace never contains a validated secret value.

## Replaying

Day 4 adds a reader that streams these events with `mode: "replay"` and no `GROQ_API_KEY`.
The replay is labelled as recorded, never presented as a live audit.

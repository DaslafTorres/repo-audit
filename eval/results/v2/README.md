# v2 tuning attempts (separate from v1)

v1 stays the benchmark of record: 30 repositories, `harness.version = day5-v1`,
results in `eval/results/agent-*.json` and `eval/results/summary.json`.

v2 was meant to fix the "agent that never reports" failure mode with a small labelled
sample. Only the negative results below fit in the day-6 quota:

| Attempt | Harness | Change | Repo | Calls | Outcome |
|---|---|---|---|---|---|
| v2a prompt-only | `day6-v2a` | System/task prompt tells the agent to report after two investigative tool calls | `seed-05` | 7 | `prompt_tokens_exhausted`, 11,175 prompt tokens, 0 findings |
| v2b forced object | `day6-v2b` | Loop forces `tool_choice={"type":"function","function":{"name":"submit_findings"}}` after 4 investigative calls | `seed-05` | 4 | `model_error`: HTTP 400 because the model tried `read_file` while the request forced `submit_findings` |
| v2 final draft | `day6-v2` | Prompt adds verified candidate snippets; loop caps investigation at 3 calls, then offers only `submit_findings` with `tool_choice="required"` | `seed-05` | 3 | `model_error`: HTTP 400 because the model tried `search`, which was not in the offered tool list |

Total spent on v2 attempts: 14 model requests, all counted against the day's 100-request
free-tier bucket. No usable v2 report exists, so no v2 recall, precision or rejection rate
is claimed. The code keeps v1 as the default; `eval.run --prompt-variant v2` writes to
`eval/results/v2/` and never touches v1 metrics.

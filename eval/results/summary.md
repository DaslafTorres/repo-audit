# Benchmark summary

- dataset: `fdcbb57582a985c6`
- ground truth: `972deeb5bba2437b`
- defects: 41
- generated: 2026-12-15T13:39:52+00:00

## agent

| metric | value |
|---|---|
| runs | 16 ok / 16 |
| reported audits | 11 reported, 5 never called submit_findings |
| recall | 72.2% (13/18) |
| precision | 100.0% (TP 22, FP 0, uncertain 0, unlabelled 0) |
| adjudicated by hand | 8 findings (see `eval/adjudication.csv`) |
| rejected rate | 0.0% (0/22) |
| findings | 22 accepted, 1 duplicate, 4 unmatched (no ground-truth match under the pre-registered rule) |
| model calls | 86 total, p50 5.0, p95 8.0 |
| prompt tokens | 128316 total, p50 7735.5, p95 11634.25 |
| wall seconds | 101.52 total, p50 6.21, p95 9.51 |

| category | detected | defects | recall |
|---|---|---|---|
| ci | 1 | 2 | 50.0% |
| dependencies | 2 | 2 | 100.0% |
| docker | 2 | 2 | 100.0% |
| hygiene | 2 | 3 | 66.7% |
| license | 2 | 3 | 66.7% |
| lockfile | 1 | 3 | 33.3% |
| secrets | 3 | 3 | 100.0% |

stop reasons: completed=11, max_model_calls=1, prompt_tokens_exhausted=4

Audits excluded from the recall denominator (never called `submit_findings`):

| repo | kind | stop reason | calls | prompt tokens |
|---|---|---|---|---|
| clean-02 | clean | prompt_tokens_exhausted | 6 | 10416 |
| real-02 | real | max_model_calls | 4 | 6944 |
| seed-03 | seeded | prompt_tokens_exhausted | 7 | 10561 |
| seed-05 | seeded | prompt_tokens_exhausted | 8 | 11615 |
| seed-08 | seeded | prompt_tokens_exhausted | 8 | 11692 |

Defects excluded from the denominator: 23.

Anchor-adjusted recall (post-hoc, not the headline): 94.4% (17/18). A finding the human adjudicated as a seeded defect cited on another line of the same file counts as detected.

## scanners

| metric | value |
|---|---|
| runs | 30 ok / 30 |
| recall | 100.0% (41/41) |
| precision | not adjudicated (scanner arm) |
| rejected rate | n/a (0/0) |
| findings | 125 accepted, 3 duplicate, 0 unmatched (no ground-truth match under the pre-registered rule) |
| model calls | 0 total, p50 None, p95 None |
| prompt tokens | 0 total, p50 None, p95 None |
| wall seconds | 0 total, p50 None, p95 None |

| category | detected | defects | recall |
|---|---|---|---|
| ci | 7 | 7 | 100.0% |
| dependencies | 4 | 4 | 100.0% |
| docker | 9 | 9 | 100.0% |
| hygiene | 6 | 6 | 100.0% |
| license | 3 | 3 | 100.0% |
| lockfile | 4 | 4 | 100.0% |
| secrets | 5 | 5 | 100.0% |
| tests | 3 | 3 | 100.0% |

Anchor-adjusted recall (post-hoc, not the headline): 100.0% (41/41). A finding the human adjudicated as a seeded defect cited on another line of the same file counts as detected.

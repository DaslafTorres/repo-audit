# Benchmark summary

- dataset: `fdcbb57582a985c6`
- ground truth: `972deeb5bba2437b`
- defects: 41
- generated: 2026-12-31T02:55:29+00:00

## agent

| metric | value |
|---|---|
| runs | 30 ok / 30 |
| reported audits | 19 reported, 11 never called submit_findings |
| recall | 80.7% (25/31) |
| precision | 100.0% (TP 37, FP 0, uncertain 0, unlabelled 0) |
| adjudicated by hand | 10 findings (see `eval/adjudication.csv`) |
| rejected rate | 0.0% (0/37) |
| findings | 37 accepted, 2 duplicate, 4 unmatched (no ground-truth match under the pre-registered rule) |
| model calls | 156 total, p50 5.0, p95 8.0 |
| prompt tokens | 237891 total, p50 7490.0, p95 11539.85 |
| wall seconds | 229.62 total, p50 5.84, p95 18.48 |

| category | detected | defects | recall |
|---|---|---|---|
| ci | 3 | 5 | 60.0% |
| dependencies | 4 | 4 | 100.0% |
| docker | 5 | 5 | 100.0% |
| hygiene | 3 | 4 | 75.0% |
| license | 2 | 3 | 66.7% |
| lockfile | 2 | 4 | 50.0% |
| secrets | 5 | 5 | 100.0% |
| tests | 1 | 1 | 100.0% |

stop reasons: completed=20, max_model_calls=1, prompt_tokens_exhausted=9

Audits excluded from the recall denominator (never called `submit_findings`):

| repo | kind | stop reason | calls | prompt tokens |
|---|---|---|---|---|
| clean-02 | clean | prompt_tokens_exhausted | 6 | 10416 |
| clean-04 | clean | prompt_tokens_exhausted | 6 | 10600 |
| clean-05 | clean | prompt_tokens_exhausted | 6 | 11088 |
| real-02 | real | max_model_calls | 4 | 6944 |
| real-04 | real | prompt_tokens_exhausted | 6 | 10613 |
| real-05 | real | prompt_tokens_exhausted | 6 | 11046 |
| seed-03 | seeded | prompt_tokens_exhausted | 7 | 10561 |
| seed-05 | seeded | prompt_tokens_exhausted | 8 | 11615 |
| seed-08 | seeded | prompt_tokens_exhausted | 8 | 11692 |
| seed-13 | seeded | completed | 4 | 5572 |
| seed-14 | seeded | prompt_tokens_exhausted | 8 | 11448 |

Defects excluded from the denominator: 10.

Anchor-adjusted recall (post-hoc, not the headline): 93.5% (29/31). A finding the human adjudicated as a seeded defect cited on another line of the same file counts as detected.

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

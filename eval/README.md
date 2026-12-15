# Benchmark

Thirty repositories, two arms, one frozen ground truth. The point is not to
show that the agent can find bugs; it is to show what it costs and how often it
is wrong, in numbers that survive a hostile reading.

## Dataset

| Arm | Count | What it is |
|---|---|---|
| `seeded` | 20 | Generated fixtures: a clean baseline plus 2–3 injected defects |
| `clean` | 5 | Small public repositories with no known defect |
| `real` | 5 | Public repositories, including this one |

The baseline passes all eight scanners with zero candidates, so every candidate
in a seeded repository traces back to an injected defect. Ground truth lives in
`ground_truth.json` and is frozen together with the SHA-256 of
`dataset.json`; every result records both hashes.

Two files are generated and not committed:

- `eval/_generated/` — the 20 fixture repositories;
- `eval/_clones/` — temporary clones of the public repositories.

## Commands

```bash
python -m eval.seed --check            # regenerate, compare, validate
python -m eval.run --arm scanners      # free, 30 repositories
python -m eval.run --arm agent --batch 1 --max-calls 95 --pause-seconds 65
python -m eval.metrics --write-adjudication
python -m eval.adjudicate              # re-apply the decisions taken by hand
python -m eval.metrics                 # summary.json + summary.md
python -m eval.inspect_findings --map  # how each finding maps onto the ground truth
python -m eval.curate_traces           # copy the six curated traces into traces/
```

`eval.run` is resumable: a successful result for the same dataset hash is not
repeated, and a run that ends in `model_error` (including a 429) is retried on
the next invocation. Results go to `eval/results/`, traces to `runs/bench/`, and
the six curated traces to `traces/`.

The agent arm is paced: Groq's free tier allows 8,000 prompt tokens per minute and one
audit uses 5–10k, so audits run at least 65 seconds apart (`--pause-seconds`). A 429 inside
an audit is retried using the delay the provider asks for.

## What the scanner arm means

The ground truth is scanner-anchored by construction: `--check` fails unless
every seeded defect has at least one scanner candidate and no candidate covers
two defects. Scanner recall on the seeded set is therefore 100%, and saying so
is more honest than presenting it as a result. The scanners arm is a control:
it fixes the upper bound of what static rules can see for free, so the agent
arm can be read as "how much of that does the model recover, and what does it
add or invent".

## Metrics

- **Detection** — an accepted finding on the same path with an overlapping line
  range.
- **Classification** — detection plus the right category; reported separately.
- **Recall** — detected defects over seeded defects, overall and per category.
  Audits that never called `submit_findings` are excluded from the denominator and
  published apart with their stop reason, calls and tokens.
- **Anchor-adjusted recall** — post-hoc, published next to the headline and labelled as
  such: counts a defect as detected when the human adjudicated a mechanically unmatched
  finding as that same defect cited on a different line.
- **Precision** — adjudicated true positives over true plus false positives;
  `uncertain` is reported separately and left out of the ratio.
- **Rejection rate** — findings rejected by the evidence contract over findings
  submitted; published even when it is zero.
- **Cost** — model calls, prompt tokens and wall seconds, with p50 and p95.

An accepted finding that does not match the ground truth is not automatically a
false positive: it may be a real defect that was never seeded. Those go through
`adjudication.csv` with a decision (`tp`, `fp`, `uncertain`), the seeded defect it
corresponds to when it is one, and a reason. The decisions live in `eval/adjudicate.py`,
so regenerating the sheet never loses them.

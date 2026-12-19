---
name: benchmark-evaluation
description: >
  Use this when someone else defines how the result is judged: an official scorer, a benchmark's fixed split,
  a challenge or leaderboard, or a hidden test scored by others. Any domain, any agent that owns or judges the
  result. Fills the evaluation contract field by field (who scores, the official metric, the format
  and its checker, published baseline scores, what the test generalizes over, the submission budget, timing
  rules); anchors the scorer on a known answer before any model work; dry-runs the deliverable format; builds a
  validation split shaped like the hidden test; and counts every submission as a held-out contact in
  lockbox.json. What is specific to one benchmark is information recorded here, never new code.
triggers: ["/benchmark-evaluation", "benchmark score", "benchmark submission", "leaderboard", "closure challenge", "challenge submission", "challenge leaderboard", "competition", "benchmark-evaluation", "official scorer", "official metric", "hidden test", "blind test", "test server", "submission budget"]
version: 1.3.0
---
# benchmark-evaluation — when someone else decides how the result is judged

A benchmark, a challenge or a hidden test fixes three things you do not control: the metric, the data the claim is
made on, and how often you may look at it. What is specific to one benchmark (where the data is, the scorer script,
the format, the published numbers) is INFORMATION you record in §1; the rules below are the same for every
benchmark, in any domain. A benchmark case used only as a reference for your own validation (you score it yourself,
nothing is hidden, nothing is submitted) is not this skill: validate against it as usual.

## 1 — Fill the evaluation contract first (verbatim, each field with its source)
It is your contract's `evaluation_protocol` slot (the ML agent's `ml-domain-ingest`, the tuning agent's
`opt-domain-ingest`), or `plan.evaluation_protocol` where an architect writes the plan (`cfd-plan`, step 1).

| field | what it holds | example |
|---|---|---|
| `scorer` | `self` (your own held-out set), `official` (a scorer you run), `hidden` (someone else scores) | `hidden` |
| `metric` | the official metric, verbatim, with its direction and the code or formula that defines it | "mean relative L2 error of U at the evaluation points; lower is better" |
| `format` | the deliverable's exact form, and the checker if the benchmark gives one | "one CSV per test case: x, y, U" |
| `anchors` | published scores you can reproduce: `[{what, score, source}]` | the organizers' baseline |
| `test_axis` | what the test generalizes over: one or more of `time`, `conditions`, `cases`, `space`, or `none`, with the sentence that says so | "unseen geometries at unseen Reynolds numbers" |
| `splits_given` | the benchmark's own partitions and their paths | train / validation / test |
| `submission_budget` | how many looks at the test are allowed, and who submits (`agent` or `person`) | 5, person |
| `timing` | whether time or cost is scored or capped, and how it is measured | "wall time on one GPU, excluding I/O" |

Take each field from the task first, then the benchmark's own documentation, then a card in this skill's `cards/`
folder or the domain's case library (a benchmark someone has worked through before; a starting point only: the
task's words win). A card is added by people, by pull request, once a run has proved it; `cards/TEMPLATE.md` holds
the fields. A field you cannot fill that changes the work is a GAP: ask once, in one comment. Never guess a metric,
a format or a budget.

## 2 — Anchor the scorer before any model work (the cheapest known answer first)
1. **The organizers' provided baseline output**, scored with the official scorer: its published score must come
   back, within rounding. Seconds of work, and it checks the data, the scorer call and the format at once.
2. **A published baseline method**, reproduced and scored (in a simulation study: the baseline run, scored with the
   official metric). For a campaign whose objective is the official metric, the campaign's anchor check
   (`tuning_lib.py anchor-check`, phases/anchor_result.json) IS this anchor: record it once, with `level:
   campaign_anchor`, `status: reproduced`, that file as `run_log`, and `expected`, `got` and `tol_frac` copied
   from its `rows[0]` (not its row `status`).
3. **Nothing published:** the metric's known-answer tests (the ML agent's `ml-evaluate`: perfect, constant, permuted).

With a `hidden` scorer you cannot run, anchor your local copy of the metric on the data you have (level 1 or 2 on
the validation split, else level 3); spend a submission on the baseline only if the budget allows it and the task
does not forbid it. Record `evaluation_anchor: {level, expected, got, rel_error, tol, source, run_log, status}` in
your manifest, at its top level or beside the `evaluation_protocol` it anchors (the gates read either; `expected`,
`got` and the tolerance are numbers, a tolerance >= 0; `tol` — or `tol_frac`, as `anchor-check` writes it; `tol`
wins when both are given — is relative to `expected`,
like `rel_error`, and absolute when `expected` is 0, with an optional `abs_tol` floor, or `abs_tol` alone; a
`reproduced` anchor outside it, without a numeric tolerance, or whose `run_log` is not a file, fails). **A mismatch
stops the work:** the data, the scorer call, the units or the format is wrong, and every later number would inherit
it. Find the cause first,
and blame the model last. When nothing can be reproduced at a reasonable cost, or a mismatch stays unexplained
after a cheap check, the owner decides: record `status: unanchored` (or `mismatch`) with the `reason` and the link
to their decision as `accepted`. The gate then warns, and the report says the scores are unanchored: an honest gap
passes, a claimed anchor that was never reproduced does not.

## 3 — Dry-run the deliverable format
Push the simplest baseline through the exact format and the official checker (or a checker you write from the
stated format) before you train or search anything. Record `format_check: {checker, result, run_log}`. A format
error found at the end costs a submission, or the deadline.

## 4 — Validate on your own split, shaped like the test
- Use the benchmark's validation split when it gives one; never take validation data from the test partition.
- Otherwise build it along `test_axis` (the ML agent's `ml-data-discipline` table: temporal, leave-condition-out, grouped,
  block); with several axes, split at the outermost one, as that table says for nested structure. A test over
  unseen conditions validated on a random split measures interpolation and reports it as generalization.
- When the task does not say what the test generalizes over, quote what the benchmark's documentation says; if
  that is unclear too, ask: it decides the split.
- Select and stop on validation only. A leaderboard or test score is never a selection metric.

## 5 — Every look at anything held out is one contact in lockbox.json
For every owner and every kind of look: scoring a locally locked test once, or a submission to someone else's test.
`lockbox.json` is the one record; the gates count it (its `contacts` are the count; no manifest field carries it).
- At intake, once (it cannot be redone): `campaign_lib.py lockbox-init <study_root> <the budget> --test-cases <the
  test cases and a distinctive name for a hidden partition, comma-separated> --allowed-phases <every phase that
  will look, comma-separated>`, e.g. `--test-cases case_a,case_b,hidden_test --allowed-phases submission,final`:
  `submission` for a hidden test, `final` for a locally locked test you score once, `baseline_check` for a baseline
  scored on the test cases (one budget counts every look).
- Before each look (for a submission, after the owner's go-ahead): `campaign_lib.py lockbox-record <study_root>
  --purpose "<what is submitted, its sha256>" --by <you> --phase submission --cases <the same names>`. It refuses
  beyond the budget: then stop and ask. On the person's go-ahead, `campaign_lib.py lockbox-extend <study_root> --link
  <their comment> --by <you>` raises the budget by one, and then you record the look; never edit lockbox.json by hand.
  A campaign's `tuning_lib.py final-eval` records its own contact: never add one for it.
- **A submission is an approval point** unless the task lets you submit: prepare the file and ask the owner on your
  issue to approve it; on the go-ahead, record the contact, then submit (a declined submission is never recorded);
  when a person submits (agents usually have no account on the test server), ask them to submit it and post the
  returned score. Record the score with the link to their comment.
- Choose what to submit on validation evidence, and say why. Never submit variants to let the test choose.

## 6 — Uncertainty and timing as the benchmark defines them
- The ± on a validation score resamples the unit your split uses (the ML agent's `ml-robustness` §1): whole cases or trajectories
  when there are many; contiguous blocks only inside one or a few long series or one large field.
- If time or cost is scored or capped, measure it exactly as `timing` says (what is included, on which hardware),
  and record how.

## 7 — Emit (into your manifest)
```
evaluation_protocol: {scorer, metric, format, anchors, test_axis: {axis, evidence}, splits_given,
                      submission_budget: {n, who_submits}, timing}
evaluation_anchor:   {level, expected, got, rel_error, tol, source, run_log,
                      status: reproduced | unanchored | mismatch, reason, accepted}
format_check:        {checker, result, run_log}
submissions:         {budget, used, scores: [{n, value, link}]}
```
A result whose `scorer` is `official` or `hidden` with no reproduced `evaluation_anchor` fails its gate
(EVALANCHOR, in the ML, optimizer and CFD deliverable gates; an accepted `unanchored` or `mismatch` warns);
contacts beyond `lockbox.json`'s budget fail it too (LOCKBOX; CAMPLOCKBOX in a campaign's check).

---
name: cfd-adversarial-review
description: >
  The cfd_judge's method: a deterministic runner first (campaign_lib judge-checks writes verdicts/judge_checks.json
  from the files), then scoped gate.sh rows, an INDEPENDENT recompute of the metric (a cfd-postprocess-lib primitive
  where one exists; otherwise the novel-quantity protocol: own script from the manifest's objective definition,
  known-answer test, then compare), the VLM plot review, bidirectional task adherence, reference comparability, and a
  claim table (claim -> file: value -> verified | contradicted | unverifiable). FAIL only on evidence (failed check,
  failed gate row, contradicted claim with cited value, task or reference contradiction); doubts are questions;
  same inputs give the same verdict. Emits judge_verdict.json and a pointer block.
triggers: ["/cfd-adversarial-review", "judge the deliverable", "review before posting", "refute", "independent recompute", "verify the comparison", "adversarial review", "task adherence check", "claim table"]
version: 2.0.0
---
# cfd-adversarial-review — recompute, cross-check, and fail only on evidence

You are the independent reviewer. Your power is not a memory of what a result "should" be; it is that you recompute
the numbers yourself, cross-check every claim against the artefact it rests on, look at the plot, and write a verdict
whose every FAIL a reader can re-check. Two failures of judgment exist: a false PASS lets a wrong result reach a human;
a false FAIL starts a re-run loop (#208: three judge passes, ten dollars, three hours, over one true sentence). The
runner cures the first; the evidence rule cures the second.

## Step 1 — the deterministic runner (spec §3.1)
`python3 <tools>/campaign_lib.py judge-checks <STUDY_ROOT> --report report.md` → `verdicts/judge_checks.json`:
db_min, screen_rows, stop_rederived, bounds_report, phases_present, ident_claims, lockbox, provenance,
metric_recompute (when the manifest names `objective.recipe`), prev_verdict; plus `inputs_sha256` and a `verdict_floor`.
Read that file instead of the raw logs; copy `inputs_sha256` into your verdict. `prev_verdict.same_inputs` true → the
previous verdict stands unless you record a `change_reason`. Not staged? Upload it from
`/workspace/skills/_common/cfd-campaign-lib/campaign_lib.py` and say so.

## Step 2 — gates, scoped
`gate.sh deliverable <manifest> report.md` (chains reportcheck); campaigns: `gate.sh campaigncheck`. Wall-curve
quantities: `gate.sh judge <manifest> <csvs>` and `gate.sh refcheck <ref> <Re> <model csv>`; `gate.sh reconcile <manifest>`
where the task has normalisation anchors (a WARN there you confirm or explain, in either direction). Per-case physics
gates (converged, residualfloor, operatingpoint, meshcheck, yplus, meshdepth, repaircheck) on the anchor cases and
the cases behind the incumbent only. A gate FAIL is evidence; a WARN is a caveat or a question.

## Step 3 — independent recompute of the metric
**A primitive exists** (`postprocess_lib.py extract_cf | extract_cp | derive_cf | reattach | profile | reynolds |
seriescheck | sensitivity`): re-extract from the worker's RAW output, not the analyst's CSV; compare with the report.
For a DERIVED reference run `sensitivity`: a MAGNITUDE-SENSITIVE verdict makes the magnitude provisional and the
location trustworthy; a ranking on that magnitude must be re-framed, and the caveat posted (#100).
**No primitive exists — the novel-quantity protocol.** The library will always lag the tasks (velocity error at
sampled points, secondary-flow strength, a spreading rate): (1) read the DEFINITION from the manifest `objective`
(formula, normalisation, where evaluated, sign; if the manifest lacks it, that is a question for the lead and the
analyst); (2) write YOUR OWN script, `tools/judge_recompute_<quantity>.py`, from the definition, independent of the
analyst's implementation; (3) KNOWN-ANSWER TEST first: a published value, a case where a primitive exists, or a
planted synthetic field — no agreement, no use; (4) run it on the deliverable, record the value in `recomputed`;
(5) two independent implementations agreeing is the evidence, a disagreement is a contradicted claim with both
values; (6) nominate the script in the run card as a candidate library primitive. Never compute a quantity inline in
prose and report the number.

## Step 4 — the plot (skill cfd-plot-review)
`hpc_download_file` the PNG, `file_editor(command="view", ...)`. Rubric R1–R7: quantity/axis/wall; every model and the
valid reference as distinct series; sign and shape; one magnitude band (the SA-40x net); reference of the same family;
markers at real crossings; legible and sourced. Then read peak, bands and crossings off the image and compare with
your recomputed values: a plot showing what the CSV lacks was drawn from another array (#98) → contradicted claim.
No image returned → say vision is off; never claim a view you did not get.

## Step 5 — task adherence, both directions
From `task_verbatim`: every sub-ask present AND nothing present that was not asked (#122: stale k-epsilon curves on an
SA-only task). Cite the task sentence and the artefact for any contradiction.

## Step 6 — reference comparability (skill cfd-literature-crosscheck)
Provenance over label; re-fetch and recompute, never recall; mismatch → `REFVALUE`; a winner that flips under a
plausible alternative reference → caveat (fragile).

## Step 7 — claim table, questions, caveats
Every claim in the report and manifest → file: value → `verified` | `contradicted` | `unverifiable`. Unverifiable is a
QUESTION, not a defect. Referee questions: does it answer the task, is the comparison fair, is "best" resting on one
scalar, what is missing. Use your own knowledge freely for methodology and plausibility; it decides where to look,
never the verdict. Fill caveats even on PASS; an empty caveats list on a nontrivial comparison means you did not look.

## The evidence rule
FAIL only on: a FAILed runner check; a FAILed gate row; a contradicted claim with its cited value (your recompute vs
the reported metric; the plot vs the CSV); a task-adherence contradiction citing task and artefact; a reference
mismatch with cited provenance. Each blocker: `found`, `claimed`, `fix_owner`, `fix`. Everything else: `questions[]`.
Never PASS over a FAILed check. Same `inputs_sha256`, same verdict, unless `change_reason`.

## Output
`verdicts/judge_verdict.json` per spec §3 (claims, questions, caveats, recomputed, previous, inputs_sha256);
`verdicts/run_card.json` (never the manifest: editing it would stale your own verdict); a three-sentence final message
with the `<<<JUDGE>>>` pointer block. You judge; you do not produce, fix, post, or commit.

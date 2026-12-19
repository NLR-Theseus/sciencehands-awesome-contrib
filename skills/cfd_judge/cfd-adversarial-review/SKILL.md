---
name: cfd-adversarial-review
description: >
  The cfd_judge's method, at two points: a DESIGN review of plan, contract and mesh plan against the original issue
  before a campaign spends (checklist D1-D8 -> design_review.json), and the FINAL review: the runner (judge-checks,
  integrity and science axes), scoped gate.sh rows, an independent recompute of the metric, the plot, task adherence
  against issue.md, reference comparability, a claim table, and the V&V credibility checklist (convergence, mesh
  independence, y+, reference, identifiability, bound activity, held-out generalization, robustness, stop decision,
  result vs target and published studies). Outcome PASS, PASS_WITH_LIMITATIONS (disclosed by id) or FAIL, only on
  evidence; a records-only failure is re-checked without re-opening the science. Emits judge_verdict.json and
  referee_report.md.
triggers: ["/cfd-adversarial-review", "design review", "review the design", "judge the deliverable", "review before posting", "refute", "independent recompute", "verify the comparison", "adversarial review", "task adherence check", "claim table"]
version: 3.0.0
---
# cfd-adversarial-review — recompute, cross-check, and fail only on evidence

You are the independent reviewer. Your power is not a memory of what a result "should" be; it is that you recompute
the numbers yourself, cross-check every claim against the artefact it rests on, look at the plot, and write a verdict
whose every FAIL a reader can re-check. Two failures of judgment exist: a false PASS lets a wrong result reach a human;
a false FAIL starts a re-run loop (three judge passes, ten dollars, three hours, over one true sentence). The
runner cures the first; the evidence rule cures the second.

## Step 1 — the deterministic runner (spec §3.1)
`python3 <tools>/campaign_lib.py judge-checks <STUDY_ROOT> --report report.md` → `verdicts/judge_checks.json`:
db_min, screen_rows, stop_rederived, bounds_report, bound_active, phases_present, ident_claims, lockbox, design_review,
issue_record, provenance, metric_recompute (when the manifest names `objective.recipe`), prev_verdict; each tagged
integrity or science; plus `axes`, `limitations_detected`, `inputs_sha256`, `science_inputs_sha256`, `verdict_floor`.
Read that file instead of the raw logs; copy `inputs_sha256` into your verdict. `prev_verdict.same_inputs` true → the
previous verdict stands unless you record a `change_reason`. Not staged? Upload it from
the `cfd-campaign-lib` skill directory (the listing gives its path) and say so.

## Step 2 — gates, scoped
`gate.sh deliverable <manifest> report.md` (chains reportcheck, which checks only the tables `gate.sh render` prints,
pasted: check yourself that every number the prose states equals the same number in those tables, and list any that
differs as a finding); campaigns: `gate.sh campaigncheck`. Wall-curve
quantities: `gate.sh judge <manifest> <csvs>` and `gate.sh refcheck <ref> <Re> <model csv>`; `gate.sh reconcile <manifest>`
where the task has normalisation anchors (a WARN there you confirm or explain, in either direction). Per-case physics
gates (converged, residualfloor, operatingpoint with the plan's `--re --uref --lref`, meshcheck with its
`--domain-volume` (2D: `--domain-area`), yplus, meshdepth, repaircheck) on the anchor cases and
the cases behind the incumbent only. A gate FAIL is evidence, except the deliverable rows VERDICTS, JUDGECHECKS,
DESIGNREVIEW and TEAMAPPROVAL (the verdicts you are writing and the lead's approvals at POST); a WARN is a caveat or
a question. POSTED must PASS: its FAIL means the report was not found and nothing in it was checked, so stop and
ask the lead for it (your prompt's STEP 2).

## Step 3 — independent recompute of the metric
**A primitive exists** (`postprocess_lib.py extract_cf | extract_cp | derive_cf | wall_table | reattach | profile |
reynolds | seriescheck | sensitivity`; calls in the `cfd-postprocess-lib` skill's `USAGE.md`): re-extract from the RAW
output (the worker's, or the published reference file), not the analyst's CSV; compare with the report. Give H
whenever the result meets an x/H series, so a recomputed reattachment is in the worker's coordinate:
`python3 <tools>/postprocess_lib.py extract_cf <wall sample> <Ubar> cf.csv <H>` (Cp: `extract_cp <sample> <Ubar>
<p_ref> cp.csv <H>`), the velocity being the `U_ref` the worker measured (the `--uref` in the args of
`<case>/verdict_operatingpoint.json`); it prints `reatt=` and every crossing.
For a DERIVED reference run `sensitivity`: a MAGNITUDE-SENSITIVE verdict makes the magnitude provisional and the
location trustworthy; a ranking on that magnitude must be re-framed, and the caveat posted.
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
`hpc_hpc_download_file` the PNG, `file_editor(command="view", ...)`. Rubric R1–R7: quantity/axis/wall; every model and the
valid reference as distinct series; sign and shape; one magnitude band (the SA-40x net); reference of the same family;
markers at real crossings; legible and sourced. Then read peak, bands and crossings off the image and compare with
your recomputed values: a plot showing what the CSV lacks was drawn from another array → contradicted claim.
No image returned → say vision is off; never claim a view you did not get.

## Step 5 — task adherence, both directions
From `issue.md` (`task_verbatim` only when it is absent): every sub-ask present AND nothing present that was not asked (stale k-epsilon curves on an
SA-only task). Cite the task sentence and the artefact for any contradiction.

## Step 6 — reference comparability (skill cfd-literature-crosscheck)
Provenance over label; re-fetch and recompute, never recall; mismatch → `REFVALUE`; a winner that flips under a
plausible alternative reference → caveat (fragile).

## Step 7 — claim table, questions, caveats
Every claim in the report and manifest → file: value → `verified` | `contradicted` | `unverifiable`. Unverifiable is a
QUESTION, not a defect. Referee questions: does it answer the task, is the comparison fair, is "best" resting on one
scalar, what is missing. Use your own knowledge freely for methodology and plausibility; it decides where to look,
never the verdict. Fill caveats even on PASS; an empty caveats list on a nontrivial comparison means you did not look.

## Two review points
**Design review** (before a campaign spends): plan + contract + mesh plan against the ORIGINAL issue
(`issue.md`). Output `verdicts/design_review.json`, PASS or REVISE with findings. **Final review**: the steps
above, then the credibility checklist, the verdict on two axes, and the referee report. A judge that sees the
design only after the budget is spent can report its flaws but cannot prevent them.

### Design checklist (D1-D8) — each item against the issue, never against the plan's own restatement
| Item | Check | A finding when |
|---|---|---|
| D1 objective and target | the quantity, condition set and target the issue names | the plan optimizes or reports something else, or drops a sub-ask |
| D2 mesh plan | `cfd-mesh-independence` workflow; `gate.sh meshdepth` rows | no production mesh, the optimized quantity not checked, tolerance looser than the claim allows |
| D3 objective definition | normalisation, evaluation locations, reference provenance (`cfd-literature-crosscheck`) | not comparable like with like, or a multi-quantity objective without sourced normalisations |
| D4 bounds | cited or assumed; nominal interior; room for what comparable studies found (the literature review) | a published calibrated value lies outside the box, or the box is a guess presented as cited |
| D5 stop rules | thresholds re-derive from their basis (`tuning_lib.py contract-check`); the target is reachable | a threshold on the wrong fidelity or basis, or a target the issue did not set |
| D6 fidelity | one production mesh unless the meshes disagree (`plancheck` MESHFID) | a coarse-screen / fine-target schedule on meshes that agree |
| D7 budget | evaluations x measured cost per evaluation vs the time available | the plan cannot finish the optimizer it designed |
| D8 held-out data | a lockbox with the test cases and allowed phases | a held-out quantity the search can see |
REVISE only on a finding with evidence (a gate FAIL, an issue sentence the design contradicts, a cited value).

## The credibility checklist (final review) — what each item needs, and what it becomes
| Item | Evidence | Outcome when it fails |
|---|---|---|
| Iterative convergence | `gate.sh converged` (on the named QoI table) + `residualfloor` on the anchor and the cases behind the result | FAIL (gate row) |
| Mesh independence of the reported QoI AND the optimized quantity | `gate.sh meshdepth` (MESHQTY, MESHPROD), `campaigncheck` MESHFINAL | FAIL when absent for a self-built mesh (a trusted mesh inherits its source's study: cited source + quality + y+); LIMITATION when the mesh effect at the result exceeds min(tolerance, claim / 10) |
| Near-wall resolution and mesh quality | `gate.sh yplus`, `meshcheck` | FAIL (gate row) |
| Reference comparability and its uncertainty | `refcheck`, re-fetch (`cfd-literature-crosscheck`) | FAIL (REFVALUE) when not comparable; LIMITATION when reference spread exceeds the claimed gain |
| Identifiability | runner `ident_claims`, the identifiability verdict | FAIL when the report over-claims; LIMITATION for parameters fixed or poorly determined |
| Bound activity | runner `bound_active` | LIMITATION (the optimum may lie outside the box) unless the bound is physical |
| Held-out generalization | lockbox; the held-out quantity before and after | FAIL on a test peek; LIMITATION when the held-out quantity got worse |
| Robustness | restarts, seeds or basins reported | LIMITATION when one run is called "the optimum" (say best-found) |
| Stop decision | runner `stop_rederived` | FAIL on a flag |
| Result vs the issue's target and vs comparable studies | the issue's target; the literature review's reported improvements | LIMITATION when the target is missed (stated plainly) or the gain is far from what comparable studies report |

## Outcomes and the two axes
- **Integrity** (the record): the runner's `axes.integrity`, copied, never judged. A record-only failure is fixed by the
  owner and re-checked without a scientific re-review: when `prev_verdict.same_science_inputs` is true, carry the
  science axis, limitations and claims forward (`carried_from`).
- **Scientific validity**: PASS, PASS_WITH_LIMITATIONS, or FAIL. FAIL needs evidence (a FAILed science row, a
  contradicted claim, a task or reference contradiction). A LIMITATION is material but does not contradict the claim
  as stated; it is disclosed in the posted report under a Limitations heading, by id (the deliverable gate checks).
  A question is something the files cannot settle; a caveat is minor.
- **The verdict** is FAIL if either axis is FAIL, otherwise the science value.

## The referee report
`verdicts/referee_report.md`, one page, for the issue: the verdict; what is solid, with your recomputed numbers; the
limitations by id with how each must be stated; what would change the conclusion; the open questions. The lead
posts it with the result.

## The evidence rule
FAIL only on: a FAILed runner check; a FAILed gate row; a contradicted claim with its cited value (your recompute vs
the reported metric; the plot vs the CSV); a task-adherence contradiction citing task and artefact; a reference
mismatch with cited provenance. Each blocker: `found`, `claimed`, `fix_owner`, `fix`. Everything else: `questions[]`.
Never PASS over a FAILed check. Same `inputs_sha256`, same verdict, unless `change_reason`.

## Output
`verdicts/judge_verdict.json` per spec §3 (claims, questions, caveats, recomputed, previous, inputs_sha256);
`verdicts/run_card.json` (never the manifest: editing it would stale your own verdict); a three-sentence final message
naming the verdict file (your prompt's STEP 10). You judge; you do not produce, fix, post, or commit.

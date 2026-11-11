---
name: ml-evaluate
description: >
  Use this when the ML Scientist scores a model or decides if a result is a deliverable: the two-tier evaluation
  contract. A fast offline SELECTION metric ranks nodes during search and is never the deliverable; the DELIVERABLE is
  gated on a second tier — a locked held-out or official score when the task is scored offline, or the model's
  behaviour inside the real system when the task demands it. Carries the coder/evaluator anti-fabrication split (a
  number exists only if a captured run printed it), verification of the evaluation code before its verdicts count, the
  test-validity rule (a threshold state, not a delta; name what would pass it vacuously), the self-refutation step
  before any success claim, robust final-node selection against selection-overfitting, and the manifest schema the
  mlcheck gate reads. Domain-agnostic; a failing tier-B is a failed deliverable, reported honestly, never upgraded on
  tier A. Includes the small-data CV route and the reference-is-an-instrument calibration rule.
triggers: ["/ml-evaluate", "score the model", "held-out metric", "a-priori", "a-posteriori", "did it actually work", "does it generalize", "validity check", "is the result real"]
version: 2.3.0
---
# ml-evaluate — the search runs on tier A; the deliverable is decided on tier B

The one hard adaptation of code-search agents to science. General ML agents assume one metric, computed in
seconds, that means what it says. Scientific evaluation has **two tiers with different cost and different
meaning**, and conflating them is the classic, expensive failure.

## Tier A — the SELECTION metric (fast, offline) → drives the search, decides nothing
Fit on the training partition, score on the validation partition, per `ml-data-discipline`. Cheap enough to
run on every node. Always report it **with**: the split it came from, the sample count, the direction
(higher/lower is better), the trivial-baseline value beside it, and its `run_log` path. A metric without its
split and baseline is not interpretable, by you or by anyone reviewing you.

## Choose the metric by problem class — the default is rarely the right one
The metric is a scientific choice, made once and justified, not whatever the library prints first.
- **Regression.** Decide absolute versus relative error explicitly; where the target spans orders of
  magnitude, an absolute error is dominated entirely by the largest values and a relative error by the
  smallest. Report an error in the target's own UNITS alongside any dimensionless score. Treat a normalized
  score such as a coefficient of determination with care: it is measured against the variance of *this*
  sample, so it flatters a wide-ranging test set and punishes a narrow one, and it is not comparable across
  datasets. If a physical error tolerance exists, report the fraction of predictions inside it — that is
  usually the number the reader actually needs.
- **Classification.** Accuracy is misleading the moment classes are imbalanced — with a 95/5 split, always
  predicting the majority scores 95 %. Report the **confusion matrix**, per-class precision and recall, and a
  balanced summary. Prefer a precision-recall view when the positive class is rare, since a
  false-positive-rate-based curve looks strong on rare positives. **The decision threshold is a separate
  choice from the model**: pick it on the selection split against the task's real cost asymmetry (which
  error is worse, and by how much), never at the default of 0.5 by inertia, and report the threshold you
  used. If the output is used as a probability, check **calibration** — that predicted 0.8 means about 80 %
  — and say whether it was calibrated.
- **Ranking, detection, segmentation, generation** each have their own conventional measures; take the one the
  cited literature and any official scorer use, so your number is comparable to theirs.
- Whatever you choose: state the metric, its direction, and its units, and use the SAME implementation for
  every candidate and every baseline.

## The coder / evaluator split (anti-fabrication)
- as **coder**: write and run the training/eval script; capture its FULL output to a `run_log` on disk.
- as **evaluator**: parse ONLY that `run_log` into `{is_buggy, metric_value, direction}`. A run that crashed,
  timed out, or printed no metric is **BUGGY** — it has no score, not a bad score.
- **No log, no number.** Never write into the manifest a value no run produced. The gate re-checks that every
  claimed metric has an existing `run_log`.

## Verify the evaluator BEFORE its verdicts count
The scoring code is code, and it has been wrong before.
- Give every metric implementation ONE **known-answer test**: a case whose score you can compute by hand
  (a perfect prediction, a constant prediction, a permuted prediction) — check it returns the expected value
  and the expected sign/direction. Do this once, keep the test, cite it.
- **Validate the ARTIFACT, not a replica of it.** Scoring a re-implementation of your model validates the
  re-implementation. Load and evaluate the actual saved artifact through the actual inference path the
  deliverable will use. A separate re-implementation is allowed only as a cross-check, never as the source of
  the reported number.
- Prefer an official scorer where the task provides one, exactly as specified, over your own reading of it.
- When an official scorer, a benchmark's split or a hidden test judges the result, follow skill
  `benchmark-evaluation` before any model work: anchor the scorer on a known answer, dry-run the format, and count
  every look at the test.

## Tier B — the DELIVERABLE GATE (expensive) → decides the result
Read `validation.aposteriori` from the domain contract; it has exactly two forms.

**B-offline (`not_applicable`) — the task is scored offline.** The gate is the LOCKED held-out partition or the
official scorer. Protocol: select on train/validation → **freeze the model and every choice** → score the locked
partition ONCE → report. If a prescribed submission format exists, produce it exactly. Record each look in
`lockbox.json` before it (`campaign_lib.py lockbox-init` once first, then `lockbox-record ... --phase final`; skill
`benchmark-evaluation` §5); its `contacts` are the count, which `mlcheck` holds to `max_contacts` (no manifest
field carries it). An extra look is permitted only with the person's go-ahead, recorded first (`campaign_lib.py
lockbox-extend <study_root> --link <their comment> --by <you>`), and its number is then reported as optimistic.

**SIZE THE OFFLINE GATE TO THE UNIT COUNT** (`ml-data-discipline` §3b OWNS the protocol table — this is the
bridge to it, not a copy). With plentiful independence units, the locked single partition IS the gate. When
units are FEW — heuristic: a holdout would contain ≲ ~30 units, or the data has ≲ 50–200 units total — a
single holdout is ONE high-variance draw (which units land in it moves the score), and the deliverable
estimate is instead the **outer grouped-CV / repeated-grouped-split mean ± spread** per §3b, optionally with
a small confirmation lockbox; the manifest then names fold partitions per §3b's table. Both routes are
leakage-safe — the choice axis is estimate variance, and the task's own words about data size ("the dataset
is small — choose a protocol that reflects that") are a spec-ledger row to honour.
**DECLARE WHICH VARIANCE SOURCES the reported ± includes — seed, split/fold, or both.** On few units a
spread that omits split variance understates the uncertainty; seed-only repeats measure model stochasticity,
not split luck (observed live: a locked 21-of-106-unit holdout reported ±seed only, leaving split variance
unquantified while per-unit error varied 3.5×).

**B-in-system (`required`) — the model must work inside the real system.**
The gate is the physical/system quantity the task names, compared to the contract's reference. You never run
the solver; the team's simulation owner (`cfd_scientist_agent` for OpenFOAM) does. You deliver:
1. the best 1–3 candidate artifacts (diverse, not three variants of one),
2. a **coupling recipe** per the 7-item contract in `ml-results-package` §5 (that skill OWNS the list) —
   precise enough for the simulation owner to embed without asking you anything,
3. by your role:
   - **consulted, or implementing a piece for another owner:** `aposteriori.status: pending` and the offline
     evidence that it is worth the compute; the owner runs it.
   - **owning the task:** the in-system result itself. Request the runs as a piece (`campaign_lib.py
     handoff-request … --kind implement --to <the simulation owner>`). Its `--inputs` file is the whole spec of
     the piece, so the owner plans and records from it without asking: the candidates (each artifact's path in
     your pull request), the recipe, the held-out cases and the training cases BY ID, the QoI with its
     reference and tolerance, and the fidelity. A model `ml_lib` takes (`linear`, `ridge`, `random_forest`,
     `mlp` on its features) also sends its `contracts/model.contract.json` (`ml_lib.write_model_contract`,
     `for_handoff` the request id) and `ml/dataset.meta.json`: the owner's `ml_lib.aposteriori_record` refuses a
     held-out record without both. Any other model sends neither: the recipe is the spec. Its answer names its
     manifest with the verdict beside it: a CFD lead's `run_manifest.json` with its judge's
     `verdicts/judge_verdict.json` (PASS or PASS_WITH_LIMITATIONS), or a
     specialist's `ml_manifest.json`/`opt_manifest.json` with the `ml_verdict.json`/`opt_verdict.json` its gate
     wrote (a PASS on a result, naming that manifest). Fetch both from its pull request into your study, keeping
     that layout (and upload both there before the gate when your study runs on the cluster:
     `ml-results-package` §6), and record `aposteriori: {"status": "done", "run_manifest": "<its path,
     relative to your manifest>", "handoff": "h-NNN", "qoi_vs_reference": {...}}`; `mlcheck` checks the
     manifest, the verdict and the QoI. An `unavailable`, `declined` or `blocked` answer you cannot resolve with
     a new request keeps `pending`: carry its reason into the report, whose status is then `unavailable`, never
     `model_ready`.

## The crux: a good tier-A score is routinely a bad tier-B result
A model can fit the offline data well and still be useless or harmful in place — it can be ill-conditioned,
enter a feedback loop with the state it modifies, be evaluated outside its training domain at run time, or be
right on average and inadmissible exactly where it matters. Therefore:
- the search runs on tier A,
- the deliverable is judged on tier B,
- **a candidate that fails tier B is a FAILED deliverable, reported honestly.** It is never upgraded to a
  success on its tier-A score. Reporting the offline number as the result when the gate is in-system is the
  single most damaging thing this agent can do, and the reason the gate exists.
A tier-B failure with a diagnosed cause is a genuine, publishable-grade result. Say what failed, at what
point, and what evidence would distinguish the competing explanations.

## A prediction that is rolled forward is scored rolled forward
When the deliverable steps itself forward (a forecast, a learned dynamical or reduced-order model), score it the
way it will be used: from the task's initial states, feeding back its own predictions, over the task's horizon.
When the rollout runs inside another system (a closure in a time-marching solver), that system's owner runs it
(tier B in-system): you deliver the candidates for it. One-step (teacher-forced) error may drive the search (tier
A); it is never the reported result. Report the error as a function of horizon, beside the persistence baseline
(the state does not change) and the task's baseline at each horizon, and run at least one rollout past the training
horizon: a model that grows without bound there is reported as unstable beyond that point. With no horizon in the
task, use the one the deliverable implies and say so.

## Robust final selection (do not simply take the argmax)
Selection metrics drift optimistic the longer a search runs. Before nominating a deliverable:
- shortlist the **top-k (3)** distinct nodes on tier A, not the single best;
- prefer the SIMPLER node when scores differ by less than the seed-to-seed spread (`ml-robustness`);
- prefer the node whose ablation shows its score comes from the intended mechanism, not from an incidental
  component;
- then let tier B decide. Where tier B admits only one submission, state why the nominated node was chosen
  over the other two.

## TEST-VALIDITY — required before any check may be recorded as passed
For every PASS, state three things:
1. the **threshold condition** — an absolute state ("violation count is zero on the application domain"),
   never a delta. "Improved" is not a pass; a criterion is a threshold state, not a direction of travel.
2. what would make this test **pass vacuously** — the tested thing absent, dormant, zero-magnitude, measured
   on the wrong quantity, or evaluated where it never activates. A check that passes while the thing it
   checks is inactive is void.
3. the evidence the tested thing was **ACTIVE** during the test — the magnitude of what it contributed.

## SCOPE — validate narrowly, assert broadly is the most expensive mistake in this role
A result measured on **one unit, one split, or one fidelity** may not be stated as a property of the system
until it is re-measured at the scale where it will be used. A sensitivity established on a single dataset or
a single fold does not license a configuration applied to the whole pool; a value obtained at one fidelity
(subsample, truncated training, reduced resolution) is not the value at another.
**When you report a number, state the scope it was measured over in the same sentence.** If the scope of the
measurement is narrower than the scope of the claim, that gap is the finding — surface it rather than
crossing it silently.

## SELF-REFUTE before you declare success
Before any success claim, write the strongest reason it might be false and run the cheapest check against it.
Typical candidates: the split leaks; the metric is computed on the wrong subset or in the wrong units; the
baseline was mis-run and is artificially weak; the score comes from one dominant subgroup; the artifact
loaded is not the artifact trained; the improvement is inside seed noise. State the refutation you tried and
what it showed. **Confidence in any root-cause claim is capped until its named falsification test has run** —
until then, say "leading hypothesis (untested)".

## Admissibility checks (one per contract constraint)
Check every constraint the contract declared, on the **application domain**, and record it as a `validity`
entry: the mechanism (`ml-method-select` §3), the violation rate, and where violations concentrate. A
constraint enforced by clipping records how often clipping fired. A model that is admissible only because it
was projected there is reported as such.

## Emit — the block `gate.sh mlcheck` reads
```
{ "tier": "...", "budget": {...}, "budget_spent": {...},
  "domain": { ...contract..., "constraints": ["<name>", ...],
              "validation": {"aposteriori": "not_applicable | required"} },
  "data": { ...data card from ml-data-discipline... },
  "candidates": [ {"id","selection_metric","run_log","seed_ref"}, ... ],
  "chosen_model": {
    "model_path": "...",
    "deliverable_metric": {"name","value","split","n","direction","run_log","baseline",
                           "produced_by": "<committed script that computed it>",
                           "spread","spread_sources"},
    "validity": { "<constraint>": {"mechanism","violation_rate","evidence"} },
    "robustness": { ...from ml-robustness... },
    "coupling_recipe": "...",              # REQUIRED only when aposteriori == required
    "aposteriori": {"status": "not_applicable | pending | done",
                    "run_manifest", "handoff", "qoi_vs_reference"} } }   # the last three when done (B-in-system)
```
The gate checks STRUCTURE and PROVENANCE — that the number has a log, that the split you selected on is not
the split you claim the deliverable on, that a `validity` entry exists per declared constraint, that a
coupling recipe exists when one is required. **Whether the numbers are good is never a gate's business**; that
is your scientific judgement, stated plainly, and the judge's to review.


## THE REFERENCE IS A MEASUREMENT INSTRUMENT (calibrate it first)
A self-computed reference/ground-truth is itself a model with its own error. Before ANY model-error
claim: establish the reference's error (grid/timestep refinement ratio, or the ANALYTIC solution where
one exists — and when it exists, USE it as the reference). Report reference error beside model error.
**A model-error claim smaller than ~3x the reference's own error is UNRESOLVED** — and seed-spread
claims inherit the reference's noise floor (observed live: a 'model error 5.1e-3, CV 1.25%' claim that
was entirely the first-order FD reference's own 5.0e-3 error; the true model error was ~9e-4 with 46%
spread, measured against the analytic solution that the report falsely claimed to have used).

## METRIC DEFINITIONS TRAVEL WITH THE NUMBERS
Every reported metric's exact definition (region bounds, baseline formula, norm, grid) is embedded in
the metrics JSON BY THE EVALUATION CODE, and reports/manifests quote it from there (observed live: a
'steep region' that was x within +-0.3 over all t in code but 'near x=0, t>0.5' in every prose
description, and a persistence baseline mislabeled 'u=0').

## LITERATURE COMPARISON NEEDS A NAMED, REAL RESULT
Name at least one real, checkable published result WITH its evaluation protocol; when the task instance
is identical to a published benchmark, state that benchmark's number explicitly; and before attributing
a gap to setup differences, VERIFY the setups actually differ (observed live: a fabricated
'different domain' excuse for a gap vs the identical benchmark).

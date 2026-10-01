# ml_scientist — what changed and why

Redesign of the ml_scientist surface (prompt + skills + gate) to be **domain-GENERAL with a pluggable
domain pack**. Nothing outside `skills/ml_scientist/**`, `agents/prompts/cosolver/ml_scientist_system_prompt.j2`
and the agent's own entry in `agents/config/cosolver/default.yaml` was touched. The three synced cross-domain
skills (`hpc-run`, `hpc-site-profile`, `cfd-revise-from-feedback`) are untouched and not duplicated.

## The problem this fixes
The agent was *described* as domain-general, but its "general" skills were written in CFD vocabulary —
turbulence terms, DNS references, named benchmark cases, realizability. A materials or chemistry user reading
`ml-evaluate` or `ml-tree-search` got a CFD document. It also had only four skills, which left three of the
places where scientific ML actually fails unaddressed: **the data split**, **robustness/uncertainty**, and
**packaging with provenance**.

## Skill set: 4 → 15 (plus 3 synced common)

| Skill | State | Concern |
|---|---|---|
| `ml-domain-ingest` | rewritten | grounding → the DOMAIN CONTRACT; the three data domains; resource acquisition; **§6 template for authoring a new `ml-domain-<x>` pack** |
| `ml-problem-triage` | **new** | what KIND of problem (prediction / corrective term / structure discovery / surrogate / inverse / classification / generative) × what EFFORT (implement / adapt / discover / evaluate-only / revise); the PROBLEM CARD; honest routing to `optimizer` or "no model warranted" |
| `ml-data-discipline` | **new** | inventory, splitting on the real unit of independence, the LOCKED test partition, transforms inside the fold, the eight leakage modes, and three cheap controls (trivial baseline + shuffled-target + adversarial validation) |
| `ml-feature-representation` | **new** | dimensional analysis as a derived (not fitted) capacity reduction; invariances built into the FEATURES with the enforcement ladder and a test; derived features with formula/units/mechanism/availability-at-prediction-time; per-class input transforms so a comparison measures models not preprocessing; target transforms and the back-transform bias; selection inside the fold with stability reported; why importance rankings are a hypothesis, not evidence |
| `ml-structure-discovery` | **new** | the library as the hypothesis space (dimensional consistency, invariance by construction, column conditioning); the sparsity path as a complexity-vs-error Pareto curve rather than one CV pick; stability selection over resamples so a term counts only if it keeps being chosen; collinearity making the expression non-unique; and the standing rule that a discovered equation is validated by USING it |
| `ml-method-select` | **new** | the model-class ladder from trivial baseline to large architectures; capacity vs independent samples; imposing symmetry/admissibility **by construction > penalty > projection**; loss choice; deployment cost as a selection criterion |
| `ml-tree-search` | rewritten | the search loop only: Draft / Debug / **Analyze (ablation-guided)** / Improve, greedy policy, journal, cheap-probe ladder, progress instrumentation, scoped memory, complexity control, the selection trap, bounded retries |
| `ml-evaluate` | rewritten | the two-tier contract, generalized: tier A selects, tier B decides — either a LOCKED held-out/official score or an in-system result; evaluator verification; test-validity; self-refutation; robust top-k selection |
| `ml-robustness` | **new** | seed/split spread, learning curve (data- vs model-limited), sensitivity, error by slice, application-vs-training domain and extrapolation, coverage-checked uncertainty, stress tests, failure catalogue |
| `ml-results-package` | **new** | artifact layout, the full `ml_manifest.json`, the provenance rule, the model card, the coupling-recipe contract, running the gate, scratch-is-not-storage, the final report and state markers |
| `ml-tune-hyperparameters` | **new** | a model's own fitting knobs: the boundary against the optimizer agent, whether to tune at all, the search sized by evaluation cost (random / successive-halving / surrogate / tree-surrogate), **tuning is selection so it runs on the selection split only**, trial budgeting against the node cap, and "a gain inside the seed spread is not a gain" |
| `ml-train-loop` | **new** | making ONE fit converge: training-optimizer choice by problem shape (adaptive first-order / quasi-Newton / momentum SGD / dedicated solver), learning rate, warmup, decay, clipping, the **dual convergence gate** (loss plateau AND validation plateau — an epoch count is never convergence), the diagnostic signature table, and "a failed fit is not evidence about the model class" |
| `ml-compare-models` | **new** | the MODE C deliverable: protocol fixed before any candidate runs, **equal tuning budget per candidate**, identical folds/seeds, paired per-fold comparison, a winner only when the gap exceeds the spread (else indistinguishable, tie-broken on cost), and the nine things that void a comparison |
| `ml-spec-ledger` | **new** | binds what the task SPECIFIED: verbatim ledger, precedence (instruction > plan/method_contract > literature > agent default), specified values FROZEN out of tuning, GIVEN-vs-CHOSEN labelling, the deviation protocol, and the design-vs-integrity boundary |
| `ml-domain-cfd` | rewritten | the CFD **worked example** of the contract, re-slotted to the new contract names; worked-example numbers explicitly labelled *re-verify, not an answer key* |

**Zero domain-specific content in the general skills** — verified mechanically (no named case, Reynolds number,
reference dataset, or physical quantity outside the `-domain-` pack). A new science is added by writing an
`ml-domain-<x>` sibling; if adding one would require editing a general skill, that general skill is
under-abstracted and gets fixed instead (stated as a rule in `ml-domain-ingest` §6).

## Prompt
Rewritten in the cfd_worker house style: `<ROLE>` / `<YOUR_INPUTS>` / `<HOW_YOU_RETURN_WORK>` /
`<MANDATORY_WORKFLOW>` with **MODE I / A / D / E + overlay R** blocks, **STEP 0b decent-try vs
ask-when-serious**, **STEP 0c decision & autonomy protocol** (fork rule, announce-and-proceed, never-invent-
results, self-refute incl. the vacuous-pass question, threshold-state-not-delta, validate-the-artifact,
confidence capped until the falsification test runs, ≤3 bounded retries, scratch-is-not-storage,
`current_state` updates, role-memory only at issue close), a step-per-skill workflow, an explicit
**COMPLETION GATE**, `<REVISION_TASKS>`, `<HARD_RULES>`, and the output contract with
`model_ready | NEEDS_INFO | BLOCKED | unavailable`.

## Gate (`gate.sh mlcheck`)
Still structure + provenance only — the header now says permanently that it never checks whether a number is
*good*. Added: data-card completeness (split kind/counts, leakage verdicts, locked-test-ids path exists);
**the deliverable split must differ from the selection split and must not be a training partition**;
deliverable-metric provenance (log exists; value present in the log → WARN if not); robustness/baseline/
`current_state` warnings; a richer honest-`unavailable` path. A bare-scalar `deliverable_metric` is now
REFUSED — that shape carries no run_log and no split, and is exactly what a fabricated number looks like; the
documented object form is required. Container fields are type-checked so a malformed manifest yields a clean
FAIL instead of a traceback (the cosolver re-runs this gate, so it must never crash). New subcommand
**`gate.sh selftest`** — nine known-answer cases the gate must agree with, so the verifier's own verdicts are
verified before they count.

## What informed the design
The Draft/Debug/Improve loop and the coder/evaluator split come from AIDE (arXiv:2502.13138). The
**ablation-guided Analyze operator** is the MLE-STAR idea (arXiv:2506.15692). "Operators matter more than
search policy", scoped memory, complexity control and the **validation→test generalization gap** come from the
AIRA line (arXiv:2507.02554) — that gap is exactly what the two-tier contract and top-k selection guard
against. The leakage taxonomy and reporting discipline follow REFORMS / Kapoor & Narayanan. The
training/validation/application domain separation, sensitivity-to-seeds, UQ propagation and documentation
recommendations follow the scientific-ML verification-and-validation literature (arXiv:2502.15496).

## Follow-up: hyperparameter optimization (added after review)
The agent knew *that* tuning happens but had no guidance on *how*, and no rule for where tuning may look.
All the search-method knowledge lived in `opt-method-select`, which sits in the **optimizer's** `skills_dir`
and is therefore unreadable by ml_scientist; and sub-agents cannot spawn sub-agents, so ml_scientist can never
call the optimizer directly. `ml-tune-hyperparameters` closes that: a compact HPO ladder scoped to fitting
knobs (deliberately not a copy of `opt-method-select`), the explicit boundary — **a model's own knobs are
ml_scientist's, a scientific model's physical parameters are the optimizer agent's, handed back through the
cosolver** — and the leakage rule that tuning IS selection. Wired into `ml-tree-search` (the Improve
operator), prompt STEP 2b, the manifest's `tuning` block, and a new gate guard: **tuning on the same split the
deliverable is claimed on is a FAIL**, with a sixth known-answer selftest case proving it.

## Follow-up 2: stress-tested against five task archetypes
Walked the surface against tabular regression, image classification, solver-coefficient optimization, a
three-model comparison, and "Adam vs other optimizers". Four gaps found and closed:
- **Fair comparison did not exist** (`ml-compare-models`, MODE C in triage, prompt MODE C block, and a gate
  guard that FAILs a comparison with no declared protocol or equal-budget flag). Unequal tuning budgets are
  the single most common way a model ranking becomes an artifact of effort.
- **Training-loop craft did not exist** (`ml-train-loop`, prompt STEP 2c). The distinction the surface was
  missing: choosing the *training optimizer* is not the same decision as choosing the *HPO search*. It also
  brings the CFD side's convergence discipline to ML — the gate now FAILs `training.stopped_by` values that
  are epoch counts, mirroring the optimizer gate's refusal of iteration-count-as-convergence.
- **The split rule was wrong for i.i.d. data.** `ml-data-discipline` §2 said "never on rows"; for genuinely
  independent design points a random split IS correct. Added as a row, requiring the independence claim to be
  stated and checked against acquisition provenance rather than file layout.
- **The ladder was wrong for perceptual tasks.** Rung 7 called pretrained models "rarely justified"; for
  images/text/audio a fine-tuned backbone is the correct DEFAULT. Added the perceptual-task exception
  (including the pretraining-data overlap leak), promoted augmentation from "weakest way to impose a symmetry"
  to a first-class regularizer with the label-preserving and training-fold-only rules, added modality
  inventory and near-duplicate-across-splits leakage, and added metric-selection-by-problem-class to
  `ml-evaluate` (regression units and normalized-score caveats; classification imbalance, threshold as a
  separate choice, PR-vs-ROC, calibration).

## Follow-up 3: directability and small-N (second stress test)
- **Nothing bound an explicit specification.** The agent had strong defaults and no mechanism to yield to an
  instruction — `ml-method-select` ("climb from the lowest rung"), `ml-train-loop` ("AdamW default") and
  `ml-tune-hyperparameters` (no frozen values) would each have quietly overridden a user who said "2 hidden
  layers, tanh, Adam at 1e-3", and reported success. `ml-spec-ledger` closes it, mirroring the cfd_worker
  REQUIREMENTS LEDGER pattern and its verbatim rule, and those three skills now carry an explicit
  yields-to-spec note at the top of the section that would have fought it. Prompt STEP 0 runs the ledger
  before grounding; the gate FAILs a row marked met with no artifact, a row deviated/not_met with no entry in
  `spec.deviations` (a silent substitution), a row with no verbatim text, and any non-empty `open_rows`.
- **The design/integrity boundary is now explicit**: a spec binds architecture, optimizer, learning rate,
  metric, budget and effort tier; it can never authorize selecting on the deliverable partition, reporting an
  offline number as an in-system result, skipping provenance, or presenting a failed run as a result. Such a
  request is read as loose wording, with the compliant reading stated.
- **Small-N evaluation had no protocol.** `ml-data-discipline` had "cross validation" as a trigger keyword and
  nothing in the body. New §3b: single split / k-fold / repeated k-fold / **nested CV**, with the inner-selects
  outer-estimates rule spelled out (tuning inside the folds you report from is selection leakage with a
  respectable name), the CV-score-has-a-spread rule, the lockbox interaction, and the leave-one-out caveat
  under grouping. The data card now records `protocol`, `k` and `folds_path`, and the folds are reused by
  every candidate in a comparison.

## Follow-up 4: final integration review (three cross-round bugs)
Walking the six task archetypes end-to-end exposed three bugs that only existed *between* the layers added in
different rounds — none visible inside any single skill:
- **A three-second fit was being forced onto a scheduler.** `ml-tree-search` §5 and the prompt said every full
  fit goes to the compute site as a batch job. Much good ML trains in seconds; queueing it turns a 5-second
  experiment into a 15-minute one for identical information — the lesson the CFD side already learned as
  "probe serially, queue only what's proven". Execution is now SIZED to the fit (run small fits directly and
  detached; reserve the site for long/GPU/memory-bound work), with the rule that never bends stated
  separately: never block synchronously on a long run. Same fix applied to `opt-search-loop` for cheap
  objectives, which should never queue at all.
- **Cross-validation had no mapping onto the gate's leakage guard.** The gate checks
  `selection_split != deliverable_split`, but under k-fold or nested CV the partitions are folds, not files,
  and nothing said what to write. Added the explicit table (single split -> val/test; k-fold ->
  cv_train_folds/cv_held_fold; nested -> inner_cv/outer_cv), so the guard still binds when the protocol is CV.
- **Comparison and specification did not compose.** For the common request shape "compare a random forest, a
  GP, and a network with two hidden layers", one candidate arrives frozen and the others do not.
  `ml-compare-models` §2b now resolves it: specified settings are frozen for that candidate, equal budget means
  equal TRIALS over each candidate's own remaining free space, frozen items are declared per candidate in the
  results table, and a specified candidate losing is a finding about that CONFIGURATION, not its model class.

## Fixed on self-review
- The prompt's MODE I/A/D/E letters and the triage skill's Tier 0/1/2/E vocabulary were two names for one
  decision with no mapping written down — `ml-problem-triage` §B now states the equivalence and asks for both
  spellings in the card.
- Closed the bare-scalar `deliverable_metric` provenance hole in the gate (above) and made the split
  requirement conditional on the a-posteriori mode, so an in-system deliverable is not failed for lacking an
  offline split.
- The gate now accepts both `uncited` and `uncited_ok` as the un-cited flag (the skills used the former).
- Named the `gap` / `unblocked_by` keys the gate looks for on an honest-unavailable manifest.
- Tightened two loose cross-references (`ml-robustness` §UQ → §6; the `ml-evaluate` Tier B branch).

## Follow-up: external skills review
The same outside read applied to the ML side. Four changes, plus two gate promotions.

- **`ml-robustness` §1 now defines the spread and requires a PAIRED interval** — the same two fixes as
  `opt-robustness`, for the same reason: a gap is real only when the CI on matched-unit differences excludes
  zero, and fold-wise differences are correlated, so the CI is taken over the independence units rather than
  over folds treated as independent samples. `ml-compare-models` §1 `decision_rule` now points at it instead
  of repeating a vaguer form of the rule.
- **A strong simple baseline is now required beside the trivial one** (`ml-compare-models` §7). Beating the
  mean predictor is not a result in scientific ML: the trivial baseline says the pipeline is not broken, the
  strong simple baseline (tuned linear/regularized, default gradient-boosted trees on tabular inputs, or the
  accepted standard method for the domain) says whether the complex model earned its complexity.
- **Adversarial validation added as a third cheap control** (`ml-data-discipline` §6). Label train 0 and
  held-out 1, fit a cheap classifier on the features only, read the AUC: ~0.5 means exchangeable partitions,
  clearly above chance quantifies the extrapolation the deliverable is claimed under, and ~1.0 carried by one
  or two features is an artefact marker to remove. It needs no labels and costs minutes. Interpreted, never
  thresholded — recorded as `controls.adversarial_validation`, with a `not_applicable` route for a plain
  random split.
- **The gate's CV route had no lockbox analogue.** Under `kfold`/`repeated_kfold`/`nested_cv` there is no
  locked test file, so `test_ids_path` never binds and nothing required the realized folds to exist. The gate
  now FAILs a CV protocol with no `data.split.folds_path`, and FAILs again if the recorded path is not on
  disk — equal footing across candidates is unverifiable otherwise.
- **Three presence checks promoted WARN -> FAIL**: the data card, the two cheap controls, and the robustness
  block. Each carries an explicit `{"status":"not_applicable","reason":...}` escape, so the rule is "declare
  it or declare why not", never "produce a number the gate likes". Presence is required; whether the value is
  acceptable stays scientific judgement, per the standing rule that gates never hold thresholds.

## Follow-up 2: review part two — composite losses and the hand-off contract
- **`ml-train-loop` §3b — when the loss is a SUM of terms.** Most scientific fits minimize a data term plus
  residual, constraint, boundary, conservation or smoothness terms, and the total then stops being
  diagnostic: it can fall steadily while one term never moves. The section requires every term declared with
  its weight and its UNITS (a weight is a unit conversion and a priority, not a tuning knob), mandatory
  per-term logging of both the raw value and the weighted contribution, and the dominant-term diagnostic at
  the first epoch and at convergence — one term holding nearly all of the total means the others are
  decorative, and a term at a ~0 share from the first epoch is not in the loss at all. Weights are balanced
  at initialization and then moved for a stated reason; adaptive weighting is allowed but its trajectory is
  logged, because a moving objective means "the loss went down" no longer carries its usual meaning. Where a
  term is evaluated on sampled points, the validation signal is the residual on a FRESH independent set —
  for an unlabelled term that held-out residual is the only generalization evidence there is. And the
  composite loss is never the deliverable metric. §4's plateau test now applies per term, and the diagnostic
  table gained the total-falls-one-term-flat signature. Nothing here is PINN-specific; that stays in the
  prompt or a domain pack.
- **`ml-results-package` §5b — the TUNING HAND-OFF.** Chaining to the optimizer was prose in both prompts,
  and prose gets re-derived. The block carries `decision_variables` in the optimizer's own machine-checkable
  shape (`{name, type, bounds, transform, unit, source}` verbatim from `opt-domain-ingest` §1, plus
  `status`), the initial point and its provenance, the objective in its own units with the training loss
  explicitly excluded, the MEASURED evaluation cost, constraints, identifiability notes, what is frozen, and
  the split. The split is the point: an optimizer starting fresh will tune on whatever partition it is
  given, and a chained result that selected on the deliverable partition is selection on the test set with
  two agents' names on it.
- **Gate**: the hand-off block is checked structurally when present, and only then. A prose hand-off
  (`decision_variables` not a list) FAILs, a bound with no `source` FAILs so an assumption cannot be
  laundered across the boundary, a missing `measured_cost_s` FAILs, and naming the same partition for
  selection and deliverable FAILs. Three new known-answer cases plus a missing `num()` helper restored;
  12/12 pass.

## Follow-up 3: ml-feature-representation (new skill)
`ml-method-select` rung 1 said "feature engineering is where the science actually lives" and then nothing
covered it. The content that should have was homeless — an inspection step in `ml-domain-ingest` §1b and a
fairness rule in `ml-compare-models` §3b, neither of which owned the craft. Those two keep the part that is
genuinely their job and now point here for the rest.

What the skill carries:
- **Dimensional analysis first.** `n` variables over `k` dimensions give `n − k` dimensionless groups: a
  reduction that is derived rather than fitted, so it costs no data and cannot overfit. Dimensionless inputs
  generalize across scale; dimensional ones memorize the scale of the training set, which is the usual reason
  a well-validated model fails at a new operating point. The reference scales ship WITH the model.
- **Invariances belong in the features.** A feature that is already invariant cannot break the invariance.
  The ladder — invariant features > equivariant architecture > augmentation > penalty — is the input-side
  half of `ml-method-select` §3, and usually the cheaper half. Component-wise inputs of a vector or tensor
  quantity teach the model the coordinate system; a fixed ordering over an interchangeable set breaks
  permutation invariance silently. Apply the transformation to held-out inputs and check.
- **The back-transform bias.** `E[exp(y)] ≠ exp(E[y])`: exponentiating a mean prediction from log space
  returns roughly the median, systematically low in the original units, on every prediction, while the
  log-space metric looks excellent. Correct it or model the original scale, and report the metric in the
  units the deliverable is claimed in — the two spaces can disagree about which model is better.
- **Selection inside the fold, with stability reported.** A feature chosen in three folds of ten is not a
  finding, whatever its score in the fold that chose it.
- **Importance under collinearity.** Shared attribution splits arbitrarily and moves with the seed; impurity
  importances are additionally biased toward high-cardinality features; permutation under-states correlated
  ones because the partner still carries the information. An importance ranking is a hypothesis about
  mechanism — if the claim matters, ablate and refit rather than quoting the bar chart.

**No gate rule was added.** Representation is judgement, and its checkable consequences are already gated
elsewhere — transforms inside the fold and selection-on-test live in the data card and the leakage checks.
A presence check here would be ceremony.

## Follow-up 4: structure discovery and surrogates
- **`ml-structure-discovery` (new skill).** Triage named structure discovery as a problem class the agent is
  expected to handle, and `ml-method-select` gave it two table rows — so the agent would have improvised the
  whole workflow. The skill's spine: the **library IS the hypothesis space**, so a mechanism absent from it
  cannot be discovered and its absence never shows up as an error — you get the best available wrong answer
  with a clean sparsity path. Dimensional consistency and invariance are built into the terms, not filtered
  afterwards. The **sparsity path is a Pareto curve**: the single CV-optimal setting returns a dense model
  that predicts well and explains nothing, because CV optimizes prediction and prediction is not the
  deliverable here. **Stability selection** over resamples drawn on the independence unit is the guard
  against a beautiful spurious law — a term chosen in a minority of resamples is noise however good its one
  fit looked, and the terms of a single fit are never "the discovered equation". Near-collinear library terms
  make several expressions fit equally well, so the honest output is the set plus what would separate them.
  And the headline rule: **a discovered equation is validated by USING it** — substituted into the system and
  run. R², sparsity and a physics-shaped expression are fit statistics about the selection data, and the
  discovered form is unconstrained in exactly the regions that data never covered.
- **Surrogates: two sections, not a skill.** Most of a surrogate workflow already exists (fitting, evaluation,
  hand-off); what was missing was the training-set DESIGN and honest cost reporting, so those went where they
  belong rather than into a fifteenth-and-sixteenth skill.
  - `ml-data-discipline` **§1b — when you GENERATE the data.** The leakage machinery mostly does not apply and
    **coverage** takes its place: nothing warns you about a region you never sampled, and a surrogate
    interpolates through it confidently and smoothly. Space-filling design over the *application* domain (not
    the convenient one), adaptive refinement recorded as a sequence of batches, and — the subtle one — the
    **held-out set is DRAWN, not split off**: a held-out subset of a space-filling design sits in the gaps of
    its own training set and flatters the model. The generator's code version, settings and tolerances are
    provenance, and its discretization error is a floor on what the surrogate can mean.
  - `ml-results-package` **§4b — the speedup is a number you must earn.** Reported with the build cost
    amortized and a **break-even call count**: a 1000x speedup that needed 50,000 runs to build has saved
    nothing until the outer loop asks for the 50,001st. Accuracy per application region rather than a mean
    over the design, which is dominated by the easy interior. Error propagated into the outer loop or an
    explicit statement that it was not — silently omitting it reads as a claim that the error does not
    matter. And confirm the finalists with the real computation: a surrogate-optimal point never checked at
    full cost is a hypothesis about the surrogate.

No gate rules added for either. Both are judgement, and the gateable parts (provenance, split structure)
already bind through the existing checks.

## Not done (deliberate)
No core files, no other agent's skills or prompts, no shared catalog domains, no `sync_skills.sh`, no rebuild, no commit.
Sub-agent skills are baked into the image, so none of this takes effect until a later rebuild.

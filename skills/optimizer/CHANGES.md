# optimizer — what changed and why

Redesign of the optimizer surface (prompt + skills + gate) to be **domain-GENERAL with a pluggable domain
pack**. Nothing outside `skills/optimizer/**`, `agents/prompts/cosolver/optimizer_system_prompt.j2` and the
agent's own entry in `agents/config/cosolver/default.yaml` was touched. The three synced `_common` skills
(`hpc-run`, `hpc-site-profile`, `cfd-revise-from-feedback`) are untouched and not duplicated.

## The problem this fixes
The agent was *described* as domain-general, but its "general" skills were written around one CFD case — the
tensor-basis closure with "~40 coefficients" was baked into the method table, the objective description and
the prompt itself. That is precisely the failure mode the house rule warns against: **the test-case
methodology belongs in the prompt, not in the system.** It also had only four skills, leaving the parts of an
optimization that actually decide whether the answer means anything — problem characterization, running with
instrumentation, constraint handling, and robustness — thin or absent.

## Skill set: 4 → 12 (plus 3 synced common)

| Skill | State | Concern |
|---|---|---|
| `opt-domain-ingest` | rewritten | grounding → the DOMAIN CONTRACT (variables with types/transforms, bounds, hidden constraints, fidelities, tuning vs held-out conditions); **§3 MEASURE cost, noise and feasibility rate**; **§6 template for authoring a new `opt-domain-<x>` pack** |
| `opt-problem-triage` | **new** | mode (TUNE / CALIBRATE / DESIGN / RESUME / REVISE) and the characterization axes; **identifiability screening** before optimizing anything the data cannot constrain; the PROBLEM CARD |
| `opt-method-select` | rewritten | the selection table keyed on the measured card, not on one case; space-filling initial design; transform-first; starting settings and restart policy; multi-fidelity and multi-objective; tested-libraries rule; budget arithmetic; anti-patterns |
| `opt-search-loop` | **new** | the append-only trace, the cheap-probe ladder (including "does the objective move the direction the science says?"), the mandatory progress line, batching, failed/timed-out evaluations, checkpoint + warm-start, restarts, honest stopping |
| `opt-constraints` | **new** | the four constraint kinds and the handling ladder (reparametrize > repair > constrained method > penalty, reported separately); feasibility-rate tracking; **an optimum on an assumed bound is a finding, not a result**; final-value re-check |
| `opt-evaluate` | rewritten | the two-tier contract generalized; the **proxy-agreement check** (does the cheap objective RANK like the true one?); convergence as a criterion MET; objective known-answer test; test-validity; self-refutation; tie-breaking within the noise |
| `opt-robustness` | **new** | repeat spread, restart/seed variance of the search, the neighbourhood (sharp vs flat = determined vs not), leave-one-condition-out, tuning→held-out generalization, parameter uncertainty and correlated directions, failure catalogue |
| `opt-results-package` | **new** | artifact layout, the full `opt_manifest.json`, the provenance rule, the parameter card **reported in the space the values will be used in**, the coupling-recipe contract (including parameters left at defaults), running the gate, scratch-is-not-storage, report + state markers |
| `opt-multi-objective` | **new** | test whether it is really one objective plus a constraint first; if scalarizing, normalize and declare the weights and their sensitivity; else report the Pareto front, the knee, the chosen point and what it gives up; **several operating conditions ARE several objectives** — a mean hides a catastrophic failure at one, so per-condition and worst-condition reporting are required |
| `opt-objective-design` | **new** | the six decisions that turn reference data into a scalar: residuals against an instrument with its own uncertainty, per-quantity normalization, uncertainty weighting that makes the objective a likelihood with an interpretable value, robust residuals and the honesty rule, condition weighting and the aggregation that hides failures, what a failed evaluation contributes, and the ranking/invariance checks |
| `opt-spec-ledger` | **new** | binds what the task SPECIFIED: verbatim ledger (free vs FIXED variables, bounds, initial point, method and settings, budget, tolerance, objective and weights), precedence, GIVEN-vs-CHOSEN labelling, the deviation protocol, and the method-vs-integrity boundary |
| `opt-domain-cfd` | rewritten | the CFD **worked example**, re-slotted to the new contract names; the coefficient count is described as "tens — count the free ones from the actual parametrization", not baked in; worked-example numbers labelled *re-verify, not an answer key*, including the note that published values legitimately disagree |

**Zero domain-specific content in the general skills** — verified mechanically (no named case, reference
dataset, or physical quantity outside the `-domain-` pack; labelled `observed live:` failure anecdotes are
deliberate — a concrete past error anchors a rule better than an abstraction, and no reader can mistake one
for a parameter). A new science is added by
writing an `opt-domain-<x>` sibling; if adding one would require editing a general skill, that general skill
is under-abstracted and gets fixed instead (`opt-domain-ingest` §6).

## Prompt
Rewritten in the cfd_worker house style: `<ROLE>` / `<YOUR_INPUTS>` / `<HOW_YOU_RETURN_WORK>` /
`<MANDATORY_WORKFLOW>` with **MODE T / C / D / S + overlay R** blocks, **STEP 0b decent-try vs
ask-when-serious**, **STEP 0c decision & autonomy protocol** (fork rule, announce-and-proceed,
never-invent-results, self-refute incl. the vacuous-pass question, threshold-state-not-delta and
"ran N iterations is not convergence", validate-the-artifact + objective known-answer test, confidence capped
until the falsification test runs, ≤3 bounded retries and *diagnose a stall rather than flee it*,
scratch-is-not-storage, `current_state` updates, role-memory only at issue close), a step-per-skill workflow,
an explicit **COMPLETION GATE**, `<REVISION_TASKS>`, `<HARD_RULES>`, and the output contract with
`optimum_ready | NEEDS_INFO | BLOCKED | unavailable`. The MIT-closure-challenge framing was removed from the
system — it belongs in an issue prompt.

## Gate (`gate.sh optcheck`)
Still structure + provenance only — the header now says permanently that it never checks whether a value is
*good*, and that bounds are read FROM the manifest, never hardcoded. Added: the reported best must be an
**actual row in the trace carrying that value** (and inside the range of feasible evaluated values);
`best.eval_id` required; convergence claimed MET must carry its measured value; more iteration/budget aliases
rejected as fake convergence; **chosen parameters must lie inside the manifest's own declared bounds** (catches
an un-inverted transform); warnings for a missing `initial` baseline, missing robustness, missing held-out
result, missing `current_state`/`stop_reason`. Container fields are type-checked so a malformed manifest
yields a clean FAIL instead of a traceback (the cosolver re-runs this gate, so it must never crash). New
subcommand **`gate.sh selftest`** — six known-answer cases the gate must agree with, so the verifier's own
verdicts are verified before they count.

## What informed the design
Method selection by measured problem characteristics (dimensionality, budget, noise) follows the black-box
algorithm-selection literature (Nevergrad/NGOpt and its benchmarking); restart policies and step-size defaults
follow standard CMA-ES practice (IPOP/BIPOP); trust-region surrogate behaviour follows the TuRBO line;
multi-fidelity promotion follows successive-halving / Hyperband practice; noisy-objective handling (repeat the
incumbent, noise-aware surrogates) follows the practical BO literature. The tuning→held-out condition split
and parameter-uncertainty reporting follow the same scientific-ML V&V recommendations used on the ml side
(arXiv:2502.15496).

## Follow-up: multi-objective (added after the five-archetype stress test)
Tuning coefficients across several operating conditions is inherently multi-objective, and the surface had it
only as one axis in the problem card plus a table row warning against a silent weighted sum — nothing
operational. `opt-multi-objective` closes that, wired into prompt STEP 3b and enforced structurally: the gate
FAILs a manifest whose problem card declares more than one objective with no `multi_objective` block, FAILs a
scalarized reading with no declared weights, and warns when no per-condition or worst-condition values are
recorded. It never judges the trade-off — only that the trade-off was declared.

## Follow-up 2: directability (second stress test)
The method table would silently override a task that said "use CMA-ES with population 20", and declared-FIXED
variables could be freed by a sensitivity screen. `opt-spec-ledger` binds the specification verbatim with the
same precedence order and deviation protocol as the ML side; `opt-method-select` now carries a yields-to-spec
note; prompt STEP 0 runs the ledger before grounding. The gate enforces it structurally — a row marked met
needs an artifact, a deviated/not_met row needs a declared deviation, and `open_rows` must be empty. Specified
bounds are used exactly (an optimum on one is reported, not widened away), and a specified budget or tolerance
is a contract rather than a suggestion.

## Follow-up 3: final integration review
`opt-search-loop` §3b and the prompt now SIZE the execution to the evaluation: a cheap objective runs directly
and in-process thousands of times, and many optimizations never queue anything at all; the compute site is for
evaluations that genuinely need it. Previously the prompt implied every evaluation path went through the
scheduler, which would have made a millisecond objective cost orders of magnitude more in queueing than in
science. The decision is driven by the cost MEASURED in `opt-domain-ingest` §3, and the path taken per fidelity
is recorded.

## Fixed on self-review
- **Step ordering was wrong**: the prompt had constraint handling as STEP 4, *after* "run it". Reparametrizing
  a variable so a constraint cannot be violated is a decision that must precede the search — doing it later
  means restarting, and it is also the change that most often unsticks a stalled search. Constraints are now
  STEP 3, with feasibility tracked during the run and re-checked at the final values.
- `opt-domain-ingest` §1 now states the machine-checkable shape of `decision_variables`
  (`[{name, type, bounds, transform, unit, source}]`), which is what the gate reads for the bounds check.
- Named the `gap` / `unblocked_by` keys the gate looks for on an honest-unavailable manifest.
- Removed two duplicate trigger keywords that had the same phrase surfacing two skills.

## Follow-up 4: external skills review
An outside technical read of the skill set raised eight claims. Five were real and are fixed here; the rest
were already covered and are recorded so they are not re-raised.

- **"Spread" was used as a decision rule without ever being defined.** `opt-robustness` §1 leaned on "a
  difference smaller than the spread is not a difference" while leaving the reader to guess the statistic.
  It now says it: the sample standard deviation across the repeats, reported as `mean ± sd [min, max]` with n
  stated, because an sd over 3-5 runs is itself noisy and the range is what stops one outlier hiding in it.
- **Unpaired comparison was the default reading.** Repeats, folds and conditions are *paired* — both
  candidates see the same ones — but the skill invited a comparison of two independent-looking summaries,
  which discards the pairing that makes the test sensitive. §1 now requires the per-pair differences and a
  CI over the units of independence, and states the verdict plainly when that interval contains zero.
- **The trace did not say which coordinate system it was in.** `opt-search-loop` §1 adds
  `space: "physical|transformed"` and requires PHYSICAL values in the row. A trace of transformed values is
  unreadable downstream and silently invalidates the bounds check, which is declared in physical units. The
  gate already catches the consequence (`... is OUTSIDE its own declared bounds — was a transform left
  un-inverted?`), so no new gate rule was added: the field makes the cause explicit rather than adding
  ceremony.
- **Local optima were being reported as "the optimum".** `opt-results-package` report item 9 now requires the
  claim to be stated: local or global, with the restart count, how many converged to the same basin, and the
  spread of their final objectives. Derivative-free and gradient methods return local optima; an unqualified
  "the optimum" reads as a global claim nobody tested.

Already covered, no change: the step-ordering claim (constraint handling already precedes the run — see
Follow-up 3 and the prompt's STEP 3), and the suggestion to add a convergence threshold to the gate (rejected
on the standing rule that gates check structure and provenance, never scientific thresholds).

## Follow-up 5: review part two — gradient verification and the hand-off contract
The second half of the same outside read. Three items on the optimizer side.

- **The objective had a known-answer test; the gradient had none.** `opt-method-select` §3b adds it: a
  directional finite-difference sweep whose relative error must trace a V (falling, a minimum, then rising
  into round-off), and the stronger Taylor-remainder form where the O(h^2) *rate* is the recorded evidence.
  At two or three points including an off-centre one, in more than one direction, and in the space the
  optimizer actually steps in — an un-chained transform derivative is the commonest adjoint error, and a
  sign error can vanish at a symmetric point. The section also states the gradient's **noise floor**: a
  gradient from an iterative solve is only as accurate as that solve's tolerance, so tighten the primal
  before calling a gradient wrong, and when the floor is real, report it and pick a noise-aware method
  rather than pushing a quasi-Newton line search through it. A wrong adjoint does not crash; it converges
  cleanly to the wrong place, which is the whole reason this is now presence-required rather than advice.
- **`opt-domain-ingest` §1b reads the ml_scientist hand-off block** as the starting contract when one
  exists, and verifies rather than trusts it: the split it names is binding, the initial point is a claim
  until evaluated (it is the first smoke test), an `assumed` bound stays assumed, `frozen` bounds the scope,
  and any disagreement with the measured cost or bounds is recorded rather than silently overridden.
- **Gate**: a declared gradient must have been verified. Keyed on `problem_card.gradients`, which the card
  already carried, so a derivative-free run is asked for nothing at all. Also promoted the chosen set's
  robustness block from WARN to FAIL with the same `not_applicable` escape used on the ML side — that
  asymmetry was left behind by Follow-up 4 and is now closed. Two new known-answer cases; 8/8 pass.

## Follow-up 6: opt-objective-design (new skill)
The ML side had "choose the loss deliberately"; the optimizer had no mirror, and nearly every CALIBRATE task
builds its objective out of several residual fields. The content that should have covered it was scattered
across ingest, evaluate and multi-objective, and none of those owned it.

The skill states the six decisions that turn reference data into a scalar — which quantities, compared where,
normalized how, weighted by what, aggregated how, and what a failed evaluation contributes — and the failure
each one produces when it is left implicit. The parts worth naming:
- **Per-quantity normalization.** Residual fields in different units summed raw optimize whichever has the
  biggest numbers, and the search converges cleanly while doing it. The normalizing scale must be fixed and
  sourced; a model-dependent scale makes the objective a different function at every evaluation.
- **Uncertainty weighting as a likelihood.** Dividing by the reference's own sigma turns the sum of squares
  into a chi-squared whose *value* is interpretable — ~1 per dof means fitting to within measurement error,
  and the residual pattern distinguishes model error from under-stated uncertainty. It also does the
  normalization defensibly. Where sigma is unknown, say so; never silently use 1.
- **Correlated errors.** Neighbouring points of a profile are not independent; treating N of them as N
  observations makes every downstream uncertainty over-confident.
- **Robust residuals with the honesty rule.** A robust loss down-weights the points that disagree most, which
  is right when they are bad data and wrong when they are the physics. Fit both; if the parameters move, the
  outliers ARE the result.
- **The sentinel's value is a design decision.** A 1e12 penalty makes every failed region equally bad and
  destroys the ranking information that would have led the search out of it.

Cross-referenced from `opt-domain-ingest` (the objective slot), `opt-problem-triage` (CALIBRATE),
`opt-search-loop` (the sentinel value) and `opt-multi-objective`, which now states that it sits on top of
this skill rather than beside it.

**Gate**: for an objective built from MORE THAN ONE quantity, each quantity needs a declared, sourced
normalization and the objective needs a failure_policy. Single-quantity objectives are asked nothing.
Structure only — the gate never judges which normalization is right. 10/10 known-answer cases.

## Follow-up 7: the identifiability ladder
§C screened identifiability one-variable-at-a-time from the initial point, which is **local and blind to
interactions** — a variable inert at that point can dominate elsewhere, and two variables inert alone can be
jointly identifiable. It is now a budget-tiered ladder, and the card records **which rung was reached**, so
"identifiability was checked" stops being a claim that hides its own depth:

1. **one-at-a-time** (~2n evaluations) — the existing screen, with its blindness stated rather than implied.
2. **global screening** (tens to hundreds) — Morris elementary effects to rank variables and flag
   nonlinearity and interaction cheaply; Sobol indices to apportion variance, where the **total-order minus
   first-order gap** measures how much of a variable's influence acts only through interactions.
3. **structural** — the residual Jacobian's rank and condition number say how many *combinations* the data
   actually determines and name the near-null directions; profile likelihood gives the honest interval for
   one variable with all others re-optimized, including the open-ended ones.

Two rules carried with it: the deliverable of a calibration is a **confidence region, not a point**; and a
profile that never rises on one side is **structurally non-identifiable** — reported as such rather than as
the bound the optimizer happened to stop at. Correlated observations do not each count toward the
data-versus-variables count (`opt-objective-design` §4). `opt-robustness` §6 now closes the loop: a variable
the screen could not determine does not acquire an interval because the search returned a value for it, and
where only rung 1 ran, the reported uncertainty is bounded below by what a local screen can see.

## Not done (deliberate)
No core files, no other agent's skills or prompts, no shared catalog domains, no `sync_skills.sh`, no rebuild, no commit.
Sub-agent skills are baked into the image, so none of this takes effect until a later rebuild.

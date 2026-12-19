---
name: opt-robustness
description: >
  Uncertainty and robustness evidence for the Optimizer agent, run on the shortlisted parameter sets before
  one is nominated. Establishes the objective noise and the repeated-run spread that decide whether a
  difference is a difference, the local landscape around the optimum (flat versus sharp basin, and which
  variables actually matter there), sensitivity of the optimum to the tuning-set composition and to the
  starting point, generalization from tuning conditions to held-out ones, parameter uncertainty for a
  calibration where the answer may be a set rather than a point, correlated or non-identifiable directions,
  and a failure catalogue for the deployed parameters. Cheap relative to the search that produced them, and
  the difference between a number and a defensible recommendation. Domain-agnostic.
triggers: ["/opt-robustness", "how sensitive", "is the optimum robust", "parameter uncertainty", "flat optimum", "restart variance", "does it generalize", "error bars on parameters", "flat direction"]
version: 1.2.0
---
# opt-robustness — an optimum without a neighbourhood is a coordinate, not a recommendation

Run on the top candidates from `opt-search-loop`, before `opt-evaluate` nominates a deliverable. All of it is
cheap compared with the search, and each item answers a question a reviewer will ask.

## 1 — Noise and repeat spread come FIRST
Re-evaluate the incumbent **3–5 times** (and the runner-up too). Report `objective ± spread`. Then apply the
rule that follows: **a difference smaller than the spread is not a difference.** This single number decides
whether the ranking you are about to report exists at all. If the objective is deterministic, say so and show
the identical repeats — that is also evidence.

**DEFINE THE SPREAD, do not leave it to the reader.** "Spread" here means the **sample standard deviation
across the repeats**, and you report it **with the min and max beside it** — `mean ± sd [min, max]` — because
an sd over 3–5 runs is itself a noisy estimate and the range is what stops a single outlier hiding inside it.
State n every time, and what the repeats vary (`repeats.spread_sources`, §8): `noise` when the same point is run
again on the same conditions, `condition_split` when the repeats are scored on different conditions or splits,
`both` when they vary both.

**A difference is real only when a PAIRED interval excludes zero.** Repeats and folds are *paired*: the same
seeds, the same folds, the same conditions, evaluated by both candidates. Compare the per-pair differences,
not the two summaries — take the differences d_i = A_i − B_i on matched units, and report their mean with a
confidence interval (a paired t or bootstrap CI over the units of independence). **If that interval contains
zero, the candidates are indistinguishable on this evidence — say so and name neither a winner.** Comparing
two independent-looking `mean ± sd` values instead is optimistic, because it throws away the pairing that
makes the comparison sensitive, and it is the most common way a difference inside the noise gets reported as
a result.

## 2 — Restart / seed variance of the SEARCH
Stochastic methods give a distribution of outcomes, not an outcome. Re-run the search from ≥3 different seeds
or starting points within the budget you can afford, and report the spread of the final objective AND of the
final parameters. Two patterns, both informative:
- objectives agree, parameters differ → the landscape has a **flat or degenerate direction**; the individual
  parameter values are not determined, and reporting them as "the calibrated values" would over-claim;
- objectives differ → the landscape is **multi-modal** and one run is not an answer. Report the best with its
  spread and say how many restarts found it.

## 3 — The neighbourhood of the optimum
Perturb each variable one at a time by a stated fraction of its range and record the objective change.
- **Sharp** in a variable → that variable is determined and the result is sensitive to it; anything that
  perturbs it in deployment matters.
- **Flat** in a variable → it is not determined by this objective. Say so explicitly rather than reporting a
  precise value with no information behind it; where possible fix it at its cited value and report the
  reduced set.
This also produces the local sensitivity ranking, which is what a downstream user most often actually needs.
Prefer a broad basin to a sharp one at equal objective: the real system will apply exactly these perturbations.

## 4 — Sensitivity to the tuning set and the starting point
- **Leave-one-condition-out:** re-tune with each tuning condition removed in turn (cheaply, warm-started).
  If the optimum swings, one condition is driving the whole result — name it. That is a finding, not a flaw
  to hide, and it usually changes what the result can claim.
- **Different start:** re-run from a different starting point in the feasible region. Landing elsewhere with
  a comparable objective is the multi-modality signal from §2.

## 5 — Generalization: tuning conditions → held-out conditions
Report the objective on the **held-out** conditions at the frozen parameters, beside the tuning value, beside
the initial-point value on the same held-out conditions. Three numbers, one table. A large gap between tuning
and held-out means the parameters absorbed the tuning conditions' idiosyncrasies — the optimization analogue
of overfitting, and the most common way a calibration fails in use. Report the gap, do not tune it away.

## 6 — Parameter uncertainty (essential for a CALIBRATE task)
The deliverable of a calibration is a parameter *and its uncertainty*. Options in ascending cost: the spread
across restarts and leave-one-out re-tunes (§2, §4); an objective-threshold region (the set of parameters
whose objective lies within the noise of the best); a local curvature estimate around the optimum; or a
posterior if the budget allows. Also report **correlated directions** — pairs or combinations that trade off
against each other, so only their combination is determined. A single point estimate with no uncertainty
misrepresents what was learned. Check again NEAR THE OPTIMUM (step 3 of the identifiability ladder):
parameters the screen kept can turn flat there. In a campaign, `tuning_lib.py identify-local` fits the
curvature on the points around the optimum and gives each parameter's range, which `campaign-result` states; a fit
that is flat there, or misses its own points by more than its tolerance, gives `not_determined` with the reason,
and no ranges. A reported optimum always carries its uncertainty: the ranges, or `{"status": "not_quantified" |
"not_determined", "reason": ...}`
(`not_applicable` with its reason when nothing was calibrated); the gates (UNCERTAINTY, CAMPUNC) fail one that
states neither, and the optimizer gate warns when the field is missing.

Close the loop with the pre-search screen: `opt-problem-triage` §C ran an identifiability ladder and recorded
which rung it reached. **The variables it flagged as non-identifiable or redundant must appear here as such**
— a variable the screen could not determine does not acquire an interval because the search returned a value
for it. Where §C reached rung 3, its profile-likelihood intervals ARE this section's answer for those
variables; where it only reached rung 1, say that the uncertainty is bounded below by what a local screen can
see.

## 7 — Failure catalogue for the deployed parameters
Where do these parameters stop working — which conditions, which ranges — and does the failure announce
itself or pass silently? If the failure is silent, supply a runtime guard the downstream system can check,
and put it in the coupling recipe. Include the behaviour at the boundary of the feasible region if the
optimum sits near it.

## 8 — Emit (into `opt_manifest.json.chosen.robustness`)
```
robustness: { repeats: {n, objective_mean, objective_spread, spread_sources: "noise | condition_split | both"},
              restarts: {n, objective_spread, parameter_spread, multimodal: bool},
              local_sensitivity: [{var, perturbation, objective_delta, verdict: "sharp|flat"}],
              leave_one_condition_out: [{condition, optimum_shift, objective_delta}],
              generalization: {tuning_objective, held_out_objective, initial_point_held_out, gap},
              parameter_uncertainty: {method, intervals: {...}, correlated_directions: [...]}
                                     | {status: "not_quantified" | "not_applicable", reason},
              failure_modes: [{condition, symptom, loud_or_silent, guard}] }
```
Every entry carries its `eval_log` or trace ids. An item deliberately skipped is recorded as skipped with the
reason — a stated scientific choice; a silently missing item is not.

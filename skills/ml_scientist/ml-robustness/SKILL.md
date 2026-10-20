---
name: ml-robustness
description: >
  Uncertainty and robustness evidence for the ML Scientist agent, run on the shortlisted candidates before
  anything is nominated as a deliverable. Establishes the run-to-run spread that makes a difference a
  difference (repeat seeds, repeat splits), the learning curve that says whether the problem is data-limited
  or model-limited, sensitivity to the choices that were made silently, error structure by slice rather than
  in aggregate, behaviour on the application domain versus the training domain with a distance-to-training
  measure, calibrated predictive uncertainty and its empirical coverage, input perturbation stress tests,
  and a failure catalogue that says whether the model fails loudly or quietly. Cheap relative to the search
  that produced the model, and the difference between a number and a result. Domain-agnostic.
triggers: ["/ml-robustness", "how confident", "error bars", "seed variance", "sensitivity", "extrapolation", "out of distribution", "uncertainty", "calibration", "conformal", "learning curve", "where does it fail"]
version: 1.2.0
---
# ml-robustness — a single number is an anecdote; this is what turns it into a result

Run on the top-k candidates from `ml-tree-search`, before `ml-evaluate` nominates a deliverable. Everything
here is cheap compared with the search that produced the model, and each item answers a question a reviewer
will ask.

## 1 — The spread comes FIRST (nothing else is interpretable without it)
Refit the candidate with **≥3 seeds** (initialisation, data-order, and any stochastic component) and report
`mean ± spread` on the selection metric. Then apply the rule that follows from it: **a gap smaller than the
spread is not a gap.** Rankings inside the spread are noise, and choosing the "best" of them is choosing
noise. If seeds are expensive, use fewer and say so — but never report a single-seed number as if it had no
variance.
Where the split itself is a choice (which groups fell in validation), repeat the split too: spread across splits is
usually larger than spread across seeds, and it is the one that matters for generalisation claims. Resample the
unit the split uses: whole cases or trajectories when there are many. When the data is one or a few long series, or
one large field, the unit is a contiguous block inside them: resample whole blocks (a moving- or stationary-block
bootstrap) at least as long as the correlation length (estimate it from the autocorrelation and state it), never
single time steps or grid points, whose near-copies shrink the interval.

**DEFINE THE SPREAD, do not leave it to the reader.** "Spread" means the **sample standard deviation across
the repeats**, reported **with min and max beside it** — `mean ± sd [min, max]`, with n stated. An sd over
three seeds is itself a noisy estimate; the range is what stops one outlier hiding inside it.

**A gap is real only when a PAIRED interval excludes zero.** Seeds, folds and splits are *paired*: both
candidates see the same ones. Compare the per-pair differences d_i = A_i − B_i on matched units and report
their mean with a confidence interval (paired t or bootstrap over the units of independence). **If that
interval contains zero the candidates are indistinguishable on this evidence — say so, and name neither a
winner.** Comparing two independent-looking `mean ± sd` summaries instead is optimistic: it discards the
pairing that makes the comparison sensitive, and it is the most common way a difference inside the noise is
reported as a result. Fold-wise differences are correlated because the folds share data — the CI must be
taken over the independence units, not over the folds as if they were independent samples.

## 2 — Learning curve: is this data-limited or model-limited?
Fit on 25 / 50 / 100 % of the training groups and plot the validation metric.
- Still improving at 100 % → **data-limited**: more data is the highest-value next step, and more capacity is
  not. Say so; it is often the most useful finding of the whole task.
- Flat well before 100 % → **model-limited**: more data will not help; the form, features, or constraints are
  the binding limitation.
This one curve regularly redirects a project more than any amount of tuning.

## 3 — Sensitivity to the choices you made quietly
Vary one at a time and record the metric change: a key hyperparameter (±factor), the preprocessing/scaling
choice, the loss weighting, the constraint mechanism, and where applicable the stopping point. A result that
swings widely under a defensible alternative choice is fragile — report the swing, do not tune it away. This
is also the honest way to report tuning: what was tuned, over what range, selected by which criterion.

## 4 — Error structure, not aggregate error
Break the error down by the slices the science cares about: by group/entity, by condition or regime, by
target magnitude, by input region. Report the **worst slice** alongside the mean. An aggregate score can be
excellent while the model is useless exactly where the task needs it, and that is a very common shape of
scientific-ML failure. Include residual behaviour: bias by slice, heteroscedasticity, and any structure left
in the residuals (structure means a missing term, not bad luck).

## 5 — Application domain vs training domain (the extrapolation question)
From the contract's `data_domains`:
- Define a **distance-to-training** measure for an input (nearest-neighbour distance in a scaled feature
  space, feature-density, or leverage) and report the metric as a function of that distance.
- Report the fraction of application-domain inputs that lie outside the training range per feature, and the
  metric on those inputs specifically.
- If the application domain is genuinely outside the training domain, say **EXTRAPOLATION** in plain words in
  the report. Some model classes cannot extrapolate at all by construction; if that class was chosen, that is
  a hard limitation to state, not a caveat to bury.

## 6 — Predictive uncertainty and whether it means anything
If the deliverable is used to make a decision, or feeds another computation, it needs an uncertainty that is
checked, not merely produced:
- **Produce it** — an ensemble spread, a GP posterior, quantile outputs, or a conformal wrapper over any
  point predictor (distribution-free, finite-sample coverage under exchangeability).
- **Check it** — empirical coverage against nominal on held-out data (does the 90 % interval contain the truth
  ~90 % of the time?), and coverage per slice, not only overall.
- **State its limits** — coverage guarantees rest on the calibration data resembling the deployment data;
  under domain shift they degrade, and the honest report says by how much where you could measure it.
An uncertainty that was never coverage-checked is decoration; label it as such or drop it.

## 7 — Stress tests (cheap, and they find real bugs)
Perturb inputs with plausible noise; feed boundary and degenerate values (zeros, constants, extremes, missing
fields); permute a feature that should not matter and confirm the prediction moves accordingly (or not);
change units on an input to confirm the pipeline rejects or handles it. Confirm any symmetry the contract
declared holds numerically on the actual artifact — a symmetry believed by construction but never measured
has been wrong before.

## 8 — Failure catalogue (what it does when it is wrong)
For the deliverable, record: where it fails, how badly, and — most importantly — **whether the failure is
loud or silent**. A model that returns an obviously wrong value on inputs outside its domain is far safer
than one that returns a plausible wrong value. If failures are silent, supply a runtime guard the downstream
system can use (an admissibility test, a distance-to-training threshold, an uncertainty cut-off) and put it
in the coupling recipe.

## 9 — Emit (into `ml_manifest.json.chosen_model.robustness`)
```
robustness: { seeds: {n, metric_mean, metric_spread}, splits: {n, metric_spread},
              learning_curve: [{frac, metric}], verdict: "data-limited | model-limited",
              sensitivity: [{knob, range, metric_delta}],
              slices: [{slice, n, metric}], worst_slice: {...},
              domain: {frac_outside_training, metric_inside, metric_outside, extrapolation: bool},
              uncertainty: {method, nominal, empirical_coverage, per_slice_coverage} | null,
              stress: [{test, result}], failure_modes: [{condition, symptom, loud_or_silent, guard}] }
```
Every entry carries its `run_log`. An item you deliberately skipped is recorded as skipped with the reason —
that is a legitimate scientific choice; a silently missing item is not.


## DECLARED = EXECUTED, and every estimate reconciled
List only seeds/repeats actually executed (a manifest declaring seeds [42,123,789] with one run is a
false record). When two estimates of the same quantity appear anywhere in the package, the report must
reconcile them or flag the discrepancy (observed live: a seed-robustness estimate sitting far from the
headline value, unremarked).

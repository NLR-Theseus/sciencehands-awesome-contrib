---
name: ml-feature-representation
description: >
  Decide what goes IN to the model, for the ML Scientist agent — the step where domain knowledge actually
  enters and the step that decides what is learnable at all. Covers dimensional analysis as the cheapest
  capacity reduction available, building required invariances into the feature set rather than hoping the
  model learns them, derived features and the mechanism each encodes, input transforms matched per model
  class so a comparison measures models and not preprocessing, target transforms and the back-transform bias
  that makes a log-fitted model systematically low in the units the deliverable is claimed in, feature
  selection as model selection that happens inside the fold with its stability reported, and why importance
  rankings are unreliable under collinearity and are a hypothesis about mechanism rather than evidence of
  one. Domain-agnostic; the representation is fitted by nobody and decides everything downstream.
triggers: ["/ml-feature-representation", "feature engineering", "which features", "derived features", "nondimensionalize", "dimensional analysis", "log transform", "transform the target", "back transform", "feature importance", "permutation importance", "collinearity", "feature selection", "scaling the inputs"]
version: 1.0.0
---
# ml-feature-representation — the representation sets the ceiling; the model only approaches it

**Scope.** What goes IN, and in what form. Choosing the model class is `ml-method-select`. *Where* a
transform is fitted (inside the fold, always) is `ml-data-discipline` §4 — this skill decides *what* the
transform is. Giving each candidate a fair representation in a comparison is `ml-compare-models` §3b, which
reads the decisions made here.

`ml-method-select` rung 1 says feature engineering is where the science actually lives. This is that step.
It is also the one part of the pipeline that no search will fix for you: a hyperparameter sweep explores a
space you already defined, and a representation that cannot express the mechanism makes every model in the
ladder fail in the same way — which reads, wrongly, as "the problem is hard".

## 1 — Dimensional analysis first (the cheapest capacity reduction there is)
Before engineering anything, reduce. Variables carrying units combine into a smaller set of dimensionless
groups: `n` variables spanning `k` independent dimensions give `n − k` of them. That reduction is **derived,
not fitted** — it costs no data, consumes no degrees of freedom, and cannot overfit.
- **Dimensionless inputs generalize across scale; dimensional ones memorize the scale of the training set.**
  A model fed raw dimensional quantities is being asked to rediscover unit conversion from examples, and it
  will manage it only inside the range it saw. This is the most common reason a model that validated well
  fails on a new operating point, a new size, or a new instrument.
- **Record the reference scales** used to non-dimensionalize, and ship them WITH the model — they are part
  of its interface, not an implementation detail (`ml-results-package` §5, runtime input construction). A
  consumer who recomputes them from their own data is running a different model.
- **Use the domain's standard groups where they exist.** Inventing an unfamiliar but equivalent set costs
  interpretability and buys nothing.
- Dimensionless does not mean bounded or well-conditioned. Check ranges afterwards anyway (§4).

## 2 — Build required invariances into the FEATURES, not into hope
If the science says the answer must not change under some transformation — translation, rotation,
reflection, permutation of interchangeable items, relabeling, a change of units, a shift in time — then the
cheapest and most reliable place to enforce it is the input: **a feature that is already invariant cannot
break the invariance.**

The ladder, best first: **invariant features by construction → an equivariant architecture → augmentation →
a penalty.** Augmentation buys approximate invariance at the cost of data and never achieves it exactly; a
penalty buys it only where the penalty was sampled. See `ml-method-select` §3 for the model-side half of the
same ladder; the two are the same decision made at two places, and the feature side is usually cheaper.

- **Component-wise inputs of a vector or tensor quantity are normally inadmissible** when a frame invariance
  is required: the model learns the coordinate system it was shown. Use invariants of the object instead.
- **Permutation invariance over a set** (of items, particles, neighbours, records) means order must not
  matter — feed order-independent aggregates, or an architecture that guarantees it. A fixed input ordering
  is an invariance silently broken, and the training metric will look fine.
- **Test it.** Apply the transformation to held-out inputs and confirm the prediction does not move beyond
  numerical tolerance. An invariance that has not been tested is an assumption, and this test costs minutes.

## 3 — Derived features are where the domain knowledge actually enters
A ratio, a gradient, a rate, an aggregate, a lag, a count, an interaction — each encodes a mechanism the raw
columns only imply. This is high-leverage work, and it is **not searchable**: no automated generator proposes
the combination that a person who understands the system proposes, and on small data a generated feature
bank mostly supplies overfitting.

For each derived feature record four things: **the formula, the units, why it should matter mechanistically,
and whether it is computable at prediction time.** The last is a leakage check, not bookkeeping — a feature
derived from information unavailable when the prediction must be made is leakage mode 3
(`ml-data-discipline` §5). Prefer few meaningful features to many generated ones: as the feature count
approaches the number of *independent* units, something will fit, and it will not be the mechanism.

## 4 — Input transforms: match to the model class, declare per candidate
Monotone transforms (log, rank, standardization) barely affect trees and reshape linear, distance and kernel
models entirely. **Feeding every candidate the same raw representation measures your preprocessing, not the
model classes** — a "trees beat linear by 2×" claim where the linear model never saw the log-transformed
variable is a preprocessing artifact reported as a model ranking. Give each candidate its fair,
class-appropriate treatment, declared in the comparison protocol *before* any candidate runs
(`ml-compare-models` §1, §3b).

Usual moves: log a positive quantity spanning decades; a rank or quantile transform for heavy tails or
outliers; standardize anything distance-based or penalized (an unstandardized penalty applies unequal
shrinkage to variables that differ only in units); leave trees alone. A variable that is constant, or nearly
so, within the data carries no information — find it here rather than after the sweep.

Every one of these is fitted **inside the training fold** (`ml-data-discipline` §4). A transform you
considered and chose not to apply is a recorded decision, not an omission.

## 5 — Target transforms, and the back-transform bias
Fitting `log y` and exponentiating the prediction is standard, convenient, and **biased**, because
`E[exp(y)] ≠ exp(E[y])`. Back-transforming a mean prediction from log space returns approximately the
**median**, which is systematically LOW in the original units — not noisily, but in one direction, on every
prediction. The log-space metric looks excellent throughout.

- If the deliverable needs an unbiased mean, apply a correction (a smearing estimator, or the lognormal
  correction where that assumption holds) or model the original scale directly with a likelihood that suits
  it. Say which you did.
- **Report the metric in the units the deliverable is claimed in**, always. A strong R² in log space is not a
  strong result in the original space, and the two can disagree about which model is better — the log metric
  weights small values heavily and large ones barely, which is a choice about what matters, not a neutral
  convenience.
- The same applies to any nonlinear target transform — square root, Box-Cox, logit. Linear rescaling
  (standardizing the target) is exempt: it inverts exactly.

## 6 — Feature selection is model selection, and it belongs inside the fold
Choosing features while looking at the whole dataset is leakage (`ml-data-discipline` §5.2), including the
innocent-looking forms: screening by correlation with the target, dropping low-variance columns using pooled
statistics, or picking the set once and reusing it across folds. Selection runs **inside each training
fold**, and the selected set may then differ between folds.

That variability is information, so report it: **selection stability** — how often each feature was chosen
across folds. A feature picked in three folds of ten is not a finding, however good its importance score in
the fold that chose it.

## 7 — Importance rankings are unreliable under collinearity
When two features are near-collinear, the importance they share is divided between them **arbitrarily**, and
the division moves with the seed, the fold and the model class. Neither number means what it looks like.
- **Check mutual predictability first**: fit each feature from the others. A high R² means its attribution is
  shared, and any ranking must be reported with that stated — before anyone interprets it.
- **Impurity-based importances are additionally biased** toward high-cardinality and continuous features.
  Permutation importance measured on **held-out** data is the safer default. But permutation *under*-states
  correlated features, because the model reads the same information from the partner that was not permuted —
  permute correlated features as a **group** when you need the group's contribution.
- **An importance ranking is a hypothesis about mechanism, never evidence of one.** If the claim matters —
  and in scientific ML it usually is the claim — test it: ablate the feature, refit the whole pipeline, and
  measure the change on held-out data with the spread across seeds or folds (`ml-robustness` §1). A bar
  chart is not that test.

## 8 — Emit (into `ml_manifest.json.features`)
```
features: { nondimensionalization: {groups: [...], reference_scales: {<name>: {value, source}},
                                    shipped_with_model: bool} | {status:"not_applicable", reason},
            invariances: [{name, enforced_by: "features|architecture|augmentation|penalty",
                           tested: bool, test_run_log}],
            derived: [{name, formula, units, mechanism, available_at_prediction_time: bool}],
            input_transforms: {<candidate_class>: {<feature>: <transform>}},
            target_transform: {kind, back_transform_correction: "<which, or none + why>",
                               metric_reported_in: "<units of the deliverable>"},
            selection: {method, inside_fold: bool, stability: {<feature>: <folds_chosen>/<folds>}}
                       | {status:"not_applicable", reason},
            importance: {method, measured_on: "held_out|train", collinearity_checked: bool,
                         caveat: "<attribution shared with ...>", ablation_tested: [...]} }
```
Fields you decided not to use carry a reason. The representation is the part of the pipeline nobody fits and
everybody inherits — if it is not written down, the next person re-derives it differently and the results
stop being comparable.

---
name: ml-structure-discovery
description: >
  Use this when the ML Scientist must discover the model FORM rather than fit a known one — sparse regression over a
  candidate library, symbolic regression, and dictionary methods, where the deliverable is an expression a human will
  read and a system will run. Covers checking that the form is really the unknown, constructing the library as the
  scientific decision it is (dimensional consistency, required invariances built in, column conditioning), reading the
  sparsity path as a complexity-versus-error Pareto curve instead of taking one cross-validated pick, stability
  selection across resamples so a term counts only if it keeps being chosen, diagnosing the collinearity that makes
  several different expressions fit equally well, and the standing rule that a discovered equation is validated by
  USING it — substituted into the system and run — never by its fit quality. Domain-agnostic.
triggers: ["/ml-structure-discovery", "discover the equation", "symbolic regression", "sparse regression", "SINDy", "candidate library", "find the form", "governing equation", "which terms", "stability selection", "sparsity path", "parsimony", "interpretable model"]
version: 1.0.0
---
# ml-structure-discovery — the deliverable is an expression, and an expression is validated by being used

**Scope.** The model FORM is the unknown. If the form is known and its coefficients are not, that is a calibration
— `parameter_tuning_agent`'s (`ml-problem-triage` §D). If you want accurate predictions and do not need the
expression itself, that is the ordinary ladder in `ml-method-select`, where interpretability is a selection
criterion rather than the goal. Discovery costs far more than either, and its output has to be defended as science,
not merely as accuracy.

## 1 — Confirm the form is really what is missing
Three readings of "find a model for this", and they lead to different agents:
1. **An interpretable model that predicts well** — `ml-method-select` rungs 1–2. Interpretability is a
   selection criterion; you are not discovering anything.
2. **The functional form IS the scientific result** — this skill. The expression will be read, argued with,
   and reused by people who were not here.
3. **The form is known, the coefficients are not** — calibration. Route to `optimizer`.
Record which one, and why. Reading 2 chosen by default is the expensive mistake here.

## 2 — The LIBRARY is the hypothesis space, and building it is the science
A sparse or dictionary method can only find combinations of terms you supplied. **A mechanism absent from the
library cannot be discovered, and its absence never appears as an error** — you get the best available wrong
answer, with a good fit and a clean sparsity path. This, not the solver, is where the result is decided.

- **State the library explicitly**: every term, why it is admissible, and what you deliberately left out.
  "What was excluded and why" is part of the deliverable — it is the shape of the claim.
- **Dimensional consistency.** Every candidate term must be dimensionally compatible with the target, or
  carry an explicit coefficient whose units you state. An inconsistent library guarantees terms that cannot
  be physical, makes every fitted coefficient uninterpretable, and wastes the sparsity budget on them.
  Enforcing it is also a large, free reduction of the hypothesis space (`ml-feature-representation` §1).
- **Build the required invariances into the terms**, not after the fact — construct the library from
  invariant quantities so that *any* expression it can produce is invariant by construction
  (`ml-feature-representation` §2). Filtering non-invariant results afterwards is strictly worse and often
  leaves nothing.
- **Condition the columns.** Terms spanning wildly different magnitudes make one sparsity penalty mean
  different things for different terms — the penalty then selects on scale rather than on relevance.
  Normalize each column, record how, and **back-transform the reported coefficients to physical units**.
- **Keep the library small enough to mean something.** As the term count approaches the number of
  *independent* units, some subset fits anything. Growing the library to improve the fit is how a discovery
  becomes a coincidence.

## 3 — The sparsity path is a Pareto curve, not one cross-validated pick
Sweep the sparsity control — threshold, penalty strength, complexity cap — across its full range, and record
at every level: the number of terms, the held-out error, and **which terms were selected**.

Report the **complexity-versus-error curve** and choose from it deliberately, normally at the knee where one
more term stops buying error. Taking the single CV-optimal setting instead typically returns a dense model
that predicts well and explains nothing: cross-validation optimizes prediction, and prediction is not the
deliverable here. Say which level you chose, and what the next one up and down would have given you — if the
selected terms change completely between adjacent levels, the structure is not determined and that is the
finding.

## 4 — Stability selection: a term is real if it keeps being chosen
Refit across bootstrap resamples or subsamples — drawn on the **unit of independence**, not on rows
(`ml-data-discipline` §2) — at each level of the path, and record every term's **selection frequency**.

A term chosen in a large majority of resamples is a candidate finding. A term appearing in a minority is
noise, however good the single fit that produced it looked. **Never report the terms of one fit as "the
discovered equation"** — report frequencies, and let a reader see which terms are robust and which are
incidental. This is the single most effective guard against a beautiful spurious law, and it costs only
repeated fits of an already-cheap regression.

## 5 — Collinear terms make the expression non-unique
Library terms are routinely near-collinear — powers and products of the same variables usually are. When
they are, **several different expressions fit equally well**, and which one the method returns depends on the
seed, the resample, and the column normalization.
- **Diagnose it**: the condition number or pairwise correlations of the library matrix, plus the tell in
  §4's frequencies — two terms each selected about half the time and rarely together.
- **Report the alternatives.** "These expressions are indistinguishable on this data, and here is what would
  separate them" is an honest, useful result. One confidently-stated equation chosen by a random seed is not,
  and it will not survive anyone else re-running it.

## 6 — A DISCOVERED EQUATION IS VALIDATED BY USING IT
This is the rule the rest of the skill exists to serve. R², sparsity, and an expression that looks like
physics are **fit statistics about the data it was selected on**. The question is whether the equation
*works* where it is meant to go: substitute it into the system it models and run it.

A term can fit residual data beautifully and still be unusable — stiff, singular, unstable in the loop, or
destructive outside the region the fit ever saw. Predicted-versus-actual on the selection data does not test
any of that. It is the a-priori/a-posteriori distinction (`ml-evaluate`), and it bites harder here than
anywhere else, because the discovered form is unconstrained in exactly the regions the data did not cover.

Before deploying an expression, check: behaviour at the edges of the domain and beyond it; sign and
admissibility at extremes; denominators that can approach zero; growth rate as inputs leave the training
range. Where in-the-loop validation is genuinely impossible in this task, say so and report the result as
**a-priori only**, with that status recorded — never as a validated law.

## 7 — Parsimony is a claim, and it has to be earned
Report the expression in **physical units**, with each coefficient's uncertainty taken from the resamples of
§4, the terms considered and rejected, the held-out error at the chosen complexity, and the strong simple
baseline it must beat (`ml-compare-models` §7 — for this problem class that baseline is usually the existing
empirical correlation or the accepted model). **An expression with more free parameters than the existing
correlation, fitting no better, is not a discovery** — it is a re-parametrization, and saying so plainly is a
result in itself.

## 8 — Emit (into `ml_manifest.json.structure_discovery`)
```
structure_discovery: {
  reading: "form_is_the_result | interpretable_predictor | calibration_routed_out",
  library: {terms: [{expr, units, rationale}], excluded: [{expr, why}],
            dimensionally_consistent: bool, invariance_by_construction: bool,
            column_scaling: {kind, applied_to, coefficients_back_transformed: bool}},
  path: {control, levels: [{value, n_terms, heldout_error, terms:[...]}],
         chosen_level, chosen_rationale, curve_path},
  stability: {n_resamples, resample_unit, frequencies: {<term>: <0-1>}},
  collinearity: {condition_number, competing_expressions: [...], what_would_separate_them},
  expression: {physical_units_form, coefficients: {<term>: {value, uncertainty}}},
  validation: {aposteriori: "passed | failed | not_possible", run_log,
               edge_behaviour_checked: bool, notes},
  baseline: {name, n_parameters, heldout_error, verdict} }
```

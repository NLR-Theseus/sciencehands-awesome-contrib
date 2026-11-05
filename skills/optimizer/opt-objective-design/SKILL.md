---
name: opt-objective-design
description: >
  BUILD the scalar the search minimizes, for the Optimizer agent — the six decisions that turn reference
  data into an objective, each of which moves the optimum. Defines residuals against a reference that has
  its own uncertainty, per-quantity normalization so the largest-magnitude field cannot silently win,
  weighting by measurement uncertainty so the objective becomes a likelihood with an interpretable value,
  robust residuals when the reference has outliers and the honesty rule that comes with them, condition
  weighting and the aggregation choice that lets one catastrophic case hide behind many good ones, what a
  FAILED evaluation is allowed to contribute, and the two cheap checks that catch a mis-built objective
  before it costs a campaign. Domain-agnostic; nearly every CALIBRATE task needs this, and an objective
  assembled implicitly in code is a set of undeclared scientific decisions nobody can review.
triggers: ["/opt-objective-design", "design the objective", "build the objective", "cost function", "loss function for calibration", "residual", "how do I weight", "normalize the residuals", "chi squared", "misfit", "outliers in the reference", "several quantities", "which conditions"]
version: 1.0.0
---
# opt-objective-design — the objective IS the science; the optimizer only obeys it

**Scope.** This skill is about constructing ONE scalar from reference data. If you have several objectives
genuinely in tension — accuracy against cost, one quantity against another, with no stated exchange rate —
that is `opt-multi-objective`, and it sits on top of this one: you still have to build each objective here
before deciding how they combine.

An optimizer is an obedient machine. It will find, efficiently and convergently, the minimum of whatever you
actually wrote down — including the minimum of a quantity you did not mean. Almost every "the optimization
succeeded but the answer is wrong" outcome is an objective-design failure, and it is invisible in the trace,
in the convergence history, and in the gate. **The search cannot be better than the objective, and no amount
of budget, restarts or robustness analysis repairs a badly built one.**

## 1 — Six decisions, made once, written down
Every objective built from reference data answers these, whether you decide them or not:

| Decision | The failure when it is left implicit |
|---|---|
| **Which** reference quantities enter | a quantity you care about has no influence on the result |
| **Where** they are compared (points, region, matching) | the model is fitted where the data is weakest |
| **How** each is normalized (§3) | the largest-magnitude field is the only one being fitted |
| **What** weights each carries (§4, §6) | an unstated preference decides the answer |
| **How** they are aggregated (§6) | one catastrophic case hides behind many good ones |
| **What a failed evaluation contributes** (§7) | the objective is finite, plausible, and partly meaningless |

Write them into the **objective card** (§10) *before* the first real evaluation. An objective assembled
incrementally inside evaluation code is a pile of undeclared scientific choices, and the first person to
question the result — reviewer, judge, or you in two weeks — cannot reconstruct any of them.

## 2 — Residuals: the reference is an instrument, not a truth
A residual is `(model − reference)` at **matched** points. Say what matched means and record it: which grid
or stations, which direction the interpolation runs, what tolerance counts as the same point, and what
happens to points outside the overlap (dropped — and counted — never quietly extrapolated).
- **Frames and normalizations are part of the residual definition.** Comparing a model quantity to a
  reference expressed in a different frame, non-dimensionalization or sign convention produces a large,
  smooth, entirely fictitious residual that the optimizer will faithfully minimize. Reconcile the convention
  once, explicitly, and record which one the objective is in.
- **The reference carries uncertainty**, and that uncertainty belongs inside the objective (§4), not in a
  caveat at the end of the report. Calibrate the instrument before you fit to it — `opt-evaluate`, *the
  reference is a measurement instrument*.
- **Interpolation error is not zero.** If you resample either side onto a common grid, that resampling has
  an error; when it is comparable to the residuals you are chasing, it is a floor on what the fit can mean.

## 3 — NORMALIZE per quantity, or the largest number wins
Residual fields of different quantities have different units and different magnitudes. Summed raw, the
objective is dominated by whichever happens to have the biggest numbers, and this looks completely normal:
the search converges, the trace is clean, the reported value falls. You have fitted one field and reported
several.
- Normalize each quantity by a **stated, fixed scale**: the reference's own RMS or range over the comparison
  region, a physically meaningful scale of the problem, or — better — its measurement uncertainty (§4).
- **Never normalize by a model-dependent quantity.** A scale that moves with the parameters makes the
  objective a different function at every evaluation; the search is then chasing a moving target and the
  trace is not comparable row to row.
- **Print each quantity's share of the total at the initial point.** One quantity holding nearly all of it
  means the rest are decorative — the same dominant-term diagnostic the ML agent's `ml-train-loop` §3b applies to
  a composite loss. A share of ≈0 means that quantity is not in the objective at all.

## 4 — Weight by uncertainty, and the objective becomes a likelihood
Where the reference carries an uncertainty `σᵢ` per point, divide each residual by it. The sum of squares is
then a **chi-squared**, minimizing it is maximum likelihood under Gaussian errors, and — this is the part
worth the effort — **the value of the objective means something**:
- `χ²/dof ≈ 1` — the model matches to within measurement error. There is nothing left to fit.
- `χ²/dof ≫ 1` — model error, or under-stated uncertainties. Which one is a scientific question, and the
  residual *pattern* answers it: structured residuals mean model error, scattered ones mean noise.
- `χ²/dof ≪ 1` — over-stated uncertainties, or you are fitting noise.

This also performs §3's normalization automatically and defensibly, which is why it is the right default whenever
uncertainties exist. When they do not: say so, use a stated proxy scale, and **never silently use 1** — an implicit
`σ=1` on a quantity measured in inconvenient units is exactly the domination failure of §3. In a campaign objective
(`campaign_lib` aggregate) this is `normalization: "uncertainty"` with the quantity's `uncertainty` (σ, with its
source); the objective's floor, the value a model inside the reference's own error scores, is recorded with the
result (`campaign_result.uncertainty.reference_floor`), and an improvement below it is not resolved.

**Correlated errors.** Neighbouring points of a measured profile or a time series are not independent.
Treating N correlated points as N independent observations inflates the effective sample size and makes
every downstream uncertainty statement over-confident. Use the covariance where it is known; where it is
not, say that the degrees of freedom are an upper bound and treat parameter uncertainties as optimistic.

## 5 — Robust residuals when the reference has outliers
A squared residual gives a single bad point leverage proportional to its square, so a handful of bad
reference values can determine the answer. Where outliers are plausible — and in real measured data they
usually are — use a robust form (Huber / soft-L1, trimmed least squares, or absolute deviation).

**Declare it, because it changes what "best fit" means.** A robust loss deliberately down-weights the points
that disagree most with the model. That is correct when those points are bad data and **wrong when they are
the physics** — the regime where your model breaks is exactly the region a robust loss will quietly discount.
Decide which by looking at the points, not by which loss converges more comfortably.

**The diagnostic is cheap:** fit with both, and compare. If the parameters barely move, the choice did not
matter and you can say so. If they move a lot, the outliers *are* the result — report that, with the points
named, instead of picking whichever fit you prefer.

## 6 — Condition weighting and aggregation
Which operating conditions / cases / datasets enter the objective, and with what weight, is a statement about
where the model is required to work. **Equal weighting is a choice**, and often a poor one when the pool is
unbalanced — five variants of one regime and one of another is a five-to-one preference nobody declared.
- **The aggregation matters more than the weights.** A mean lets one catastrophic condition hide behind many
  good ones; a max fixates on the hardest; a high quantile is often the honest middle. Choose deliberately
  and record it. Report **per-condition values always**, not only the aggregate. Where the conditions are
  genuinely in tension, they are several objectives: `opt-multi-objective` §4.
- **Hold conditions OUT.** An objective that consumes every available condition leaves nothing with which to
  show the parameters generalize, and "it fits everything it was fitted to" is not a result
  (`opt-evaluate`, SCOPE). The tuning/held-out split is part of the objective's design, not an afterthought.

## 7 — What a FAILED evaluation is allowed to contribute
The policy — exclude, or feed the method a sentinel — is `opt-search-loop` §5. The *design* question is what
the sentinel's value should be, and it has a wrong answer that looks responsible:
- A huge penalty (`1e12`) makes every failed region equally, maximally bad. That flattens the landscape
  across the whole infeasible region and destroys the ranking information that would have guided the search
  back out of it. Prefer a value **just beyond the worst real value observed**, and record it.
- **A per-unit failure silently deletes that unit's information from the aggregate.** The objective stays
  finite and plausible while one case contributes a constant. Check the per-unit breakdown at the smoke test
  (`opt-search-loop` §2) — **any unit sitting at its sentinel before the search starts is a STOP**, not a
  baseline to optimize around.

## 8 — The objective is not the deliverable
The objective is machinery, usually in mixed or normalized units. Report it **alongside** the raw per-quantity
errors in their own physical units, and never in place of them. "The weighted misfit fell from 3.1 to 0.9" is
a statement about your cost function; the deliverable is the task's metric on the held-out conditions
(`opt-evaluate` Tier B). A report that leads with the objective value is reporting the tool.

## 9 — Two CONSTRUCTION checks before the budget is spent
The known-answer test — evaluate at the reference parameters, at a deliberately wrong point, and at the data
itself where that is constructible — belongs to `opt-evaluate`, *verify the objective*, and it is the first
thing to run. Two further checks belong here, because they test what you BUILT rather than what it returns:

- **Invariance.** Change something that must not matter — the ordering of points, the grid resolution within
  its tolerance, the units in and back out — and confirm the objective does not move. This is what catches a
  mismatched ordering or a half-applied conversion, which are otherwise perfectly silent and survive every
  check that only looks at values.
- **Share-at-initial.** Print each quantity's contribution at the initial point (§3). One quantity holding
  nearly all of the total means the others are decorative, and you are entitled to claim only what the
  dominant one measures — whatever the objective was called.

Record both in the objective card; a check you did not run is not a check someone else can assume.

## 10 — Emit (into `opt_manifest.json.objective`)
```
objective: { description, direction: "minimize|maximize", units,
             quantities: [{name, unit, where: "<points/region/matching rule>",
                           normalization: {kind: "uncertainty|rms|range|physical_scale",
                                           value, source}, share_at_initial}],
             residual_form: "squared | huber(delta) | trimmed(frac) | absolute",
             robust_rationale: "<why, and what the non-robust fit gave>" | null,
             uncertainty_weighting: {used: bool, source, dof, dof_is_upper_bound: bool},
             conditions: {included: [...], weights: {...}, aggregation: "mean|max|q<p>",
                          held_out: [...]},
             failure_policy: {mode: "exclude|sentinel", sentinel_value, rationale},
             checks: {known_answer: {run_log, verdict},   # opt-evaluate
                      invariance: {run_log, verdict}, share_at_initial: {run_log, verdict}} }
```
Every field is a decision you made. A `null` with a reason is an answer; a missing field is a decision that
made itself.

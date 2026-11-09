---
name: opt-constraints
description: >
  Use this when the Optimizer meets bounds, constraints or evaluations that fail: constraint and feasibility handling.
  Separates the four kinds that need different treatment — bounds, explicit inequalities you can evaluate, equalities,
  and hidden constraints where an evaluation simply fails — and gives the handling ladder: reparametrize so the
  constraint cannot be violated, else repair, else use a constrained method, else penalize as a last resort with the
  penalty reported separately from the objective. Covers feasibility-rate tracking, what an optimum sitting exactly on
  a bound means and how to respond, why an infeasible optimum is not an optimum, equality handling by elimination, and
  the per-evaluation feasibility record the manifest and gate require. Domain-agnostic; the constraint names come from
  the domain contract.
triggers: ["/opt-constraints", "infeasible", "penalty", "feasibility", "optimum on the bound", "evaluation failed", "reparametrize", "equality constraint"]
version: 1.0.0
---
# opt-constraints — an infeasible optimum is not an optimum

Constraint handling decides more searches than the optimizer choice does, and it is where a plausible-looking
result most often turns out to be meaningless.

## 1 — Four kinds, four treatments
| Kind | Example shape | Treatment |
|---|---|---|
| **Bounds** | `lo ≤ x ≤ hi` per variable | never violated: the method enforces them, or you reparametrize |
| **Explicit inequality** | `g(x) ≤ 0`, cheap to evaluate | a constrained method, a repair step, or a penalty (§2) |
| **Equality** | `h(x) = 0` | eliminate a variable, or reparametrize onto the constraint surface — penalties handle equalities poorly |
| **Hidden** | the evaluation crashes / never converges / is non-physical, with no `g` to evaluate | direct-search methods that tolerate failures; record every failure as a feasibility observation (`opt-search-loop` §5) |
Classify every constraint the contract declared. A constraint you did not classify will be handled by
accident.

## 2 — The handling ladder (prefer the top; each rung is weaker than the one above)
1. **Reparametrize so it cannot be violated.** Optimize a quantity whose every value is feasible — a
   log-parameter for a positive quantity, a simplex parametrization for values that must sum to one, a
   cumulative parametrization for an ordering, a bounded transform for a bounded quantity. *Best: the
   constraint stops being an issue at all, and the optimizer sees an easier landscape.*
2. **Repair.** Project an infeasible proposal to the nearest feasible point and evaluate THAT — recording
   both the proposed and the evaluated point, because the optimizer must be told what was actually run.
3. **Constrained method.** Use a method that models the constraint directly rather than folding it into the
   objective. Preferred when the constraint is expensive or the feasible region is small.
4. **Penalty — last resort.** Add a violation term to the objective. Two rules, both mandatory:
   **(a) report the penalty separately** — the manifest records the true objective and the violation, never
   only their sum, or "best objective" silently means "least-penalized"; **(b) the penalty scale is a
   declared choice** — too small and the optimum is infeasible, too large and the search cannot approach the
   boundary where good solutions usually live.

## 3 — Feasibility is a tracked quantity
Every trace row carries `feasible` and the constraint values. With the campaign driver, the scorer marks a
violated constraint in `score.json` (`"feasible": false` beside the objective, which it keeps); the row is
never ranked as the best, and CMA-ES is told the driver's fixed penalty for it, 1.10 x the generation's worst
feasible objective (recorded in its history): a declared choice. A problem that needs another scale puts the
constraint into the scorer's objective with its own declared penalty (§2). Report the **feasibility rate**
over the run and its trend. Interpretation:
- Rate near zero → the bounds, the parametrization, or the constraint definition is wrong. Fix that before
  blaming the optimizer; a search that cannot find feasible points is not searching.
- Rate falling as the search proceeds → the optimum is being approached from inside toward a constraint
  boundary. Expected, and worth saying.
- Rate near one throughout → the constraints are not binding. Also worth saying: it means the answer is
  determined by the objective alone, and the constraint work was insurance.

## 4 — An optimum on a bound is a finding, not a result
If any chosen value sits at (or within noise of) its bound, the bound is doing the optimizing, not the data.
Then: state which bound is active; check whether it is **cited or assumed** (`opt-domain-ingest` §1) — an
active assumed bound is a serious caveat; and if the science permits, widen it and re-search locally to see
whether the objective keeps improving. Never report an on-the-bound value as an unqualified optimum.

## 5 — Verify feasibility of the DELIVERABLE, at the point of use
The nominated parameter set is re-checked against every constraint **as it will be applied**, not as it was
represented inside the optimizer:
- re-evaluate every constraint at the final values, independently of the search code;
- confirm the values are inside their bounds after any transform is inverted (a round-trip through a
  transform is a classic place to land just outside);
- where the constraint must also hold at run time inside a downstream system, say so and provide the runtime
  guard in the coupling recipe (`opt-results-package` §5).
State the threshold condition as an absolute state, not a delta: "satisfied at every evaluated condition",
never "much closer to satisfied than before". **A criterion is a threshold state.**

## 6 — Record (into `opt_manifest.json.chosen.constraints`)
```
constraints: { bounds: {status, active: ["<var>"], source: "cited|assumed"},
               "<named constraint>": {kind, mechanism, status, margin, checked_at: "final values"},
               feasibility_rate: <fraction>, penalty: {used, scale, reported_separately: true}|null }
```
The gate requires a `bounds` entry always, plus one entry per constraint the CONTRACT declared, and checks
that the chosen values lie inside the manifest's own declared bounds. It checks structure and consistency —
never whether a margin is scientifically large enough. That judgement is yours to state and the judge's to
review.

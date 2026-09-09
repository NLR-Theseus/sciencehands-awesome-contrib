---
name: opt-method-select
description: >
  Choose the optimization METHOD from the problem card, for the Optimizer agent. Maps dimensionality,
  evaluation cost and parallelism, noise, gradient availability, variable types, constraint kind, objective
  count and available fidelities onto a method class — gradient and quasi-Newton when derivatives exist,
  surrogate/Bayesian methods when evaluations are expensive and few, evolution strategies for tens of
  black-box variables, trust-region surrogates in higher dimensions, tree-structured or mixed-variable
  surrogates for categorical spaces, multi-fidelity and successive-halving schedules when cheap
  approximations exist, and dedicated multi-objective methods instead of a silent weighted sum. Carries the
  space-filling initial design, sane starting settings and restart policies, the use-a-tested-library rule,
  and the anti-patterns that waste budget. Domain-agnostic.
triggers: ["/opt-method-select", "which optimizer", "Bayesian optimization", "CMA-ES", "gradient based", "trust region", "multi-fidelity", "Pareto front", "categorical variables", "restart policy", "initial design"]
version: 2.0.0
---
# opt-method-select — the method follows the problem card, not preference

> **If the task SPECIFIED the method or its settings, use them — this table does not apply to that choice**
> (`opt-spec-ledger` §3). You may add your table's choice as a clearly-labelled second run, which is useful
> evidence; the deliverable remains the specified method. The table decides what the task left open.

One decision dominates everything else, and it is set by measured properties, not habit. Read
`problem_card` from `opt-problem-triage` and choose.

## 1 — The selection table
| Situation | N | Cost / gradients / types | Method class |
|---|---|---|---|
| derivatives available (adjoint / autodiff) | any | cheap-to-moderate, smooth | **gradient-based** — quasi-Newton (bounded L-BFGS) for smooth deterministic; stochastic first-order for large N or noisy gradients. Almost always the cheapest route when it applies |
| expensive black box, small budget | ≲ 20 | hours per eval, no gradient | **surrogate / Bayesian optimization** — sample-efficient; use batch acquisition to fill available parallelism |
| very small budget, smooth, local | ≲ 10 | a few dozen evals total | **derivative-free trust-region / direct search** — cheap to run, strong for a local polish, good warm-up before anything fancier |
| black box, moderate budget | ~10–100 | seconds-to-minutes per eval | **evolution strategy (CMA-ES)** — robust default for rugged, ill-conditioned, gradient-free landscapes |
| black box, higher dimension | ≳ 100 | moderate | **trust-region surrogate** methods, or a structured/low-dimensional reparametrization. Plain global surrogate methods degrade badly here |
| mixed / categorical / conditional variables | any | any | **tree-structured or mixed-variable surrogates** (tree-Parzen, random-forest surrogates) — most continuous methods cannot represent these spaces at all |
| hidden constraints (evaluations fail) | any | any | **direct-search / mesh-adaptive** methods, which tolerate failed points, plus `opt-constraints` |
| stochastic objective | any | any | a **noise-aware** variant: replicate evaluations, or a surrogate that models observation noise. Never a method that assumes exact comparisons |
| cheaper fidelities exist | any | any | **multi-fidelity**: screen many candidates cheaply, promote survivors (successive-halving / bracketed schedules), confirm the finalists at full fidelity |
| several objectives in tension | any | any | **multi-objective** (Pareto-front methods) — report a front and a chosen point, not a hidden weighted sum |
| the model FORM is unknown, not its values | — | — | not an optimization task: route to `ml_scientist` (`opt-problem-triage` §A) |

Combinations are normal: an expensive noisy objective with a cheap fidelity is "multi-fidelity screening +
noise-aware surrogate on the finalists". Record `method`, the rationale in one line, and the rejected
alternatives.

## 2 — Always start with a space-filling design
Before any adaptive method, evaluate a small **space-filling** design over the bounds (Latin-hypercube or
low-discrepancy, in the transformed space). It costs little and returns three things at once: a starting
surrogate/covariance, a feasibility rate, and the sensitivity screen from `opt-problem-triage` §C. Size it
around a few points per free variable — enough to see structure, small enough not to spend the budget on it.
Include the contract's `initial_point` in the design so the incumbent is always at least as good as the
current best-known parameters.

## 3 — Starting settings that are usually right
- **Transform first.** Optimize in the space where the variable is natural: log-scale a positive quantity
  spanning decades, normalize every variable to a comparable range. Most reported "the optimizer failed"
  cases are badly scaled variables, not bad optimizers.
- **Evolution strategies:** initial step size a modest fraction of each variable's range (a quarter to a
  sixth is the usual guidance), the library's default population size unless the landscape is multi-modal,
  and a **restart policy** — restart with a larger population for global structure, and interleave small
  cheap restarts for many-local-optima landscapes. Restarts are how these methods handle multi-modality;
  a single run that stalls is not evidence the method failed.
- **Surrogate/Bayesian:** report and check the surrogate's own fit (held-out predictive error on the trace)
  — if the surrogate cannot predict, its acquisition proposals are noise. Balance exploration explicitly and
  say which acquisition you used.
- **Trust-region methods:** expand after consecutive successes, shrink after consecutive failures, and
  restart the region when it collapses. Record the radius over time; it is the clearest single diagnostic of
  whether the search is still making progress.
- **Multi-fidelity:** state the promotion rule (how many survive each rung, at what fidelity) BEFORE running,
  and confirm the winner at full fidelity — a low-fidelity ranking that is not confirmed is a guess.

## 4 — Use tested libraries; do not hand-roll
Take the optimizer from an established, maintained library and pin its version. Hand-rolled search loops
reliably contain subtle bugs — mis-signed updates, mishandled bounds, silently dropped failed evaluations —
that produce plausible traces and wrong optima. If no library covers the case, write the smallest possible
loop and give it a **known-answer test** on a standard function with a known optimum before its results
count. If you are genuinely unsure which method fits, a portfolio/algorithm-selection wizard from such a
library is a legitimate, honest default; record that you used one.

## 5 — Budget arithmetic, done before the first real evaluation
`total_evals × eval_cost / parallelism ≤ wall_clock_budget`. If it does not fit, change something explicit:
fix non-identifiable variables, drop to a cheaper fidelity, reduce the condition set, or reduce scope — and
say which. Discovering the arithmetic does not close halfway through the budget is the expensive way.

## 6 — Anti-patterns (each has cost real budget)
- A thousand-evaluation global search on three variables with an available gradient.
- A global surrogate method in hundreds of dimensions.
- Sequential single-point proposals while a cluster sits idle.
- A deterministic method on a stochastic objective, so the "optimum" is the luckiest draw.
- Bounds invented rather than cited, then an optimum that sits exactly on one of them (§`opt-constraints`).
- Tuning on every available condition, leaving nothing held out to show the result generalizes.
- Switching methods after every stall. Two well-run methods with different assumptions beat six abandoned
  ones; a stall is diagnosed (scaling, noise, constraints, identifiability) before it is fled.

---
name: opt-problem-triage
description: >
  The entry classifier for the Optimizer agent: before any optimizer is chosen, decide what KIND of
  optimization this is (tune a parametrization, calibrate against reference data as an inverse problem,
  design search over a space, resume a prior trace, or revise from feedback) and characterize the problem
  along the axes that actually select a method — dimensionality, evaluation cost and available
  parallelism, noise, gradient availability, variable types, constraint kind, single or multiple
  objectives, and available cheaper fidelities. Emits a PROBLEM CARD with a hard-capped evaluation and
  wall-clock budget, a stop rule, and a budget-tiered IDENTIFIABILITY LADDER — one-at-a-time screening,
  global Morris/Sobol screening, then Jacobian rank and profile likelihood — that says which variables the
  data can actually constrain, which are only determined in combination, and which are structurally
  non-identifiable, on the standing rule that the deliverable of a calibration is a confidence region and
  not a point. Prevents a thousand-evaluation search on three variables and vanilla surrogate methods
  on hundreds. Domain-agnostic; reads only the domain contract.
triggers: ["/opt-problem-triage", "what kind of optimization", "how many variables", "problem card", "size the budget", "is it noisy", "do I have gradients", "identifiability", "Morris screening", "Sobol indices", "profile likelihood", "is it identifiable", "how many objectives", "calibration or design"]
version: 1.2.0
---
# opt-problem-triage — characterize the problem before you pick a method

The method decision is dominated by a handful of measured properties. Establish them first (many come from
`opt-domain-ingest` §3), write the PROBLEM CARD, then let `opt-method-select` read it.

## A — What KIND of optimization is this?
**Is this even my job?** If the model FORM itself is unknown (not just its parameter values), that is
`ml_scientist`'s task — say so and hand back (see the prompt's ROLE block). You tune a GIVEN parametrization.
| Mode | Signature | What changes |
|---|---|---|
| **TUNE** | a parametrization and an objective are given; find good values | the standard path |
| **CALIBRATE** | match parameters so the model reproduces reference observations (an inverse problem) | **identifiability first** (§C) and **build the objective deliberately** (`opt-objective-design`) — the misfit you assemble decides the answer; the result may be a set, not a point; report parameter uncertainty, not just the best fit |
| **DESIGN** | search a design/configuration space for the best performer | constraints and feasibility usually dominate; the space may be mixed-typed |
| **RESUME** | a prior trace exists (budget-limited stop, or new budget) | continue from the trace; never restart a search you already paid for |
| **REVISE** | prior artifacts + a specific reviewer/judge objection | see §D |

## B — The characterization axes (measure, do not assume)
1. **Dimensionality N** — count of FREE variables after fixing what the task fixes. Fixing a variable the
   literature already settles is often worth more than any algorithm choice.
2. **Evaluation cost + parallelism** — seconds or hours? how many concurrent evaluations can you actually
   run? A method that proposes one point at a time wastes an idle cluster; a batch method wastes nothing.
3. **Noise** — deterministic, or stochastic with measured spread? (Contract `noise`.) Noise changes both the
   method and what "improvement" means.
4. **Gradients** — is the objective differentiable, is an adjoint or autodiff available, or is it a black
   box? An available gradient is usually worth more than any gradient-free cleverness.
5. **Variable types** — all continuous, or integer/ordinal/categorical/mixed? Mixed spaces rule out several
   otherwise-obvious methods.
6. **Constraints** — bounds only; explicit inequalities you can evaluate cheaply; or **hidden** constraints
   where an infeasible point simply fails. (See `opt-constraints`.)
7. **Objectives** — one scalar, or several in tension? Say so now: a scalarized weighted sum silently encodes
   a preference the task may not have given you.
8. **Fidelities** — is there a cheaper approximation (shorter run, coarser resolution, a subset of
   conditions)? If yes, a multi-fidelity strategy usually beats a single-fidelity one at equal cost.
9. **Budget** — total evaluations affordable at each fidelity, and the wall-clock ceiling.

## C — Identifiability, before you optimize anything (CALIBRATE especially)
Can the data even constrain these variables? **The deliverable of a calibration is a confidence region, not
a point** — a parameter the data cannot pin down does not become determined because an optimizer returned a
number for it. Screen first, and screen at a depth your budget can afford.

**Always, whatever the budget — the count.** Informative, *independent* data points versus free variables.
Fewer independent observations than variables means the fit is under-determined no matter how cleanly the
optimizer converges. Correlated points (neighbouring samples of one profile, repeated measurements of one
condition) do not each count as one — see `opt-objective-design` §4.

**The ladder.** Each rung costs more and sees more. Pick the highest one the budget reaches, and record
which rung you ran — a rung-1 screen reported as "identifiability was checked" overstates what you know.

| Rung | What it costs | What it does | What it MISSES |
|---|---|---|---|
| 1 · one-at-a-time | ~2n evaluations | perturb each variable from the initial point; anything moving the objective by less than the noise is **not identifiable from this data** — fix it at its cited value and say so | it is **local and blind to interactions**: a variable inert at this point may dominate elsewhere, and two variables inert alone can be jointly identifiable |
| 2 · global screening (Morris / Sobol) | tens to hundreds | sample the whole box, not one point. Morris (elementary effects) ranks variables and flags nonlinearity/interaction cheaply; Sobol indices apportion variance, with the **total-order minus first-order** gap measuring how much of a variable's influence acts only through interactions | it ranks influence, not *determinacy* — a variable can be influential and still not uniquely recoverable |
| 3 · structural (Jacobian rank / profile likelihood) | a factorization, or ~10–50 evaluations per variable | the residual Jacobian's rank and condition number say how many **combinations** the data actually determines; its near-null directions name them. Profile likelihood — re-optimize all other variables at each fixed value of one — gives the honest interval for that variable, including the flat or open-ended ones | needs derivatives or a fit cheap enough to repeat |

**Redundancy is the finding, not an obstacle.** If two variables change the objective in nearly the same way,
only their combination is identifiable. Report the combination and its interval; presenting either one alone
as "the calibrated value" states a precision the data does not contain. A profile-likelihood curve that never
rises on one side is a **structurally non-identifiable** parameter — say so plainly rather than reporting the
bound the optimizer stopped at.

The screen also returns a ranked variable list, which is the cheapest dimension reduction available — and the
rung you reached sets how much the ranking is worth.

## D — MODE REVISE: never restart the search
Follow `cfd-revise-from-feedback` for the general discipline. The optimizer-specific delta:
- **Reuse the trace.** Prior evaluations remain valid evidence unless the OBJECTIVE itself changed. Warm-start
  from them; re-running an identical search to answer one objection is churn.
- **Route by what the objection touches:** the *objective definition, bounds, or variable set* → re-ground via
  `opt-domain-ingest`, then re-run only what actually changed (a widened bound may need only a local
  re-search near the boundary); the *convergence or provenance claim* → re-report from the trace, no new
  evaluations; the *parametrization or the physics being tuned* → that is a PLAN change, hand it back.
- Always state the before/after of the affected number.

## E — The PROBLEM CARD (emit before choosing a method)
(The card's mode words ARE the prompt's MODE letters — T=TUNE, C=CALIBRATE, D=DESIGN, S=RESUME,
R=REVISE — one vocabulary, two spellings; a reader grepping either must find this card.)
```
problem_card: { mode: "TUNE|CALIBRATE|DESIGN|RESUME|REVISE",
                n_free, variable_types, bounds_source: "cited|assumed",
                eval_cost_s, max_concurrent, noise: {stochastic, spread}, feasibility_rate,
                gradients: "adjoint|autodiff|finite-difference|none",
                constraints: "bounds|explicit|hidden|mixed", objectives: 1|n,
                fidelities: [{name, cost_ratio}],
                identifiability: {rung: 1|2|3, screened: bool, non_identifiable: [...],
                                  redundant_pairs: [...], determined_combinations: [...],
                                  intervals: {<var>: [lo,hi] | "open"} },
                budget: {max_evals_per_fidelity, max_aposteriori_evals, wall_clock_h},
                stop_rule: "<criterion, not an iteration count>",
                deliverable_gate: "<from the contract>" }
```
Announce the card and proceed — FYI, not a permission request. If two method classes are defensible and a
short probe (a few dozen cheap evaluations each) would decide between them, **run the probe**; do not ask.

---
name: opt-problem-triage
description: >
  The entry classifier for the Optimizer agent: before any optimizer is chosen, decide what KIND of
  optimization this is (tune a parametrization, calibrate against reference data as an inverse problem,
  design search over a space, resume a prior trace, or revise from feedback) and characterize the problem
  along the axes that actually select a method — dimensionality, evaluation cost and available
  parallelism, noise, gradient availability, variable types, constraint kind, single or multiple
  objectives, and available cheaper fidelities. Emits a PROBLEM CARD with a hard-capped evaluation and
  wall-clock budget, a stop rule, and an identifiability warning where the data cannot constrain the
  variables at all. Prevents a thousand-evaluation search on three variables and vanilla surrogate methods
  on hundreds. Domain-agnostic; reads only the domain contract.
triggers: ["/opt-problem-triage", "what kind of optimization", "how many variables", "problem card", "size the budget", "is it noisy", "do I have gradients", "identifiability", "how many objectives", "calibration or design"]
version: 1.1.0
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
Can the data even constrain these variables? Cheap checks, worth minutes:
- **Sensitivity screening** — perturb each variable one at a time from the initial point and record the
  objective change. A variable that moves the objective by less than the noise is **not identifiable from
  this data**: fix it at its cited value and say so. Optimizing it produces a confident number with no
  information behind it.
- **Redundancy** — if two variables change the objective in nearly the same way, only their combination is
  identifiable. Report that; do not present either individually as "the calibrated value".
- **Count** — informative data points versus free variables. Fewer independent observations than variables
  means the fit is under-determined regardless of how well the optimizer converges.
This screening also gives you a ranked variable list, which is the cheapest possible dimension reduction.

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
                identifiability: {screened: bool, non_identifiable: [...], redundant_pairs: [...]},
                budget: {max_evals_per_fidelity, max_aposteriori_evals, wall_clock_h},
                stop_rule: "<criterion, not an iteration count>",
                deliverable_gate: "<from the contract>" }
```
Announce the card and proceed — FYI, not a permission request. If two method classes are defensible and a
short probe (a few dozen cheap evaluations each) would decide between them, **run the probe**; do not ask.

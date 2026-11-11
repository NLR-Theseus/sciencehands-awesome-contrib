---
name: opt-domain-cfd
description: >
  Use this when the Optimizer calibrates the coefficients of a turbulence closure: the CFD domain pack, an OPTIONAL,
  pre-filled domain contract (see opt-domain-ingest) showing how one science plugs into the general method. Supplies
  the parametrization and what its coefficients are, cited bounds and the baseline coefficient set as the initial
  point, the offline objective against high-fidelity reference fields, the in-solver deliverable gate, realizability
  and solver stability as constraints including their hidden-constraint behaviour, the multi-flow tuning versus
  held-out condition split, the method note for this dimensionality, and the OpenFOAM embedding hand-off to the
  simulation owner. Worked-example numbers are labelled and must be re-verified. Pluggable: a materials or kinetics
  pack is a sibling file; the general skills never change.
triggers: ["/opt-domain-cfd", "closure calibration", "tensor basis coefficients", "RANS coefficients", "calibrate turbulence model", "eddy viscosity", "anisotropy fit", "realizability", "embed coefficients in OpenFOAM"]
version: 2.0.0
---
# opt-domain-cfd — the CFD worked example of the domain contract

This is a **domain pack**: one filled contract plus the pitfalls of this science. The spine — every
general (non-domain) skill — is domain-general and reads only contract slots. Everything CFD
lives here. To add a new science, copy the structure of this file — do not edit the general skills
(`opt-domain-ingest` §6).

## The filled DOMAIN CONTRACT (CFD: turbulence-closure coefficient calibration)

| Slot | Filled value |
|---|---|
| `objective` | minimize the weighted error between the closure's prediction and high-fidelity reference data over the flow field (offline), or the error in the physical QoI against the reference (in-solver) |
| `decision_variables` | the closure's coefficients. Two common shapes: (a) the handful of constants of a standard eddy-viscosity model; (b) the coefficients of a general eddy-viscosity / tensor-basis expansion, where the anisotropy is a sum over invariant tensor bases whose scalar coefficient functions of the flow invariants are themselves parametrized — this yields **tens** of coefficients. Count the FREE ones from the actual parametrization the plan gives you; do not assume a number |
| `initial_point` | the published baseline coefficients of the model being generalized (the linear eddy-viscosity values are the natural start) — the search must never end worse than these |
| `priors` / `bounds` | published ranges, or plausible multiples of the baseline values. Cite them; an assumed bound that ends up active is a serious caveat (`opt-constraints` §4) |
| `cheap_objective` | the offline (a-priori) fit: the closure's predicted anisotropy or corrective field evaluated **as a formula on precomputed reference invariants and tensor bases** — no solver run, so thousands of evaluations are affordable. Differentiable forms admit gradient methods |
| `fidelities` | offline formula (cheapest) → short/coarse solver run → full converged solver run. A mesh level that the requester's mesh study showed agrees within tolerance IS the production fidelity: search on it alone and check the winner once on the finer mesh. Use the ladder only across fidelities that disagree, and confirm finalists at full fidelity |
| `noise` | the offline objective is deterministic; solver-based objectives are effectively noisy through convergence tolerance and iteration count — measure it before comparing solver-based values |
| `constraints` | **realizability** of the predicted stress (anisotropy eigenvalues within the barycentric triangle, trace zero) at every evaluation; **bounds**; **solver stability** — a diverged or non-converged coupled run is a HIDDEN constraint (a failed evaluation), not a bad objective value |
| `conditions` | the flows/Reynolds numbers the coefficients must work across. Split them: tune on some, hold out others. Coefficients tuned on a single flow generalizing to that same flow is not a result |
| `deliverable_gate` | task-dependent — offline score, or the in-solver QoI against the reference. Read it from the TASK |
| `reference` | the high-fidelity dataset the task names (DNS/LES fields or experimental profiles), cited by `ref_id` |

## Method note for this problem shape
Tens of gradient-free coefficients with a cheap offline objective → an **evolution strategy** is the robust
default, with **Bayesian optimization** preferred when each evaluation is expensive (a solver in the loop) and
the free-variable count is small, and **trust-region surrogate** methods when the coefficient count grows. If
the offline objective is made differentiable, a **gradient method** is by far the cheapest route for the
offline stage. Seed at the baseline coefficients; screen sensitivity first — in practice a minority of the
coefficients carry most of the objective, and fixing the rest at their cited values is the cheapest possible
dimension reduction (`opt-problem-triage` §C). A search whose evaluations run the solver is the simulation owner's
campaign, run through `tuning_lib`: design it in that library's form (a Morris + LHS screen, then CMA-ES) and record
the method this note would pick as a rejected alternative, with why (`opt-problem-triage`, CONSULT (ii)).

## The a-priori → a-posteriori pitfall, spelled out for closures
Coefficients that minimize the offline error routinely do not minimize the in-solver error:
- **the closure changes the field it is evaluated on** — offline it sees the reference field's invariants; in
  the solver it sees the corrected solution's, so it operates off the manifold it was fitted on;
- **an inadmissible prediction is not merely inaccurate** — an anisotropy outside the realizable set can act
  as a negative effective viscosity and drive a self-reinforcing collapse;
- **non-convergence is a constraint violation, not a bad score** — record it as a failed evaluation;
- **"improved" is not "passed"** — realizability is a threshold state; a coefficient set that is admissible
  only because its correction is negligible has demonstrated nothing (check the magnitude of the change from
  the baseline, per `opt-evaluate` test-validity).
So the in-solver result decides, and coefficients that win offline but worsen or destabilize the solver are a
FAILED deliverable, reported honestly with the diagnosis. This is the optimizer's "converged ≠ correct".

## Embedding — a hand-off, not your job to run
You never embed or run the coefficients; the simulation owner (`cfd_scientist_agent`) does. Its worker embeds
them (skill `cfd-custom-turbulence-model`: authoring, compiling, coupling, the verify ladder), its analyst
compares the result with the reference, and its judge reviews it. Consulted, or implementing a piece, your
recipe goes in your answer and the owner runs it; owning the task, you request the runs from the simulation
owner as an `implement` piece (`opt-evaluate`, B-in-system). Your `coupling_recipe` (`opt-results-package` §5)
must give: the complete coefficient
set including the ones left at baseline, the exact expansion/model form they belong to (which basis, which
invariant definitions and their SIGN conventions — an invariant defined with the opposite sign flips every
coefficient that multiplies it), where each value goes in the case, the realizability guard to apply per
evaluation, any activation/ramp parameter and whether it is a numerical aid or part of the deployed model,
and the expected QoI signature versus the signature of the most likely mis-application.

## Worked example — re-verify, NOT an answer key
A first bounded problem with well-defined offline and in-solver gates: calibrate on a canonical separated
flow such as the **periodic hill at Re = 5600**, where reference DNS and baseline RANS results already exist.
Reported reattachment lengths for this case **legitimately disagree between sources** (values around 4.5 and
around 5.1 both appear, from different definitions, spanwise extents and post-processing) — compare like with
like, re-fetch the reference you actually cite, and never hardcode a target number. Baseline coefficient
values are equally re-verifiable, not givens.
**These numbers are a worked example, to be re-verified — not an answer key.**
Start from the baseline coefficients, converge the offline objective on a tuning flow, check the offline
objective actually ranks candidates the way the in-solver QoI does (`opt-evaluate` proxy-agreement), then
validate the best few in the solver — and hold at least one flow out so the result can claim generality.

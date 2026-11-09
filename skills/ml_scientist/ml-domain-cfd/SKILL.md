---
name: ml-domain-cfd
description: >
  Use this when the ML Scientist works on a CFD problem (data-driven turbulence modelling: a closure correction, a
  Reynolds-stress or eddy-viscosity model, embedding in OpenFOAM): the CFD domain pack, an OPTIONAL, pre-filled domain
  contract (see ml-domain-ingest) showing how one science plugs into the general method. Supplies the target and
  candidate model forms with citations, the invariant input representation and the frame-invariance requirement,
  realizability and stability as admissibility constraints, the offline anisotropy/correction metric that drives
  selection, the in-solver deliverable gate and its reference data, the a-priori-to-a-posteriori pitfalls specific to
  coupled closures, and the OpenFOAM embedding hand-off to the simulation owner. Worked-example numbers are labelled
  and must be re-verified. Pluggable: a materials or chemistry pack is a sibling file; the general skills never
  change.
triggers: ["/ml-domain-cfd", "turbulence closure", "data-driven RANS", "Reynolds stress", "TBNN", "eddy viscosity correction", "embed the model in OpenFOAM", "anisotropy", "realizability"]
version: 2.0.0
---
# ml-domain-cfd — the CFD worked example of the domain contract

This is a **domain pack**: one filled contract plus the pitfalls of this science. The spine — every
general (non-domain) skill — is domain-general and reads only contract slots. Everything CFD lives here. To add a
new science, copy the structure of this file — do not edit the general skills (`ml-domain-ingest` §6).

## The filled DOMAIN CONTRACT (CFD: data-driven turbulence modelling)

| Slot | Filled value |
|---|---|
| `target` | a correction to a RANS closure: the Reynolds-stress anisotropy `b` (dimensionless, symmetric, traceless), or an additive/multiplicative correction to a transport-equation term |
| `candidate_forms` | (a) **tensor-basis neural network** — anisotropy as a sum of invariant tensor bases with scalar-invariant inputs, invariant by construction (Ling et al. 2016); (b) **frozen-substitution / sparse-regression correction** — a corrective field for the k or ω equation, or a multiplier on production, regressed over an invariant × tensor-basis candidate library (SpaRTA-style); (c) **field-inversion + machine learning** — infer a spatial multiplier β that reproduces reference data, then learn β from local features |
| `inputs` | **scalar invariants** of the normalized strain-rate S and rotation-rate Ω tensors, plus optional markers (wall distance, turbulence Reynolds number). Raw velocity-gradient components are NOT admissible inputs — they break Galilean and rotational invariance. Take the exact invariant set from the cited method in the literature review |
| `required_symmetries` | Galilean and rotational invariance of the inputs; frame-consistent (tensor-basis) outputs. Enforce **by construction** (rung 1 of `ml-method-select` §3) — augmentation is not sufficient here |
| `admissibility` | **realizability** of the predicted stress (anisotropy eigenvalues within the barycentric triangle, trace zero); **boundedness** of the correction relative to the baseline stress; **solver stability** of the coupled system |
| `selection_metric` | offline error of the predicted correction against the high-fidelity field on held-out flows — e.g. weighted L2 of `b_pred − b_ref` over cells. Cheap: a formula on precomputed fields, no solver run |
| `deliverable_gate` | task-dependent — see below |
| `reference` | the high-fidelity dataset the task names (DNS/LES fields, or an experimental profile set), cited by `ref_id` |
| `data_domains` | training = the flows/Re the fitting data covers; validation = held-out flows; application = the flow the model will actually be run on. Cross-flow generalisation is the usual research question, so these usually DIFFER — record it |
| `constraints` (names) | `invariance`, `realizability`, `boundedness`, `stability` |

## Choosing the deliverable gate for a CFD task
- The task is an **offline-scored benchmark** (predict fields → an official scorer; held-out cases for
  generalisation) → `validation.aposteriori: not_applicable`; the locked held-out score IS the deliverable.
  Use the official scorer exactly as published, and never fit on the test cases.
- The task says **"then run it in the solver and compare <QoI>"** → `validation.aposteriori: required`; the
  in-solver quantity against the reference IS the deliverable, and you hand off a coupling recipe.
Read this from the TASK. Do not assume either.

## The a-priori → a-posteriori pitfall, spelled out for closures
A correction can fit reference fields excellently offline and still be a failed deliverable when coupled,
because the closure is inside a nonlinear feedback with the mean field it modifies:
- **it changes the field it is evaluated on** — at run time the inputs are the corrected solution's
  invariants, not the baseline's, so the model is immediately being asked to extrapolate off its training
  manifold;
- **an inadmissible prediction is not merely inaccurate** — an anisotropy outside the realizable set can act
  as a negative effective viscosity and drive a self-reinforcing collapse;
- **the momentum path and the reported-stress path can disagree** — a coupled run can be healthy while the
  written wall quantity is degenerate (or vice versa), so the reported QoI needs an independent recompute;
- **"improved" is not "passed"** — an admissibility criterion is a threshold state, and a correction that is
  only realizable because it is dormant (attenuated to near zero) has validated nothing.
So: the in-solver result decides, and a model that fits offline but destabilises or worsens the solver is a
FAILED deliverable, reported honestly with its diagnosis. This is the ML cousin of "converged ≠ correct".

## Offline validity checks specific to this domain (feed to `ml-evaluate`)
On the frozen baseline field, before any coupled run: the prediction is symmetric and traceless; realizable
after the projection you intend to ship; finite and bounded; reproduces its declared source (the paper's
equation or the reference anisotropy) to a stated tolerance; and of *correction* magnitude relative to the
baseline stress, not dominating it. If these fail, the implementation is wrong — fix it before spending
solver time, because a failure here and a failure of the model itself are otherwise indistinguishable.
Realizability projection: use a single exact shift-projection on the eigenvalues; do not alternate clipping
and de-tracing passes, which can cycle on extreme tensors.

## Embedding — a hand-off, not your job to run
You never compile or run the closure; the simulation owner (`cfd_scientist_agent`) does. Its worker embeds it
(skill `cfd-custom-turbulence-model`: compiling, coupling, instrumentation, the verify ladder), its analyst
compares the result with the reference, and its judge reviews it. Consulted, or implementing a piece, your
recipe goes in your answer and the owner runs it; owning the task, you request the runs from the simulation
owner as an `implement` piece (`ml-evaluate`, B-in-system). Your `coupling_recipe` (`ml-results-package` §5)
must state: which field
the model corrects, which equation it enters and whether it ADDS to or REPLACES the existing term, the sign
convention, how the invariant inputs and any normalisation constants are computed at run time (ship the
constants with the model), the realizability guard to apply per evaluation, the activation/ramp parameter and
whether it is a numerical aid or part of the deployed model, and the expected QoI signature versus the
signature of the most likely mis-wiring.

## Worked example — re-verify, NOT an answer key
A first bounded problem with well-defined offline and in-solver gates: a data-driven correction on the
**periodic hill at Re = 5600**, where reference DNS and baseline RANS results already exist. Reported
reattachment lengths in the literature for this case **legitimately disagree between sources** (values around
4.5 and around 5.1 both appear, from different definitions, spanwise extents and post-processing) — so
compare like with like, re-fetch the reference you actually cite, and never hardcode a target number.
Baseline model results for the same case are equally re-verifiable, not givens.
**These numbers are a worked example, to be re-verified — not an answer key.** A run that "matches" a
remembered number is not evidence; a run whose comparison basis is documented is.
Start at tier 0/1 (a simple, cited form) and prove the loop end to end — fit → hand off → embed → run →
compare — before considering a tier-2 search. A thirty-node search on an unproven pipeline is the expensive
way to discover a wiring bug.

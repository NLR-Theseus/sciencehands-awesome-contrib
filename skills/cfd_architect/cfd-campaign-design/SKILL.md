---
name: cfd-campaign-design
description: >
  DESIGN a campaign — a parametric sweep, a calibration, or a closure-coefficient search — and write it into the
  plan as a `campaign` block, so plancheck can gate it BEFORE anything is built or submitted. Covers the seven
  decisions a campaign plan must carry (which parameters and sourced bounds; what is frozen; the objective's
  quantities, sourced normalization, weights and aggregation; the failure_policy; the train/test split with no
  test-peek; the identifiability rung to reach FIRST; the budget derived from a MEASURED per-evaluation cost; the
  anchor the evaluator must reproduce). Use when the task needs MANY evaluations of the SAME validated setup rather
  than one new case — that is MODE E (D is already taken by the worker for embedding a closure, and the two compose). STAY IN LANE: you decide and record, you do NOT build the evaluator, write
  cases, or submit anything; cfd_worker executes this via cfd-evaluator-build.
triggers: ["/cfd-campaign-design", "campaign", "mode e", "parametric study", "parameter sweep", "calibration", "coefficient search", "optimize coefficients", "many cases", "design a campaign", "sweep plan", "budget evaluations"]
version: 1.0.0
---
# cfd-campaign-design — decide the campaign, record it, let plancheck gate it

## When a task is MODE E
Not "is it hard" but **"is it the same validated setup many times?"**

| The task | MODE |
|---|---|
| build a new case / adapt a provided one / build on a provided mesh | A / B / C — the normal path |
| N evaluations of an ALREADY-VALIDATED setup, varying parameters | **E — CAMPAIGN** |

If the base case is not yet validated, **MODE E is not yet available.** Plan the single validating case first and
say so. A campaign over an unvalidated case is N wrong answers.

## Bounded sweep or iterative campaign? Decide it here
If the point list is **fixed before the run starts** (an enumerated set of values), it is a bounded sweep:
plan it as an ordinary MODE A/B/C task and let `cfd-experiment` run it as one array (state SWEEP; the worker
records the points in `phases/sweep_result.json` with `campaign_lib.write_phase_result`). MODE E is for an
**iterative** search whose next points depend on the last results — a calibration, an optimisation, "find the best coefficients". Getting this wrong in either direction is costly: a bounded sweep dressed as a
campaign pays for machinery it never uses, and a calibration dressed as a sweep re-derives its loop and
spends an agent turn per case.

Note that **changing a model CONSTANT needs no code modification** — SA `Cb1`, kOmegaSST `a1` and the rest
are runtime-read entries in the RAS coefficient dict in `constant/momentumTransport`. Do not plan a
`cfd-code-modify` phase for a coefficient calibration; that phase is only for changing the model's
equations. Do plan the verification that the entry actually reached the solver (see `cfd-experiment`).

## Stay in lane
You **decide and record**. You do not build the evaluator, write case directories, or submit jobs — the worker does
that via `cfd-evaluator-build`. The reason is structural: you have no compute and no FoamAgent, so you cannot test
an evaluator, and an untested evaluator is worse than none. Equally, the plan must exist *before* the build so
`plancheck` can gate it.

## The seven decisions — write them into `plan.campaign` in run_manifest.json
```
plan.campaign = {
  "design": {"mode": "grid"|"explicit", ...},      # or "optimizer" + method, if searching
  "parameters": {
     "<name>": {"bounds": [lo, hi], "source": "<where the bounds came from>",
                "nominal": <value>}
  },
  "frozen": ["<name>", ...],                        # explicitly NOT varied, and why
  "objective": {
     "quantities": {"<q>": {"reference": <v>, "normalization": <v>|"reference",
                            "source": "<citation/derivation>", "weight": <w>}},
     "aggregate": "mean"|"rms"|"max",
     "failure_policy": {"mode": "sentinel"|"skip"|"fail", "value": <v if sentinel>}
  },
  "split": {"train": [<case ids>], "test": [<case ids>], "test_peek": false},
  "identifiability": {"rung": "OAT"|"morris"|"sobol"|"jacobian_profile",
                      "run_first": true|false, "why": "..."},
  "budget": {"cost_per_eval_s": <MEASURED>, "measured_from": "<which run>",
             "n_generations": <n>, "population": <n>, "total_core_hours": <n>},
  "anchor": {"<q>": <known value>, "tol_frac": <v>, "source": "<where the known value came from>"},
  "suite": {"cases": [                              # ONLY for a multi-case campaign
     {"id": "<case id>", "base_case": "<path>", "role": "train"|"test",
      "reference": {"<q>": <value for THIS flow>},
      "validated_by": "<the gate verdict/commit that validated this case>"}
  ]}
}
```

### 1–2. Parameters and what is frozen
Every bound needs a **source** — a paper, a physical limit, a prior calibration. An invented bound is the most
common way a search produces a confident wrong answer: it either excludes the truth or wanders somewhere
unphysical. Say explicitly which parameters are **frozen** and why; a reader must not have to infer it from absence.

### You are not the search expert — request a consult, do not improvise
The optimizer skills named below (`opt-objective-design`, `opt-problem-triage`, `opt-method-select`) live in
the **parameter_tuning_agent's** pack, **not yours** — you cannot read them. So for the SEARCH decisions
(method, identifiability rung, multi-fidelity schedule) ask the cosolver to request a consult from the
Parameter Tuning specialist, exactly as a plan is sent to plan_verifier, and **record what it returns**
in `plan.campaign` with the consult cited. If no such specialist is on the team, say so in the plan and mark
the search decisions `must_verify` rather than inventing them — a guessed search method and a guessed
cluster default are the same class of failure.

### 3. The objective — the six decisions (owned by `opt-objective-design`)
Do not improvise this. That skill names the six decisions that turn reference fields into one scalar. Two of them
the gate will enforce: **every quantity needs a sourced normalization** (otherwise you optimise whichever quantity
has the biggest units) and the **`failure_policy` must be declared** — at N=1 you would notice a diverged case; at
N=1000 a sentinel the search can exploit will steer it *into* the failure region, because a sentinel looks like a
good score.

### 4. The split, and no test-peek
Name which cases train and which test, and record `test_peek: false`. The deliverable is a model that generalises,
so a coefficient set chosen with any sight of the test cases is not a result. For an a-posteriori calibration this
means: freeze θ\* on the training set, then evaluate the test set **once**.

### 5. Identifiability — decide whether to screen FIRST
This is the decision with the largest effect on cost, and it is yours.

With many coefficients the dominant risk is not compute, it is that the coefficients are **not jointly
identifiable** from the training cases — you spend a campaign and get an answer that is one of many equally good
fits, and would not reproduce. Route to `opt-problem-triage`'s ladder and record the rung you require:

| Rung | Buys you |
|---|---|
| OAT from the nominal point | cheapest, local, blind to interactions |
| Morris screening | which parameters matter at all — often collapses the set dramatically |
| Sobol | variance attribution, interactions |
| Jacobian rank + profile likelihood | genuine identifiability, confidence region |

**The cheapest way to afford 1000 evaluations is to discover you only need 150.** A Morris screen on a coarse-mesh
subset frequently shows a minority of the parameters carry the signal. Plan it as generation 0 and say so.

### 6. Budget from a MEASURED cost, never a guess
`cost_per_eval_s` must come from a run that actually happened — cite which one in `measured_from`. Then
`n_generations × population × cost` is a real number you can defend to an allocation. This is `hpc-run`'s rule
applied to a campaign: a budget derived from a guess is how a campaign gets killed at 60% with nothing to show.

**Fidelity follows the mesh study** (`cfd-mesh-independence`): every campaign run uses the ONE production mesh
(the coarser mesh of the pair that agreed within the tolerance), so the campaign is single-fidelity and the final
result is run once on the finer mesh. A cheaper fidelity (a coarser mesh, a short run) is worth a multi-fidelity
schedule only when it DISAGREES with the production mesh beyond the tolerance; then screen on it and make the
claim on the production mesh. A cheaper fidelity that is not a mesh level (a short run) carries its reason in
`optimizer.fidelity_reason` (contract, copied into `plan.campaign`); `plancheck` row MESHFID checks it.

### 7. The anchor the evaluator must reproduce
Give the worker a **known answer** for at least one quantity, with its source, and the `tol_frac` you consider
reproducing it. The worker's first action is to check the evaluator against this. Without an anchor the campaign
cannot be verified, only believed.

## Is this ONE case or a SUITE? And is the suite ready?
This is the first question, before any of the seven decisions.

| What exists | Asked for | Plan |
|---|---|---|
| one **validated** case | best theta | MODE E, single-case - `campaign.suite` absent |
| a **validated suite** (N flows) | best theta | MODE E with `campaign.suite` inlined |
| **nothing yet**, N flows named | best theta | **PHASE 1 first** - see below |

A suite campaign scores every parameter set on **every train flow**, each with **its own reference**, so one
evaluation is M simulations. `campaign.suite` must be **inlined in the plan**, not given as a path: `plancheck`
reads the plan, and a path it cannot read is a suite nobody checked. Every entry needs `id`, `role`, a
`reference` for each objective quantity, and a **`validated_by`** naming the gate verdict that validated it.

### PHASE 1 / PHASE 2 - when the suite does not exist yet
Do **not** plan a campaign against cases that have not been built. Emit the phase structure explicitly:

* **PHASE 1 - build the suite.** N ordinary case tasks (MODE A/B/C as each flow warrants), one per flow, each with
  its own plan, gates and anchor. Specify for each: the flow, the Re/operating point, the reference and its source,
  and the anchor it must reproduce. Each completed case contributes one `suite.cases` entry with its
  `validated_by`. **This phase varies the PHYSICS; the campaign varies only NUMBERS** - they are different kinds of
  work, and conflating them is how a campaign ends up silently running over a broken case.
* **PHASE 2 - the campaign**, planned once PHASE 1's entries exist and carry their verdicts.

Say plainly in your report which phase this plan covers and what PHASE 2 will need. **A campaign over an
unvalidated suite is N wrong answers delivered confidently** - and with a suite it is worse than with one case,
because a bad flow is invisible in the aggregate.

### Tasks that need CFD **plus** a specialist — plan the phase chain
Any task whose deliverable is a **model learned from data**, not just coefficients tuned, needs the
machine_learning specialist alongside CFD. Any task whose deliverable needs a **search shaped** needs the
parameter_tuning specialist. Many need both. Each phase has a different owner and a different deliverable, and
getting the ORDER wrong wastes the whole compute budget — so plan the chain, don't discover it mid-run.

The general shape is always the same four questions:

```
DATA   who produces it?      an existing dataset / provided DNS-LES / a CFD campaign (MODE E)
MODEL  what is learned?      ML owns the form, the features and the protocol
USE    where does it go?     INSIDE the solver (embedded) or OUTSIDE it (analysis, surrogate)
CLAIM  what is being said?   embedded -> the a-posteriori coupled result
                             outside  -> the held-out metric
```

| Task shape | DATA | MODEL | USE | The CLAIM |
|---|---|---|---|---|
| Surrogate of a solver | a CFD campaign | f(inputs) -> QoI | outside | held-out error **and** a speedup that is EARNED after build cost |
| Corrective closure from reference data | provided DNS/LES | a correction term | **inside** | the a-posteriori coupled solve |
| Structure / equation discovery | DNS or a CFD campaign | a symbolic form | **inside** | a-posteriori, and the form actually USED |
| Field-inversion ML | an inversion campaign (search-shaped, CFD-run) | beta ≈ f(features) | **inside** | a-posteriori on flows held out from EVERY phase — see the four-phase note below |
| Detection / regime classification | CFD or reference fields | a classifier | outside | held-out metric, scored by FLOW |
| Surrogate-accelerated search | a CFD campaign | a cheap surrogate | inside the SEARCH loop | the final answer **re-checked at full fidelity** |

#### Field-inversion ML is FOUR phases, not three
The model modification comes **first** and is easy to leave out of a plan:

```
0. AUTHOR the beta-augmented closure   MODE D, ONCE. A stock kOmegaSST has no beta multiplier on
                                       production. The modified model must read its beta parameterisation
                                       at RUNTIME (cfd-code-modify / cfd-custom-turbulence-model).
1. INVERT                              MODE E over the suite. Parameters = the beta parameterisation.
2. LEARN beta ~ f(eta)                 ML consult shapes it; needs an (eta, beta) DATASET -- see below.
3. EMBED f + A-POSTERIORI              MODE D again, then run on flows held out from phases 1 AND 2.
```

**Without an adjoint, beta must be PARAMETERISED, and that changes the problem — not just the method.**
A derivative-free search (Bayesian ~20 dims, CMA-ES ~100) cannot touch one-unknown-per-cell (~10^4). So
beta is restricted to a basis of tens of coefficients. That is a legitimate and affordable method, but a
basis-restricted beta cannot represent the same discrepancy field an adjoint recovers, so the inferred beta
and the learned f differ from the published result. **Say so in the plan: it replicates the PROCEDURE, not
the numbers.** Claiming exact replication of an adjoint-based result from a basis-restricted inversion is the
claims-hygiene failure this system exists to prevent.

(Consequence for the gate: with `gradients: "none"` the optimizer's `gradient_check` is correctly not
demanded — derivative-free is unburdened. Declare `adjoint` only if one actually exists, because then the
check IS demanded and an unverified adjoint converges cleanly to the wrong place.)

**The (eta, beta) dataset is the step with no library support — do NOT hand-author field parsing.** Export
the cell-centre quantities with OpenFOAM's OWN function objects (`writeCellCentres`, a volume `sample`/`surfaces`
FO, or `postProcess -func ...`) to CSV, then read the CSV with the existing tooling. Hand-parsing
`volScalarField` files — ascii vs binary, uniform vs nonuniform internalField — is exactly the kind of fresh
numerics that produced every recurring correctness bug in this system. Record in the plan which FO exports
which quantity, and that the features are ones the solver can evaluate at RUN TIME (the ML consult's
`deployment_contract`) — a feature available only in post-processing makes the learned model undeployable.

#### The invariants, whatever the shape
1. **Producing the data is itself a CFD phase.** If it takes many runs it is a MODE E campaign and needs its own
   budget, anchor and failure policy — not an afterthought folded into "then we train a model".
2. **Split by independence unit, not by sample.** Flows and cases are independent; cells within one case are not.
   A split on cells inflates every metric and the model fails on the first unseen flow.
3. **If the model goes INSIDE the solver, a-priori is intermediate and a-posteriori is the claim.** An excellent
   a-priori fit with a coupled solve that degrades the QoI is the *normal* outcome, not a surprise. Plan the
   a-posteriori phase from the start, with the solver in the loop, and get the ML consult's
   `deployment_contract` **early** — a feature the solver cannot evaluate at run time makes the model
   undeployable, and that is discovered late, after the data campaign has been paid for.
4. **If it stays OUTSIDE, the claim is the held-out metric** — and for a surrogate the speedup must be EARNED:
   build cost amortized, break-even call count stated, error propagated into whatever used it.
5. **Held-out cases are held out from EVERY phase.** A flow used to generate training data is not a test flow,
   even if the model never saw its features directly. `test_peek:false` applies across the whole chain.

Frame each consult as **"shape this phase"**, never "do this work": both specialists are leaf advisers with no
compute. Record each consult's payload in the plan and cite it, so the judge can distinguish a decision that was
reasoned from one that was improvised.

## Acceptance criteria for a campaign
Pre-declare what success looks like, as always — but campaign-shaped:
* the anchor reproduced within the declared tolerance
* the objective improved on **train** by a stated margin, and the **test** result reported once
* the identifiability rung reached and recorded
* the failure rate stayed below a stated level (and what you will do if it does not)
* the chosen parameter set reported **with** its basin/restart evidence, not as "the optimum"
* for a SUITE: the anchor reproduced on **every** case, and `n_cases_used` reported per parameter set -
  one flow failing across all parameter sets is invisible in the objective under a `skip` policy

## The anchor you declare WILL be enforced
`gate.sh plancheck` checks you DECLARED an anchor; `gate.sh campaigncheck` checks the worker RAN it and it
passed, with the `tol_frac` recorded. So declare an anchor the evaluator can actually reproduce, and a
tolerance you can defend — not a generous one to be safe. For a SUITE, give an anchor for **every** case: a
broken ruler on one of ten flows is invisible in the aggregate objective.

## Related
`opt-objective-design` · `opt-problem-triage` (identifiability ladder) · `opt-method-select` (search method,
gradient check, multi-fidelity) · `opt-search-loop` (failure alarms, resume) · `cfd-campaign-lib` (what the worker
will call) · `cfd-evaluator-build` (how the worker executes this plan) · `hpc-run` (measured cost)

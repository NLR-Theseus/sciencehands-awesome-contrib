---
name: cfd-campaign-design
description: >
  Use when a task needs MANY evaluations of the SAME validated setup (a calibration, a coefficient search, an
  optimisation: MODE E) or a fixed sweep: decide sweep or campaign, plan the suite (PHASE 1) and the phase chain
  with the ML and tuning specialists, and PROMOTE the tuning agent's design contract into `plan.campaign`
  (`campaign_lib.py promote-contract`) so plancheck can gate it before anything is built. You never design the
  search yourself: with no contract on disk you plan the baseline and say the campaign follows. STAY IN LANE: you
  plan and record; cfd_worker executes the campaign via cfd-evaluator-build.
triggers: ["/cfd-campaign-design", "parametric study", "parameter sweep", "coefficient search", "optimize coefficients", "design a campaign", "sweep plan", "budget evaluations"]
version: 1.0.0
---
# cfd-campaign-design — plan the campaign, promote the contract, let plancheck gate it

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
You **plan and record**. You do not build the evaluator, write case directories, or submit jobs — the worker does
that via `cfd-evaluator-build`. The reason is structural: you have no compute and no FoamAgent, so you cannot test
an evaluator, and an untested evaluator is worse than none. Equally, the plan must exist *before* the build so
`plancheck` can gate it.

Nor do you design the search. The parameters and their sourced bounds, what is frozen, the objective, the screen
and identifiability, the method, the stop rules, the anchor and the failure policy are the parameter_tuning_agent's
decisions, delivered as `contracts/design.contract.json`. You copy them into the plan and check that the validated
base case can execute them; you never re-decide one.

## The campaign block comes from the contract
1. **No contract on disk** (`contracts/design.contract.json` beside the manifest): do not design one. Plan the
   baseline (BUILD/VALIDATE → BASELINE_DONE: the validated case, with its measured solve time and core count in
   `phases/baseline_result.json`) and state in the plan and in your report that the campaign is planned in a later
   PLAN delegation, once the lead holds the contract (`CONTRACT_RECEIVED`). Name what the consult will need: the
   validated case, the reference data with its source, the measured cost. The lead sends the request (a design
   consult is refused before the baseline phase exists) and decides who designs the search; you never fill the gap
   with a guessed design.
2. **A contract on disk** (the lead consumed it after `gate.sh contractcheck`): promote it, never retype it, on
   the cluster where the manifest lives, through `slurm_command`:
   `cd <STUDY_ROOT> && python3 tools/campaign_lib.py promote-contract run_manifest.json contracts/design.contract.json`
   It copies every key of the contract whole except its envelope (`schema`, `producer`, `identity_class`,
   `for_handoff`, `produced_at`), optional blocks such as `validation` too, records `contract` and `for_handoff`,
   keeps your own `suite` and `split`, and drops and names any other key an earlier draft left. Set the mode the
   same way (`python3 tools/campaign_lib.py manifest-merge run_manifest.json '{"plan": {"mode": "E"}}'`) if the
   plan does not say it yet.
3. **Check that the base case can execute it, and record what you checked.** You never change a contract value:
   - every parameter reaches the solver: a runtime-read entry (a model constant in `constant/momentumTransport`
     needs no code change), or a planned `cfd-code-modify` phase when it changes the model's equations;
   - the fidelities name meshes that exist: the search and the claim on the production mesh, `confirmation` on the
     finer mesh (`cfd-mesh-independence`; plancheck MESHFID);
   - the anchor's quantity is one the evaluator computes, at a fidelity it runs;
   - the budget fits: the budget stop rule × the population × the measured `solve_s_<fidelity>` in
     `phases/baseline_result.json`, against the allocation; size every wall limit to that measured cost
     (units × measured per-unit cost + margin), never to a habit.
   A contract that fails one of these goes back through the lead, with the reason, as a revised consult. A plan
   that re-decides a value fails plancheck `CAMPCONTRACT`.
4. **Run `gate.sh plancheck`** and fix every FAIL before the plan verdict: `CAMPCONTRACT` (plan against contract:
   parameters, bounds, stop rules, anchor, fidelities), `CAMPSTOPFID`, `MESHFID` and the other `CAMP*` rows.

## Is this ONE case or a SUITE? And is the suite ready?
This is the first question, before the campaign is planned.

| What exists | Asked for | Plan |
|---|---|---|
| one **validated** case | best theta | MODE E, single-case - `campaign.suite` absent |
| a **validated suite** (N flows) | best theta | MODE E with `campaign.suite` inlined |
| **nothing yet**, N flows named | best theta | **PHASE 1 first** - see below |

A suite campaign scores every parameter set on **every train flow**, each with **its own reference**, so one
evaluation is M simulations. `campaign.suite` must be **inlined in the plan**, not given as a path: `plancheck`
reads the plan, and a path it cannot read is a suite nobody checked. Every entry needs `id`, `role`, a
`reference` for each objective quantity, a **`base_case`** (the validated case directory the worker stages from)
and a **`validated_by`** naming the gate verdict that validated it (plancheck `CAMPSUITE` FAILs an entry that
lacks one of them).
With held-out flows also record `split` (`train`, `test`, `test_peek: false`; plancheck `CAMPSPLIT`). `suite` and
`split` are yours, built from PHASE 1's verdicts; `promote-contract` keeps them.

### PHASE 1 / PHASE 2 - when the suite does not exist yet
Do **not** plan a campaign against cases that have not been built. Emit the phase structure explicitly:

* **PHASE 1 - build the suite.** N ordinary case tasks (MODE A/B/C as each flow warrants), one per flow, each with
  its own plan, gates and anchor. Specify for each: the flow, the Re/operating point, the reference and its source,
  and the anchor it must reproduce. Each completed case contributes one `suite.cases` entry with its
  `base_case` and `validated_by`. **This phase varies the PHYSICS; the campaign varies only NUMBERS** - they are different kinds of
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
0. AUTHOR the beta-augmented closure   worker A3, ONCE. A stock kOmegaSST has no beta multiplier on
                                       production. The modified model must read its beta parameterisation
                                       at RUNTIME (cfd-code-modify / cfd-custom-turbulence-model).
1. INVERT                              MODE E over the suite. Parameters = the beta parameterisation.
2. LEARN beta ~ f(eta)                 ML consult shapes it; needs an (eta, beta) DATASET -- see below.
3. EMBED f + A-POSTERIORI              worker A3 again, then run on flows held out from phases 1 AND 2.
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
which quantity, and that the features are ones the solver can evaluate at RUN TIME (the model contract's
`deployment`) — a feature available only in post-processing makes the learned model undeployable.

#### The invariants, whatever the shape
1. **Producing the data is itself a CFD phase.** If it takes many runs it is a MODE E campaign and needs its own
   budget, anchor and failure policy — not an afterthought folded into "then we train a model".
2. **Split by independence unit, not by sample.** Flows and cases are independent; cells within one case are not.
   A split on cells inflates every metric and the model fails on the first unseen flow.
3. **If the model goes INSIDE the solver, a-priori is intermediate and a-posteriori is the claim.** An excellent
   a-priori fit with a coupled solve that degrades the QoI is the *normal* outcome, not a surprise. Plan the
   a-posteriori phase from the start, with the solver in the loop, and get the model contract's
   `deployment` **early** — a feature the solver cannot evaluate at run time makes the model
   undeployable, and that is discovered late, after the data campaign has been paid for.
4. **If it stays OUTSIDE, the claim is the held-out metric** — and for a surrogate the speedup must be EARNED:
   build cost amortized, break-even call count stated, error propagated into whatever used it.
5. **Held-out cases are held out from EVERY phase.** A flow used to generate training data is not a test flow,
   even if the model never saw its features directly. `test_peek:false` applies across the whole chain.

Each specialist's deliverable is a file on disk, never chat: the tuning agent's `contracts/design.contract.json`
(promoted into `plan.campaign`, which records its path), the ML agent's `contracts/model.contract.json` (never
promoted: the lead takes it through MODEL_TRAIN and APOSTERIORI, spec §9 shape 5), or a piece it ran itself and
handed back with its manifest. The record keeps each file, so the judge can tell a decision that was reasoned
from one that was improvised.

## Acceptance criteria for a campaign
Pre-declare what success looks like, as always — but campaign-shaped:
* the anchor reproduced within the declared tolerance
* the objective improved on **train** by a stated margin, and the **test** result reported once
* the identifiability rung reached and recorded
* the failure rate stayed below a stated level (and what you will do if it does not)
* the chosen parameter set reported **with** its basin/restart evidence, not as "the optimum"
* for a SUITE: the anchor reproduced on **every** case, and `n_cases_used` reported per parameter set -
  one flow failing across all parameter sets is invisible in the objective under a `skip` policy

## The anchor WILL be enforced
The anchor is the contract's. `gate.sh plancheck` checks it is declared; `gate.sh campaigncheck` checks the worker
RAN it and it passed, with the `tol_frac` recorded. If the evaluator cannot reproduce it (step 3), send it back; do
not loosen it. For a SUITE, every case also carries its own PHASE 1 validation (`validated_by`): a broken ruler on
one of ten flows is invisible in the aggregate objective.

## Related
`cfd-campaign-lib` (`promote-contract`; the loop the worker will call) · `cfd-evaluator-build` (how the worker
executes this plan) · `cfd-mesh-independence` (the production and finer meshes the fidelities name) ·
`cfd-study-record` (the contracts, the states, `phases/baseline_result.json`). The search itself is the tuning
agent's `opt-objective-design`, `opt-problem-triage`, `opt-method-select` and `opt-search-loop`, not in your pack:
their decisions reach you in the contract.

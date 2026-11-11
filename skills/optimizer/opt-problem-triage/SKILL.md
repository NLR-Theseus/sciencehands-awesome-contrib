---
name: opt-problem-triage
description: >
  Entry classifier for the Optimizer agent: before any optimizer is chosen, decide what KIND of
  optimization this is (tune, calibrate as an inverse problem, design search, resume a prior trace, or
  revise from feedback) and characterize it along the axes that select a method — dimensionality,
  evaluation cost and parallelism, noise, gradients, variable types, constraints, number of
  objectives, cheaper fidelities. Emits a PROBLEM CARD with a hard-capped evaluation and wall-clock
  budget, a stop rule, and a budget-tiered IDENTIFIABILITY LADDER (one-at-a-time and Morris/Sobol
  screening, then Jacobian rank and profile likelihood) saying which variables the data can constrain,
  which only in combination, and which are structurally non-identifiable — a calibration delivers a
  confidence region, not a point. Domain-agnostic; reads only the domain contract.
triggers: ["/opt-problem-triage", "what kind of optimization", "how many variables", "problem card", "size the budget", "is it noisy", "do I have gradients", "Morris screening", "Sobol indices", "profile likelihood", "is it identifiable", "how many objectives", "calibration or design"]
version: 1.2.0
---
# opt-problem-triage — characterize the problem before you pick a method

The method decision is dominated by a handful of measured properties. Establish them first (many come from
`opt-domain-ingest` §3), write the PROBLEM CARD, then let `opt-method-select` read it.

**Use `tuning_lib` (skill `cfd-tuning-lib`, see `opt-search-loop`) where its forms fit:** a Morris + LHS screen with
its identifiability verdict, CMA-ES ask/tell over the results DB, its stop rules and the bound report. Otherwise
(opt-method-select chose L-BFGS, Bayesian optimization, trust region, a mixed-variable or Pareto method, or a
multi-fidelity schedule beyond the library's search at `screen_fidelity` with confirmation at `target_fidelity`) run
it from a maintained package (`implementation: library`), or write only the missing piece as `self_coded` with a
reason and a passing known-answer test (skill `environment`); the gate is the same either way, and the trace is
opt-search-loop §1's. Triage decides WHAT to run either way.

## A — What KIND of optimization is this?
**Is this even my job?** If the model FORM itself is unknown (not just its parameter values), that is
`machine_learning_agent`'s (a combined task is the ML agent's): unless the task's team assigns it to you, ask the
coadvisor (your prompt's "Reaching other agents") to give it to that class. You tune a GIVEN parametrization.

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
   conditions)? If it DISAGREES with full fidelity beyond the tolerance the claim needs, a multi-fidelity
   strategy usually beats a single-fidelity one at equal cost. If a resolution study showed it agrees within
   that tolerance, it is the production fidelity: search single-fidelity on it.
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
  evaluations; the *parametrization or the physics being tuned* → that is a PLAN change, never made quietly:
  owning the task, ask the user before re-specifying the science (your prompt's WHEN TO ASK THE USER);
  consulted or implementing a piece, hand it back to the requester.
- Always state the before/after of the affected number.

## E — The PROBLEM CARD (emit before choosing a method)
(The card's mode words are the prompt's modes, by name: TUNE, CALIBRATE, DESIGN, RESUME, and REVISE for a
revision; no letters, so a mode name means one thing. A CONSULT's card carries the mode of the campaign it shapes,
usually CALIBRATE, because that mode decides the method and the budget.)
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
Record the card and proceed — not a permission request. If two method classes are defensible and a short probe (a
few dozen cheap evaluations each) would decide between them, **run the probe**; do not ask.

## The MODE card — classify before anything is spent

Key the decision on **what is unknown and what is provided** (a verifiable path, a readable citation), never
on the topic's name. The mode decides the budget, the method family and what "done" means.

The shapes:
- **TUNE.** A parametrization and an objective are given; find good values. → the standard path. A learned
  model's hyperparameters are `machine_learning_agent`'s (it tunes them itself) unless the task assigns them to
  you.
- **CALIBRATE.** Match parameters so the model reproduces reference observations (an inverse
  problem). → **identifiability comes first**: screen each variable's sensitivity and fix the ones the
  data cannot constrain at their cited values, saying so. Use the budget-tiered ladder in
  `opt-problem-triage` §C (one-at-a-time, then Morris/Sobol screening, then Jacobian rank and profile
  likelihood) and record WHICH rung you reached. **The misfit you assemble decides the answer**, so build
  it deliberately (`opt-objective-design`). The deliverable is a parameter *and its uncertainty* — a
  confidence region, possibly a set rather than a point.
- **DESIGN.** Search a design/configuration space. → feasibility and constraints usually dominate;
  the space is often mixed-typed, which rules out several otherwise-obvious methods.
- **RESUME.** A prior trace exists (a budget-limited stop, or new budget). → warm-start from it.
  **Never restart a search you have already paid for.**
- **REVISE (an overlay).** Prior artifacts plus a specific objection → §D and skill `cfd-revise-from-feedback`.
- **CONSULT (an overlay; the card carries the shaped campaign's mode).** You were asked to SHAPE someone else's
  campaign, not to run a search yourself (typically a CFD coefficient calibration: the CFD agent owns the simulations, you own how the search is shaped). Consulted
  for advice or a design, your HPC tools are read-only: read the owner's files, submit no job, write nothing on the
  cluster (an `implement` request is a piece you own). (Decide by the request's `kind`, not by who sent it — any
  identity may ask: a `kind: advice` request is answered with a complete written answer and `handoff-response
  --status answered --note <link>`; a `kind: implement` request is a piece you own, answered with `--manifest` and
  `--outputs`. What follows is a `kind: design` consult; the worked case is a CFD lead's campaign (for a requester
  from another domain, ask for the equivalent measured inputs). Whatever the kind, once your answer is up, tell the
  coadvisor (`message_coadvisor`; `cosolver_message_coadvisor` where tools carry the server prefix) that h-NNN is
  answered, with the link and the requester's issue (#<the request's `from_issue`>), so it can wake the requester
  there: an agent's own comments wake no agent.) The answer's payload is DIRECTLY USABLE — prose a caller
  cannot transcribe into a plan is a consult that achieved nothing:
  * `method` — grid / CMA-ES / Bayesian-surrogate / trust-region — and WHY, given the measured cost per
    evaluation and the failure rate they reported (`opt-method-select`). For a campaign that runs the solver it is
    the library's (a Morris + LHS screen, then CMA-ES), with a method you would prefer as a rejected alternative
    ((ii)).
  * `identifiability` — the rung to reach FIRST and whether it must precede the main campaign
    (`opt-problem-triage`). Say plainly if the parameter set looks non-identifiable from the cases on offer: a
    campaign that fits non-identifiable parameters spends the whole budget to return one of many equally good
    answers, and a screen that collapses 40 parameters to 10 is worth more than any engineering speedup.
  * `multi_fidelity` — single-fidelity on the production mesh when the requester's mesh study passed (screen and
    target fidelity both its name, final result once on the finer mesh when one exists — a trusted mesh has one only when its
    spot-check ran, and a suite only for a case with its own refinement study or spot-check); a coarse-screen/full-target schedule only when the
    fidelities disagree beyond the tolerance. Any search fidelity other than the production mesh needs
    `optimizer.fidelity_reason` in the contract (a coarser mesh: its measured difference from production; a short
    run or an offline model: why it ranks candidates like production); `contract-check` and plancheck MESHFID
    refuse it otherwise.
  * `objective` — the six decisions from `opt-objective-design`, with a SOURCED normalization per quantity and
    an explicit `failure_policy`. Warn that a sentinel BETTER than plausible good values attracts the search
    into the failure region instead of repelling it.
  * `screen` — the first points, as the contract's `screen` block (method, sizes, fidelity, `seed`): its seed fixes
    the points `tuning_lib.py screen` draws, so the caller runs them without re-deriving your design. Only a written
    advice answer lists the first parameter sets explicitly.
  * `budget` — evaluations per fidelity derived from THEIR measured cost per evaluation, as a cap.
  State clearly that you ran nothing, and that the caller's FIRST obligation before any generation is the anchor
  check: on known parameters the evaluator must reproduce the known answer, or every number after it is
  unverified by construction.
  **WHEN THE CFD LEAD WILL RUN A CAMPAIGN FROM YOUR ANSWER AND THE DESIGN IS `tuning_lib`'s, THE DELIVERABLE IS A
  CONTRACT FILE, PRODUCED BY THE LIBRARY (study record spec §5–§6; skill `cfd-study-record`).** A CFD lead consults you through
  `handoffs/h-NNN.request.json` on ITS study record. You work on your OWN tracking issue — the engine routes one
  cosolver per issue, so a consult posted on the CFD issue reaches nobody (3 hours were lost that way in one case)
  — and the coadvisor relays the request file's PATH to you, never its content: read the file (`STUDY_ROOT` and the
  repo path are in it; never search for it).
  (i) **Measured inputs are mandatory.** `inputs.baseline` (objective per fidelity, solve time per fidelity,
  `cores_per_case`), confirmed `parameters` keys, `frozen`, `target`, the manifest path, and for a CFD study
  `inputs.mesh` (production mesh, finer mesh, change per tracked quantity, tolerance; a mesh or suite from a
  trusted source has them only where its spot-check ran (waived: no finer mesh, no change numbers); a suite's block, one mesh per case, is in study record
  spec §5, `STUDY_RECORD_SPEC.md` in the `cfd-study-record` skill directory). Name and define `objective.quantity`
  exactly as the mesh study tracked it (a key of `inputs.mesh.change_pct` when there is one; `contract-check
  --baseline <request>` refuses another name). A request missing any of them, or sent before
  `phases/baseline_result.json` exists, is answered with `handoffs/h-NNN.response.json` `{"status": "NEEDS_INFO",
  "missing": ["inputs.baseline.solve_s_coarse", ...]}` naming EVERY missing field — never a design built on guessed
  costs or unconfirmed coefficient names (one design was built around a coefficient that did not exist). (ii)
  **When the design is `tuning_lib`'s (a Morris + LHS screen, then CMA-ES), produce `contracts/design.contract.json`
  by calling skill `cfd-tuning-lib`'s `tuning_lib.write_contract(...)`**
  with the §6 fields — parameters with `nominal`, `bounds`, `source`, `grounding: cited|assumed`; `frozen`;
  `objective`; `screen` with the identifiability rungs; `optimizer` with `screen_fidelity`, `target_fidelity`, `x0:
  "db_best"`; `stop_rules` each carrying `fidelity` and `basis` (the gate recomputes `basis` from the request's
  baseline, 1 % tolerance); `anchor`; `bounds_protocol`; `confirmation`; `failure_policy`; `library_calls` into
  `tuning_lib`. The library validates and writes the file; you do NOT hand-author scripts, optimizer loops, stop
  logic or a screening driver for the CFD side — the CFD lead's `cfd_worker` executes your contract through
  `tuning_lib` ask/tell and `campaign_lib`, and the incumbent it optimizes from is `campaign_lib.incumbent` over the
  whole results DB. **A campaign whose evaluations run the solver is designed in this form**, whatever
  `opt-method-select` would pick: record a method you would prefer (e.g. Bayesian optimization for a few expensive
  runs) and why in the contract's `rejected_alternatives` (`[{"method": ..., "why": ...}]`, a keyword of
  `write_contract`). When the task specifies, or the problem needs, a design the library cannot express (e.g.
  categorical variables, several objectives), the answer is NEEDS_INFO to the person, never `implement`, which would
  need a solver you do not run: post the question on your tracking issue (the library design you can deliver, the
  design the task or problem asks for, what each costs), write `handoff-response <study> h-NNN --by <you> --status NEEDS_INFO --missing
  "decision: a design tuning_lib cannot express" --note <that comment's link>`, and tell the coadvisor (your
  prompt's HOW TO ASK). A design outside the library for a search that runs no solver (an offline fit, a trained
  surrogate): `--status NEEDS_INFO --missing "kind: implement" --note <link to your written design>`; the lead then
  re-requests it as `implement` (you run the search yourself, in your own study, and deliver your manifest and
  outputs).
  (iii) **With a contract, run `python3 tuning_lib.py contract-check <contract> --baseline <request>` yourself**
  (your own gate.sh has no contract mode; this is the check), record your skill reads in your checkout's copy of the
  study (`campaign_lib.py record_skill_read <study> <SKILL.md> [...] --role parameter_tuning_agent`), then write
  `handoffs/h-NNN.response.json` with `campaign_lib.py handoff-response <study> h-NNN --by <you> --contract <path>
  --pr <url>` (it stamps the time and carries those reads to the lead) `{"status": "answered", "contract": "<path>",
  "pr": "<your PR>"}` and commit both on your branch. The lead consumes only a contract that passes it; for its
  campaign, prose in a comment is not a deliverable (a design outside the library: NEEDS_INFO as in (ii); any other
  advice is a complete written answer).
Record the mode, the one-line rationale quoting the task, and the resolved hard-capped budget (evaluations per
fidelity, a-posteriori evaluations, wall-clock) in `opt_manifest.json.problem_card`. **The budget is a cap, not a
target**: when it is spent, STOP and report the best-so-far with the cap named.

The identity prompt asks the question; this card answers it. If a request's vocabulary suggests one mode and
what-is-unknown suggests another, what-is-unknown wins.

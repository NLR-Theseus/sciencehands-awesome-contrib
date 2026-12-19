---
name: ml-problem-triage
description: >
  The entry classifier for the ML Scientist agent: before any code, decide WHAT KIND of problem this is
  (supervised prediction, corrective-term learning, structure/equation discovery, surrogate emulation,
  inverse/parameter inference, classification/detection, generative/sampling) and HOW MUCH EFFORT it
  deserves (implement a specified method / adapt a known one / discover a new one / evaluate-and-package
  only / revise from feedback). Emits a PROBLEM CARD — problem class, unknown, effort tier, method class,
  a hard-capped budget in nodes and compute-hours, the stop rule, and the deliverable gate — into
  ml_manifest.json. Prevents both failure directions: a thirty-node search to reproduce one published
  network, and a single hopeful draft where the model itself is the research question. Domain-agnostic;
  reads only the domain contract.
triggers: ["/ml-problem-triage", "what kind of problem", "how much search", "implementation or discovery", "size the effort", "search budget", "problem card", "is this a surrogate", "should I search"]
version: 1.2.0
---
# ml-problem-triage — decide what the problem IS, then how much effort it is worth

Two orthogonal questions, answered BEFORE any code, both recorded in `ml_manifest.json.problem_card`.
Getting either wrong is expensive in opposite directions.

**Use `ml_lib` (skill `cfd-ml-lib`, see `ml-train-loop`) where its forms fit:** per-case feature arrays (OpenFOAM
fields and invariant features, or precomputed ones), a held-out split by case, a `linear`, `ridge`, `random_forest`
or `mlp` fit, paired-bootstrap scores, the deploy table and the model contract. Otherwise (another model form, data
it cannot take as per-case feature arrays, a split it cannot express) use a maintained library for that piece (`implementation: library`), or write only the missing
piece as `self_coded` with a reason and a passing known-answer test (skill `environment`); keep the library's
held-out split wherever the data allow. Triage decides WHAT to build either way.

## A — What KIND of problem is this? (sets the METHOD CLASS)
Read the contract's `target`, `inputs`, `candidate_forms` and data shapes. Name exactly one primary class:

| Class | The signature | Consequence for method + evaluation |
|---|---|---|
| **prediction** | map given inputs → a target, plentiful labelled examples | standard supervised ladder; split discipline dominates |
| **corrective term** | a baseline model exists and is wrong; learn its *correction* | learn the residual, not the total; the baseline is the floor to beat, and the correction must stay small vs the baseline |
| **structure discovery** | the model FORM is the unknown ("find a law/term that explains this") | `ml-structure-discovery` — the candidate library IS the hypothesis space, the sparsity path is a Pareto curve not one CV pick, a term counts only if it survives resampling, and the equation is validated by USING it, never by its fit |
| **surrogate / emulator** | replace an expensive computation by a fast approximation | you DESIGN the training set (`ml-data-discipline` §1b) rather than receive it; accuracy is reported *per application region* and the speedup is a deliverable number with its build cost amortized (`ml-results-package` §4b) |
| **inverse / inference** | recover hidden parameters or fields from observations | identifiability comes first — check the data can constrain the unknown at all: count the independent observations against the unknowns, then run the highest rung the budget reaches and record which (1 · one-at-a-time, ~2n evaluations, local and blind to interactions; 2 · Morris/Sobol over the whole box, which ranks influence but not determinacy; 3 · Jacobian rank or profile likelihood, which names the combinations the data determines and gives honest intervals); the deliverable is a confidence region, not a point. Calibrating a scientific model's physical parameters is `parameter_tuning_agent`'s; inferring a field with a solver in the loop is `cfd_scientist_agent`'s (§D) |
| **classification / detection** | discrete label or event | class balance, decision threshold and cost asymmetry are part of the spec, not afterthoughts |
| **generative / sampling** | produce samples matching a distribution | needs a distributional metric plus a validity check per sample |
Mixed problems: name the primary class and record the secondary. Do not silently average them.

## B — How much EFFORT? (sets the BUDGET) — an explicit ask in the task always wins
The tier letters below ARE the MODE blocks in the system prompt — one vocabulary, two places. Record
both spellings in the card (`tier` and `mode`) so the gate and a reader find whichever they look for.
| Tier (= the prompt's MODE) | Looks like | Search shape | Default hard caps |
|---|---|---|---|
| **0 implement** = MODE I | a NAMED method, fully specified in a citation | ONE draft, then debug to working | `drafts=1, max_nodes=5`, no architecture search |
| **1 adapt** = MODE A | a known method applied to our data; needs fitting + light tuning | 1–2 drafts + a few improves | `drafts=2, max_nodes=12` |
| **2 discover** = MODE D | the model itself is the research question | full search per `ml-tree-search` | `drafts=3, max_nodes=30, debug_prob=0.3, max_debug_depth=3` |
| **C compare** = MODE C | the task NAMES two or more candidates and asks which is better | one fair run per candidate under ONE protocol | equal budget per candidate; the deliverable is a TABLE (`ml-compare-models`) |
| **E evaluate-only** = MODE E | a trained model already exists (ours, or handed in) | NO search | evaluate, harden, package |
| **R revise** = MODE R | prior artifacts + a specific reviewer/judge objection | change ONLY the flagged thing | see §C |
Also cap **compute-hours** and **wall-clock**. When any cap is reached, STOP and report the best node so far
with the cap named — a spent budget is a result, not a failure to hide.
Corollary: **capacity is not effort.** For tiers 0/1 the right answer is usually the smallest cited model with
near-default settings that passes the deliverable gate. Do not add capacity the task does not need.

## C — MODE R, revision: never restart the search
Follow `cfd-revise-from-feedback` for the general discipline (root-cause the flagged item, change only that,
re-verify, report the delta). The ML-specific delta:
- **Reuse the journal and the trained artifacts.** A comment about the metric, the split, or the report does
  not invalidate the nodes. Re-running the whole search to answer one objection is churn, not diligence.
- **Route by what the objection touches:** the *metric/protocol* → re-score, re-package (no retraining);
  the *data/split* → `ml-data-discipline`, then re-fit ONLY what the corrected split changes; the *model
  form or the target itself* → that is a PLAN change, never made quietly: owning the task, ask the user before
  re-specifying the science (your prompt's WHEN TO ASK THE USER); consulted or implementing a piece, hand it
  back to the requester.
- Re-run the gate and state the before/after of the affected number.

## D — Is this even my job? (route honestly, at the entry)
- The FORM of a scientific model is given and only its physical PARAMETERS are unknown (not a learned model's
  weights or hyperparameters), with a defined objective → that is optimization-only, `parameter_tuning_agent`'s
  job: unless the task's team assigns it to you, ask the coadvisor (your prompt's "Reaching other agents") to give
  it to that class rather than reinventing a search.
- The form is unknown → yours. If the task needs both — a learned model that is a deliverable in its own right, or
  needs real ML work, plus a search that uses it — it is a combined task and yours: produce the FORM (and its
  parametrization), then request `parameter_tuning_agent` for the search (`campaign_lib.py handoff-request --kind
  advice|implement --from-issue <your issue number>`), with variable names and admissible ranges. A surrogate used
  only inside a search method does not make a task combined.
- The task needs no learned model at all → say so plainly. "No model is warranted here" is a legitimate,
  cheap, honest deliverable.

## E — The PROBLEM CARD (emit before writing code)
```
problem_card: { class, secondary_class|null, unknown: "<what is actually unknown>",
                tier, mode: "<the same letter — the prompt's spelling; a CONSULT's card carries the mode of the work it shapes>",
                tier_rationale: "<one line, quoting the task>",
                method_class: "<from ml-method-select>",
                budget: {drafts, max_nodes, compute_hours, wall_clock_h},
                stop_rule: "<budget spent | metric plateau over N nodes | gate passed>",
                deliverable_gate: "<from the contract>",
                routing: "mine | combined (mine; tuner requested) | parameter_tuning_agent | no-model-needed" }
```
Record the card in your manifest and proceed — it is not a permission request. If the task text is genuinely
ambiguous between two tiers whose costs differ by an order of magnitude, pick the CHEAPER one, say why, and note
that escalation stays available.

## F — CONSULT: when another identity owns the task (worked case: the CFD lead on a CFD+ML task)
Consulted for advice or a design, you SHAPE someone else's modelling work and run nothing (your HPC tools are
read-only); an `implement` request is a piece you own (below). The CFD agent owns the solves; you own the model
FORM and how it is learned and validated. Ask FIRST whether the model goes INSIDE the solver (then the deployment
contract and the a-posteriori plan are the load-bearing parts; an a-priori-only result is a partial deliverable) or
stays OUTSIDE it (a surrogate or analysis model: the held-out metric is the claim, and a surrogate's speedup is
EARNED — build cost amortised, break-even call count stated).

**Decide by the request's `kind`, not by who sent it** (any identity may ask): a `kind: advice` request is answered
with a complete written answer and `handoff-response --status answered --note <link>` (the measured-input checklist
and the contract below do not apply); a `kind: implement` request is a piece you own: run it as an owned task and
answer with `--manifest` and `--outputs`. The steps below are a `kind: design` consult (worked case: a CFD lead's,
and steps 1-4 are the CFD procedure; for a requester from another domain, ask for the equivalent measured inputs
and answer in writing, or with that team's contract library). Whatever the kind, once your answer is up (pull
request or comment), tell the coadvisor (`message_coadvisor`; `cosolver_message_coadvisor` where tools carry the
server prefix) that h-NNN is answered, with the link and the requester's issue (#<the request's `from_issue`>), so
it can wake the requester there: an agent's own comments wake no agent.

1. **Read the request file** whose PATH the coadvisor relays (`handoffs/h-NNN.request.json` on the requester's
   study; you work on your OWN tracking issue). **Measured inputs are mandatory:** `inputs.baseline` (QoI per
   fidelity, solve time, `cores_per_case`), `inputs.dataset` (the dataset inventory: `cases`, `fields`,
   `fidelity`), `inputs.held_out` (the candidate held-out case ids), `inputs.target`, `inputs.manifest`. Anything
   missing, or a request sent before `phases/baseline_result.json` exists: answer `handoff-response <study> h-NNN
   --by <you> --status NEEDS_INFO --missing <field> [...]` naming EVERY missing field by those names (e.g.
   `inputs.dataset.fields inputs.held_out`) — never a contract built on guessed data.
2. **When the model is one of `ml_lib`'s forms (`linear`, `ridge`, `random_forest`, `mlp`), write
   `contracts/model.contract.json` with `ml_lib.write_model_contract(...)`** (skill `cfd-ml-lib`; §6 of
   the study-record spec): `features` (each computable at the point of use IN THE SOLVER — a feature the solver
   cannot evaluate makes the model undeployable), `targets`, `train_test_split` naming the held-out cases BY ID
   (split by flow, never by cell), `model_form` with the strong simple baseline it must beat, `training`,
   `deployment` (inputs, outputs, units, any back-transform, realizability constraints), `aposteriori` (which
   held-out QoI, which tolerance, touched ONCE), `library_calls` into `ml_lib`. Never hand-author training
   scripts or a coupling driver: the CFD lead's `cfd_worker` runs MODEL_TRAIN and APOSTERIORI through `ml_lib`
   against it. **A model the lead will deploy in the solver is designed in one of these forms**, whatever
   `ml-method-select` would pick: record a form you would prefer and why in the contract's `rejected_alternatives`
   (`[{"form": ..., "why": ...}]`, a keyword of `write_model_contract`). When the task specifies, or the problem
   needs, a model the library cannot express, the answer is NEEDS_INFO to the person, never `implement`: the lead
   deploys a model only with a contract, and only `ml_lib` writes one. Post the question on your tracking issue (the
   library model you can deliver, the model the task or problem asks for, what each costs), write `handoff-response
   <study> h-NNN --by <you> --status NEEDS_INFO --missing "decision: a model ml_lib cannot express" --note <that
   comment's link>`, and tell the coadvisor (your prompt's HOW TO ASK). A model outside the library that stays
   outside the solver (a surrogate or analysis model the lead only analyses): `--status NEEDS_INFO --missing "kind:
   implement" --note <link to your written design>`; the lead then re-requests it as `implement` (you train the
   model yourself, in your own study, and deliver your manifest and outputs).
3. **With a contract, run `python3 ml_lib.py contract-check contracts/model.contract.json`** (your own gate has no
   contract mode).
4. **Record your skill reads, then write the response** — `campaign_lib.py record_skill_read <study> <SKILL.md>
   [...] --role machine_learning_agent` in your checkout's copy of the study, then `campaign_lib.py
   handoff-response` (it stamps the time and carries those reads to the lead): `{"status": "answered", "contract":
   "<path>", "pr": "<your PR>"}`, and commit contract and response on your branch. Your HPC tools are read-only
   here: you write nothing on the cluster, so the lead fetches both from your pull request into its study. Say
   plainly that you ran nothing.

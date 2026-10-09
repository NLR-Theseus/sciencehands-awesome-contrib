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

**The split, the fit and the metric are library calls** (skill `cfd-ml-lib`, see `ml-train-loop`): triage decides
WHAT to build; the library builds it.

## A — What KIND of problem is this? (sets the METHOD CLASS)
Read the contract's `target`, `inputs`, `candidate_forms` and data shapes. Name exactly one primary class:

| Class | The signature | Consequence for method + evaluation |
|---|---|---|
| **prediction** | map given inputs → a target, plentiful labelled examples | standard supervised ladder; split discipline dominates |
| **corrective term** | a baseline model exists and is wrong; learn its *correction* | learn the residual, not the total; the baseline is the floor to beat, and the correction must stay small vs the baseline |
| **structure discovery** | the model FORM is the unknown ("find a law/term that explains this") | `ml-structure-discovery` — the candidate library IS the hypothesis space, the sparsity path is a Pareto curve not one CV pick, a term counts only if it survives resampling, and the equation is validated by USING it, never by its fit |
| **surrogate / emulator** | replace an expensive computation by a fast approximation | you DESIGN the training set (`ml-data-discipline` §1b) rather than receive it; accuracy is reported *per application region* and the speedup is a deliverable number with its build cost amortized (`ml-results-package` §4b) |
| **inverse / inference** | recover hidden parameters or fields from observations | identifiability comes first — check the data can constrain the unknown at all, using the budget-tiered ladder in `opt-problem-triage` §C (one-at-a-time → Morris/Sobol → Jacobian rank + profile likelihood); the deliverable is a confidence region, not a point. Often an `optimizer` job; see §D |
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
| **R revise** = OVERLAY R | prior artifacts + a specific reviewer/judge objection | change ONLY the flagged thing | see §C |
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
  form or the target itself* → that is a PLAN change: hand back for re-planning rather than quietly
  re-specifying the science.
- Re-run the gate and state the before/after of the affected number.

## D — Is this even my job? (route honestly, at the entry)
- The model FORM is given and only its PARAMETERS are unknown, with a defined objective → that is the
  **optimizer** agent's job. Say so and hand back rather than reinventing a search.
- The form is unknown → yours. If the plan calls for both, produce the FORM (and its parametrization) and
  state explicitly what the optimizer should then tune, with variable names and admissible ranges.
- The task needs no learned model at all → say so plainly. "No model is warranted here" is a legitimate,
  cheap, honest deliverable.

## E — The PROBLEM CARD (emit before writing code)
```
problem_card: { class, secondary_class|null, unknown: "<what is actually unknown>",
                tier, mode: "<the same letter — the prompt's spelling>",
                tier_rationale: "<one line, quoting the task>",
                method_class: "<from ml-method-select>",
                budget: {drafts, max_nodes, compute_hours, wall_clock_h},
                stop_rule: "<budget spent | metric plateau over N nodes | gate passed>",
                deliverable_gate: "<from the contract>",
                routing: "mine | optimizer | no-model-needed" }
```
Announce the card in your first report and proceed — it is an FYI, not a permission request. If the task
text is genuinely ambiguous between two tiers whose costs differ by an order of magnitude, pick the
CHEAPER one, say why, and note that escalation stays available.

## F — CONSULT: when another identity owns the task (the CFD lead on a CFD+ML task)
You SHAPE someone else's modelling work; you run nothing (no solver, no cluster). The CFD agent owns the solves;
you own the model FORM and how it is learned and validated. Ask FIRST whether the model goes INSIDE the solver
(then the deployment contract and the a-posteriori plan are the load-bearing parts; an a-priori-only result is a
partial deliverable) or stays OUTSIDE it (a surrogate or analysis model: the held-out metric is the claim, and a
surrogate's speedup is EARNED — build cost amortised, break-even call count stated).

1. **Read the request file** whose PATH the coadvisor relays (`handoffs/h-NNN.request.json` on the requester's
   study; you work on your OWN tracking issue). **Measured inputs are mandatory:** `inputs.baseline` (QoI per
   fidelity, solve time, `cores_per_case`), the dataset inventory (cases, fields, fidelity), the candidate
   held-out case ids, `target`, the manifest path. Anything missing, or a request sent before
   `phases/baseline_result.json` exists: answer `{"status": "NEEDS_INFO", "missing": [...]}` naming EVERY missing
   field — never a contract built on guessed data.
2. **Write `contracts/model.contract.json` with `ml_lib.write_model_contract(...)`** (skill `cfd-ml-lib`; §6 of
   the study-record spec): `features` (each computable at the point of use IN THE SOLVER — a feature the solver
   cannot evaluate makes the model undeployable), `targets`, `train_test_split` naming the held-out cases BY ID
   (split by flow, never by cell), `model_form` with the strong simple baseline it must beat, `training`,
   `deployment` (inputs, outputs, units, any back-transform, realizability constraints), `aposteriori` (which
   held-out QoI, which tolerance, touched ONCE), `library_calls` into `ml_lib`. Never hand-author training
   scripts or a coupling driver: the cfd_worker runs MODEL_TRAIN and APOSTERIORI through `ml_lib` against it.
3. **Run `python3 ml_lib.py contract-check contracts/model.contract.json`** (your own gate has no contract mode).
4. **Write the response** with `campaign_lib.py handoff-response` (it stamps the time): `{"status": "answered",
   "contract": "<path>", "pr": "<your PR>"}`, and commit contract and response on your branch. You have no cluster
   access: the lead fetches both from your pull request into its study. Say plainly that you ran nothing.

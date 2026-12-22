---
name: opt-domain-ingest
description: >
  Use this when the Optimizer starts a task (STEP 0): become domain-aware by building the DOMAIN CONTRACT from the
  task, the literature review and the provided objective code and data — the agent has NO hardwired domain. Fills the
  contract slots (objective and direction, decision variables with types, bounds and transforms, initial point and
  priors, constraints including hidden ones, the cheap search objective and cheaper fidelities, noise and evaluation
  cost, operating conditions, deliverable gate and validation depth, reference yardstick, resources), acquires what
  the task points at as LOCAL paths, and records it in opt_manifest.json.domain so every other skill reads the
  CONTRACT and never a domain name. Reads the ml_scientist hand-off block as the starting contract when present —
  verified, not trusted; its split is binding. Also holds the template for AUTHORING a new opt-domain-<x> pack.
triggers: ["/opt-domain-ingest", "ground the optimizer", "domain contract", "what are the variables", "what are the bounds", "no domain skill", "standalone optimization", "new domain pack", "what is the objective", "hand-off block", "continuing ml_scientist work", "coupling notes"]
version: 2.2.0
---
# opt-domain-ingest — become domain-aware for ANY optimization, from the task + literature + objective

Run FIRST, before choosing a method. The output is the **DOMAIN CONTRACT** — the only thing the other skills
read. They never mention a science by name; they read contract slots.

## 1 — Fill the DOMAIN CONTRACT (every slot, for ANY domain)

| Slot | What it is | Source (priority order) |
|---|---|---|
| `objective` | what is being optimized, its UNITS, and the direction (min/max). Where it is BUILT from reference data rather than given, design it deliberately — `opt-objective-design` | task → literature |
| `decision_variables` | one entry each: name, type (continuous / integer / ordinal / categorical), bounds, natural **transform** (log-scale for a positive quantity spanning decades), unit, and whether it is free or fixed | literature + task |
| `initial_point` | the starting design — usually a published or currently-used parameter set | literature |
| `priors` | plausible ranges or a prior distribution per variable, where the literature gives one | literature |
| `constraints` | explicit inequalities, equalities, and **hidden constraints** (evaluations that simply fail: a crash, a non-converged run, an infeasible geometry) | task + the objective code |
| `cheap_objective` | the fast surrogate/offline objective the search actually drives on | task + literature |
| `fidelities` | cheaper approximations available (shorter runs, coarser resolution, subsets of conditions) and their cost ratios | the objective code |
| `noise` | is a repeated evaluation at identical inputs identical? if not, the observed spread | **measure it** (§3) |
| `eval_cost` | wall time and resource per evaluation of each fidelity; how many can run concurrently | measure it |
| `conditions` | the set of operating conditions/cases the parameters must work across, split into a **tuning set** and a **held-out set** | task + data |
| `deliverable_gate` | what the DELIVERABLE is judged on — see §2 | **the TASK** |
| `validation.aposteriori` | `not_applicable` \| `required` — see §2 | **the TASK** |
| `reference` | the yardstick the deliverable is compared against, cited | literature / provided data |
| `evaluation_protocol` | a fixed condition set? who scores (`self` / `official` / `hidden`), the official metric, the format, published scores, what the test generalizes over, the submission budget, timing: field by field in skill `benchmark-evaluation` | task, then the benchmark's documentation |
| `resources` | datasets / repos / objective code the task points at, as LOCAL paths | task |

Write it to `opt_manifest.json.domain`. Record `decision_variables` in the machine-checkable shape
`[{"name": "<var>", "type": "...", "bounds": [lo, hi], "transform": "...", "unit": "...", "source": "ref_id|assumed"}, ...]`
— the gate reads it to confirm the chosen values lie inside the bounds you yourself declared, which is what
catches a transform left un-inverted. A slot you cannot fill is a `GAP`, recorded as such. A bound or prior
with no citation is marked `assumed: true` — **never invent a bound silently**, because a bound that excludes
the true optimum turns a converged search into a confidently wrong answer.

## 1b — If a HAND-OFF block exists, it is your starting contract — read it, then verify it
When `machine_learning_agent` built the form and you are calibrating its values, its manifest carries
`handoff.to_optimizer` (the ML agent's `ml-results-package` §5b): `decision_variables` already in the shape
above, the `initial_point` and where it came from, the objective and its units, the measured evaluation cost, the
constraints, what is frozen, and **the split**. Read it before filling anything in §1 — those slots are
already answered, and re-deriving them is how the two agents end up calibrating different things.

Read it, and then verify rather than trust:
- **The split is binding.** Tune on the selection split it names. The deliverable split is not yours to
  search on; a chained result that selected on it is selection on the test set with two agents' names
  attached, and no amount of downstream rigour repairs it.
- **`initial_point` is a claim until you evaluate it.** It is your first smoke test (`opt-search-loop` §2),
  and your incumbent must end at least as good — if it does not reproduce, that is the finding, not a
  nuisance to work around.
- **Bounds still carry `source`.** A bound handed to you as `assumed` is still assumed; inherit the flag,
  do not launder it into a citation by copying it.
- **`frozen` bounds your scope.** Do not tune what it lists. If the search needs one of those to move, that
  is a hand-back and a conversation, not a silent widening.
- **Disagreement is recorded, never silently overridden.** If the cost you measure, a bound, or the
  identifiability picture differs from the hand-off, keep both and say which you used and why.

A missing or prose-only hand-off is a GAP: fill §1 yourself, and record that you did.

## 2 — The DELIVERABLE GATE and validation depth are READ FROM THE TASK
- **`not_applicable`** — the task is scored offline (an official scorer, a prescribed metric on held-out
  conditions). The deliverable is that held-out score, evaluated once at the frozen parameters.
- **`required`** — the parameters must then be run inside the real system and judged by a physical/system
  quantity against the reference. You never run the solver; the team's simulation owner does. Owning the task,
  you request the runs from it as a piece and record `aposteriori.status: done` from its answer; consulted or
  implementing a piece, you emit the best 1–3 feasible parameter sets plus a coupling recipe and mark
  `aposteriori.status: pending` (`opt-evaluate`, B-in-system).
- Task says neither → default to `not_applicable`, FLAG the default, proceed. Never invent a system run.

## 3 — MEASURE the three properties that decide the method (do not assume them)
Before `opt-problem-triage` can classify anything, spend a few evaluations establishing:
1. **Cost** — time one evaluation of each available fidelity, including queueing.
2. **Noise** — evaluate the SAME point 3–5 times. If the values differ, the objective is stochastic and every
   later comparison must respect that spread. A deterministic assumption on a noisy objective produces an
   "optimum" that is a lucky draw.
3. **Feasibility rate** — evaluate a handful of points sampled across the bounds. What fraction return a
   usable value? A low rate means the constraint handling, not the optimizer, is the real problem.
Also confirm the objective is **reproducible from a fixed seed** where it should be, and that it returns a
scalar in the units the contract claims. Record all of it; this is the cheapest work in the whole task and it
determines everything downstream.

## 4 — ACQUIRE the resources (paths, not URLs)
Clone/download what the task points at, record LOCAL paths, sizes, checksums where given, and the
citation/licence. A resource you could not acquire is a `GAP` with a reason, never a placeholder path.

## 5 — Grounding sources, in priority order
1. **A matching `opt-domain-<x>` pack** — a pre-filled contract + worked example. A convenience, never
   authoritative over the task.
2. **The literature review** (`literature/review.md`, the literature agent's report) — the PRIMARY source for bounds, priors, initial points, and known-good sets.
3. **The task/issue text** — the parametrization, objective, and data paths given directly.
4. **The objective code itself** — read it. It tells you the true variable count, the real constraints, the
   failure modes, and the units. A measured property of the code wins over a claim about it.

## 6 — AUTHORING a new `opt-domain-<x>` pack
A pack contains, and contains only: the §1 slots filled for that domain with citations; the domain's
constraints written as testable predicates; the domain's cheap-versus-expensive objective pair and why the
cheap one can mislead; the coupling/hand-off description; and worked-example numbers each labelled
**"worked example, re-verify — not an answer key."** It must NOT contain method logic. Adding a pack must
require **zero** edits to ANY general (non-domain) skill. If it would, fix the general skill instead.

## 7 — Degrade gracefully
- No pack, rich literature → ground from the literature (the standalone case; normal).
- No literature → ground from the task + the objective code, and mark bounds/priors `assumed`.
- No working objective at all → you cannot optimize. Emit `opt_manifest.json` with `unavailable: true`, the
  specific gap, and what would unblock it. That is a correct outcome.

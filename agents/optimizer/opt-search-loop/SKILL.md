---
name: opt-search-loop
description: >
  Run the chosen optimizer so the result is trustworthy and resumable, for the Optimizer agent. Defines the
  append-only evaluation trace that is both the memory and the provenance, the periodic progress line every
  long search must emit (evaluation index, incumbent, budget spent, feasibility rate, step size or trust
  radius), the cheap-probe ladder that catches a broken objective in seconds instead of hours, batching to
  fill available parallelism, checkpoint and warm-start so a budget-limited stop is resumable rather than
  wasted, explicit handling of failed and timed-out evaluations, seed and determinism control, restart
  policy, and honest stopping on a stated criterion with the reason recorded. Domain-agnostic; a value that
  is not in the trace does not exist.
triggers: ["/opt-search-loop", "run the optimizer", "optimization trace", "progress line", "warm start", "resume optimization", "failed evaluation", "batch evaluations", "checkpoint", "restart", "budget spent"]
version: 1.0.0
---
# opt-search-loop — the trace is the memory, the provenance, and the resume point

## 1 — The TRACE (append-only, on disk, one row per evaluation)
`$SCRATCH/<study>/opt_trace.jsonl`:
```
{ eval_id, iter, fidelity, params:{...}, objective, objectives:{...}|null,
  feasible: true|false, constraint_values:{...}, status: "ok|infeasible|failed|timeout",
  n_repeats, objective_spread, seed, wall_s, eval_log, timestamp }
```
Rules: append **before** you act on a value; never edit or delete a row; a failed evaluation is a row with a
status, never a silent gap. The trace is what makes the result auditable and what makes it resumable — the
number you report must be a row in it, and the gate re-checks exactly that.

## 2 — Cheap probes BEFORE the real search (a hard sequencing rule)
1. **Objective smoke test** — evaluate the contract's `initial_point` once. Does it return a finite scalar,
   in the claimed units, in the expected time? Does re-running it reproduce (or not — that is the noise
   measurement)?
2. **Boundary probe** — evaluate a few points near the bounds. Do they run, fail, or return nonsense? This is
   where hidden constraints surface.
3. **Sanity of direction** — perturb the most sensitive variable and confirm the objective moves the way the
   science says it should. A sign error in the objective is common, invisible in the trace, and turns the
   whole search into a careful walk toward the worst answer.
4. Only then start the real search.

## 3 — INSTRUMENTATION (required, not optional)
Every long run prints, at a fixed cadence (every evaluation for expensive objectives, every N for cheap ones):
```
eval <id>/<cap> fid=<f> obj=<value> best=<value>@<eval_id> feasible=<n>/<n_total>
  step=<sigma|trust_radius> evals_left=<n> elapsed=<t> eta=<t>
```
Plus a milestone report at each new incumbent, at each restart, and when the budget is half spent — reported
and continued, not paused for permission. A search that runs for hours with no progress output cannot be
diagnosed, cannot be reported honestly, and looks identical to a hung job.

## 3b — Size the EXECUTION to the evaluation
A cheap objective — a formula on precomputed data, milliseconds to seconds — is run **directly**, thousands of
times, in-process. Do not put a millisecond objective behind a scheduler: the queueing would cost orders of
magnitude more than the science. Submit to the compute site only when a single evaluation genuinely needs it
(a simulation, a long fit, a GPU). Many optimizations are entirely cheap-objective and never queue anything;
some are mixed, cheap for the search and expensive only for the finalists. Decide from the cost you MEASURED
in `opt-domain-ingest` §3, and record which path each fidelity took.

## 4 — Fill the parallelism you actually have
If `max_concurrent > 1`, propose and evaluate in batches; keep the workers busy. Never hold a compute job
synchronously — submit and collect. For expensive evaluations, submit each as its own job, record the job id
in the trace row, and reconcile results back into the trace as they land. An idle allocation is spent budget.

## 5 — Failed, infeasible, and timed-out evaluations
Decide the policy up front and record it:
- **Infeasible (constraint violated, evaluable)** → record the constraint values; handle per `opt-constraints`.
- **Failed (crash, non-convergence, no output)** → a *hidden* constraint, not a data point. Never impute a
  number for it. Either exclude it and record the exclusion, or feed the optimizer the method-appropriate
  sentinel (a worst-case value for methods that need one), and say which you did.
- **Timed out** → a wall-clock cap per evaluation is mandatory for expensive objectives; without one a single
  pathological point can consume the whole budget.
- Track the failure rate. A rate that climbs as the search moves is the search walking into an infeasible
  region — that is information about the problem, and it belongs in the report.

## 6 — Checkpoint, warm-start, resume
Persist the optimizer's own state (surrogate/population/step size, the RNG state) alongside the trace at a
regular cadence. Then a budget-limited stop, a job pre-emption, or a fresh agent instance can **resume**
instead of restarting. On resume: read `current_state` and the trace first, re-establish the incumbent from
the trace (not from memory), and continue. Re-running evaluations you already paid for is the most common
avoidable cost in this role.

## 7 — Seeds and determinism
Record the seed of the optimizer and of any stochastic objective. Where the method is stochastic, a single
run is one sample of its behaviour: plan for repeated runs from different seeds if the result is close
(`opt-robustness`). Report which seed produced the reported optimum.

## 8 — Restarts
If the search stalls (no incumbent improvement beyond the noise over a stated window) and budget remains,
restart per the method's policy — a larger population, a re-expanded trust region, or a new start point from
an unexplored region — rather than continuing a collapsed search. Record every restart in the trace. Stalling
is expected on multi-modal problems; treating a stall as convergence is the error.

## 9 — Stop honestly, and say which rule fired
Stop when: the declared convergence criterion is MET (`opt-evaluate`), the evaluation/wall-clock cap is
reached, or the search has stalled after its restart allowance. Record `stop_reason` verbatim. **A budget cap
is not convergence** — a run that stopped at the cap is reported as budget-limited with the best-so-far, and
that is an honest, useful result. Update `opt_manifest.json.current_state` at every phase transition.

## 10 — Hand-off
Take the best feasible candidates (typically 1–3, and diverse where the landscape is flat) to `opt-evaluate`
for the deliverable gate. The search does not decide the deliverable; the gate does.

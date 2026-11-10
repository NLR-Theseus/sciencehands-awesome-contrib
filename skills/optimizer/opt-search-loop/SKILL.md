---
name: opt-search-loop
description: >
  Use this when you run the chosen optimizer, so the result is trustworthy and resumable. Defines the
  append-only evaluation trace that is both the memory and the provenance, the periodic progress line every
  long search must emit (evaluation index, incumbent, budget spent, feasibility rate, step size or trust
  radius), the cheap-probe ladder that catches a broken objective in seconds instead of hours, batching to
  fill available parallelism (a batch of expensive evaluations is one job array), checkpoint and warm-start
  so a budget-limited stop is resumable rather than
  wasted, explicit handling of failed and timed-out evaluations, seed and determinism control, restart
  policy, and honest stopping on a stated criterion with the reason recorded. Domain-agnostic; a value that
  is not in the trace does not exist.
triggers: ["/opt-search-loop", "run the optimizer", "optimization trace", "progress line", "warm start", "resume optimization", "failed evaluation", "batch evaluations", "budget spent"]
version: 1.3.0
---
# opt-search-loop — the trace is the memory, the provenance, and the resume point

## Use the library where its forms fit — skill `cfd-tuning-lib`
Screening designs, identifiability, CMA-ES ask/tell with resumable state, stop rules and bound reports are
implemented and tested in `tuning_lib.py` (skill `cfd-tuning-lib`; the listing gives its directory). When the
method is one of these, CALL it: do not rewrite a Morris design, a CMA-ES loop or a stop rule. Otherwise run the
method from a maintained package (`implementation: library`), or write only the missing piece as a `self_coded`
implementation with a reason and a passing known-answer test (skill `environment`; the gate checks it). Open that
skill before the first search step and record the read. A search run through `tuning_lib` is declared
`"implementation": {"method": "library", "library": "tuning_lib", "source": "skill cfd-tuning-lib"}`.

## 1 — The TRACE (append-only, on disk, one row per evaluation)
`$SCRATCH/<study>/opt_trace.jsonl`:
```
{ eval_id, iter, fidelity, space: "physical|transformed", params:{...}, objective, objectives:{...}|null,
  feasible: true|false, constraint_values:{...}, status: "ok|infeasible|failed|timeout",
  n_repeats, objective_spread, seed, wall_s, eval_log, timestamp, supersedes? }
```
**One trace, never two.** A search run through `tuning_lib` / `campaign_lib` keeps every evaluation in
`results_db.jsonl` (study-record spec §4) and writes no `opt_trace.jsonl`; the manifest's `trace_path` names
`results_db.jsonl`. A search you run yourself writes `opt_trace.jsonl`. Field by field: `eval_id`, `fidelity`,
`params`, `objective`, `objectives`, `feasible`, `wall_s` and `supersedes` are the same; `iter` is `generation` (null
for screen and anchor rows, which carry `phase`); status `ok` is `ok` (`converged` in imported screen rows),
`failed` is `failed`, a timed-out task has no row (the batch is refused until it is re-scored or abandoned),
`infeasible` is `feasible: false`; `eval_log` is `case_dir` (+ `job_id`); `timestamp` is
`ts`; `space`, `constraint_values`, `n_repeats`, `objective_spread` and `seed` exist only in `opt_trace.jsonl`. The
gate reads either (`eval_id`, `objective`, `feasible`, `supersedes`). `supersedes` (optional) lists the earlier
`eval_id`s a row replaces (e.g. a case run again after a fix): those rows stay in the trace but are not results, so
the reported best is never one of them.
**`space` says which coordinates `params` are in, and the trace records PHYSICAL values.** If the
search runs in a transformed space (log, normalized, simplex), invert the transform before writing the row,
or write both and mark which is which. A trace of transformed values is unreadable by anyone downstream,
silently breaks the bounds check (bounds are declared in physical units), and is the reason a log-space value
gets reported as a physical one — a total, silent error.

Rules: append **before** you act on a value; never edit or delete a row; a failed evaluation is a row with a
status, never a silent gap. The trace is what makes the result auditable and what makes it resumable — the
number you report must be a row in it, and the gate re-checks exactly that.

## 2 — Cheap probes BEFORE the real search (a hard sequencing rule)
1. **Objective smoke test** — evaluate the contract's `initial_point` once. Does it return a finite scalar,
   in the claimed units, in the expected time? Does re-running it reproduce (or not — that is the noise
   measurement)?
   - **A finite aggregate is NOT evidence that the evaluation worked.** If the objective aggregates over
     units (cases, folds, splits, datasets, sub-problems), open the per-unit breakdown and confirm every
     unit returned a *measured* value. An objective built from failure sentinels is finite, plausible, and
     meaningless. **Any unit at its sentinel/penalty default at this stage is a STOP** — report it and fix
     the evaluation before searching. You cannot optimize a quantity you cannot measure.
   - **Cover every distinct family.** Evaluate at least one unit of each kind present in the pool (each
     case class, fold type, split, problem class). Families differ in setup, and a family that fails
     uniformly contributes a constant — it removes its entire share of the objective from the search while
     looking like a normal number.
2. **Boundary probe** — evaluate a few points near the bounds. Do they run, fail, or return nonsense? This is
   where hidden constraints surface.
3. **Sanity of direction** — perturb the most sensitive variable and confirm the objective moves the way the
   science says it should. A sign error in the objective is common, invisible in the trace, and turns the
   whole search into a careful walk toward the worst answer.
   - Perturb across a **ladder of amplitudes**, not one step. The scale at which the objective actually
     responds sets the initial step size; a step far below that scale makes every candidate look identical
     and the search contracts onto its starting point.
   - Direction sensitivity is usually **anisotropic**: some directions improve, others destabilize at the
     same magnitude. Probe more than one, and set per-coordinate steps (or a starting point inside the
     productive region) rather than one isotropic step across all variables.
4. **Variability of the parameterization** — print min/mean/max of every design variable and every derived
   feature the objective consumes, over at least two *dissimilar* units. A quantity that is constant, or
   pinned at a bound, cannot be fitted: it consumes budget and contributes nothing. Find it here, not after
   the campaign. A "bounded" quantity that needs an artificial clip to stay in range is usually
   mis-derived — check the derivation before adding the clip.
5. **Proxy validity** — if the search evaluates at reduced cost (truncated run, subsample, lower fidelity),
   confirm the proxy **preserves the ordering** of 3–4 candidates against the full setting before trusting
   it. See `opt-evaluate`. Close agreement in value is not the test; agreement in *rank* is.
6. Only then start the real search. Record all five probe results in the trace — they are the evidence that
   the search was capable of finding something before it was allowed to spend the budget.

## 3 — INSTRUMENTATION (required, not optional)
Every long run prints, at a fixed cadence (every evaluation for expensive objectives, every N for cheap ones):
```
eval <id>/<cap> fid=<f> obj=<value> best=<value>@<eval_id> feasible=<n>/<n_total>
  step=<sigma|trust_radius> evals_left=<n> elapsed=<t> eta=<t>
```
Plus a milestone line in `progress.log` at each new incumbent, at each restart, and when the budget is half
spent — recorded and continued: not posted, and not paused for permission. A search that runs for hours with no
progress output cannot be diagnosed, cannot be reported honestly, and looks identical to a hung job.

## 3b — Size the EXECUTION to the evaluation
A cheap objective — a formula on precomputed data, milliseconds to seconds — is run **directly**, thousands of
times, in-process. Do not put a millisecond objective behind a scheduler: the queueing would cost orders of
magnitude more than the science. Submit to the compute site only when a single evaluation genuinely needs it
(a long run of the model code the task gives, a long fit, a GPU). A solver evaluation is never yours to submit:
it comes from the team's simulation owner as a piece. Many optimizations are entirely cheap-objective and never
queue anything; some are mixed, cheap for the search and expensive only for the finalists. Decide from the cost
you MEASURED in `opt-domain-ingest` §3, and record which path each fidelity took.

## 4 — Fill the parallelism you actually have
If `max_concurrent > 1`, propose and evaluate in batches; keep the workers busy. Never hold a compute job
synchronously — submit and collect. For expensive evaluations, submit each batch as **one** job array (skill
`hpc-scale-up` §7: one evaluation per task, each writing its own result file; never `sbatch` in a loop), record the
array id and task index in each trace row, and reconcile results back into the trace as they land. An idle
allocation is spent budget.

## 5 — Failed, infeasible, and timed-out evaluations
Decide the policy up front and record it:
- **Infeasible (constraint violated, evaluable)** → record the constraint values; handle per `opt-constraints`.
- **Failed (crash, non-convergence, no output)** → a *hidden* constraint, not a data point. Never impute a
  number for it. Either exclude it and record the exclusion, or feed the optimizer the method-appropriate
  sentinel (a worst-case value for methods that need one), and say which you did. The sentinel's *value*
  is an objective-design decision, and an extreme one flattens the landscape it was meant to describe —
  `opt-objective-design` §7.
- **Timed out** → a wall-clock cap per evaluation is mandatory for expensive objectives; without one a single
  pathological point can consume the whole budget.
- Track the failure rate, **per unit as well as in aggregate**, and record the pre-flight rate as the
  baseline. Two distinct alarms:
  - **Non-zero at the start** (§2) — not a baseline to optimize around: a broken evaluation. STOP.
  - **Rising during the search** — the search walking into an infeasible region; that is information about
    the problem, and it belongs in the report.
  A unit that fails on *every* candidate is never "the search exploring" — it is a setup defect, and its
  weight is silently absent from the objective for as long as it persists.

## 6 — Checkpoint, warm-start, resume
Persist the optimizer's own state (surrogate/population/step size, the RNG state) alongside the trace at a
regular cadence. Then a budget-limited stop, a job pre-emption, or a fresh agent instance can **resume**
instead of restarting. On resume: read `current_state` and the trace first, re-establish the incumbent from
the trace (not from memory), and continue. Re-running evaluations you already paid for is the most common
avoidable cost in this role.

**A checkpoint is only worth what your resume discipline is.** A campaign you launch is yours until it
terminates:
- **Size the allocation to the measured work** — generations (or epochs) x the *measured* per-generation
  cost, plus margin. Sizing a long campaign to a short wall limit guarantees a mid-run kill.
- **Make it self-continuing** — requeue-on-preemption, a resubmit-on-exit wrapper, or a chained-job pattern,
  so the campaign advances without a human in the loop.
- **Verify termination, do not assume it.** Record the job id and expected completion, then check the exit
  state. A scheduler timeout or pre-emption is a *failure to resume from*, not a completion — and it looks
  identical to success in every artifact except the scheduler's own record.
- **"Launched" is not a deliverable.** The result of the campaign is the deliverable. Never report a
  campaign as started and treat your part as finished.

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

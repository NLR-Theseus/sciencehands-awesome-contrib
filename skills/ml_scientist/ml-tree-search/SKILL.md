---
name: ml-tree-search
description: >
  Use this when the ML Scientist runs its model search (drafting, debugging and improving candidates until a stop
  rule): the search loop, sized by the problem card: a journal of solution nodes on disk and four operators over them
  — Draft a deliberately simple candidate, Debug a broken one from its real error, Analyze which component actually
  carries the score, and Improve exactly one thing. Greedy is the default policy because operator quality dominates
  policy cleverness; richer policies are earned, not assumed. Covers seeding candidates from the literature,
  cheap-probe-before-full-fit, per-node progress instrumentation, scoped memory (siblings for exploring, ancestors for
  debugging), complexity control, bounded debug retries with structured escalation, hard budget caps, and honest stop
  rules. A one-node tree is the correct shape for an implementation task. Domain-agnostic.
triggers: ["/ml-tree-search", "run the ML search", "train the model", "draft debug improve", "search loop", "ablation", "which change helped", "how many drafts", "stop the search"]
version: 2.0.0
---
# ml-tree-search — a journal of nodes, four operators, and a budget you cannot exceed

The loop that turns a sized problem card into a trained artifact. It is deliberately simple: the leverage is
in **operator quality and honest evaluation**, not in a clever search policy. Evidence from agent research
is consistent — swapping greedy search for a sophisticated policy buys little until the operators improve.
So: make each node count, and let the policy be boring.

**Shape the tree to the tier.** Tier 0 is one draft plus debugging — a one-node tree is not a failure to
search, it is the right answer. Tier 2 earns the full loop. Never escalate silently.

## 1 — SEED from the literature (do not start from a blank page)
For each `candidate_forms` entry in the domain contract, write a SEED:
`{seed_ref, form, inputs, loss, constraints_mechanism, reported_result: "<value + quote>"}`.
Drafts start from seeds. A seed's reported result is **context, not a target to match** — a published number
was obtained on the author's data and protocol, and matching it is not evidence of anything until you have
matched the protocol too. If there is no literature, take the simplest defensible form and mark it `uncited`.

## 2 — The JOURNAL is the memory (on disk, never only in context)
`$SCRATCH/<study>/journal/` with one record per node:
```
{ id, parent, op: draft|debug|improve|analyze, hypothesis: "<what this node tests>",
  change: "<the ONE thing that differs from parent>", code_path, run_log, wall_s, compute_h,
  selection_metric, direction, is_buggy, seed_ref, notes }
```
Every node states a **hypothesis** and **one change**. Nodes whose delta is unattributable are wasted budget.
Write the record when the node finishes, pass or fail — failed nodes are the most reusable part of a journal.

## 3 — The four operators
- **Draft** — a fresh, deliberately SIMPLE candidate from a seed: the smallest form that could express the
  target, near-default settings, no ensembling, no premature complexity. Working-simple beats broken-complex,
  and a draft that runs end-to-end today is worth more than an elaborate one that runs tomorrow.
- **Debug** — take a BUGGY node, read its ACTUAL captured error, make the MINIMAL fix. Never re-draft to dodge
  an error you can read; never "try something else" while an unexplained failure stands.
- **Analyze** — do not guess which part to improve; MEASURE it. Ablate the current best node component by
  component (feature group, preprocessing step, loss term, capacity, constraint mechanism) and record each
  component's contribution to the score. The largest-contribution component is where the next Improve goes.
  This one operator is what turns aimless tweaking into targeted refinement; run it before the first Improve
  on any tier-1/2 task, and again whenever the score stalls.
- **Improve** — take the best working node and change exactly ONE thing, chosen by the last Analyze, with a
  stated hypothesis. One change per node, always, so the delta is attributable. When that one thing is the
  model's own fitting knobs, run it as a declared sweep per `ml-tune-hyperparameters` — sized by evaluation
  cost, on the SELECTION split only, with its trials counted against this node budget. A sweep is one node's
  worth of change, not an escape from the cap.

## 4 — Policy: greedy, with earned exceptions
Each step: if `drafts < quota` → **Draft**; else if a buggy leaf exists within `max_debug_depth` (with
probability `debug_prob`) → **Debug** it; else if the best node has no current ablation → **Analyze**;
else if a working node exists → **Improve** the best one; else (nothing works yet) → **Draft** again.
Escalate beyond greedy (multi-start, population, lookahead) only when you can state why greedy is stuck AND
the budget covers it. Record the policy in the manifest.

## 5 — Cheap probes before expensive fits (a hard sequencing rule)
Every node runs in this order, stopping at the first failure:
1. **smoke** — a tiny subsample, one or two epochs/iterations: does the pipeline run end to end and produce a
   finite number? (seconds)
2. **sanity** — does it beat the trivial baseline on a small split, and does the shuffled-target control
   collapse? (`ml-data-discipline` §6; minutes)
3. **full fit** — only now spend the real compute, sized per the rule below.
Most failures die at step 1 for the price of seconds. Paying full price to discover a shape mismatch is the
avoidable cost this ladder exists to prevent.

**Size the EXECUTION to the fit — queue only what is worth queueing.** A great deal of useful science is a
model that trains in seconds on a laptop-sized dataset, and wrapping it in a scheduler turns a 5-second
experiment into a 15-minute one for identical information.
| Fit cost | How to run it |
|---|---|
| seconds to a couple of minutes (small tabular models, classical learners, a small network on modest data) | run it **directly** where you are, detached and non-blocking, and read the log. No scheduler. |
| minutes to hours, or it needs a GPU or more memory than you have | **submit as a batch job** via `hpc-site-profile` + `hpc-run` — never held synchronously — then hand off with the job id |
| you do not yet know which it is | time the smoke test and extrapolate; that measurement takes seconds and decides correctly |
The rule that never bends is **never block synchronously on a long run**. Running a short fit directly is not
a violation of it — it is the correct reading. Record which path each node took.

## 6 — INSTRUMENTATION (required, not optional)
- **The training run prints its own progress**: every N steps, one line with step, training loss, validation
  metric, elapsed, and — where applicable — the constraint-violation count. A long fit with a silent log is
  a run you cannot diagnose and cannot honestly report on.
- **The search prints its own progress**: after every node, one line —
  `node <id> op=<op> metric=<value> best=<value>@<node> nodes=<n>/<cap> compute=<h>/<cap> elapsed=<t>`.
- Record the natural milestones (first working draft, new best, budget half-spent) as lines in `progress.log`
  and keep going: they are recorded, not posted, and never a request for permission.

## 7 — Complexity control and the selection trap
- **Complexity is earned.** Add capacity, terms, or ensembling only after an Analyze attributes the gap to
  their absence. Early over-engineering is the classic way a search burns its budget before it has a baseline.
- **The selection trap:** as the search runs, the metric you select on keeps improving while true
  generalisation plateaus or declines — the gap grows with search length. Therefore: keep the **top-k (3)**
  distinct nodes, not just the argmax; prefer a simpler node when its score is within the run-to-run spread
  of a more complex one; and let `ml-evaluate` decide the final node on the deliverable gate, not on the
  selection metric.
- **Diversity beats depth.** Three structurally different candidates are worth more than fifteen variants of
  one — both for the deliverable and for what you can honestly say about the problem.

## 8 — Scoped memory (what a node is told)
Give a node only what it needs: for **Debug**, its ancestor chain (the code, the change, the actual error);
for **Draft/Improve**, its siblings' summaries (what was tried at this level and what it scored). Feeding the
whole journal into every node causes mode collapse onto one idea. Keep summaries short and factual.

## 9 — Bounded retries and honest stopping
- **≤3 distinct hypotheses** for the same failure, each named and tested. Three refuted hypotheses is not a
  reason for a fourth guess: escalate structurally — change the rung (`ml-method-select`), reduce the scope,
  or report the blocker with the three refutations as evidence.
- Never repeat an identical failing run hoping for a different result.
- **Stop** when: the stop rule in the problem card fires, a cap (nodes / compute / wall-clock) is reached, or
  the selection metric has not improved beyond run-to-run noise over a stated window. Record WHICH fired.
  A budget-limited stop reported honestly is a result; a cap silently exceeded is a process failure.
- At each phase transition, update `ml_manifest.json.current_state` so a fresh instance can resume without
  re-deriving anything.

## 10 — Hand-off
Take the top-k working nodes to `ml-evaluate` for the deliverable gate. The search does not choose the
deliverable — the gate does.

---
name: opt-multi-objective
description: >
  Use this when the Optimizer has several objectives in tension, or parameters that must work across several operating
  conditions. Starts by testing whether the problem is genuinely multi-objective or is one objective plus constraints,
  which is simpler and usually the honest reading. If the objectives are combined into one, the weights are a declared
  scientific choice made on normalized units with their sensitivity reported, never a silent default. Otherwise a
  Pareto front is produced, and the front plus the chosen point plus the trade-off are all reported rather than a
  single number. Treats parameters that must work across several operating conditions as several objectives, since a
  mean across conditions hides a catastrophic failure at one of them, and requires per-condition reporting. Covers
  method choice, budget implications, and what the deliverable looks like. Domain-agnostic.
triggers: ["/opt-multi-objective", "multi-objective", "several objectives", "trade-off", "Pareto", "weighted sum", "competing goals", "across conditions", "which weights", "compromise solution"]
version: 1.1.0
---
# opt-multi-objective — a single number is a preference you may not have been given

> This skill sits **on top of** `opt-objective-design`: each objective here is one built there. If your
> question is how to turn several residual fields into one scalar at all, that is objective design, not
> a trade-off. Come back when you have two scalars that genuinely compete.

## 1 — First: is it really multi-objective?
Three readings of "optimize A and B", and they are not equivalent. Choose deliberately and record which:
1. **One objective plus constraints** — "minimize A subject to B staying acceptable". If a threshold on B
   exists or can be elicited, this is the simplest and most honest reading, and it turns into an ordinary
   constrained problem (`opt-constraints`). **Try this first.**
2. **A genuine trade-off with a known preference** — the task states how much B is worth relative to A.
   Combine them with those stated weights.
3. **A genuine trade-off with NO stated preference** — nobody has said what B is worth. Then you must not
   invent an exchange rate: produce the front (§3) and let the decision-maker choose.
Silently summing objectives encodes a preference the task never gave you, and it is invisible in the result.

## 2 — If you scalarize, the weights are a declared choice
- **Normalize first.** Objectives in different units and magnitudes cannot be summed; the larger-magnitude one
  simply wins. Normalize each by a stated reference scale, and record it.
- **Record the weights, their source, and the exchange rate they imply** in plain language ("this weighting
  says one unit of A is worth three of B").
- **Report weight sensitivity.** Re-solve at two or three alternative weightings; if the optimum moves a lot,
  the weighting IS the answer and must be presented as an assumption, not a detail.

## 3 — Otherwise, produce a front
- Generate the Pareto set — repeated scalarized runs across a spread of weights, or a dedicated
  multi-objective method — and report the **front**, not one point.
- Report the **knee region**: where a small concession in one objective buys a large gain in the other. That
  is what most readers want, and it is a property of the front, not of any single run.
- Then name the point you would choose and why, and say what it gives up. A recommendation with its cost
  stated is useful; a recommendation with the cost hidden is not.
- Every point on the reported front is a real evaluated row in the trace, like any other value.
- **With the campaign driver** (`tuning_lib.drive`, which minimizes one scalar): the scorer writes the named
  objectives beside the scalar (`score.json`: `objectives: {name: value}`, carried into every results-DB row);
  run one scalarized campaign per weight or bound, each in its own sub-study folder (`stages/<k>_<name>/`, the
  spec §6 layout; no import between them), and collect the front from their rows at one fidelity with
  `campaign_lib.pareto_front(rows, [names], fidelity=<target>)` (held-out and role-check rows never enter).
  Say how many scalarizations ran: a front is only as dense as they are.

## 4 — Several CONDITIONS are several objectives (the case that gets missed)
Parameters that must work across multiple operating conditions, cases, or regimes are a multi-objective
problem even when nobody calls it one. A mean across conditions is a scalarization with equal weights —
declare it as such if you use it — and it **hides a catastrophic failure at a single condition** behind good
average performance.
- Always report **per-condition** objective values for the chosen parameters, not only the aggregate.
- Report the **worst condition** explicitly. Improving the mean while badly degrading one condition is a
  result that must be visible, and is often a rejection.
- Keep the tuning/held-out condition split from `opt-evaluate`; generality across conditions is the usual
  point of the exercise.

## 5 — Method and budget
Scalarized repeats reuse your single-objective method and warm-start from neighbouring weightings, which is
cheap and usually enough. A dedicated multi-objective method is worth it when the front's shape matters and
the objectives are expensive. Either way the budget multiplies with the number of front points — size it in
`opt-problem-triage` up front, not after the first sweep.

## 6 — Emit (into `opt_manifest.json.chosen.multi_objective`)
```
multi_objective: { reading: "constrained | scalarized | front",
                   objectives: [{name, unit, direction, normalization, source}],
                   weights: {...} | null, weight_sensitivity: [{weights, optimum_shift}],
                   front: [{params, objectives, eval_id}] | null, knee: {...} | null,
                   per_condition: [{condition, objective, eval_log}], worst_condition: {...},
                   chosen_point: {params, why, what_it_gives_up} }
```

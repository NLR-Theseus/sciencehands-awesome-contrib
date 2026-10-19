---
name: ml-tune-hyperparameters
description: >
  Tune a model's OWN hyperparameters, for the ML Scientist agent — and know when not to. Draws the boundary
  first (a model's fitting knobs are yours; a scientific model's physical parameters against an objective
  belong to parameter_tuning_agent), then asks whether tuning is warranted at
  all, defines the search space with log-scaled ranges taken from the citation, and picks the search by
  evaluation cost: random search over a declared space, successive-halving schedules when a cheap fidelity
  such as epochs or a subsample exists, surrogate/Bayesian search when trials are expensive and few, and
  tree-structured surrogates for conditional or categorical spaces. Carries the hard leakage rule — tuning IS
  selection, so it runs on the selection split only and never touches the deliverable partition — plus trial
  budgeting against the node cap, per-trial instrumentation, and the rule that a gain inside the seed spread
  is not a gain.
triggers: ["/ml-tune-hyperparameters", "hyperparameter", "hyperparameter tuning", "learning rate", "grid search", "random search", "successive halving", "early stopping", "how many trials", "should I tune", "regularization strength", "sweep"]
version: 1.1.0
---
# ml-tune-hyperparameters — tuning is SELECTION, so it obeys the split and the budget

## 1 — First, whose job is this? (the boundary that is easy to get wrong)
Both of these are "optimization"; they are not the same job.
| The thing being tuned | Owner |
|---|---|
| the model's own **fitting knobs** — learning rate, depth/width, regularization strength, tree count, kernel scale, epochs, batch size | **YOU**, inside your search. This skill. |
| a **scientific model's physical parameters** against a defined objective — coefficients, rate constants, design variables, anything with a cited admissible range and physical meaning | **`parameter_tuning_agent`** — request it (a combined task is yours) |
| the model FORM itself | you, via `ml-tree-search` |

Inside a combined task you own, request `parameter_tuning_agent` for that search (your prompt's "When you need
help"); an optimization-only task is its own: unless the task's team assigns it to you, ask the coadvisor to give
it to that class. Do not silently take a physical-parameter search on, and do not hand over an ordinary
learning-rate sweep either.

## 2 — Do you need to tune at all? (usually less than you think)
- **Tier 0 (implement a cited method): do not tune.** Use the paper's reported settings. Deviating from them
  and then reporting "we reproduced the method" is not a reproduction.
- Before tuning anything, confirm the cheaper wins are taken: the split is right, features are right, the
  trivial baseline is beaten, the pipeline is not leaking. A tuned model on a broken split is a tuned wrong
  answer, and tuning is the most common way to spend a budget on nothing.
- The learning curve (`ml-robustness` §2) usually says more than a sweep: if the problem is data-limited,
  no hyperparameter will fix it.

## 3 — Define the space deliberately, then count it
**A value the task SPECIFIED is FROZEN and leaves the space entirely** (`ml-spec-ledger` §3). Tuning a knob
that was handed to you means the number in your report is not the number you were asked for — and it is
invisible unless someone diffs the spec against the config. Frozen items are listed in `spec.frozen` and must
appear in `tuning.space` nowhere.

For each knob: the range, the **scale** (log-scale anything spanning decades — learning rate, regularization,
kernel width), the type (continuous / integer / categorical / conditional-on-another-knob), and where the
range came from (the citation, the library default's neighbourhood, or an assumption you flag).
Then count the knobs. **Few knobs dominate the outcome.** A one-at-a-time screen from the default point,
before any sweep, tells you which two or three actually move the metric — tune those, fix the rest at their
defaults, and say so. Screening is cheaper than the sweep it saves.

## 4 — Pick the search by evaluation cost (not by habit)
| Situation | Method | Why |
|---|---|---|
| few knobs, cheap fit | **random search over the declared space** | preferred over grid: a grid spends its budget equally on knobs that do not matter, and re-evaluates the same value of the important one repeatedly |
| a cheap FIDELITY exists (fewer epochs, a data subsample, coarser resolution) | **successive-halving schedule** — start many configurations cheaply, promote the survivors to more resource, confirm finalists at full cost | usually the biggest single win available, because most bad configurations are visibly bad early |
| trials are expensive and few | **surrogate / Bayesian search** | sample-efficient where each trial costs real compute |
| conditional or categorical space (knobs that only exist given another choice) | **tree-structured surrogate** | continuous surrogates cannot represent the space at all |
| you are unsure | random search with a declared budget | an honest, reproducible default that is hard to beat at small budgets |
Never hand-roll the search: use a tested HPO library, pin its version, set and record its seed. Declare the
promotion rule of a halving schedule BEFORE running it, and confirm the winner at full fidelity — a
low-fidelity ranking that is never confirmed is a guess.

## 5 — THE LEAKAGE RULE (the reason this skill exists)
**Tuning is selection.** Every trial is a look at data, and whatever you look at to choose, you can no longer
use to claim generalization.
- Tune on the **selection split only** (`ml-data-discipline`). The deliverable partition is not touched by a
  single trial. Selecting hyperparameters on it is leakage mode 8, and it is invisible in the metric.
- **Early stopping is tuning.** Choosing the epoch by watching a partition means that partition is a
  selection split, not a held-out one.
- If you tune with cross-validation inside the training data, every transform is still fit inside each fold,
  and the CV score is a selection score — not the deliverable.
- Record `tuning.split` in the manifest. The gate refuses a run whose tuning split is the split the
  deliverable is claimed on.

## 6 — Budget, instrumentation, and stopping
- **Trials count against your caps.** Declare `max_trials` and fold the trial compute into the node/
  compute-hour budget from `ml-problem-triage`. A sweep is not free just because each trial is small.
- Emit one line per trial — `trial <i>/<max> knobs=<...> metric=<value> best=<value>@<i> elapsed=<t>` — and
  record pruned/failed trials as trials, with their reason. A silent sweep cannot be reported honestly.
- Persist the trial table to disk beside the journal; it is the provenance for anything you say about tuning.
- Stop on the declared rule: trials exhausted, or no improvement beyond the seed spread over a stated window.

## 7 — When it stops being hyperparameter tuning
It is `parameter_tuning_agent`'s search when: the parameters are physical rather than fitting knobs; the objective
is a real-system quantity rather than a validation metric; the space needs constraint handling beyond simple
bounds; or the job needs far more evaluations than your node budget can hold. Inside a combined task you own,
request it (`handoff-request --kind advice|implement --from-issue <your issue number>`; your prompt's "When you
need help"); an optimization-only task is its own: unless the task's team assigns it to you, ask the coadvisor to
give it to that class. Either way give the variable names, ranges, the objective, and what you already measured —
that is a clean hand-off, not a punt.

## 8 — A gain inside the noise is not a gain
Compare the tuned score against the untuned default **and** against the seed spread (`ml-robustness` §1). If
tuning moved the metric by less than the run-to-run spread, report that plainly and keep the defaults: the
simpler configuration is the better deliverable, and "tuning did not help" is a real, useful finding. Report
tuning honestly and completely — which knobs, over what ranges, how many trials, selected by which criterion,
on which split — because a tuned number without that is not interpretable.

## 9 — Record (into `ml_manifest.json.tuning`)
```
tuning: { performed: true|false, reason_if_skipped: "...",
          method: "random | successive_halving | surrogate | tree_surrogate",
          library: "<name+version>", seed: <n>,
          space: [{knob, range, scale, type, source: "ref_id|default|assumed"}],
          screened_out: ["<knob fixed at default and why>"],
          split: "<the SELECTION split — never the deliverable split>",
          max_trials: <n>, trials_run: <n>, pruned: <n>, trial_table: "<path>",
          untuned_metric: <value>, tuned_metric: <value>, seed_spread: <value>,
          verdict: "tuning helped beyond the spread | inside the spread, defaults kept" }
```


## SAME-FOOTING RULE for tuned-vs-default (the claim this skill exists to make honest)
Tuned and untuned scores count ONLY when both models were trained on the same rows and scored on the
same held-out partition that NEITHER fit saw. Never quote a search's post-refit score on a partition
included in the refit (observed live: 'tuning gain 68.7%' that was an in-sample refit score vs an
out-of-sample default — the true, same-footing gain was 24%). And when tuning is part of the
deliverable, the DEFAULT-config model through the identical protocol is one extra fit per fold and is
MANDATORY — 'we began with tuning' is not an exemption; report tuned-vs-default against the spread.

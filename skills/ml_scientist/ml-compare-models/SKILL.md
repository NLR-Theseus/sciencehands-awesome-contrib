---
name: ml-compare-models
description: >
  Run a fair comparison between named candidate models, for the ML Scientist agent — the task whose
  deliverable is a TABLE and a defensible winner, not a single model. Fixes the whole protocol before any
  candidate runs (split, preprocessing policy, seed set, metric and direction, and the comparison rule),
  enforces the equal-budget rule that most published comparisons break, pairs every candidate on the same
  folds so the difference is measured rather than inferred from separate spreads, declares a winner only
  when the gap exceeds the run-to-run spread and otherwise reports the candidates as indistinguishable and
  breaks the tie on cost or simplicity, and refuses to count a candidate that failed to train as evidence
  about its model class. Carries the checklist of things that void a comparison outright. Domain-agnostic.
triggers: ["/ml-compare-models", "compare models", "model comparison", "which model is better", "fair comparison", "benchmark the models", "random forest vs", "is the difference significant", "equal budget", "shootout"]
version: 1.3.0
---
# ml-compare-models — the protocol is fixed before the first run, or the comparison means nothing

Use this when the task names two or more candidates and asks which is better. The deliverable is a
**comparison table plus a defensible verdict** — and "they are indistinguishable on this data" is one of the
valid verdicts, not a failure to conclude.

## 1 — Fix the PROTOCOL before any candidate runs, and write it down
Record this in `ml_manifest.json.comparison.protocol` **before** any result exists. Writing it afterwards is
how a comparison gets rationalized into whatever the numbers happened to say.
```
protocol: { candidates: ["<name + ref_id each>"],
            split: "<from ml-data-discipline: identical folds for every candidate>",
            preprocessing_policy: "identical | per-model-standard (declare each)",
            seeds: [<the SAME set for every candidate>],
            tuning_budget_per_candidate: {trials|compute|"defaults-for-all"},
            metric: {name, direction}, secondary_metrics: [...],
            cost_measures: ["train time","inference time","memory"],
            decision_rule: "winner only if the PAIRED CI on matched units excludes zero
                            (ml-robustness §1); else indistinguishable" }
```

## 2 — THE EQUAL-BUDGET RULE (the single most common invalidator)
Every candidate gets the **same tuning budget**, declared in the same currency — trials, wall-clock, or
compute — and you say which currency. Tuning one candidate hard and running another at library defaults does
not compare the model classes; it compares your effort, and the result will reliably favour whichever you
tried harder on.
- Comparing **all at defaults** is a legitimate, cheap protocol — say so explicitly, and then no candidate is
  tuned. It answers "which works out of the box", which is often the real question.
- Comparing **all tuned** is legitimate and more expensive. Then each gets the same trial count over its own
  sensible space (`ml-tune-hyperparameters`), and the spaces are recorded.
- Mixing the two is not a comparison. If circumstances force it, the result is reported as a **budget
  artifact**, not as a ranking.
- Model classes differ in how much tuning they need — a strong default learner beating a barely-tuned flexible
  one at equal budget is a real and useful finding, provided the budget is stated.

## 2b — When the task SPECIFIES some candidates and leaves others open
This is the common shape of a real request — "compare a random forest, a Gaussian process, and a network with
two hidden layers": one candidate arrives with its architecture fixed, the others do not. Resolve it this way:
- **Specified settings are frozen for that candidate** (`ml-spec-ledger` §3). You do not tune the network's
  layer count because the task set it, and you do not "fix" it upward because your ladder would prefer more
  capacity. Its remaining free knobs are still tunable.
- **Equal budget means equal TRIALS over each candidate's own remaining free space** — not equal space size.
  A candidate whose architecture was handed to you simply has less to search, which is a property of the
  request, not an advantage to correct for.
- **Declare the frozen items per candidate in the results table**, so a reader can see the network was not
  allowed to grow. A comparison where one candidate was constrained and the table does not say so reads as a
  claim about model classes when it is a claim about one specific configuration.
- If a specified candidate loses, that is a finding about **that configuration**, not about its model class —
  say which. Offering to explore the frozen setting is useful; doing it silently instead of the specified run
  is not.

## 3 — Everything else held identical
- **The same folds**, in the same order, for every candidate. Not "the same split procedure" — the same
  realized partitions, loaded from the locked ids.
- **The same seed set**, so per-seed pairing is possible.
- **Preprocessing:** either one identical pipeline for all, or each candidate's standard pipeline (some model
  classes need scaling, others are invariant to it). Both are defensible; the choice is declared, and
  whichever you take, every transform is still fit inside the fold.
- **The same metric**, computed by the same code path for every candidate.

## 3b — IDENTICAL protocol does NOT mean identical raw representation
Candidates differ in transform sensitivity: monotone transforms (log, standardise) barely affect trees but
reshape linear, distance and kernel models. Feeding every candidate the same raw representation measures
your preprocessing, not the model classes — give each candidate its FAIR, class-appropriate treatment
(from the `ml-domain-ingest` §1b inspection), DECLARED in the §1 protocol before any candidate runs.
A "tree beats linear by 2×" claim where linear never saw the log-transformed variable is a preprocessing
artifact reported as a model ranking. The per-class transform decisions themselves are made in
`ml-feature-representation` §4 and recorded there; this section's job is only to require that they were
declared before the comparison ran.

## 4 — PAIR the comparison (do not compare two independent spreads)
Because every candidate saw the same folds and seeds, compare **per fold/seed differences**, not the gap
between two means. The paired difference is far less noisy than either candidate's own spread, and it is what
answers "is A better than B *on this data*".
Report, for each pair of interest: the mean paired difference, its spread across folds/seeds, and how many
folds each candidate won. A candidate that wins on average while losing most folds is a finding worth stating.

## 5 — Declare a winner only when the evidence supports one
- Gap **exceeds** the paired spread → name the winner, with the gap and the spread beside it.
- Gap **within** the spread → **"indistinguishable on this data"**, then break the tie deliberately and say on
  what: cost (training and inference time, memory), simplicity, interpretability, uncertainty support, or
  deployment fit. This is a real verdict and usually the more useful one.
- Report the **trivial baseline** in the same table always, **and a STRONG SIMPLE baseline beside it** — a
  tuned linear/regularized model for tabular regression or classification, a default gradient-boosted tree
  ensemble where the inputs are tabular, or the accepted standard method for the domain. Beating the mean
  predictor is not a result in scientific ML: the trivial baseline tells you the pipeline is not broken, and
  the strong simple baseline tells you whether the complex model earned its complexity. A candidate that
  does not beat the strong simple baseline is reported as not having earned it, whatever it does to the
  trivial one. A comparison in which no candidate clearly beats the trivial predictor is the headline
  result, whatever the ranking among them.
- Report **cost columns** even when there is a clear winner: a marginal accuracy gain for an order of
  magnitude more compute is a decision the reader must be allowed to make.

## 6 — A candidate that failed to train is NOT evidence about its class
If a candidate diverged, hit NaN, or never converged, that is a failure of YOUR training run
(`ml-train-loop`), not proof the model class is worse. Fix it, or record it explicitly as
`status: did_not_converge` and exclude it from the ranking with the reason. Silently listing a broken run as
the loser is the most misleading row a comparison table can contain.

## 7 — What VOIDS a comparison (check each before reporting)
1. Unequal tuning budgets, undeclared. 2. Different splits or fold orders. 3. A single seed with no spread.
4. Tuned-versus-default mixing. 5. Choosing the winner by looking at the deliverable/test partition — pick on
the selection split, then score the winner once. 6. Different preprocessing that was not declared as policy.
7. A different metric or metric implementation per candidate. 8. A failed run counted as a fair result.
9. Dropping a candidate that performed badly without saying so.
Record a verdict for each; the gate checks that the protocol and the budgets are declared, never who won.

## 8 — Emit (into `ml_manifest.json.comparison`)
```
comparison: { protocol: {...as section 1, written BEFORE results...},
              equal_budget: true|false, budget_currency: "trials|compute|wallclock",
              results: [ {candidate, metric_mean, metric_spread, per_fold: [...],
                          frozen: ["<settings the task specified for THIS candidate>"],
                          tuning: {trials, space}, cost: {train_s, infer_ms, memory},
                          status: "ok|did_not_converge", run_log} ],
              baseline: {name, metric},
              paired: [ {pair: "A vs B", mean_diff, spread, folds_won} ],
              verdict: "<winner + why> | indistinguishable: <tie-break and why>",
              voids_checked: { "<each item of section 7>": "pass|fail+fix" } }
```
The chosen candidate then flows through `ml-evaluate` as the deliverable like any other model — the
comparison selects it, the deliverable gate still decides whether it is any good.

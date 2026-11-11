---
name: ml-train-loop
description: >
  Use this when the ML Scientist must make ONE fit converge and be diagnosable — distinct from choosing which
  hyperparameters to search. Picks the training optimizer by problem shape (adaptive first-order, quasi-Newton,
  momentum SGD, or a dedicated convex solver) plus the learning rate, warmup, decay and gradient clipping that decide
  whether a fit works. Dual convergence gate: training loss AND validation metric must both plateau over a stated
  window; an epoch count is never convergence. Diagnostic signatures (overfitting, underfitting, divergence/NaN,
  chance-level plateau, oscillation) and their causes. COMPOSITE losses: declared terms with units, per-term logging,
  dominant-term diagnostic, balancing at initialization, held-out residual. Plus determinism, checkpointing, and the
  rule that a failed fit is never evidence about the model class. Domain-agnostic.
triggers: ["/ml-train-loop", "training optimizer", "adamw", "l-bfgs", "sgd momentum", "learning rate schedule", "warmup", "gradient clipping", "loss is nan", "training diverged", "is the training converged", "overfitting", "underfitting", "loss plateau", "composite loss", "loss weights", "physics informed", "collocation points", "residual term"]
version: 1.2.0
---
# ml-train-loop — one fit, converged, diagnosed, and honestly reported

Scope: making a **single** training run work. Which knobs to *search* is `ml-tune-hyperparameters`; which
model FORM to try is `ml-tree-search`. This is the craft in between, and it is where most "the model doesn't
work" reports actually originate.

## Use the library where its forms fit — skill `cfd-ml-lib`
Dataset building with an enforced held-out split, training, evaluation with paired bootstrap intervals, field
reading and invariant features, deploy tables and the model contract are implemented and tested in
`ml_lib.py` (skill `cfd-ml-lib`; the listing gives its directory). CALL it wherever it fits the task: its split
REFUSES a test id in train, and a hand-rolled split does not. Open that skill before the first fit and record
the read. If the task needs something the library lacks, say so: use a maintained package for it (`implementation:
library`), or write only the missing piece and record it as a `self_coded` implementation with a reason and a
passing known-answer test. A fit done through `ml_lib` is declared
`"implementation": {"method": "library", "library": "ml_lib", "source": "skill cfd-ml-lib"}`.

## 1 — Choose the training optimizer by problem shape
> **If the task SPECIFIED the optimizer, use it — this table does not apply** (`ml-spec-ledger` §3). If the
> specified optimizer then fails to converge, that is a diagnosis to report (§5, §7), not a licence to swap it.
> The same holds for a specified learning rate, schedule, batch size or epoch count: they are frozen inputs,
> not starting points.
Start at the default for the shape; **change it only after diagnosing why the default failed**, and record
the diagnosis. Switching optimizers to escape an undiagnosed failure just moves the symptom.
| Problem shape | Default | Why, and what breaks it |
|---|---|---|
| minibatch deep network, stochastic gradients | **adaptive first-order (Adam / AdamW)** | robust to scale differences and poor conditioning with almost no tuning; AdamW when weight decay matters, because coupling decay into an adaptive update changes what it means |
| small model, **full-batch**, smooth, deterministic objective — common in scientific ML, physics-constrained fits, and small dense nets | **quasi-Newton (L-BFGS)** | uses curvature and converges far tighter than first-order on smooth deterministic problems. **It requires full-batch, deterministic gradients** — feed it minibatch noise and the line search fails or it stalls. A frequent pattern: adaptive first-order to get close, then L-BFGS to polish |
| large-batch perceptual training with a long budget | **momentum SGD with a schedule** | often generalizes better than adaptive methods at equal loss, at the cost of needing its schedule tuned |
| convex / linear / kernel objective | **the library's dedicated solver** | a closed-form or specialized solver beats any gradient loop; reaching for a neural-net optimizer here is a mistake |
| pathological curvature, small parameter count | second-order / natural-gradient variants | expensive per step; justify it against a diagnosed conditioning problem |
Record `optimizer`, its settings, and the one-line reason in the manifest.

## 2 — The learning rate is the knob that decides most fits
- Take the starting value from the cited method or the library default for that optimizer; if neither exists,
  run a short **range test** (a few hundred steps sweeping the rate) — minutes, and it removes the guesswork.
- **Warmup** when the batch is large or the model is deep: a few hundred steps ramping from near zero avoids
  the early-step blow-up that looks like a bad architecture.
- **Decay** on a declared schedule; a rate that never decays plateaus above what the model can reach.
- **Gradient clipping** by norm whenever gradients can spike; it converts a run-ending divergence into a
  survivable step.
- Signatures: loss spiking or NaN → rate too high (or bad init / unnormalized inputs); loss falling
  imperceptibly and smoothly → rate too low; loss oscillating around a floor → rate too high for the final
  phase, or the batch is too small.

## 3 — Regularization and stopping
Weight decay, dropout, and early stopping are all *selection pressure*. **Early stopping is tuning**: the
partition you watch to choose the stopping point is a selection split, never the deliverable partition
(`ml-tune-hyperparameters` §5). Record the chosen epoch and what it was chosen on.

## 3b — When the loss is a SUM of terms (composite objectives)
Many scientific fits minimize several things at once: a data-fit term plus one or more residual, constraint,
boundary, conservation, smoothness or regularization terms. The moment the loss has more than one term, the
total stops being diagnostic — it can fall steadily while one term never moves at all — and the weights stop
being hyperparameters in the ordinary sense.

- **Declare every term, its weight, and its UNITS.** Terms of different physical quantities are not
  commensurable; a weight is a unit conversion *and* a statement of priority, and treating it as a tuning
  knob hides both. Write down what each term is for and what would be lost if it were dropped.
- **Log every term SEPARATELY, every epoch — unweighted value and weighted contribution.** This is not
  optional and it costs nothing. A composite loss logged only as its total is a number you cannot diagnose,
  cannot debug, and cannot defend; the per-term curves are the first thing anyone reviewing the fit will
  ask for.
- **The dominant-term diagnostic.** At the first epoch and again at convergence, print each term's *share*
  of the total. Two readings matter:
  - one term holds almost all of the total throughout → the model is fitting that term and the others are
    decorative. You are entitled to claim only what the dominant term measures, whatever the loss was called.
  - a term's share is ≈0 from the very first epoch → its weight is too small for it to be in the loss at
    all. Reporting it as a term of the objective is then untrue.
- **Balance at initialization, then choose deliberately.** Set the weights so the terms' contributions are
  comparable at the *start* (normalize each by its value at initialization), then move them for a stated
  reason. Record the final weights as chosen quantities with that reason — never as inherited defaults.
  Adaptive schemes (gradient-norm balancing, learned/uncertainty weighting) are legitimate, but log the
  weight trajectory: an adaptive weight makes the objective itself move, so "the loss went down" no longer
  carries its usual meaning and cannot be used as the convergence signal on its own.
- **A term that never descends is a failed fit, even when the total descends.** Apply §4's plateau test
  per term, not only to the total.
- **The validation signal is the residual on points NOT used in training.** Where a term is evaluated on
  sampled points (collocation, quadrature, boundary or interior samples), draw a fresh independent set and
  report the term there. The training residual on the same points is a fit statistic, not evidence of
  generalization — and where the term has no labels, this held-out residual is the only generalization
  evidence that exists.
- **The composite loss is never the deliverable metric.** It is training machinery in arbitrary mixed units.
  The deliverable is the task quantity on the task's partition (`ml-evaluate`); a report that leads with the
  total loss is reporting the tool, not the result.

Record `loss_terms: [{name, weight, units, initial_share, final_share, converged: bool}]` and, where
sampled points are involved, `heldout_residual: {points_n, value, run_log}`.

## 4 — IS THE FIT CONVERGED? The dual gate
A fit is converged **iff both** hold, each over a stated window:
1. the **training loss** has plateaued — its relative change is below a declared tolerance, and
2. the **validation metric** has plateaued (or has begun to worsen, which is the stopping point, not
   convergence of the loss).
For a composite loss, both tests are applied **per term** as well as to the total (§3b) — a plateaued total
can hide a term that never descended.

**An epoch count is not convergence.** "Trained for 200 epochs" is a budget statement; if the loss was still
descending, the run is **undertrained** and must be reported that way, not as a converged result. Record
which criterion was met and its measured value — the same discipline the optimizer agent applies to a
search, and for the same reason: a number from an unconverged run says nothing about the model.
`mlcheck` reads `stopped_by` as text: on a fit not recorded `undertrained` or `did_not_converge`, a count or budget
with no criterion in it ("ran 200 epochs", "max_iter", "budget exhausted") FAILs, and so does a reason that says the
fit did not converge ("before convergence", "loss was decreasing"); "early stopping on val loss after 200 epochs" or "patience 20 epochs" passes. A fit that stopped
at its count is `status: undertrained` (or `did_not_converge`), and then the count is its honest `stopped_by`.

## 5 — Diagnostic signatures (read the curves before changing anything)
| What you see | What it means | First move |
|---|---|---|
| training loss ↓, validation metric ↑ | **overfitting** | more/stronger regularization, more data, less capacity — in that order |
| both flat and poor | **underfitting**, or the rate is too low | more capacity, better features, longer schedule, check the rate |
| loss → NaN or explodes | rate too high, bad init, unnormalized inputs, or a log/divide by zero in the loss | clip, lower the rate, check input scaling, check the loss for undefined regions |
| stuck at chance / at the mean | labels misaligned with inputs, dead units, rate far too low, or a broken target transform | verify one batch by hand — inputs and targets side by side |
| validation *better* than training | leakage, or a regularizer active only in training (this one is benign) | check which, and say so |
| loss falls then jumps permanently | a single bad batch or an unstable step | clipping, and inspect the offending batch |
| total loss ↓ but one term flat | a **composite-loss imbalance** — that term is not being optimized (§3b) | read the per-term shares; re-balance at initialization, do not just train longer |
Verify one batch by hand — inputs, targets, shapes, units, and one prediction — before spending a long run.
It costs a minute and catches the errors no amount of tuning will fix.

## 6 — Determinism, checkpoints, instrumentation
Fix and record every seed; note that full determinism on accelerators may be unattainable, in which case run
multiple seeds and report the spread (`ml-robustness` §1). Checkpoint at a regular cadence so a pre-empted or
budget-limited run resumes rather than restarts. Print the progress line from `ml-tree-search` §6 — step,
training loss, validation metric, elapsed — because a long silent fit cannot be diagnosed or honestly reported.

## 7 — A failed fit is not a result about the model
A diverged, NaN, or unconverged run is evidence your training configuration is wrong, **not** evidence that
the model class is unsuitable. Never report it as the model's performance, never let it lose a comparison
(`ml-compare-models` §6), and never quietly drop it — record `status: did_not_converge` with the diagnosis and
what you tried.

## 7b — Before a SWEEP or campaign: verify the configuration once, cheaply
A sweep multiplies one configuration by many fits; verify it before the multiplication.
- **Feasibility.** Run one fit for every distinct family in the pool (each split type, dataset, task
  variant). Every one must return a *measured* score. If a failed fit yields a sentinel or penalty default,
  assert the sentinel count is zero — an aggregate built from sentinels is finite, plausible, and
  meaningless. Any sentinel here is a STOP, not a baseline to train around.
- **Variability.** Print min/mean/max of every input feature over >=2 dissimilar units. A feature that is
  constant or pinned at a bound cannot be learned from; it consumes capacity and contributes nothing.
- **Proxy validity.** If the sweep ranks candidates at reduced cost (subsample, short schedule, small
  resolution), confirm the proxy preserves candidate ORDER against the full setting before trusting it
  (`ml-evaluate`).
- **During the sweep:** track the failure rate per unit. A unit failing on every configuration is a setup
  defect, not exploration — its share of the objective is silently absent until fixed.

## 8 — Emit (into `ml_manifest.json.training`)
```
training: { optimizer, settings: {lr, schedule, warmup, clip, weight_decay, batch_size},
            reason: "<why this optimizer for this shape>",
            epochs_run, stopped_by: "<criterion, not a count; a count only when status is not converged>",
            convergence: {loss_plateau: {met, window, value},
                          val_plateau:  {met, window, value}},
            loss_terms: [{name, weight, units, initial_share, final_share, converged}] | null,
            heldout_residual: {points_n, value, run_log} | null,
            curves_path, seeds: [...], checkpoints_path,
            status: "converged | undertrained | did_not_converge",
            diagnosis: "<if not converged: the signature and what was tried>" }
```

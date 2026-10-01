---
name: ml-method-select
description: >
  Choose the MODEL CLASS and how its scientific constraints are imposed, for the ML Scientist agent. Walks
  a capability ladder from the trivial baseline through linear and sparse/symbolic forms, kernel and GP
  models, tree ensembles, small structured networks, and only then large architectures — climbing a rung
  only when evidence says the current one is beaten. Covers matching capacity to sample count, imposing
  symmetry and admissibility BY CONSTRUCTION rather than by penalty or clipping, choosing a loss that
  matches the metric and the noise, deployment cost when the model runs inside an expensive outer loop,
  and picking a form that can carry uncertainty or be inspected when the deliverable demands it. Emits a
  cited method decision; never invents an architecture the literature does not support. Domain-agnostic.
triggers: ["/ml-method-select", "which model", "which architecture", "model class", "how much capacity", "impose constraints", "invariance", "symbolic regression", "sparse regression", "which loss", "small data"]
version: 1.2.0
---
# ml-method-select — the smallest form that can express the science, constrained by construction

> **If the task SPECIFIED the model form, this ladder does not apply to that choice.** Build what was
> specified (`ml-spec-ledger` §3). The ladder then still earns its keep as a source of *reference* rows — the
> trivial baseline and one simpler model, clearly labelled as extras — so the specified choice can be judged
> against something. Climbing the ladder is for deciding what is unspecified, never for overruling a decision
> that was already made for you.

Two decisions, both cited, both recorded in `ml_manifest.json.method`: **which class of model**, and **how
its constraints are imposed**. Everything after is fitting.

## 1 — The ladder: start at the lowest rung that could work
Climb only when the current rung is *measured* to be insufficient — not when it feels too simple. Every rung
is scored against the rung below it, and against the trivial baseline from `ml-data-discipline`.

| Rung | Class | Take it when | Watch for |
|---|---|---|---|
| 0 | existing/analytic model, or trivial predictor | always run it — it is the floor | if nothing beats it, that is the finding |
| 1 | linear / generalised-linear on domain features | few samples, need interpretability, effects plausibly additive | feature engineering is where the science actually lives — `ml-feature-representation` |
| 2 | **sparse regression over a candidate library** (L1 / elastic net / thresholded ridge) | the FORM is unknown but expressible as a sparse combination of interpretable terms | the library defines what is discoverable; run the whole workflow from `ml-structure-discovery` |
| 2b | **symbolic regression** | you need a compact closed-form expression, not just coefficients | huge search space — constrain operators, complexity, and dimensional consistency; `ml-structure-discovery` |
| 3 | kernel / Gaussian process | small-to-medium data, smooth response, uncertainty wanted for free | cost grows steeply with sample count |
| 4 | tree ensemble (boosted / random forest) | heterogeneous tabular features, robust strong default | cannot extrapolate outside the training range at all |
| 5 | small network (MLP) on engineered/invariant inputs | moderate data, smooth nonlinearity, must be cheap to call | the default over-choice; justify it against rungs 1–4 |
| 6 | structured network (invariant/equivariant, graph, convolutional, basis-expansion output) | the symmetry or topology is essential and known | more code, more ways to be subtly wrong — see §3 |
| 7 | large / pretrained / fine-tuned | a transferable pretrained representation exists for this modality, or the data is genuinely large | see the perceptual-task exception below — for images, text, audio and video this rung is usually the FIRST choice, not the last |

**The perceptual-task exception — read the ladder differently for images, text, audio and video.** For these
modalities the ladder is close to inverted: a **pretrained backbone, fine-tuned** (or used frozen as a feature
extractor with a small head on top) is the correct DEFAULT, and training a network from scratch is the choice
that needs justifying. The reason is that the representation is the hard part and it transfers; with a
few thousand labelled examples a fine-tuned backbone routinely beats a from-scratch network by a wide margin
at a fraction of the compute. Still run rung 0 (the trivial baseline) and still consider the frozen-features
plus simple-classifier option, which is cheap, strong, and gives an honest floor for what fine-tuning buys.
Record the backbone, its pretraining data, and its licence — pretraining data that overlaps your evaluation
set is a leak, and it is one you must check for rather than assume away.

**Capacity heuristic:** compare trainable parameters with independent samples (independent = groups from the
split, not rows). Parameters far exceeding independent samples means you are fitting noise regardless of what
the validation number says. Prefer more structure over more parameters.

## 2 — Rank the candidates you will actually draft
Take `candidate_forms` from the domain contract. Draft in this order: the cited method the task names, then
the simplest rung that could express the target, then one structurally different alternative. Three well-
chosen candidates beat ten variations of one. Each carries its `ref_id`; an uncited form is flagged.

## 3 — Impose constraints BY CONSTRUCTION, in this order of preference
For each entry in the contract's `required_symmetries` and `admissibility`:
1. **Built into the representation or architecture** — invariant features; an output form that cannot violate
   the constraint (a positive parametrisation for a positive quantity, a normalised output for a bounded one,
   a basis expansion that is symmetric by construction). *Best: the constraint cannot be violated, so it needs
   no policing.*
2. **Enforced in the loss** — a penalty term. *Weaker: it trades the constraint against accuracy, and the
   trade is invisible unless you measure the violation separately. If you use a penalty, you must still
   report the violation, not the penalty value.*
3. **Post-hoc projection / clipping** — mapping an inadmissible prediction back into the admissible set.
   *Weakest, and legitimate only as a safety net.* Two rules: project exactly (a single well-posed operation,
   never an alternating loop of partial repairs, which can cycle), and COUNT how often it fires. A model that
   needs frequent repair is the wrong model, and a repair rate near zero on the training range says nothing
   about the application range.
4. **Data augmentation** — as a way of imposing a symmetry it is the weakest: it encourages, never
   guarantees. **But do not conclude augmentation is a weak tool.** As a REGULARIZER on limited perceptual
   data it is often the highest-value single change available, and it is standard practice rather than a
   fallback. Two rules: every transformation must be **label-preserving** for this task (a horizontal flip is
   harmless for many object categories and destroys a task about handedness or text), and augmentation is
   applied to the TRAINING fold only — augmenting before the split copies near-duplicates across partitions,
   which is leakage mode 5.
Record for each constraint: which mechanism, and how it is verified (`ml-evaluate` requires one `validity`
entry per constraint the contract declared).

## 4 — Choose the loss deliberately
- Match the loss to the **deliverable metric**; if they differ, say why and report both.
- Match the loss to the **noise structure** (heteroscedastic weighting, robust loss for heavy tails, a
  likelihood if the noise model is known). An unweighted squared error assumes uniform Gaussian noise —
  usually a decision, rarely a fact.
- **Weighting is a scientific choice.** If some samples/regions matter more, weight them explicitly and
  record the weighting; do not encode importance by duplicating rows.
- Where the target spans orders of magnitude, decide between absolute and relative error and state it —
  this single choice can invert a ranking.

## 5 — Deployment cost is a selection criterion, not an afterthought
If the model will be called inside an expensive outer loop (a simulation step, an optimiser evaluation, a
control loop), then per-call cost, numerical stability, smoothness, and — if the outer loop needs gradients —
differentiability outrank a marginal offline accuracy gain. A compact algebraic or sparse form that the
downstream system can absorb is frequently the *better* deliverable than a larger model with a better offline
score. Record the per-call cost and the interface the downstream worker must implement.

## 6 — Uncertainty and interpretability, if the deliverable needs them
- Needs calibrated uncertainty → GP / quantile regression / deep ensemble / a conformal wrapper over any
  point predictor (`ml-robustness` §6). Decide this NOW: retro-fitting UQ usually means refitting.
- Needs to be read, audited, or transcribed into another system → rungs 1–2b, or a structured form with
  named terms. "Interpretable" means a domain expert can state what each term does.

## 7 — Standing rules
- **Use well-tested libraries** for optimisers, splitters, model classes, and metrics. Hand-rolled training
  loops and hand-rolled metrics are a recurring source of silent error; if you must write one, give it a
  known-answer test first.
- **Cite or flag.** Every model form traces to a `ref_id` from the literature or is explicitly `uncited`.
- **One change per node.** Class, features, loss, and capacity are separate decisions — changing several at
  once makes the resulting metric delta unattributable (`ml-tree-search`).
- **Record the decision, including the rejected rungs and why.** The rejected options are evidence that the
  choice was a choice.

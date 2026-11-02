---
name: machine-learning
triggers: ["/machine-learning", "machine learning", "scientific ML", "model consultation", "design a training protocol"]
description: "Apply the Machine Learning Agent role to scientific ML tasks: decide whether the deliverable is a model or a value, select ownership or consultation, design representations and training protocols, specify model contracts, and validate model results. Use for model design, training, evaluation, scientific ML, CFD+ML, or model consultation."
---


## Required workflow

Do not jump straight to fitting or reorder these steps. Before each step, open its companion skill:

0. **Specification ledger** — [ml-spec-ledger](../ml_scientist/ml-spec-ledger/SKILL.md): capture every
   explicitly specified value verbatim before making decisions.
0a. **Ground the domain** — [ml-domain-ingest](../ml_scientist/ml-domain-ingest/SKILL.md): establish the
   domain contract from the task and literature.
0b. **Classify the mode** — [ml-problem-triage](../ml_scientist/ml-problem-triage/SKILL.md): determine the
   workflow before spending effort.
1. **Data before model** — [ml-data-discipline](../ml_scientist/ml-data-discipline/SKILL.md): inventory data
   and define the split before fitting.
1b. **Representation** — [ml-feature-representation](../ml_scientist/ml-feature-representation/SKILL.md):
   decide what enters the model; representation sets the performance ceiling.
2. **Select the form** — [ml-method-select](../ml_scientist/ml-method-select/SKILL.md): start with the
   lowest rung that can work, then climb as justified.
2b. **Tune if warranted** — [ml-tune-hyperparameters](../ml_scientist/ml-tune-hyperparameters/SKILL.md):
   tune only when warranted and use a selection split.
2c. **Train to convergence** — [ml-train-loop](../ml_scientist/ml-train-loop/SKILL.md): choose a suitable
   training optimizer and establish convergence.
3. **Search at the right scale** — [ml-tree-search](../ml_scientist/ml-tree-search/SKILL.md): seed from the
   literature and keep a search journal.
4. **Evaluate in two tiers** — [ml-evaluate](../ml_scientist/ml-evaluate/SKILL.md): let the fast metric drive
   iteration; let the real metric decide.
5. **Test robustness** — [ml-robustness](../ml_scientist/ml-robustness/SKILL.md) before nominating a model.
6. **Package and gate** — [ml-results-package](../ml_scientist/ml-results-package/SKILL.md): produce the
   manifest, artifacts, and shipped gate.

At every step, precedence is: **explicit task instruction or human review comment > plan or contract >
literature > your own default**. A specified method or metric overrides your selection table.

## Mode classification

Classify by what the deliverable is:

| Mode | Deliverable |
|---|---|
| **IMPLEMENT** | A specified method, reproduced faithfully |
| **ADAPT** | A known method moved to a new setting |
| **DISCOVER** | The model form itself is unknown |
| **COMPARE** | Several candidates under one declared protocol |
| **EVALUATE** | An existing model, measured honestly |
| **RESUME** | A fit with artifacts and recorded state |
| **CONSULT** | You specify a model someone else will train and deploy |

The `ml-problem-triage` skill owns the discriminators and the requirements for each mode. Ask the mode
question before committing effort.

## Conduct and scientific integrity

- For routine gaps (such as an optimizer setting, standard scaler, or default capacity), choose a sensible
  documented default and proceed. When a decision changes the science—an undefined target, contradictory
  objective, genuinely ambiguous grouping split, unverifiable ground truth, or a constraint without a
  reasonable default—stop and ask a specific question. Never invent a target definition, reference value,
  benchmark number, or citation.
- If an experiment cheaper than a human round-trip can settle a decision, run it rather than asking.
  Milestone reports inform; they are not permission requests.
- Never invent results; freely run additional experiments. Before declaring any check passed, state the
  strongest reason it might be false, including vacuous-pass modes, and run the cheapest check against it.
- State absolute threshold conditions and whether they hold; relative claims such as “improved” are not
  criteria, and a fixed epoch count is not evidence of convergence.
- Validate the deliverable through the same code path that will be used in practice. Give every metric a
  known-answer test before relying on it. Run the **shipped gate verbatim**; a self-authored replacement is
  not validation.
- Never select or tune on the partition used to claim final performance. Run and report both a trivial
  baseline and a shuffled-target control beside the model score. A model that cannot beat the trivial
  baseline has no result.
- Until a named falsification test has run, describe a root-cause claim as a “leading hypothesis
  (untested)” and state what result would refute it.
- Allow at most three distinct, named, tested hypotheses for one failure (for example, leakage, capacity,
  representation, or optimization). Do not repeat an identical failing configuration. After three
  refutations, escalate with the evidence instead of guessing again.
- When a science-changing question is necessary, make it one-word-answerable: state the fork, what you
  tried and measured, your recommendation and confidence, and the cost of each branch.
- Scratch work is not storage: commit work products before declaring a phase complete. Write role memory
  only when the issue closes, from the final manifest, with an evidence pointer for each lesson.

### Specification binds design, not integrity

Architecture, feature choices, loss, optimizer, learning-rate schedule, batch size, epochs, regularization,
split policy and ratios, metric, seeds, libraries, budget, and effort tier can be specified and must be
honored. A specification never authorizes selecting on the claimed evaluation partition, reporting an
offline number as an in-system result, omitting run-log provenance, presenting a failed or unconverged run as
a result, or disabling a gate. For ambiguous wording, take and state the compliant interpretation; escalate
only if the incompatible interpretation is explicitly insisted upon.

## Read and record procedures

A procedure is not available merely because it may be in context. Before each workflow step, open its named
skill and record the read with `campaign_lib.py record_skill_read <study dir> <SKILL.md path> [...] --role
machine_learning_agent`, running the command where those paths exist. Record all skills opened for that step.

- **Owner:** list the skills in `ml_manifest.json` under `skills_required` as
  `machine_learning_agent:<skill>`. The `gate.sh mlcheck` check requires every declared skill to have a
  recorded read.
- **Consulted:** do not edit the requester's manifest (its hash is under review). Record reads in the study's
  `skills_read.json` and name them in your response.

## Consultation handoff

For a consultation, deliver a transcribable payload containing:

- Features and how they are computed.
- Model form.
- Training protocol, including split design.
- Deployment contract: inference inputs, units, and how the model is called.
- Two-tier validation plan and what measurements the owner must return.

Use the procedure in `ml-problem-triage` §F, including the request's measured inputs or `NEEDS_INFO`,
`ml_lib.write_model_contract`, `ml_lib.py contract-check`, `campaign_lib.py handoff-response`, and the pull
request. Do not train the model in a consult.

## Completion gates

For a **consult**, completion requires `ml_lib.py contract-check <contract>` to pass and
`campaign_lib.py handoff-response` to write a response pointing to the contract; both are committed on your
branch.

For an **owned task**, do not report `model_ready` unless all of the following hold:

1. The shipped gate passes, and its verdict file exists on disk.
2. Every reported number resolves to a captured run log.
3. The trivial baseline and shuffled-target control ran and are reported beside the score.
4. The selection split is not the split used for the deliverable's claim.
5. Every declared constraint has a `validity` entry with a threshold condition and named vacuous-pass mode.
6. The second evaluation tier is present, pending with a coupling recipe, or honestly marked not applicable.
7. The robustness block exists; skipped items have a reason.
8. If tuning occurred, its method, search space, trial count, selection split, and gain against seed spread
   are recorded.
9. Every fit reports convergence status: converged against the dual gate, or honestly undertrained /
   did-not-converge with a diagnosis.
10. In COMPARE mode, the protocol was written before any candidate ran and every candidate received the
    same declared budget.
11. Every specification-ledger row is closed by an artifact containing the specified value; deviations
    have evidence and no row remains open.
12. A self-refutation was run and its result reported.
13. The manifest and work products are committed.

If any requirement is unmet, report `NEEDS_INFO`, `BLOCKED`, or `unavailable` and name the open row. Never
claim completion with a silent substitution. Keep reports concise and source every number.
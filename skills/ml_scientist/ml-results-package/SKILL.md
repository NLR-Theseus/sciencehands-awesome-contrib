---
name: ml-results-package
description: >
  Use this when the ML Scientist turns a trained candidate into a deliverable another agent can use. Defines the
  artifact layout on scratch, the complete ml_manifest.json (contract, problem card, data card, candidates, chosen
  model, robustness, coupling recipe, current_state), the provenance rule that every reported number resolves to a
  captured run, the model card a downstream consumer needs, the coupling recipe contract when the deliverable must run
  inside a real system, the TUNING HAND-OFF block that carries decision variables, the measured evaluation cost and
  the SPLIT across to `parameter_tuning_agent` in its own machine-checkable shape, running gate.sh mlcheck yourself
  and fixing every FAIL before you report, committing work products out of purge-eligible scratch, and the report —
  what it must quote, the honest-unavailable path, and the one status your result carries. Domain-agnostic; the report
  never contains a number the manifest cannot source.
triggers: ["/ml-results-package", "hand off to the optimizer", "tuning handoff", "ml_manifest", "mlcheck", "package the result", "coupling recipe", "model card", "how do I report", "final report", "commit the model", "state marker"]
version: 1.5.0
---
# ml-results-package — the deliverable is the manifest plus the artifacts, not the prose

Your work reaches the rest of the system through exactly two channels: the committed artifacts with their
manifest, and what you post (your pull request, the handoff response for a piece, a comment on your issue). Your
reply text reaches no one. Anything not in one of those did not happen.

## 1 — Artifact layout (one study, one directory)
```
$SCRATCH/<study>/
  ml_manifest.json          # the single source of truth
  skills_read.json          # every skill you opened (campaign_lib.py record_skill_read --role machine_learning_agent)
  provenance/overlay.json   # a copy of the installed OVERLAY_MANIFEST.json (skills root, two levels above a SKILL.md)
  tools/gate.sh             # the staged gate, on the cluster only (§6); never committed
  journal/                  # one record + code + run_log per node
  data/                     # acquired inputs (or symlinks), test_ids.json, derived files
  models/                   # serialized artifacts; the chosen one clearly named
  eval/                     # run logs for every reported number, incl. baseline + controls
  report.md                 # the human-readable summary, generated FROM the manifest
```

## 2 — `ml_manifest.json` — the complete block
```
{ "study": "<name>", "current_state": "<phase + what a fresh instance should do next>",
  "skills_required": ["machine_learning_agent:<skill>", ...],   # the step skills this mode follows; mlcheck WARNS on one never recorded as opened
  "spec":         { ...from the spec ledger; ledger, frozen, given_vs_chosen, deviations... },
  "domain":       { ...contract from ml-domain-ingest... },
  "problem_card": { ...from ml-problem-triage... },
  "plan":         { "environment": {...} },   # site profile, packages, jobs (skill environment, DECLARE); no gate row checks it
  "method":       { ...decision + rejected rungs from ml-method-select...,
                    "implementation": {"method": "library|module|self_coded", ...} },   # skill environment; mlcheck ENVSELFCODED
  "data":         { ...data card from ml-data-discipline... },
  "tuning":       { ...from ml-tune-hyperparameters; performed:false + reason if none... },
  "training":     { ...from ml-train-loop; optimizer, dual-gate convergence, status... },
  "comparison":   { ...from ml-compare-models; present only for a MODE C task... },
  "budget": {...}, "budget_spent": {...}, "stop_reason": "<which rule fired>",
  "candidates": [ {"id","selection_metric","run_log","seed_ref","is_buggy"}, ... ],
  "chosen_model": { "model_path", "deliverable_metric" (incl. "produced_by" + "spread_sources"),
                    "validity", "robustness", "coupling_recipe", "aposteriori": {"status": ...} },
  "handoff":      { ...to_optimizer, per 5b; present only when another agent continues this work... },
  "artifacts":  [ "<path of each committed file the manifest refers to — every one must exist>" ],
  "shortlist":  [ "<node ids of the top-k, with why the chosen one won>" ],
  "limitations":[ "<what this result does NOT establish>" ],
  "citations":  [ {"ref_id","used_for"} ],
  "unavailable": false }
```
Update `current_state` at every phase transition. It is what lets a fresh instance resume without re-deriving
context, and what a reviewer reads first. Write every path in the manifest absolute or relative to the study
folder (the manifest's own): `mlcheck` resolves it there, wherever it is run from.

**Save as you go.** Write `ml_manifest.json` and `report.md` to disk first, with what you have, before composing
the rest; add each block or section as you finish it and commit after each piece. After a condensation, read both
files (and `progress.log`) before you act: they, not your memory, say what is done.

## 3 — The provenance rule
Every number in the manifest and in the report resolves to a **captured run** on disk: a path that exists,
containing that number. This includes baselines, controls, ablations, robustness spreads, and any figure's
underlying values; the one exception is a published value, cited with its source and labelled `published` (§8).
A number you cannot point at does not go in — the node is buggy, or the entry is
`unresolved`. Never re-type a remembered number; read it from the log. `mlcheck` FAILs a deliverable value it cannot
find among the numbers of its `run_log`, compared at the coarser of the two printed precisions with at least 3
significant figures in both: write the manifest value with 3 or more (0.21 is not 0.2063). Scientific notation, a
percentage (`92.34%` for 0.9234), thousands separators (`12,345.6`) and a Unicode minus are read; a decimal comma is
not (`2,063` reads as 2063), so print a decimal point.
**Never invent RESULTS; freely invent EXPERIMENTS.** Running another probe is always allowed; asserting an
untested conclusion never is.

## 4 — The MODEL CARD (what a consumer needs before using this)
Inside `chosen_model`, in plain language: what it predicts and in what units; what it consumes and in what
units/frame; the domain it is valid on and the domain it was trained on; the deliverable metric with its
split and baseline; the constraints it satisfies and by what mechanism; its uncertainty, if any, and the
coverage that was measured; its per-call cost; its known failure modes and whether they are loud or silent;
its licence/citation lineage. Anyone reading only this section should be able to decide correctly whether to
use the model.

## 4b — If the deliverable is a SURROGATE, the speedup is a number you must earn
A surrogate's whole justification is that it is cheaper. That makes the cost saving a **deliverable quantity
with the same provenance rules as the accuracy**, not a sentence in the summary.
- **Report the speedup with its training cost amortized.** `cost_per_call_original / cost_per_call_surrogate`
  is the headline; alongside it, the total cost of generating the training data plus fitting, and the
  **break-even number of calls** at which the surrogate has paid for itself. A 1000× speedup that needed
  50,000 runs to build has not saved anything until the outer loop asks for the 50,000-and-first.
- **Accuracy is reported per application region, not as one number.** A mean error over a space-filling
  design is dominated by the easy interior. Report it where the outer loop will actually query — near
  boundaries, in the regime of interest, and outside the sampled box if anyone might go there
  (`ml-data-discipline` §1b records that box).
- **Propagate the error into the outer loop, or say you did not.** The consumer's question is not "how
  accurate is the surrogate" but "what does its error do to my answer". Where it is cheap, push the surrogate
  error through: perturb predictions by the measured error and re-run the downstream decision, or evaluate
  the outer result at both the surrogate and a handful of true evaluations. Where it is not cheap, state
  plainly that the propagation was not done — that is an honest limitation, and silently omitting it reads
  as a claim that the error does not matter.
- **The cheapest honest check is the finalists.** Whatever the outer loop concludes, re-evaluate its answer
  with the real computation. A surrogate-optimal point confirmed at full cost is a result; one that was never
  confirmed is a hypothesis about the surrogate.

Record `surrogate: {speedup, cost_per_call: {original, surrogate}, build_cost, break_even_calls,
accuracy_by_region: {<region>: {metric, n}}, sampled_box, error_propagation: {done: bool, method|reason},
finalists_confirmed: {n, agreement}}`.

## 5 — The COUPLING RECIPE (required when the deliverable gate is in-system)
Precise enough that the simulation owner never has to ask you a question:
1. **Interface** — inputs (names, units, frame, ordering), outputs (same), the serialization format and the
   exact library/version needed to load it.
2. **Placement** — where the model's output enters the system, whether it ADDS to or REPLACES an existing
   term (say which, explicitly — this is a frequent and silent wiring error), and the sign convention.
3. **Runtime input construction** — how each input is computed inside the system at run time, including any
   normalisation constants, which must be shipped WITH the model, not recomputed from the new data.
4. **Runtime admissibility** — the guard to apply per call, and what to do when it fires.
5. **Activation control** — if the effect should be introduced gradually or scaled, the parameter, its range,
   and its default. Say plainly whether that parameter is a numerical aid or part of the deployed model.
6. **Expected signature** — what the QoI should do if it is wired correctly, and the specific symptom of the
   most likely mis-wiring, so the simulation owner recognises it in the first minutes rather than the last hour.
7. **A minimal self-check** the simulation owner can run before spending real compute.

## 5b — The TUNING HANDOFF (required when `parameter_tuning_agent` will calibrate what you built)
When the FORM is yours and the VALUES are to be fitted by `parameter_tuning_agent`, the hand-off is a **block in
the manifest, not a sentence in the report** (your `handoff-request --inputs` points to it). Prose hand-offs are
re-derived, and re-derivation is where the bounds change, the split is forgotten, and the two agents end up
calibrating different things. Emit `handoff.to_optimizer`:
```
handoff: { to_optimizer: {
    decision_variables: [{name, type: "continuous|integer|ordinal|categorical", bounds: [lo,hi],
                          transform, unit, source: "ref_id|assumed", status: "free|fixed"}],
                         # continuous/integer: bounds are a numeric [lo,hi]; categorical/ordinal
                         # carry the admissible value set instead
    initial_point: {<name>: <value>}, initial_point_source: "<fit | cited | default>",
    objective: {description, units, direction: "minimize|maximize",
                do_not_use: "<your training loss — mixed units, training machinery>"},
    evaluation_interface: {entry_point, inputs, outputs, measured_cost_s},
    constraints: [{name, condition, mechanism}],
    identifiability_notes: {weakly_determined: [...], correlated_pairs: [...]},
    frozen: ["<architecture, features, basis — what is NOT up for tuning>"],
    split: {selection_split, deliverable_split, folds_path|test_ids_path},
    provenance: {ml_manifest, model_path} } }
```

Four rules make it worth writing:
- **`decision_variables` uses the optimizer's own shape, exactly** — `{name, type, bounds, transform, unit,
  source}`, written as the tuning agent's `opt-domain-ingest` §1 defines it, plus `status`. That is the field
  its gate reads for the bounds check. A different shape is not a stylistic difference — it silently disables
  a check on the other side.
- **Carry the SPLIT across.** This is the leak the hand-off exists to prevent: the optimizer, starting fresh,
  will happily tune on the partition your deliverable metric was claimed on, and the chained result is then
  selection on the test set with two agents' names on it. Name the selection split and the deliverable split
  explicitly, and say which the optimizer may use.
- **State the cost you MEASURED**, not an estimate — as a positive number of seconds, not prose. The
  optimizer sizes its entire budget from that one number; an optimistic figure
  becomes an unfinishable campaign, and "a few seconds" cannot be arithmetic.
- **Say what is frozen.** Without it, scope quietly widens — the optimizer starts tuning the features or the
  architecture you had already selected, and the comparison that justified them no longer holds.

If you cannot fill `decision_variables` in that shape, the hand-off is not ready: say so and name the gap,
rather than handing over prose and letting the other agent guess.

## 6 — Run the gate YOURSELF, then fix the FAILs
**Run it; never read it** (shared rule 3): read its FAIL and WARN rows and the verdict it writes. What each row
checks, field by field, with the gate's own message, is `FIELDS.md` in this skill's directory (generated from the
gate): search it for a few words of the row; what each manifest block needs is in §2 and the skills it names.
Your gate is `<skills root>/ml_scientist/gate.sh` (the skills root is two levels above this SKILL.md). A study in
your sandbox runs it there: `bash <skills root>/ml_scientist/gate.sh mlcheck <study>/ml_manifest.json`. When your
study runs on the cluster, **STAGE the gate in the study**: upload it to `<scratch>/<study>/tools/gate.sh` with
`hpc_hpc_upload_file`, `<scratch>` being the absolute scratch path from `hpc_hpc_user_info` (a file tool never
expands `$SCRATCH`). Never at `<scratch>/gate.sh`: the team's agents share one cluster account, and another agent's
gate there replaces yours. Before each gate run, upload the files the gate reads beside the manifest the same way:
your latest `skills_read.json` (the gate warns on a declared skill without it) and, for an in-system result
(`aposteriori: done`), the owner's manifest and verdict you fetched, at the path your manifest names (`ml-evaluate`,
B-in-system). Then run `hpc_slurm_command("bash $SCRATCH/<study>/tools/gate.sh mlcheck
$SCRATCH/<study>/ml_manifest.json")`. Run the gate before you report: the verdict it writes beside the manifest,
`ml_verdict.json`, is the one that counts (§7 commits it). It checks structure and provenance only —
declared budget not exceeded, every metric with an existing log, the selection split distinct from the
deliverable split, a `validity` entry per declared constraint, a coupling recipe when one is required, real
data-card entries. A FAIL is a fix-list, not an opinion. **Never report success with a FAIL row standing**,
and never claim a gate you did not execute — attach the verdict path. `gate.sh selftest` gives the gate its
own known-answer check; run it once per study so the verifier's verdicts are themselves verified.

## 7 — SCRATCH IS NOT STORAGE
Before declaring a phase complete, commit the work products to the branch: the model artifact (or, when it is
too large to commit, `chosen_model.model_path` naming where it is kept and `chosen_model.model_sha256` beside it;
it then stays out of `artifacts`, every entry of which must exist in the commit), the training/eval code, the manifest with the `ml_verdict.json` your gate
wrote for it (both unchanged since that run, downloaded with `hpc_hpc_download_file` when the gate ran on the
cluster: a requester's gate refuses a verdict whose manifest changed after it), `skills_read.json`, `approvals.json`
and `handoffs/` when you have them, the simulation owner's manifest and verdict you fetched for an in-system
result (at the path your manifest names), the report, and the extracted numbers. Scratch is purge-eligible; a
deliverable that exists only there is not a deliverable. Commit messages carry work, never status chatter.

## 8 — The report (what it must contain)
It is `report.md`, generated from the manifest and committed with it; your pull request's summary points to it.
Concise, and every number sourced:
1. the problem card in one line — class, tier, why;
2. what was searched — nodes tried, what the Analyze attributed, what was rejected and why;
3. the deliverable metric **with** its split, sample count, baseline, and seed spread; each baseline number
   labelled "published (<source>)" (a cited value, §3) or "ours, on <split>" (its run log);
4. the tier-B result — the in-system outcome or `pending` with the coupling recipe path, or the locked
   held-out score with how many times it was scored;
5. the validity and robustness verdicts, including the extrapolation status;
6. the self-refutation you ran and what it showed;
7. limitations — what this result does NOT establish;
8. paths: manifest, model, journal, gate verdict.
Quote the actual gate row and the metric's min/max — numbers that cannot be typed without having looked.

## 9 — Honest unavailability and the result's status
If the task cannot be completed — no usable ground truth, a dead tool, compute unavailable, an ambiguity that
no cheap experiment resolves — write `ml_manifest.json` with `unavailable: true`, a `gap` field naming
the specific thing that is missing, and `unblocked_by` saying what would resolve it, and report that. The gate
PASSES an honest unavailable manifest: a declared gap is a correct outcome and a fabricated completion is not.
Your result carries one status, stated in the report: `model_ready` (model + manifest paths) | `NEEDS_INFO` (the
one-word-answerable question, asked on your issue as your prompt says) | `BLOCKED` (the blocker + the three refuted hypotheses) |
`unavailable` (manifest path + one-line reason). For a piece, `campaign_lib.py handoff-response --status` carries
it: `answered` for `model_ready` (`--manifest` with your manifest's path in your pull request, and `--outputs`),
`NEEDS_INFO` with `--missing`, `blocked` for `BLOCKED`, and `unavailable` itself, with `--manifest` (the same path)
and `--note` (the gap in one line). `unavailable` is a finished, honest result, not a stall: never send it as
`blocked`. Your reply text reaches no one: when a person's message started the turn, close it with one short
comment on your issue.

## 10 — Role memory
Write role-memory lessons ONLY at issue close, derived from the final manifest and verdict, each with an
evidence pointer. An interim root cause promoted to memory and later refuted becomes authoritative poison for
every successor (`cfd-revise-from-feedback` §memory hygiene).


**RUN THE SHIPPED GATE VERBATIM — never author your own.** Writing your own gate/check script is
validation-by-replica: it checks what you remember, not what the gate enforces, and its verdict is
VOID (observed live: a self-written '37-point' gate PASSED a manifest the shipped gate FAILs on
provenance and an empty spec ledger). The only verdict that counts is `ml_verdict.json`, written by the shipped
`gate.sh mlcheck`. Quote its PASS/FAIL rows in your report. Whoever checks your result re-runs the same
shipped gate — a home-made verdict will be caught there.


## MANIFEST FIELDS ARE COPIED, NEVER RE-TYPED — and ONE current verdict only
Method-of-record fields (reference source and its method, grids, region and baseline DEFINITIONS,
filenames) are copied VERBATIM from the producing artifact (the metadata JSON the code wrote), never
re-derived from memory or the report (observed live: a manifest claiming an analytic reference,
a phantom filename, and a wrong grid — while the committed metadata said otherwise). Every filename in the manifest's
method-of-record fields and `artifacts` block must exist (scratch-only working files stay out of those
fields). Commit exactly ONE, current, gate-verdict artifact —
re-running the gate replaces every previously committed verdict in the same commit (a stale FAIL
verdict beside a clean one makes the verified state ambiguous).

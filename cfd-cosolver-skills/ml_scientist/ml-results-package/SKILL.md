---
name: ml-results-package
description: >
  Turn a trained candidate into a deliverable another agent can use, for the ML Scientist agent. Defines
  the artifact layout on scratch, the complete ml_manifest.json (contract, problem card, data card,
  candidates, chosen model, robustness, coupling recipe, current_state), the provenance rule that every
  reported number resolves to a captured run, the model card a downstream consumer needs, the coupling
  recipe contract when the deliverable must run inside a real system, running gate.sh mlcheck yourself and
  fixing every FAIL before returning, committing work products out of purge-eligible scratch, and the final
  text report — what it must quote, the honest-unavailable path, and the state markers the cosolver reads.
  Domain-agnostic; the report never contains a number the manifest cannot source.
triggers: ["/ml-results-package", "ml_manifest", "mlcheck", "package the result", "coupling recipe", "model card", "how do I report", "final report", "commit the model", "state marker"]
version: 1.2.0
---
# ml-results-package — the deliverable is the manifest plus the artifacts, not the prose

Your work reaches the rest of the system through exactly two channels: the artifacts on disk with their
manifest, and your final text message. Anything not in one of those did not happen.

## 1 — Artifact layout (one study, one directory)
```
$SCRATCH/<study>/
  ml_manifest.json          # the single source of truth
  journal/                  # one record + code + run_log per node
  data/                     # acquired inputs (or symlinks), test_ids.json, derived files
  models/                   # serialized artifacts; the chosen one clearly named
  eval/                     # run logs for every reported number, incl. baseline + controls
  report.md                 # the human-readable summary, generated FROM the manifest
```

## 2 — `ml_manifest.json` — the complete block
```
{ "study": "<name>", "current_state": "<phase + what a fresh instance should do next>",
  "spec":         { ...from the spec ledger; ledger, frozen, given_vs_chosen, deviations... },
  "domain":       { ...contract from ml-domain-ingest... },
  "problem_card": { ...from ml-problem-triage... },
  "method":       { ...decision + rejected rungs from ml-method-select... },
  "data":         { ...data card from ml-data-discipline... },
  "tuning":       { ...from ml-tune-hyperparameters; performed:false + reason if none... },
  "training":     { ...from ml-train-loop; optimizer, dual-gate convergence, status... },
  "comparison":   { ...from ml-compare-models; present only for a MODE C task... },
  "budget": {...}, "budget_spent": {...}, "stop_reason": "<which rule fired>",
  "candidates": [ {"id","selection_metric","run_log","seed_ref","is_buggy"}, ... ],
  "chosen_model": { "model_path", "deliverable_metric" (incl. "produced_by" + "spread_sources"),
                    "validity", "robustness", "coupling_recipe", "aposteriori": {"status": ...} },
  "artifacts":  [ "<path of each committed file the manifest refers to — every one must exist>" ],
  "shortlist":  [ "<node ids of the top-k, with why the chosen one won>" ],
  "limitations":[ "<what this result does NOT establish>" ],
  "citations":  [ {"ref_id","used_for"} ],
  "unavailable": false }
```
Update `current_state` at every phase transition. It is what lets a fresh instance resume without re-deriving
context, and what a reviewer reads first.

## 3 — The provenance rule
Every number in the manifest and in the report resolves to a **captured run** on disk: a path that exists,
containing that number. This includes baselines, controls, ablations, robustness spreads, and any figure's
underlying values. A number you cannot point at does not go in — the node is buggy, or the entry is
`unresolved`. Never re-type a remembered number; read it from the log.
**Never invent RESULTS; freely invent EXPERIMENTS.** Running another probe is always allowed; asserting an
untested conclusion never is.

## 4 — The MODEL CARD (what a consumer needs before using this)
Inside `chosen_model`, in plain language: what it predicts and in what units; what it consumes and in what
units/frame; the domain it is valid on and the domain it was trained on; the deliverable metric with its
split and baseline; the constraints it satisfies and by what mechanism; its uncertainty, if any, and the
coverage that was measured; its per-call cost; its known failure modes and whether they are loud or silent;
its licence/citation lineage. Anyone reading only this section should be able to decide correctly whether to
use the model.

## 5 — The COUPLING RECIPE (required when the deliverable gate is in-system)
Precise enough that the downstream worker never has to ask you a question:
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
   most likely mis-wiring, so the worker recognises it in the first minutes rather than the last hour.
7. **A minimal self-check** the worker can run before spending real compute.

## 6 — Run the gate YOURSELF, then fix the FAILs
First **STAGE the gate next to the manifest**: copy `gate.sh` from your skills directory
(`skills/ml_scientist/gate.sh`) to `$SCRATCH/gate.sh` — the cosolver independently re-runs
`bash $SCRATCH/gate.sh mlcheck <manifest>` after you return, and an unstaged gate breaks that
verification. Then `bash gate.sh mlcheck <ml_manifest.json>` before you return. It checks structure and provenance only —
declared budget not exceeded, every metric with an existing log, the selection split distinct from the
deliverable split, a `validity` entry per declared constraint, a coupling recipe when one is required, real
data-card entries. A FAIL is a fix-list, not an opinion. **Never report success with a FAIL row standing**,
and never claim a gate you did not execute — attach the verdict path. `gate.sh selftest` gives the gate its
own known-answer check; run it once per study so the verifier's verdicts are themselves verified.

## 7 — SCRATCH IS NOT STORAGE
Before declaring a phase complete, commit the work products to the branch: the model artifact (or a pointer
plus its checksum if it is too large), the training/eval code, the manifest, the report, and the extracted
numbers. Scratch is purge-eligible; a deliverable that exists only there is not a deliverable. Commit messages
carry work, never status chatter.

## 8 — The final report (what it must contain)
Concise, and every number sourced:
1. the problem card in one line — class, tier, why;
2. what was searched — nodes tried, what the Analyze attributed, what was rejected and why;
3. the deliverable metric **with** its split, sample count, baseline, and seed spread;
4. the tier-B result — the in-system outcome or `pending` with the coupling recipe path, or the locked
   held-out score with how many times it was scored;
5. the validity and robustness verdicts, including the extrapolation status;
6. the self-refutation you ran and what it showed;
7. limitations — what this result does NOT establish;
8. paths: manifest, model, journal, gate verdict.
Quote the actual gate row and the metric's min/max — numbers that cannot be typed without having looked.

## 9 — Honest unavailability and state markers
If the task cannot be completed — no usable ground truth, a dead tool, compute unavailable, an ambiguity that
no cheap experiment resolves — write `ml_manifest.json` with `unavailable: true`, a `gap` field naming
the specific thing that is missing, and `unblocked_by` saying what would resolve it, then RETURN. The gate PASSES an honest unavailable manifest: a declared gap is a correct
outcome and a fabricated completion is not.
End every turn with a final text message carrying a `<<<STATE>>>` block:
`model_ready` (model + manifest paths) | `NEEDS_INFO` (the one-word-answerable question) |
`BLOCKED` (the blocker + the three refuted hypotheses) | `unavailable` (manifest path + one-line reason).
A turn that ends on a tool call reaches the cosolver as nothing at all, and the work is lost.

## 10 — Role memory
Write role-memory lessons ONLY at issue close, derived from the final manifest and verdict, each with an
evidence pointer. An interim root cause promoted to memory and later refuted becomes authoritative poison for
every successor (`cfd-revise-from-feedback` §memory hygiene).


**RUN THE SHIPPED GATE VERBATIM — never author your own.** Writing your own gate/check script is
validation-by-replica: it checks what you remember, not what the gate enforces, and its verdict is
VOID (observed live: a self-written '37-point' gate PASSED a manifest the shipped gate FAILs on
provenance and an empty spec ledger). The only verdict that counts is `ml_verdict.json`, written by the staged
`gate.sh mlcheck`. Quote its PASS/FAIL rows in your report. The cosolver independently re-runs the same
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

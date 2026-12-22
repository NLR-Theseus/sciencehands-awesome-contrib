---
name: opt-results-package
description: >
  Use this when the Optimizer turns a converged search into a deliverable another agent can use. Defines the artifact
  layout on scratch, the complete opt_manifest.json (contract, problem card, method, trace, initial and best,
  convergence, constraints, robustness, held-out result, coupling recipe, current_state), the provenance rule that
  every reported number is a row in the trace, the parameter card a downstream consumer needs, the coupling recipe
  contract when the parameters must run inside a real system, running gate.sh optcheck yourself and fixing every FAIL
  before you report, committing work products out of purge-eligible scratch, and the report — what it must quote, the
  honest-unavailable path, and the one status your result carries. Domain-agnostic; the report never contains a number
  the trace cannot source.
triggers: ["/opt-results-package", "opt_manifest", "optcheck", "package the result", "coupling recipe", "parameter card", "final report", "how do I report", "commit the parameters", "state marker"]
version: 1.4.0
---
# opt-results-package — the deliverable is the manifest plus the trace, not the prose

Your work reaches the rest of the system through exactly two channels: the committed artifacts with their
manifest, and what you post (your pull request, the handoff response for a piece, a comment on your issue). Your
reply text reaches no one. Anything not in one of those did not happen.

## 1 — Artifact layout (one study, one directory)
```
$SCRATCH/<study>/
  opt_manifest.json         # the single source of truth
  skills_read.json          # every skill you opened (campaign_lib.py record_skill_read --role parameter_tuning_agent)
  provenance/overlay.json   # a copy of the installed OVERLAY_MANIFEST.json (skills root, two levels above a SKILL.md)
  tools/gate.sh             # the staged gate, on the cluster only (§6); never committed
  opt_trace.jsonl           # every evaluation, append-only (results_db.jsonl instead when tuning_lib ran the search)
  optimizer/                # optimizer state for resume/warm-start (tuning_lib: optimizer/cmaes_state.pkl, its sidecar beside it)
  eval/                     # per-evaluation logs, incl. the initial point and the held-out runs
  params/                   # the chosen parameter set(s) in the exact format the consumer needs
  report.md                 # human-readable summary, generated FROM the manifest
```

## 2 — `opt_manifest.json` — the complete block
```
{ "study": "<name>", "current_state": "<phase + what a fresh instance should do next>",
  "skills_required": ["parameter_tuning_agent:<skill>", ...],   # the step skills this mode follows; optcheck WARNS on one never recorded as opened
  "spec":         { ...from the spec ledger; ledger, frozen, given_vs_chosen, deviations... },
  "domain":       { ...contract from opt-domain-ingest... },
  "problem_card": { ...from opt-problem-triage... },
  "plan":         { "environment": {...} },   # site profile, packages, jobs (skill environment, DECLARE); no gate row checks it
  "method": {"name","library","version","settings","rationale","rejected_alternatives",
             "gradient_check": {...} | {"status":"not_applicable","reason":...},
             "implementation": {"method": "library|module|self_coded", ...}},   # skill environment; optcheck ENVSELFCODED
  "budget": {...}, "budget_spent": {...}, "stop_reason": "<which rule fired>",
  "trace_path": "...", "initial": {...}, "best": {...},
  "proxy_agreement": {...} | null,
  "convergence": {"criterion","met","value","window"},
  "chosen": { "params": {"<name in domain.decision_variables>": <physical value>, ...}, "constraints", "robustness", "held_out",
              "multi_objective": {...},   # only when objectives > 1 (opt-multi-objective section 6)
              "coupling_recipe", "aposteriori": {"status": ...} },
  "artifacts":  [ "<path of each committed file the manifest refers to — every one must exist>" ],
  "shortlist":   [ "<tied/runner-up sets, and why the chosen one won>" ],
  "limitations": [ "<what this result does NOT establish>" ],
  "citations":   [ {"ref_id","used_for"} ],
  "unavailable": false }
```
Update `current_state` at every phase transition — it is what lets a fresh instance resume without
re-deriving context, and what a reviewer reads first. Write every path in the manifest absolute or relative to the
study folder (the manifest's own): `optcheck` resolves it there, wherever it is run from.

**Save as you go.** Write `opt_manifest.json` and `report.md` to disk first, with what you have, before composing
the rest; add each block or section as you finish it and commit after each piece. After a condensation, read both
files (and `progress.log`) before you act: they, not your memory, say what is done.

## 3 — The provenance rule
Every number in the manifest and the report is a **row in the trace** or a captured `eval_log` on disk. This
includes the initial-point value, the held-out values, the repeats, the sensitivity deltas, and any figure's
underlying numbers. Never re-type a remembered value; read it from the trace.
**Never invent RESULTS; freely invent EXPERIMENTS.** Another probe is always allowed; an untested conclusion
never is.

## 4 — The PARAMETER CARD (what a consumer needs before using these values)
In plain language: each parameter's name, value, **unit**, and the transform already inverted; the objective
it optimizes and its direction; the conditions it was tuned on and the conditions it was validated on; which
bounds are active and whether they were cited or assumed; the objective at the initial point, at the tuning
optimum, and on the held-out conditions; the constraint margins; the parameter uncertainty and any correlated
directions; and the known failure modes with whether they are loud or silent. Anyone reading only this
section should be able to decide correctly whether to use these values.
**Report the values in the space they will be used in** — inverse-transform before reporting, and say so.
Reporting a log-space value as if it were the physical one is a silent, total error.

## 5 — The COUPLING RECIPE (required when the deliverable gate is in-system)
Precise enough that the simulation owner never has to ask you a question:
1. **Where each parameter goes** — the exact name, file/dictionary/field, format and unit in the target
   system, and whether it replaces an existing value or is added to one.
2. **The complete set** — every parameter, including those you left at their defaults, so the downstream run
   is reproducible from the recipe alone. A partially specified set is the classic cause of an unreproducible
   in-system result.
3. **Runtime constraints** — the guard to apply, when to apply it, and what to do when it fires.
4. **Activation control** — if the change should be introduced gradually, the parameter, range, and default,
   and whether it is a numerical aid or part of the deployed configuration.
5. **Expected signature** — what the system quantity should do if the parameters are applied correctly, and
   the specific symptom of the most likely mis-application, so the simulation owner recognises it in the first
   minutes.
6. **A minimal self-check** the simulation owner can run before spending real compute.

## 6 — Run the gate YOURSELF, then fix the FAILs
**Run it; never read it** (shared rule 3): read its FAIL and WARN rows and the verdict it writes. What each row
checks, field by field, with the gate's own message, is `FIELDS.md` in this skill's directory (generated from the
gate): search it for a few words of the row; what each manifest block needs is in §2 and the skills it names.
Your gate is `<skills root>/optimizer/gate.sh` (the skills root is two levels above this SKILL.md). A study in your
sandbox runs it there: `bash <skills root>/optimizer/gate.sh optcheck <study>/opt_manifest.json`. When your study
runs on the cluster, **STAGE the gate in the study**: upload it to `<scratch>/<study>/tools/gate.sh` with
`hpc_hpc_upload_file`, `<scratch>` being the absolute scratch path from `hpc_hpc_user_info` (a file tool never
expands `$SCRATCH`). Never at `<scratch>/gate.sh`: the team's agents share one cluster account, and another agent's
gate there replaces yours. Before each gate run, upload the files the gate reads beside the manifest the same way:
your latest `skills_read.json` (the gate warns on a declared skill without it) and, for an in-system result
(`aposteriori: done`), the owner's manifest and verdict you fetched, at the path your manifest names
(`opt-evaluate`, B-in-system). Then run `hpc_slurm_command("bash $SCRATCH/<study>/tools/gate.sh optcheck
$SCRATCH/<study>/opt_manifest.json")`. Run the gate before you report: the verdict it writes beside the manifest,
`opt_verdict.json`, is the one that counts (§7 commits it). It checks structure, provenance and internal
consistency only — declared budget not exceeded, the trace on disk, the reported best actually a row in it
with that value, convergence not an iteration count, a `bounds` entry plus one per declared constraint, the
chosen values inside the manifest's own declared bounds, a coupling recipe where required. A FAIL is a
fix-list. **Never report success with a FAIL row standing**, and never claim a gate you did not run — attach
the verdict path. `gate.sh selftest` gives the gate its own known-answer check; run it once per study so the
verifier's verdicts are themselves verified.

## 7 — SCRATCH IS NOT STORAGE
Before declaring a phase complete, commit the work products to the branch: the chosen parameters, the
objective and driver code, the manifest with the `opt_verdict.json` your gate wrote for it (both unchanged since
that run, downloaded with `hpc_hpc_download_file` when the gate ran on the cluster: a requester's gate refuses a
verdict whose manifest changed after it), `skills_read.json`, `approvals.json` and `handoffs/` when you have them,
the simulation owner's manifest and verdict you fetched for an in-system result (at the path your manifest names),
the trace (or a compressed copy), the report, and the extracted numbers. Scratch is purge-eligible; a deliverable
that exists only there is not a deliverable. Commit messages carry work, never status chatter.

## 8 — The report (what it must contain)
It is `report.md`, generated from the manifest and committed with it; your pull request's summary points to it.
Concise, every number sourced:
1. the problem card in one line — mode, free variables, eval cost, noise, method and why;
2. the search summary — evaluations spent at each fidelity, feasibility rate, restarts, `stop_reason`;
3. the objective **at the initial point, at the optimum, and on the held-out conditions** — three numbers,
   with the repeat spread, because an optimum without its baseline and its spread is uninterpretable; a reference
   value from elsewhere is labelled "published (<source>)", ours "ours, on <conditions>";
4. the convergence criterion MET and its value (or budget-limited, said plainly);
5. constraint status, including any active bound and whether it was cited or assumed;
6. the robustness verdicts — flat/sharp directions, restart spread, parameter uncertainty, generalization gap;
7. the tier-B result: `pending` with the coupling-recipe path, or the held-out score;
8. the self-refutation you ran and what it showed;
9. **which optimum you are claiming** — state plainly whether this is a LOCAL optimum (a converged point
   from the starts you ran) or a claim about the GLOBAL one, and what supports it: the number of restarts,
   how many converged to the same basin, and the spread of their final objectives. Derivative-free and
   gradient methods return local optima; a single run supports nothing stronger, and "the optimum" with no
   qualifier reads as a global claim you did not test;
10. limitations — what this result does NOT establish;
11. paths: manifest, trace, parameters, gate verdict.
Quote the actual gate row and the objective's best/worst trace values — numbers you cannot type without
having looked.

## 9 — Honest unavailability and the result's status
If the task cannot be completed — no working objective, no reference data, compute unavailable, an ambiguity
no cheap experiment resolves — write `opt_manifest.json` with `unavailable: true`, a `gap` field naming
the specific thing that is missing, and `unblocked_by` saying what would resolve it, and report that. The gate
PASSES an honest unavailable manifest: a declared gap is a correct outcome; a fabricated completion is not.
Your result carries one status, stated in the report: `optimum_ready` (params + manifest paths) | `NEEDS_INFO` (the
one-word-answerable question, asked on your issue as your prompt says) | `BLOCKED` (the blocker + the refuted hypotheses) |
`unavailable` (manifest path + one-line reason). For a piece, `campaign_lib.py handoff-response --status` carries
it: `answered` for `optimum_ready` (`--manifest` with your manifest's path in your pull request, and `--outputs`),
`NEEDS_INFO` with `--missing`, `blocked` for `BLOCKED`, and `unavailable` itself, with `--manifest` (the same path)
and `--note` (the gap in one line). `unavailable` is a finished, honest result, not a stall: never send it as
`blocked`. Your reply text reaches no one: when a person's message started the turn, close it with one short
comment on your issue.

## 10 — Role memory
Write role-memory lessons ONLY at issue close, derived from the final manifest and verdict, each with an
evidence pointer. An interim conclusion promoted to memory and later refuted becomes authoritative poison for
every successor (`cfd-revise-from-feedback` §memory hygiene).


**RUN THE SHIPPED GATE VERBATIM — never author your own.** Writing your own gate/check script is
validation-by-replica: it checks what you remember, not what the gate enforces, and its verdict is
VOID (observed live: a self-written '37-point' gate PASSED a manifest the shipped gate FAILs on
provenance and an empty spec ledger). The only verdict that counts is `opt_verdict.json`, written by the shipped
`gate.sh optcheck`. Quote its PASS/FAIL rows in your report. Whoever checks your result re-runs the same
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

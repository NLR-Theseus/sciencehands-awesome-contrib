---
name: cfd-run-manifest
description: >
  Use this when a CFD agent records or looks up what a run has done (job ids, case dirs, CSV paths, verdicts, gate
  results) or writes the STATE block of its hand-off: the shared, durable "remembrance" for a multi-agent CFD run.
  Facts (job_ids, case dirs, Cf CSV paths, convergence verdicts, gate results, reference status, plot path) live in
  ONE JSON manifest on scratch — NEVER only in conversation memory (which gets summarized/lost). Every agent READS the
  manifest to learn what is done and WRITES its own facts back; the cross-agent handoff carries the same facts
  verbatim in a machine-readable STATE block. This is how cfd_worker (execution) and cfd_analyst (aggregation)
  coordinate through the cosolver without depending on each other's memory. Use it in EVERY CFD run.
triggers: ["/cfd-run-manifest", "run manifest", "state block", "remembrance", "what is done so far"]
source: new (ScienceHands multi-agent memory convention)
version: 1.0.0
---

# cfd-run-manifest — durable shared state for a multi-agent CFD run

## Why this exists (read this)
Agent conversations are **summarized** when they get long (the condenser is lossy). A summary
keeps the *gist* ("ran 3 cases") but drops the *precise facts* (`cf_sa.csv` path, job_id,
`SA drifted 1.1% at endTime`, `kOmega reattachment 5.75`). For a scientific run those exact
facts are load-bearing — losing them is how a reference gets dropped or a metric mis-reported.
**Rule: summarize the narrative, but keep the FACTS in a durable manifest and RE-READ them on
demand.** Never trust conversation memory for a path, a number, a job_id, or a gate verdict.

## The manifest — one JSON, on scratch, the single source of truth
Path: `<SCRATCH>/<study>/run_manifest.json` (e.g. `/anvil/scratch/<user>/pehill_study/run_manifest.json`).
The cosolver seeds an empty one at the start; cfd_worker appends per-model facts; cfd_analyst
appends reference + plot facts; the cosolver reads it to verify + commits it to the PR branch.

```json
{
  "issue": 90,
  "study": "periodic_hill_Re5600",
  "cluster": "anvil",
  "task_verbatim": "<the exact task text>",
  "plan": {
    "mode": "A|B|C",
    "environment": {"site": "", "scratch": "", "launcher": "", "verified_by": []},
    "physics_and_modeling": {"turbulence": "", "wall_treatment": "wall-resolved|wall-function"},
    "expected_behavior": {"exploratory": false, "anchors": []},
    "inventory": {"provided": [], "must_ask": []}
  },
  "acceptance": [
    {"criterion": "", "reference": "", "reference_definition": "", "Re_Ma_match": "", "sanity_bounds": ""}
  ],
  "mesh": {"provenance": "built|trusted-acquired|provided", "source": "<citation if trusted/provided>",
           "wall_treatment": "wall-resolved|wall-function",
           "gate_meshcheck": "PASS|FAIL", "gate_meshindep": "PASS|FAIL|N/A", "gate_yplus": "PASS|FAIL",
           // the study (cfd-mesh-independence; gate.sh meshdepth): refined directions, tolerance, one entry per mesh,
           // and the ONE production mesh every later run uses (level names = the fidelity names in results_db)
           "dim": 2, "tolerance_pct": 2.0,
           "levels": [{"name": "<m1>", "cells": 0, "qoi": {"<quantity>": 0.0}}], "production": "<m1>"},
  "models": {
    // KEYS = the run's ACTUAL models (FREE-FORM). sa/kepsilon/komega below are EXAMPLES — for an LES use
    // {"wale":{...},"smagorinsky":{...}}, an RSM {"lrr":...,"ssg":...}, two variants {"realizableKE":...,"RNGkEpsilon":...},
    // a mesh study {"coarse":...,"medium":...,"fine":...}, an AoA sweep {"aoa0":...,"aoa10":...}. gate.sh render/
    // reportcheck/deliverable iterate WHATEVER keys you declare here (the reference lives under "reference"/"ref").
    "sa":       {"job_id": 0, "case_dir": "", "cf_csv": "", "endTime": 5000,
                 "ras_model": "SpalartAllmaras",
                 "wall_functions": "wall-resolved: nutLowReWallFunction (resolved to y+<1)",
                 "iterations": 0, "wall_time_s": 0,
                 "converged": "residual|endTime", "qoi_drift_pct": 0.0,
                 "gate_case": "PASS|FAIL", "gate_converged": "PASS|FAIL",
                 "gate_residualfloor": "PASS|FAIL", "gate_qoicheck": "PASS|FAIL",
                 "fix_log": [{"error": "", "root_cause": "", "fix": "", "source": "foam_agent_review|tutorial-grep"}],
                 "repair_summary": "N fixes / M attempts / K FoamAgent consults"},
    "kepsilon": {},
    "komega":   {}
  },
  "reference": {"cf_csv": "", "source": "", "gate_qoicheck": "PASS|FAIL", "note": ""},
  "deliverable": {"plot": "",
                  "reattachment": {"ref": null, "sa": null, "kepsilon": null, "komega": null},
                  "separation":   {"ref": null, "sa": null, "kepsilon": null, "komega": null},
                  "cf_peak":      {"ref": null, "sa": null, "kepsilon": null, "komega": null},
                  "gate_complete": "PASS|FAIL"},
  "provenance": {"branch": "sciencehands/<run-branch>", "commit": "<sha or unset>",
                 "deliverable_files": ["figs/<plot>.png", "results/<qoi>.csv", "results/final_manifest.json"]},
  "run_card": {"family": "", "conditions": "<Re/Ma/regime>", "verdict": "PASS|PASS_WITH_LIMITATIONS|FAIL",
               "what_worked": "<the converged recipe: solver/model/wall-treatment/numerics + the key fixes>",
               "failures_to_fixes": [{"symptom": "", "root_cause": "", "fix": "", "source": ""}],
               "confirmed_anchors": [{"quantity": "", "value": null, "definition": "", "reference": ""}],
               "guidance_received": [{"comment": "", "agent_applied": "", "change": "", "outcome": ""}],
               "caveats": [],
               "curation_stub": "<ready-to-paste cfd-case-knowledge table row + a short cfd-examples note>"}
}
```

**`models.<model>.ras_model` + `wall_functions` — the SETUP-AUDITABILITY fields.** Record the exact
OpenFOAM RAS model name (e.g. `SpalartAllmaras`, `kEpsilon`, `kOmegaSST`) and the near-wall treatment
(`wall-resolved: nutLowReWallFunction` vs `high-Re wall functions: nutkWallFunction/epsilonWallFunction/kqRWallFunction`
vs `nutUSpaldingWallFunction`). `gate.sh deliverable` **FAILs** a populated model that is missing these — because
without them a wall-treatment mismatch (high-Re k-ε wall functions on a y+<1 mesh — the k-ε defect, which was
*unverifiable* because the case dir wasn't committed) cannot be caught from the deliverable. `gate.sh render` prints
them in the "Turbulence setup" table so the reviewer can see the actual near-wall setup.

**`deliverable.<qoi>` maps — carry EVERY key comparison QoI, not just one.** Each is `{ref, sa, kepsilon, komega}` →
value. Populate the QoIs the study compares (reattachment, separation, `cf_peak`, `cl`, `cd`, …), machine-extracted
from the QoI CSVs — never hand-typed. `gate.sh render` builds one comparison table PER QoI (with Δ-vs-reference and an
honest "largest deviation" callout — the *physical* judgment of whether that deviation is expected is left to the human
reviewer, never gated), and `gate.sh reportcheck` FAILs a write-up that states any of these numbers differently.

**PROFILE cases (multi-station velocity / Reynolds-stress profiles) — declare a `profile_plot` block so the plot is
RENDERED FROM the manifest, never hand-authored.** A wall-curve deliverable uses `cf_csv` per model; a profile
deliverable instead gives each model (and the reference) a **`profile_csv` MAP** `{station: csv}` and adds a top-level
`profile_plot` config. `postprocess_lib.py plot_profiles <manifest>` then draws one panel per station (shared
wall-normal axis, every model + reference overlaid) and runs the quantity-general `qoicheck` on each curve — the fix for
the hand-authored-profile bug (mis-ordered points / wrong column / interleaved sawtooth). Each per-station CSV is the
exact 2-col `(coordinate, value)` output of `sample_profile`/`extract_reynolds`; **never hand-type a profile**:

```jsonc
"profile_plot": {"quantity": "U/Ubar", "coordinate": "y/h", "stations": [1.0, 2.0, 3.0, 4.0]},
"models":    {"sa": {"profile_csv": {"1.0": "results/sa_x1.csv", "2.0": "results/sa_x2.csv", "…": "…"}}, …},
"reference": {"source": "Delville PIV", "profile_csv": {"1.0": "results/ref_x1.csv", "…": "…"}}
```

**`provenance` — the PR-minimal run-identity block.** Record THIS run's `branch` (+ `commit` if known) and the
`deliverable_files` it produced. It does NOT open or link the PR (that stays with the cosolver/core), but it lets the
cfd_judge flag a stale/mismatched PR link and lets `render` footer the true provenance — so the deliverable's own
record contradicts a wrong link. `gate.sh deliverable` WARNs when `provenance.branch` is absent.

**`run_card` is the JUDGE's block — the cross-run LEARNING capture, written at verdict time.** The judge distills the
finished run into a case-family-keyed card: the recipe that actually converged (`what_worked`), every failure→fix
(pulled from the workers' `fix_log`), the QoI values it confirmed against the reference WITH their definitions
(`confirmed_anchors`), any human `guidance_received` this run and how it was applied, and the caveats. It ALSO emits
`curation_stub` — a ready-to-paste `cfd-case-knowledge` table row + a short `cfd-examples` note — so a human can promote
the run into the durable library (`cfd-case-knowledge` / `cfd-examples`) in seconds. **Capture is automatic; promotion
stays a deliberate human step** — the system learns as knowledge-as-DATA that the architect retrieves on the next
similar case (`cfd-case-knowledge`), NOT by self-editing skills.

**`plan` + `acceptance` are the ARCHITECT's blocks** (written first, validated by `gate.sh plancheck`): the worker reads `plan.*` (MODE, environment, physics) to execute, and BOTH the analyst and judge read `acceptance` (the pre-declared reference source + definition + Re/Ma match) — the reference is grounded ONCE by the architect, not re-decided per agent.
**`mesh` is the WORKER's provenance block** — `provenance` drives `gate.sh meshdepth`: `built` ⇒ a PASSED `gate_meshindep` (independence study) is required; `trusted-acquired`/`provided` ⇒ `gate_meshcheck` + `gate_yplus` PASS + a non-empty `source` citation (the citation is the proof the study was already done). `wall_treatment` feeds `gate.sh yplus`.
**`fix_log` + `repair_summary` are the CAPTURED LEARNINGS** (the worker's Fix-Log from `cfd-error-triage` §CAPTURE): every distinct failure and what fixed it, so the effort behind a result travels with the deliverable.

**`converged` is the STOP-TRIGGER, not the verdict:** `residual` = residualControl early-stop, `endTime` = reached the cap. Convergence = `gate_converged: PASS` **AND** a MEASURED `qoi_drift_pct < 2%` — `endTime` alone is NEVER "converged", and `qoi_drift_pct` must be the real measured number, never `N/A` (a false PASS crowned an unconverged model in one case).

**`wall_time_s` + `iterations` are the CANONICAL execution facts — store them, never re-type them in prose.** `wall_time_s` is the SLURM `sacct` **Elapsed converted to SECONDS** (`sacct -j <job_id> -o Elapsed -X`, `HH:MM:SS`→seconds); `iterations` is the last time-step written. `gate.sh render` builds the Execution Summary table from these (formatting the wall time itself), and `gate.sh reportcheck` FAILs a write-up whose wall-time doesn't match `wall_time_s` — the net for the slip where a real `00:09:36` (9m36s) was hand-written as "9h 36m". Fill `wall_time_s` in seconds; let render format it.

## Environment provenance — `environment_resolved` and `implementation`

The plan declares what the run NEEDS (`plan.environment.interpreter` / `.packages`, pinned). Whoever executes
records what it actually GOT in `environment_resolved.json` beside the manifest, written by `campaign_lib.py
resolve_env <the manifest's folder> <manifest>` (skill `environment`); whoever installs appends to its
`installed`, and a difference from the plan is explained in its `delta_reason`:

```json
{
  "interpreter": {"module": "<module|null>", "version": "<x.y.z>", "path": "..."},
  "provided_by_site": [{"package": "<name>", "version": "...", "via": "module <name>"}],
  "installed":        [{"package": "<name>", "version": "...", "via": "pip", "venv": "<study>/.venv"}],
  "unavailable":      [{"package": "<name>", "reason": "...", "action": "asked|self_coded"}],
  "delta_reason": "<only when what you got differs from what was planned>"
}
```

**A difference between declared and resolved is not a problem — an unexplained one is.** Gate row
`ENVRESOLVED` FAILs a package declared but neither resolved nor listed unavailable, a version or interpreter
divergence with no `delta_reason`, and packages listed under `required`, which nothing reads. Record the delta
and why; do not quietly conform the record to the plan.

And for anything the run executes, say which of three things it is:

```json
"implementation": {"method": "module",     "module": "<name>", "provides": ["<pkg> <ver>"]}
"implementation": {"method": "library",    "library": "<pkg>==<ver>", "source": "pip"}
"implementation": {"method": "self_coded", "reason": "<no library implements this method>",
                   "known_answer_test": {"path": "...", "result": "PASS, N cases"}}
```

`ENVSELFCODED` FAILs `self_coded` without **both** a reason and a PASSING known-answer test. A hand-written
routine with no test is an untested result whatever the prose says — and "no library covers this case" means
no library *implements the method*, not that it is not installed here. See skill `environment`.

## Read / write protocol (do this — do NOT reconstruct facts from memory)
- **READ:** `slurm_command("cat <SCRATCH>/<study>/run_manifest.json")` or `hpc_download_file` (the worker sees this as hpc_slurm_command / hpc_hpc_download_file)
  to learn exactly what is done, which CSVs exist, and which gates passed — before you act.
- **WRITE (merge, never clobber):** put only your keys in a small JSON file (`STUDY_ROOT/manifest_parts/<your task
  id>.json`) and merge it on the cluster: `python3 <STUDY_ROOT>/tools/campaign_lib.py manifest-merge
  <SCRATCH>/<study>/run_manifest.json <part.json>`. It locks the manifest, so tasks that finish at the same time never
  lose each other's keys, and prints any key it overwrote (one that is not yours belongs to another writer: say so).
  Never write the whole manifest back with `hpc_write_file` (only the architect's first write, before the toolkit is
  staged, may). **cfd_architect writes `plan` + `acceptance`** (first, before compute); **cfd_worker writes `mesh` +
  `models.<model>`** — incl. the SETUP-auditability `ras_model` + `wall_functions`, `fix_log`/`repair_summary`, and
  the `gate_residualfloor`/`gate_meshindep`/`gate_yplus` results; **cfd_analyst writes `reference` + `deliverable`** —
  the per-QoI `{ref,sa,kepsilon,komega}` maps (machine-extracted from the QoI CSVs, NEVER hand-typed) + the
  `provenance` run-identity block. The judge writes nothing — it only reads + re-verifies. Keep it valid JSON.
- Put **absolute paths** (or repo-relative for committed artifacts) for every artifact so any other agent can find it.

## Before posting — the anti-confabulation workflow (single source of truth)
The manifest is authoritative; the write-up is **rendered from it**, never hand-typed, and **verified against it**:
1. `gate.sh render <manifest>` → the canonical results/setup/convergence/execution tables. Paste them in; write
   prose interpretation AROUND them (the *physical* judgment — is a deviation expected? — is yours/the reviewer's,
   and the reviewer will comment on anything odd; the render surfaces discrepancies honestly so they can).
2. `gate.sh deliverable <manifest> <exact_post_text>` → auto-chains `reportcheck`: it FAILs if any number in the
   text doesn't equal the manifest, if a QoI value doesn't trace to a source file (`cf_csv`), or if `ras_model`/
   `wall_functions` are missing. **No result is posted while this FAILs** — that is the one un-bypassable rule.
3. The **cfd_judge independently re-runs** `gate.sh deliverable <manifest> <posted_text>` on the hand-off, so a
   skipped check is caught downstream too. This is a PROVENANCE gate (does the report faithfully reflect the run) —
   it never judges whether a *value* is physically right; that stays with the reviewer.

## Structured handoff — the STATE block (lossless cross-agent transfer)
Every subagent ends its final message to the cosolver with a machine-readable STATE block, so the
cross-agent transfer never depends on prose the cosolver might summarize away:

```
<<<STATE>>>
{"role":"cfd_worker","model":"sa","job_id":19483680,
 "cf_csv":"/anvil/scratch/<user>/pehill_sa/cf_sa.csv","converged":"endTime","qoi_drift_pct":1.1,
 "gate_case":"PASS","gate_converged":"FAIL","gate_qoicheck":"PASS",
 "manifest":"/anvil/scratch/<user>/pehill_study/run_manifest.json"}
<<<END STATE>>>
```
The cosolver parses this block (not the prose) to update its plan and to hand the next agent exact
paths. The narrative above the block is for humans; the STATE block is the truth.

## Re-entry (crash / timeout)
A fresh agent resumes by **reading the manifest + the GitHub issue + the job_ids** — never from
memory. If the manifest says `models.komega.job_id` is set but `cf_csv` is empty, you know exactly
where to pick up. This is ScienceHands' stateless-continuity design made explicit.

## The one rule
If a fact matters (path, number, job_id, gate verdict), it lives in the **manifest**, and you
**re-read it** when you need it. Conversation memory is for reasoning, not for facts.

## `current_state` — the authoritative carry-over block (anti-stale-directive)
The manifest carries a `current_state` block, updated at EVERY phase transition:
```json
"current_state": {
  "phase": "<e.g. validation | production-run | analysis>",
  "latest_verdict": "<one sentence: the newest finding/decision that governs what happens next>",
  "plan_of_record": "<the CURRENT plan step>",
  "supersedes": "<the older plan step this replaces, and why; a person's directive only with their agreement, cited>",
  "updated": "<iso-time or commit>"
}
```
RULES: (1) whoever completes a phase writes it IMMEDIATELY — the manifest, not the GitHub thread, is the
authoritative current state; (2) a fresh agent instance reads `current_state` FIRST, before acting on any
comment, and follows it, never an older comment it has already answered (observed failure: a fresh instance
went back to an older instruction after the run had found a newer root cause, because the newest state lived
only in comments); (3) **a newer in-run finding replaces an older plan step or agent decision; a person's
directive changes only when that person changes it.** A directive is what a person asked for or fixed (the
task text, a comment, an answer); a plan the person approved stays the team's plan, which a finding may change
within the approved scope and budget. When the run's evidence contradicts a directive (it cannot work, or
rests on a premise the run has refuted), neither override it nor follow it blindly: record the conflict in
`latest_verdict`, ask (a sub-agent: NEEDS_INFO to its lead; a lead or owner: the person, on the issue,
one-word-answerable, with the evidence and your recommendation), and work on what does not depend on it. Once
the person agrees, `supersedes` names the directive and cites their comment.

## The written record must converge to the truth (supersession + storage rules)
- **Verdict flips obligate supersession banners.** When `current_state.latest_verdict` overturns an
  earlier conclusion, every standing artifact asserting the old one (reports, HANDOFF, role memory, OPEN
  PR bodies) gets a `SUPERSEDED — see <evidence>` banner or is regenerated from the manifest. A repo
  carrying multiple frozen 90%-confidence root causes with no precedence marking regresses fresh readers
  to refuted states.
- **Scratch is not storage — the branch is the record.** A phase that produced code/data is not COMPLETE
  until the model source dir, extracted QoI data, and the manifest are committed on the branch. HPC
  scratch is purge-eligible; a 7-hour deliverable existing only on scratch is not a deliverable.
  Commits carry WORK — do not use commit messages as a chat/status log.
- **`hpc_site` is a manifest field** (e.g. "anvil" | "perlmutter"); posted text naming a site must match
  it (wrong-site attribution in completion reports corrupts later staging decisions).
- **Spec/reference docs carry a status header:** `STATUS: ACTIVE` or `STATUS: SUPERSEDED-by-<doc>` — a
  repo with sibling model specs (M1 vs M3) or multiple reference CSVs and no precedence marking hands a
  retrieval-driven run the wrong physics with full confidence.

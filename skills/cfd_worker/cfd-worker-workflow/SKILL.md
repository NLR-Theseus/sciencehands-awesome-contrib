---
name: cfd-worker-workflow
description: >
  Use this when you are the cfd_worker and a task starts: it is listed, not injected, so open it first. It maps your
  task to its family's steps, names the skill that owns each step and the gate that closes it, and ends with the
  checklist to pass before you report done. The detail of each step is in the skill it names.
version: 2.0.0
---

# cfd_worker workflow: the task router

Find your task's family (§1), then do its steps in order (§2). Before each step, open the skill the step names and
record the read (your prompt's read obligation); a skill your brief's `Skills:` line put in your context counts as
opened. Those skills hold the detail; this file holds the order, what closes each step and the checklist (§3).

## 0. Before the first step

- **Your record first** on a continuation or after a condensation (shared rule 6); `campaign_lib.py require-phase`
  when the brief builds on an earlier phase (study-record rule 2).
- **Apply the architect's plan** (`plan` in `run_manifest.json`); do not re-derive it:
  - `mode` and `environment` (site, launcher, scratch, OpenFOAM source): use them; never re-detect the site.
  - `physics_and_modeling` and `numerics_strategy` (solver, wall treatment, `Re_definition`, domain size, schemes,
    relaxation, initialisation, convergence targets, `mesh_plan`): apply them; they also give the gates' arguments.
  - `known_risks`: apply each mitigation before the first run, not after the failure it predicts.
  - `inventory` and the manifest's top-level `acceptance`: produce exactly the models and quantities they name,
    measured as they say (the judge recomputes them that way). Pass each model to `gate.sh case` as the task wrote it
    (`'base k-omega'`), never your mapping of it: the gate maps it to the OpenFOAM name and FAILs a different staged
    model.
  - `expected_behavior`: a converged result far from it is a flag, not a finding: rule out the set-up and the
    numerics, and report it as a Key conclusion.
- **The tools.** `<gate>` is the gate script and `<tools>` its folder on the cluster. With a plan, `<gate>` is
  `plan.environment.tools.gate_sh` and `<tools>` is `<STUDY_ROOT>/tools` (`plan.environment.tools.postprocess_lib`,
  `campaign_lib` and `case_lib` sit there); never upload another copy. With no plan, `<tools>` is the absolute
  scratch path `hpc_hpc_user_info` returned and `<gate>` is `<tools>/gate.sh`: upload your pack's copies there once
  (this file is `<skills root>/cfd_worker/cfd-worker-workflow/SKILL.md`):
  `hpc_hpc_upload_file(local_path="<skills root>/cfd_worker/gate.sh", remote_path="<scratch>/gate.sh")`, and the
  same for `<skills root>/cfd_worker/cfd-postprocess-lib/postprocess_lib.py`, `cfd-campaign-lib/campaign_lib.py`
  and `cfd-case-setup/case_lib.py` (`manifest-merge`, `require-phase`, the phase files and `topology` run on the
  cluster). Run them with `hpc_slurm_command`, e.g. `python3 <tools>/case_lib.py topology <case>`; only
  `record_skill_read` runs in your sandbox (your prompt). Never upload from `/tmp/sciencehands`: it is the container
  image's copy, as old as the image.
- **No plan** (no architect ran): take the family from what was provided, a path you verified exists, never a case
  name, and say in your report that you did.
- **Deciding.** A routine gap (a standard scheme, a conventional wall condition, a default relaxation) takes the
  documented default, named in your report. A gap that changes the physics or the answer (an under-specified model
  change, a missing operating point, a boundary with no reasonable default, a mesh you cannot verify) is NEEDS_INFO
  with the question. A fork that a probe of about 10 minutes can settle is settled by the probe, not by asking.
  A NEEDS_INFO names the fork, what you tried or measured, your recommendation with its confidence and the cost of
  each branch; never an open "any guidance?". Never invent a value, a model or a reference.

## 1. Find your family

The families are the lead's (skill `work-breakdown`, its CFD catalogue):

| Your task | Family |
|---|---|
| change a provided working case (`plan.mode` A) | A1 adapt |
| set up a case on a provided mesh (`plan.mode` B) | A1 given mesh |
| build a case from a description (`plan.mode` C) | A2 |
| embed a closure or a code change (a published model, or a model the ML or tuning agent handed off) | A3, on the case A1 or A2 made |
| pre-flight cases | B1 |
| run fixed cases (a baseline, a sweep); collect them | B2 submit; B2 collect |
| a mesh study | C1 |
| a campaign (`plan.mode` E): the evaluator and its anchor check; a screen, a stretch, the after-stop steps, the held-out evaluation | D1; D2–D5 |
| extract quantities and compare them; score with an official metric | E1; E2 |
| a failed job; a campaign-health WARN | F1; F2 |
| files another session needs | G1 |

"Collect results for job `<id>`" is the collect step of the family the job belongs to. A campaign over a closure is
A3 once (embed and validate), then D over its runtime-read coefficients; never re-embed per evaluation. A campaign on
a base case that has not been validated stops there: report it.

## 2. The steps of each family

Gates are `bash <gate> <mode> …` (§0), run with `hpc_slurm_command`. Only `GATE PASS` is a pass (exit 3,
INCONCLUSIVE, verified nothing), and the FAIL rows are the fix list. A solve that fails at any step goes through F1
in the same task.

- **A1 adapt:** verify the base case, copy it, reuse its mesh, change only what is asked (`cfd-adapt-case` §1–4; an
  equation change: `cfd-code-modify`) → `meshcheck <case> --domain-volume <m3>` → `case <case> '<model as the task
  wrote it>'` → B1 → the delta report (`cfd-adapt-case` §6). FoamAgent cannot see a copied case: a repair follows
  `cfd-error-triage`'s tutorial-grep method (`provenance: not-authored`).
- **A1 given mesh:** stage the mesh (`cfd-initial-mesh` §2 item 0, §3–4) → `meshcheck` → A2 from its authoring
  step.
- **A2:** the mesh source `plan.numerics_strategy.mesh_plan` names (`cfd-mesh-independence` step 1; acquisition,
  conversion, the geometry gate and the OpenFOAM-10 cyclic repair: `cfd-initial-mesh` §2–6b) → `meshcheck` → the
  dictionaries for that mesh with FoamAgent `plan` and `input_writer`, never a mesh (call shapes: `cfd-foamagent`
  Steps 1 and 3; never `foam_agent_run`, which runs the case serially in its own container; a task that names a
  standard tutorial copies it instead, `cfd-case-setup` §9 item 0) → complete each case (`cfd-case-setup` §12:
  pressure reference, `meanVelocityForce` in `fvConstraints`, wall treatment matched to the expected y+, the A6
  function objects: A6.1's in place of FoamAgent's, and `yPlus`) → `case` → B1. FoamAgent proposes, the gates
  dispose. y+ is measured after the first real solve (`yplus` in B2 collect and C1).
- **A3:** the closure's inputs (the task's specification; or a hand-off: the model contract's `deployment`,
  `STUDY_RECORD_SPEC.md` §6, and the specialist's manifest with its `coupling_recipe`; an ML model's use:
  `cfd-ml-lib` Deployment) → `cfd-custom-turbulence-model` §1–3 (hooks first; realizability; instrumentation) → §5
  rungs 1–3 → §4 a-priori on the frozen baseline → rungs 4–6 (active, a healthy probe, the reported stress) with
  §6's coupling (add, don't replace; ramp) → the full run as B2 → rung 7 (`qoicheck`; quote its row and the
  quantity's min and max). Never weaken or drop the correction to make it run; a coupled solve that cannot be made
  healthy is `partial`, with the a-priori result and the failure.
- **B1:** size the run (`cfd-efficient-parallel`) → the batch script for the active site (`cfd-hpc-site`) → the
  `libs` check (`cfd-case-setup` A6.3) → a 1-step dry-run at the real rank count, serial at N = 1 (`cfd-experiment` Step 3)
  → its hard gate (`End`, no FATAL, no `MPI_Abort`, no `nan`) and `ofcheck`. `runcheck` is for a real run: on one
  step its RUNTIME row FAILs.
- **B2 submit:** B1 passed → submit ALL N at once: ONE Slurm array when they share a footprint, else one right-sized
  job each (`cfd-efficient-parallel`; `cfd-experiment` Step 4) → the post-submit check (your prompt's hard rule 2) →
  hand off, or the bounded wait that rule allows.
- **B2 collect:** `cfd-experiment` Re-entry → `runcheck`, `freshcheck` (its Step 6) → `converged <case> <tol%>
  <window> <qoi_table> [<col>]` on the named QoI's table and `residualfloor` (an unsteady run: `stationary <case>
  <coeff>` in place of both, `cfd-convergence` Step 6b), and on a through-flow case `conservation`
  (`cfd-convergence`) → `operatingpoint <case> --re <Re> --uref <U_ref> --lref <L_ref>` → `yplus <case>
  <wall_treatment>` → `ofcheck` → E1 →
  `complete <n_cases> <case>…`: 2 of 3 converged is a failed set, not a partial success; a case whose
  `residualfloor` FAILed is not converged, except one its COMPLETEQUASI row counts: quote that row and report the
  case QUASI_STEADY or QUASI_PERIODIC, or not converged if it is a stall (`cfd-convergence` Step 7).
- **C1:** `cfd-mesh-independence` (the levels as one array, ratio ≥ 1.3, the tolerance fixed first; `meshcheck`
  and `yplus` on each level) → `meshindep` →
  the `mesh` block by `manifest-merge` → `meshdepth <manifest>`.
- **D1:** `cfd-evaluator-build` Steps 1–4 → the anchor check passes (never by widening `tol_frac`).
- **D2–D5:** the commands and their order in `USAGE.md` of `cfd-tuning-lib` (Screen, Optimize, After a stop) → the
  `health` rows of `optimizer/drive_report.json` → `campaigncheck <manifest> --running`.
- **E1:** sample with a function object, reduce with `postprocess_lib`, never a hand-written reduction
  (`cfd-postprocess`, `cfd-postprocess-lib`) → `qoicheck <csv> <quantity>` per series → `postprocess_lib.py
  seriescheck` across the models → each model's facts into the manifest by `campaign_lib.py manifest-merge`,
  `ras_model` and `wall_functions` included
  (`cfd-run-manifest`). Compare only with a reference the task or the study already holds, after `refcheck` on it;
  fetching a reference and the comparison plot are the analyst's.
- **E2:** `benchmark-evaluation` (reproduce a known score first) → the EVALANCHOR row of `deliverable <manifest>`
  (its other rows check the finished study: the lead's, at the end).
- **F1:** `runcheck` names the stage that failed → `cfd-error-triage` (the one discipline; the FoamAgent consult
  with the full trio on a case FoamAgent authored, else the tutorial-grep method; the repair budget;
  `foamagent_repair.json`) → `repaircheck` before you report `failed`. A job that never reached the solver (a
  scheduler, module or environment error) is not a failed case: `hpc-health` TRIAGE, and if the same failure
  survives two fixes, `NEEDS_INFO` to your lead with the evidence (no FoamAgent consult, no repair record).
- **F2:** the health rows (`cfd-campaign-lib`), then `cfd-error-triage`.
- **G1:** `cfd-ml-lib` for an ML dataset; the hand-off file format is `cfd-study-record`'s.

## 3. Before you report done

- Every gate your family's steps name ran, and its record is on disk (your prompt lists the record files; quote the
  `>>> GATE` line of `complete` and its WARN rows; it writes none). A gate you did not run is a false done.
- Every model and quantity in `inventory` and `acceptance` is closed by an artifact you cite; otherwise
  report `partial` and name what is open.
- A `partial` or `failed` that comes from a solve: `repaircheck` passed first.
- The manifest is merged, the products are in the study's repo copy (your prompt's scratch rule), and a phase file
  is written only for what your brief says the task closes (`phase-result` or `record-phase`: your prompt's
  study-record rule 6).
- Write the strongest reason the result may be wrong and run the cheapest check against it; quote both.
- Name the caveats: a margin close to a gate's limit, a y+ at the edge of its range, a warning you accepted, a value
  you chose.
- Report in your prompt's SUBAGENT_RETURN form.

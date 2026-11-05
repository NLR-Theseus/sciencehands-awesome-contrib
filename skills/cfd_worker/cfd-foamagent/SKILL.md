---
name: cfd-foamagent
description: >
  Generate ONE OpenFOAM case from a natural-language requirement using the FoamAgent MCP
  (plan -> input_writer -> review), stage it to $SCRATCH, run it PARALLEL on Perlmutter via
  the NERSC SFAPI MCP, verify checkMesh + convergence, and return a TEXT report. The cosolver
  delegates this when the issue task needs a fresh case built from a physics description
  (the first case of a new physics group, or a case that needs RAG grounding in similar tutorials).
triggers: ["/cfd-foamagent", "generate a case", "build an OpenFOAM case", "new case from requirement", "foamagent"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-foamagent  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-foamagent — generate one case, run it parallel on Perlmutter, report

Build a single OpenFOAM case from a natural-language requirement using the **FoamAgent MCP**
(planner -> writer -> reviewer loop), stage it to the active cluster's `$SCRATCH`, run it **in
parallel** through the HPC MCP, validate the mesh and convergence, and hand a concise text report
back to the cosolver.

**Boundary (what this owns vs the sibling skills).** This is the FoamAgent AUTHORING step
(planner→writer→reviewer). Making the case physically COMPLETE + correct (pRefCell / meanVelocityForce /
wall-functions / QoI FOs) is `cfd-case-setup`; the RUN orchestration (single / sweep / array + gates) is
`cfd-experiment`; the tested QoI extraction is `cfd-postprocess-lib`. **Site glue is NOT hardcoded here** —
the launcher / MPI / modules / #SBATCH / OF-source and the site NAME come from `cfd-hpc-site` for whatever
cluster is active; any "Perlmutter"/SFAPI wording below is ONE example — the ACTIVE site (Perlmutter / Anvil /
Kestrel) WINS.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs. The rules that bind THIS skill:

- **Issue-driven, never autonomous.** Build exactly the ONE case the delegated task describes.
  Do not decide follow-up cases, do not start a sweep unless the task explicitly defines one,
  do not auto-invoke viz/interpret/stats afterward. If `user_requirement` / geometry / mesh
  source / solver family is missing or ambiguous, return **NEEDS_INFO** — do not guess.
- **Tools = FoamAgent MCP + NERSC SFAPI MCP.** Authoring → `foam_agent_plan` +
  `foam_agent_input_writer`; **repair a FAILED run** → `foam_agent_review` → `foam_agent_apply_fixes`
  (FoamAgent's OF-10 self-correction loop — the RUN itself is yours on NERSC, NOT `foam_agent_run`
  which is in-container/serial; `foam_agent_visualization` exists but prefer the cfd_analyst's cfd-viz,
  via the cosolver). Physical
  completeness (fields/BCs/pRef/meanVelocityForce/QoI) + the dry-run gate: `../cfd-case-setup`.
  Execution → `hpc_hpc_write_file` (stage
  case files + sbatch under the absolute scratch path from `hpc_hpc_user_info`; a file tool never expands
  `$SCRATCH`), `hpc_slurm_submit`, `hpc_slurm_status` (the post-submit check),
  `hpc_slurm_command` (log tails, `checkMesh`, `postProcessing`). There is NO local `./Allrun`,
  no `subprocess.run`, no LangGraph / `orchestrator_run.py` / `foam_run.py`, no native
  Read/Write/Bash-on-local for the run. `file_editor`/`terminal` hit the LOCAL machine, not NERSC.
- **Parallel-on-Perlmutter is the default.** `decomposePar` + the solver under the active site's launcher
  (`cfd-hpc-site`; never `runParallel`), with `numberOfSubdomains == --ntasks == N`. Serial only if the task
  explicitly says so or the
  mesh is trivially small.
- **Single or Slurm array — never an adaptive loop.** One case → one job. A DEFINED batch/sweep →
  generate all cases + submit ONE Slurm array (`--array=0-N`, one submission), monitor, collect all.
  No open-ended "pick the next case from the last result" loop — that is the cosolver's job.
- **Verify binaries at runtime.** `command -v blockMesh`, `command -v decomposePar`,
  `command -v <solver>`, `command -v checkMesh` on the compute/login node before promising them.
  Do NOT hard-code that a solver, converter, or `wmake` exists.
- **Report, don't publish.** Return a TEXT report (status, solver, checkMesh summary,
  convergence/residuals, key QoIs, wall time, cores, **Slurm job_id**, log tails on failure). Do
  NOT post to GitHub (the cosolver does). Always return the `job_id` so "collect results for job
  `<id>`" can re-enter statelessly.

## Overview

The FoamAgent MCP owns the LLM-driven case-authoring loop that the source skill wrote out by hand:
it parses the requirement into `case_info`, does FAISS RAG retrieval over the OpenFOAM tutorial
corpus, decomposes into subtasks, writes each foamfile, and (when a run fails) reviews the logs and
proposes minimal rewrites. We call it via `foam_agent_plan` and `foam_agent_input_writer` instead
of embedding every prompt and calling `scripts/rag_query.py` ourselves.

What ScienceHands changes vs. the source:
- **Execution moves off the local box onto Perlmutter.** No local `Allrun`; the case is staged to
  `$SCRATCH` and run via Slurm through the NERSC MCP, parallel by default.
- **No stage-gate machinery.** No `stage_gate_audit.py`, no `*_done.json` checkpoints, no timeline
  events, no route/mode taxonomy, no "the chain continues automatically." Continuity is the
  `job_id` + the GitHub issue.
- **Return a report, not a published artifact.** The worker hands text back to the cosolver.

The genuinely reusable CFD core is kept: the parse → RAG → decompose → write → run → review-loop
recipe, the **case-solver mapping guidance**, the file-writing order, the convergence/`End`/FATAL
success criteria, and the anti-hallucination rules.

## When to Use This Skill

Use when the delegated task requires a **fresh OpenFOAM case authored from a natural-language
requirement** — for example:

- The task is the **first case of a new physics group** (no working baseline to copy).
- The task genuinely needs **RAG retrieval** to ground the writer/reviewer in similar tutorials.
- The requirement gives geometry + physics + solver family in prose and needs to become a runnable
  case ("simulate flow over a backward-facing step at Re=5100 using simpleFoam with kOmegaSST").

Do NOT use when the delegated task is a **parameter variation against a known baseline** — that is
`../cfd-experiment/SKILL.md` sweep mode (copy the baseline, edit fields, submit a Slurm array; no
FoamAgent needed, much faster). Do NOT use to acquire a mesh — that is `../cfd-initial-mesh/SKILL.md`
(mesh-first). If the requirement itself is under-specified, that is `../cfd-requirements/SKILL.md`;
if you cannot proceed, return **NEEDS_INFO**.

## Inputs (from the delegated task)

- `user_requirement` (required) — natural-language description of the case.
- `case_dir` (required) — case name / relative path under the run's `$SCRATCH` case root.
- `mesh_type` (optional) — `standard_mesh` (default, `blockMesh`), `custom_mesh` (polyMesh
  supplied), `gmsh` (`.geo`/`.msh` supplied → `gmshToFoam`), `copied_case` (mesh already on disk).
- `case_stats` (optional) — `{case_domain, case_category, case_solver}` allowed lists. If absent,
  FoamAgent infers them from its FAISS corpus.
- `ntasks` (optional) — MPI rank count / `numberOfSubdomains`. If absent, choose from mesh size
  (see Step 4) and state the choice in the report.
- `max_loop` (optional, default 10) — FoamAgent review-rewrite cap.

If `user_requirement` or `case_dir` is missing → **NEEDS_INFO**.

## Procedure

### Step 1 — Plan the case (FoamAgent MCP)

Call `foam_agent_plan` with `user_requirement` (+ `case_stats` if supplied). It returns the parsed
`case_info` `{case_name, case_domain, case_category, case_solver}` and the subtask decomposition
(`{file_name, folder_name}` list) grounded by FAISS RAG over the tutorial corpus.

If the plan cannot map the requirement to a known solver/domain (RAG returns nothing usable),
report the ambiguity and return **NEEDS_INFO** rather than inventing a solver.

### Step 2 — Case–solver mapping (keep this guidance)

Sanity-check the planner's `case_solver` against the physics before writing files:

| Physics in the requirement | Expected solver family |
|---|---|
| Steady incompressible (RANS) | `simpleFoam` |
| Transient incompressible (LES/URANS) | `pimpleFoam` / `pisoFoam` |
| Compressible / high-speed | `rhoSimpleFoam`, `rhoPimpleFoam`, `sonicFoam` |
| Buoyant / heat transfer | `buoyantSimpleFoam`, `buoyantPimpleFoam` |
| Multiphase (VOF) | `interFoam` |
| Passive scalar / species transport | solver + `scalarTransportFoam` post, or reactingFoam |

Turbulence-model files follow the solver era: RANS uses `constant/momentumTransport` (modern) or
`constant/turbulenceProperties` (legacy naming) — do not mix. If the planner's solver contradicts
the stated physics, prefer the physics and note the override in the report.

### Step 3 — Write the case files (FoamAgent MCP)

Call `foam_agent_input_writer` to author each subtask foamfile with cross-file consistency. Write
in the order that gives each step the context it needs:

1. `system/controlDict` (sets `application` everything else aligns to — **the only authority for
   the solver name**).
2. `system/fvSchemes`, `system/fvSolution`.
3. `constant/transportProperties` (or `physicalProperties` / `cloudProperties`, per solver).
4. `constant/momentumTransport` (RANS) **or** `constant/turbulenceProperties` (legacy).
5. `system/blockMeshDict` — **only** if `mesh_type == standard_mesh`.
6. `0/<field>` files, one per field declared by `controlDict` / transport / turbulence model.
7. Any remaining subtasks.

**Mesh routing** (do not let the writer emit mesh-gen it shouldn't):

| `mesh_type` | Action |
|---|---|
| `standard_mesh` (default) | Include `system/blockMeshDict`; the run does `blockMesh` first. |
| `custom_mesh` | polyMesh supplied under `constant/polyMesh/`; skip `blockMeshDict`; run solver (+ optional `checkMesh`). |
| `gmsh` | `.geo`/`.msh` supplied; run `gmshToFoam` first; extract boundary names for `0/<field>` blocks. |
| `copied_case` | polyMesh already on disk; skip ALL mesh-gen subtasks; reviewer must NOT propose remeshing. |

If a source mesh comes from a read-only starter/baseline, copy it into the case dir before editing
— **never mutate a path under a starter/baseline directory**.

### Step 4 — Stage to $SCRATCH and build the parallel run (NERSC MCP)

1. Resolve the run root: `<scratch>` is the `scratch` field of `hpc_hpc_user_info`, taken verbatim (your
   prompt's rule; on an SSH site it is the configured scratch, which a login shell's `$SCRATCH` may not match).
2. Stage every generated foamfile to `<scratch>/<case_dir>/…` with `hpc_hpc_write_file`, `<scratch>` being the
   path step 1 returned (a file tool takes a path as written and never expands `$SCRATCH`). Do NOT
   use local `file_editor`/`terminal` — those write to the local machine, not NERSC.
3. **Verify binaries** on the target node before committing to them:
   `command -v blockMesh decomposePar <solver> checkMesh` (and `gmshToFoam` if `mesh_type=gmsh`).
   If a required binary is absent, report it and stop — do not fabricate a fallback.
4. Choose `ntasks` = `numberOfSubdomains`. Size per `../cfd-efficient-parallel` (~10k cells/rank,
   SERIAL below ~20k cells); keep it a product-friendly factorization for `decomposePar`
   (`simpleCoeffs`/`hierarchicalCoeffs`). Enforce the invariant
   `numberOfSubdomains == --ntasks == srun -n N`. State the chosen count in the report.
5. Write `system/decomposeParDict` (with the chosen `numberOfSubdomains`) and an **sbatch** script
   to `<scratch>/<case_dir>/` via `hpc_hpc_write_file`. **⚠️ Site-specific glue** (`#SBATCH`
   account/partition/constraint/qos, module loads, the OpenFOAM-source line, and the MPI launcher
   `srun` vs `mpirun`) comes from skill `cfd-hpc-site` for the **ACTIVE** cluster — the sbatch body
   below is the **Perlmutter example** (`-C cpu`, `-q regular`, `srun -n <N>`); do NOT hardcode it on
   an Anvil/Kestrel run:

   ```bash
   #!/bin/bash
   #SBATCH -C cpu
   #SBATCH -q regular
   #SBATCH -N <nodes>
   #SBATCH --ntasks=<N>
   #SBATCH -t <hh:mm:ss>
   #SBATCH -J <case_name>
   #SBATCH -o slurm-%j.out
   cd "$SLURM_SUBMIT_DIR"
   command -v blockMesh >/dev/null || { echo "MISSING blockMesh"; exit 3; }
   # blockMesh ONLY if a blockMeshDict exists AND no acquired polyMesh (never regenerate an acquired mesh)
   if [ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ]; then blockMesh 2>&1 | tee log.blockMesh
   else echo "using the existing mesh"; fi
   checkMesh  2>&1 | tee log.checkMesh
   decomposePar 2>&1 | tee log.decomposePar
   srun -n <N> <solver> -parallel 2>&1 | tee log.<solver>
   reconstructPar 2>&1 | tee log.reconstructPar
   ```

   For `mesh_type=custom_mesh`/`copied_case`, drop `blockMesh`. For `gmsh`, run `gmshToFoam` before
   `checkMesh`. Read the solver name from `controlDict.application` — never hard-code it.

   **For a DEFINED batch/sweep** (task lists N cases explicitly): stage all N case dirs, then submit
   ONE array with `#SBATCH --array=0-<N-1>` that `cd`s into the case selected by `$SLURM_ARRAY_TASK_ID`.
   One submission, N tasks. No per-case resubmission loop.

### Step 5 — Submit and monitor (NERSC MCP)

- Submit with `hpc_slurm_submit` (the sbatch's absolute path under `<scratch>`, never a literal `$SCRATCH`). **Capture the `job_id`** — it is
  the stateless hand-off key; include it in every report and support "collect results for job `<id>`".
- Then the one post-submit check (your prompt's hard rule 2): `hpc_slurm_status` and a `tail` of
  `log.<solver>` to confirm the `Time =` / residual lines advance, never in a loop. A job that outlasts your
  time box is handed off: its `progress.log` line (hard rule 3) and the job id in your final message.
- Declare a stall only when the log mtime is old AND no new `Time =` line has appeared — do not kill
  a slow-but-advancing run.

### Step 6 — Validate mesh + convergence (NERSC MCP)

Via `hpc_slurm_command`:

- **`checkMesh`**: read `log.checkMesh`. `Mesh OK.` and non-negative volumes are required. High
  non-orthogonality (> ~70°) or skewness (> ~4) is a warning to surface, not silently pass.
- **Convergence**: for steady solvers, residuals should drop several orders and plateau; confirm the
  solver log ends with `End`. For transient, confirm the run reached `endTime` with bounded Courant
  number. Extract requested QoIs from `postProcessing/` (forces, `yPlus`, probes) if the task named any.

### Step 7 — Success criteria (kept verbatim from the source)

`status: "success"` requires ALL of:
- the run's exit was clean (sbatch completed, `srun` returned 0),
- the solver log (`log.<solver>`) ends with the `End` line, AND
- **no** `log.*` contains `FOAM FATAL ERROR` / `FOAM FATAL IO ERROR`.

A FATAL — even one the run appeared to survive — forces `status: "failed"`: a FATAL is never an
admissible documented success. A missing `End` line (segfault / FPE / divergence) or `nan`/`inf`
residuals is likewise **not** success. Report failure honestly.

### Step 8 — FoamAgent repair loop — repair-FIRST, bounded, diverse (the professor you ask early)

If the run fails (non-zero exit, missing `End`, FATAL in any `log.*`, `nan`/`inf`, unphysical QoI, or silent
stall): **do NOT blind-resubmit and do NOT jump to a human comment.** Because this case was FoamAgent-authored,
its files live in the FoamAgent container at the `case_dir` `input_writer` returned — so FoamAgent's own repair
brain can see them. Use it FIRST, with the full context the user asks for (problem statement + complete case +
the exact error). The RIGHT tools are `foam_agent_review` → `foam_agent_apply_fixes` — **NOT** `input_writer`
(there is no "edit mode"; it regenerates). See `../cfd-error-triage` §CONSULT for the exact mechanics; the loop:

1. **Collect the real evidence** from Anvil (`hpc_slurm_command`): `tail -n ~60` of `log.<solver>`, the FATAL
   block, `log.blockMesh`/`log.checkMesh`, `slurm-<id>.out`, PLUS a one-line human symptom.
2. **`foam_agent_review(case_dir=<the in-container path from input_writer>, errors=[those tails + symptom],
   user_requirement=<the COMPLETE problem statement — geometry+physics+solver+BCs+operating point+QoI>)`.**
   It reads every foamfile + RAG-retrieves OF-10 tutorials and returns an **`analysis` text**. Passing the full
   problem statement (not just the error) is what makes the fix precise.
3. **Apply the ONE in-place element fix** `analysis` names to the **Anvil** case (via `hpc_hpc_write_file`) —
   that is how FoamAgent's fix reaches the real run. Obey `../cfd-error-triage` THE ONE DISCIPLINE: fix the
   wrong element (placement/syntax/missing sibling), **never** a physics swap to "make it run".
4. **`foam_agent_apply_fixes(case_dir, error_logs, review_analysis, user_requirement)`** to advance FoamAgent's
   in-container copy so a *next* `review` sees the evolved state. (It returns changed **paths, not contents**;
   there is no read-back, so it does not deliver bytes to Anvil — step 3 delivers the fix. Its job here is loop
   coherence, not transport.)
5. **Re-stage + re-submit**, then re-verify the physics (`gate.sh operatingpoint`, `qoicheck`) — a clean exit
   is necessary, not sufficient.

Bounded, DIVERSE, trajectory-tracked (try like a grad student, THEN ask):
- **≤3 FoamAgent-assisted attempts**, each a *different* hypothesis. Keep a trajectory
  `attempt → change → result`; pass a one-line "already tried X" note into the next `review`'s `errors` so it
  will not re-suggest a spent fix. If the SAME error recurs, step up the context you hand `review` (FATAL block
  → whole offending dictionary → full case) rather than repeating.
- **On divergence** the fix is conservative: reduce `deltaT` / lower relaxation / tighten schemes — never bump
  parameters upward hoping it converges. **Never** change a parameter the `user_requirement` fixed — find another fix.
- If the same file is rewritten for **3 consecutive loops** with no progress, or `max_loop` is exhausted, the
  loop is stuck — STOP and hand back status `failed` with a **structured** report: the trajectory table, the
  current case state, your single best remaining hypothesis, and the specific guidance needed. That structured
  escalation (not a bare "failed") is what lets the cosolver or a human review comment act instead of restarting.
- **Leave the proof (ENFORCED).** Maintain `<case_dir>/foamagent_repair.json` as you loop, and pass
  **`gate.sh repaircheck <case_dir> [manifest.json]`** before any `blocked`/`failed` hand-off — the un-skippable
  evidence that you consulted FoamAgent first (schema + rule in `../cfd-error-triage` §LEAVE THE PROOF; the
  cfd_judge re-runs it).

## Anti-hallucination rules (kept verbatim)

- **Never** edit files outside the case directory (no other case dirs, no FoamAgent/OpenFOAM source
  tree, no `$WM_PROJECT_DIR`).
- **Never** write `polyMesh/` files by hand. If the mesh is wrong, regenerate via `blockMesh` /
  `gmshToFoam` / re-import — do not text-edit mesh data.
- **Never** hardcode the solver application. Read it from `system/controlDict.application` — that is
  the only authority.
- **Never** skip the `End` + FATAL check before writing `status: "success"`. A non-zero exit is not
  the only failure mode; some solvers exit 0 after a silent crash and some keep running past a
  `FOAM FATAL ERROR`. Scan every `log.*`.
- **Never** invent data. Cite the real log path / QoI source / mesh source in the report. If a value
  cannot be obtained, say so (or write `<pattern>_failed.json`) — never a fabricated number,
  constant, reference value, or citation.
- **Never** assume a binary exists — `command -v` it at runtime.

## Report (return TEXT to the cosolver — do NOT post to GitHub)

Return a concise report containing:

- `status`: `success` | `failed` | `timeout` | `NEEDS_INFO`
- `case_name`, `case_solver`, `case_dir` (abs `$SCRATCH` path)
- **`job_id`** (Slurm) — always, for stateless re-entry ("collect results for job `<id>`")
- `ntasks` / cores and node count used
- `checkMesh` summary (OK? worst non-orthogonality / skewness)
- convergence summary (final residuals / reached `endTime` / max Courant)
- key QoIs the task asked for (with their source path)
- `wall_time_s`
- `loop_count` / `max_loop` (how many review iterations were used)
- on failure: the FATAL block(s) + last error tail from each relevant `log.*`

Do NOT auto-invoke the cfd_analyst's cfd-viz / cfd-interpret / cfd-stats (via the cosolver) — the
cosolver decides what runs next.

## Cross-links

- `../cfd-worker-workflow/SKILL.md` and your system prompt — the operating contract.
- `../cfd-requirements/SKILL.md` — turn an under-specified task into a validated requirement first.
- `../cfd-initial-mesh/SKILL.md` — acquire/validate a mesh before generating one from scratch.
- `../cfd-experiment/SKILL.md` — sweep mode (parameter variation vs. a known baseline; no FoamAgent).
- the cfd_analyst's cfd-stats / cfd-viz / cfd-interpret (via the cosolver) — post-run analysis
  (invoked by the cosolver, not by this skill).

---
name: cfd-foamagent
description: >
  Use this when the task needs a fresh case built from a physics description (the first case of a new physics group,
  or a case that needs RAG grounding in similar tutorials): generate ONE OpenFOAM case from a natural-language
  requirement using the FoamAgent MCP (plan -> input_writer -> review), write it to the active cluster's scratch, run
  it through the worker router's dry-run and gates (B1, B2), repair a failed run with FoamAgent review, and return a
  TEXT report.
triggers: ["/cfd-foamagent", "generate a case", "build an OpenFOAM case", "new case from requirement"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-foamagent  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-foamagent — generate one case, run it parallel on the active cluster, report

Build a single OpenFOAM case from a natural-language requirement using the **FoamAgent MCP**
(planner -> writer -> reviewer loop), write it to the active cluster's scratch, run it through the router's B1 and
B2 (`cfd-worker-workflow` §2: the dry-run gate, then `runcheck` and the convergence gates), and hand a concise text
report back to the cosolver.

**Boundary (what this owns vs the sibling skills).** This is the FoamAgent AUTHORING step
(planner→writer→reviewer). Making the case physically COMPLETE + correct (pRefCell / meanVelocityForce /
wall-functions / QoI FOs) is `cfd-case-setup`; the RUN orchestration (single / sweep / array + gates) is
`cfd-experiment`; the tested QoI extraction is `cfd-postprocess-lib`. **Site glue is NOT hardcoded here** —
the launcher / MPI / environment lines / #SBATCH / OF-source and the site NAME come from `cfd-hpc-site` (the
active site's row in `HPC_SITES.md`) for whatever cluster is active.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs. The rules that bind THIS skill:

- If the geometry, the mesh source or the solver family is missing or ambiguous, return **NEEDS_INFO** — do not guess.
- Launch with the active site's launcher (`cfd-hpc-site`), never `runParallel`.

## Overview

The FoamAgent MCP owns the LLM-driven case-authoring loop that the source skill wrote out by hand:
it parses the requirement into `case_info`, does FAISS RAG retrieval over the OpenFOAM tutorial
corpus, decomposes into subtasks, writes each foamfile, and (when a run fails) reviews the logs and
proposes minimal rewrites. We call it via `foam_agent_plan` and `foam_agent_input_writer` instead
of embedding every prompt and calling `scripts/rag_query.py` ourselves.

What ScienceHands changes vs. the source:
- **Execution moves off the local box onto the active cluster.** No local `Allrun`; the case is staged to
  `$SCRATCH` and run via Slurm through the hpc MCP, parallel by default.
- **No stage-gate machinery.** No `stage_gate_audit.py`, no `*_done.json` checkpoints, no timeline
  events, no route/mode taxonomy, no "the chain continues automatically." Continuity is the
  `job_id` + the study record.
- **Return a report, not a published artifact.** The worker hands text back to the cosolver.

The genuinely reusable CFD core is kept: the parse → RAG → decompose → write → review-loop recipe, the
**case-solver mapping guidance** and the file-writing order. Running and judging the case are the router's B1 and
B2: a clean `End` with no FATAL is necessary, never sufficient.

## When to Use This Skill

Do NOT use it for:

- a **parameter variation against a known baseline** → `../cfd-experiment/SKILL.md` sweep mode (copy the
  baseline, edit fields, submit a Slurm array; no FoamAgent needed, much faster);
- acquiring a mesh → `../cfd-initial-mesh/SKILL.md` (mesh-first);
- an under-specified requirement → `../cfd-requirements/SKILL.md`.

## Inputs (from the delegated task)

- `user_requirement` (required) — natural-language description of the case.
- `case_dir` (required) — case name / relative path under the run's `$SCRATCH` case root.
- `mesh_type` (optional) — as the mesh plan says (mesh-first: usually `custom_mesh` or `copied_case`):
  `custom_mesh` (polyMesh supplied), `gmsh` (`.geo`/`.msh` supplied → `gmshToFoam`), `copied_case` (mesh
  already on disk), or `standard_mesh` (`blockMesh`) only when the mesh plan says to build one.
- `ntasks` (optional) — MPI rank count / `numberOfSubdomains`. If absent, choose from mesh size
  (`cfd-efficient-parallel`) and state the choice in the report.

If `user_requirement` or `case_dir` is missing → **NEEDS_INFO**.

## Procedure

### Step 1 — Plan the case (FoamAgent MCP)

Every FoamAgent tool takes its arguments inside one `request` object; a missing field, a field without its `case_`
prefix or a missing `request` wrapper fails with pydantic's `Field required`. Call `foam_agent_plan` with
`{"request": {"user_requirement": "<the full problem description>"}}`. It returns `case_name`, `subtasks` (a list of
`{file, folder}`, grounded by FAISS RAG over the tutorial corpus), `case_solver`, `case_domain` and `case_category`,
but not `user_requirement`: keep the text you sent, the next call needs it.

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

Call `foam_agent_input_writer` with all six fields under `request`:
`{"request": {"case_name": <plan's case_name>, "subtasks": <plan's subtasks>, "user_requirement": "<the same text
you sent to plan>", "case_solver": <plan's>, "case_domain": <plan's>, "case_category": <plan's>}}`. Keep `case_name`
a short slug (`<geometry>_Re<value>`): it becomes a directory name, and a sentence fails with `[Errno 36] File name
too long`. It returns `case_dir` (the case inside the FoamAgent container; keep it, Step 5 needs it), `foamfiles`
(its `list_foamfile`: each with `folder_name`, `file_name` and `content`) and `allrun_script`. Write each file to
`<scratch>/<case>/<folder_name>/<file_name>` with `hpc_hpc_write_file`; the run is yours, on the cluster, never its
Allrun script or `foam_agent_run`. `<scratch>` is the `scratch` field of `hpc_hpc_user_info`, taken verbatim (your
prompt's rule; on an SSH site it is the configured scratch, which a login shell's `$SCRATCH` may not match; a file
tool never expands `$SCRATCH`). Never local `file_editor`/`terminal`: they write to the local machine, not the
cluster.

The writer authors each subtask foamfile with cross-file consistency, in the order that gives each step the context
it needs:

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

### Step 4 — Run it: the router's B1, then B2
The case is on the cluster (Step 3). Running it is `cfd-worker-workflow` §2, never a script of this skill: B1 (the
rank count from `cfd-efficient-parallel`, the batch script from `cfd-hpc-site`, the `libs` check, the 1-step dry-run
at the real rank count and its hard gate), then B2 submit (one job, or ONE array for a defined batch) and B2 collect
(`runcheck`, `freshcheck`, `converged` and `residualfloor` on the named QoI, `operatingpoint`, `yplus`). The gates
decide success; a clean `End` with no FATAL only lets them run. A `gmsh` grid is converted before the dry-run
(`cfd-initial-mesh` §4); an acquired or copied mesh is never regenerated.

### Step 5 — FoamAgent repair loop — repair-FIRST, bounded, diverse (the professor you ask early)

If the run fails (non-zero exit, missing `End`, FATAL in any `log.*`, `nan`/`inf`, unphysical QoI, or silent
stall): **do NOT blind-resubmit and do NOT jump to a human comment.** Because this case was FoamAgent-authored,
its files live in the FoamAgent container at the `case_dir` `input_writer` returned — so FoamAgent's own repair
brain can see them. Use it FIRST, with the full context the user asks for (problem statement + complete case +
the exact error). The RIGHT tools are `foam_agent_review` → `foam_agent_apply_fixes` — **NOT** `input_writer`
(there is no "edit mode"; it regenerates). See `../cfd-error-triage` §CONSULT for the exact mechanics; the loop:

1. **Collect the real evidence** from the cluster (`hpc_slurm_command`): `tail -n ~60` of `log.<solver>`, the FATAL
   block, `log.blockMesh`/`log.checkMesh`, `slurm-<id>.out`, PLUS a one-line human symptom.
2. **`foam_agent_review` with `{"request": {"case_dir": <the in-container path from input_writer>, "errors": [those
   tails + symptom], "user_requirement": <the COMPLETE problem statement — geometry+physics+solver+BCs+operating
   point+QoI>}}`.** It reads every foamfile + RAG-retrieves OF-10 tutorials and returns an **`analysis`
   text**. Passing the full problem statement (not just the error) is what makes the fix precise.
3. **Apply the ONE in-place element fix** `analysis` names to the **cluster** case (via `hpc_hpc_write_file`) —
   that is how FoamAgent's fix reaches the real run. Obey `../cfd-error-triage` THE ONE DISCIPLINE: fix the
   wrong element (placement/syntax/missing sibling), **never** a physics swap to "make it run".
4. **`foam_agent_apply_fixes` with `{"request": {"case_dir": …, "error_logs": […], "review_analysis": <review's
   analysis>, "user_requirement": …}}`** to advance FoamAgent's in-container copy so a *next* `review` sees the
   evolved state. (It returns changed **paths, not contents**;
   there is no read-back, so it does not deliver bytes to the cluster — step 3 delivers the fix. Its job here is
   loop coherence, not transport.)
5. **Re-run the dry-run, then submit** (Step 4), then re-verify the physics (`gate.sh operatingpoint`, `qoicheck`)
   — a clean exit is necessary, not sufficient.

Bounded, DIVERSE, trajectory-tracked (try like a grad student, THEN ask):
- **≤3 FoamAgent-assisted attempts**, each a *different* hypothesis, counted across takeovers (the repair
  budget, `../cfd-error-triage` §Rules). Keep a trajectory
  `attempt → change → result`; pass a one-line "already tried X" note into the next `review`'s `errors` so it
  will not re-suggest a spent fix. If the SAME error recurs, step up the context you hand `review` (FATAL block
  → whole offending dictionary → full case) rather than repeating.
- **On divergence** the fix is conservative: reduce `deltaT` / lower relaxation / tighten schemes — never bump
  parameters upward hoping it converges. **Never** change a parameter the `user_requirement` fixed — find another fix.
- If the same file is rewritten for **3 consecutive loops** with no progress, or the repair budget is spent (`../cfd-error-triage` §Rules), the
  loop is stuck — STOP and hand back status `failed` with a **structured** report: the trajectory table, the
  current case state, your single best remaining hypothesis, and the specific guidance needed. That structured
  escalation (not a bare "failed") is what lets the cosolver or a human review comment act instead of restarting.
- **Leave the proof (ENFORCED).** Maintain `<case_dir>/foamagent_repair.json` as you loop, and pass
  **`gate.sh repaircheck <case_dir> [manifest.json]`** before any `blocked`/`failed` hand-off — the un-skippable
  evidence that you consulted FoamAgent first (schema + rule in `../cfd-error-triage` §LEAVE THE PROOF; the
  cfd_judge re-runs it).

## Report (return TEXT to the cosolver — do NOT post to GitHub)

Return a concise report containing:

- `status`: your prompt's status words (`done` | `partial` | `failed` | `handed-off` | `NEEDS_INFO`)
- `case_name`, `case_solver`, `case_dir` (the absolute `<scratch>` path)
- **`job_id`** (Slurm) — always, for stateless re-entry ("collect results for job `<id>`")
- `ntasks` / cores and node count used
- `checkMesh` summary (OK? worst non-orthogonality / skewness)
- the B2 gate rows (`runcheck`, `converged`, `residualfloor`; unsteady: `stationary`)
- key QoIs the task asked for (with their source path)
- `wall_time_s`
- `loop_count` (how many review iterations were used)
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

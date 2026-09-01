# cfd_worker skills

Skills for the **cfd_worker** sub-agent — the CFD execution specialist in ScienceHands.
The cfd_worker is spawned on-the-fly by the **cosolver** to handle ONE delegated CFD task
(derived from a GitHub issue), using the **FoamAgent MCP** (case generation) + the
**NERSC SFAPI MCP** (parallel execution on Perlmutter), and it **returns a text report** to
the cosolver.

These skills were adapted from the autonomous **AI CFD Scientist** project. ScienceHands is a
different shape — **shared, collaborative, interactive, human-in-the-loop** — so every skill
obeys the operating contract below. Each `SKILL.md` restates the relevant rules in a short
"Operating rules" preamble; this file is the canonical reference.

## Operating contract (every skill obeys these)

1. **Issue-driven, never autonomous.** Act ONLY on the task delegated to you (derived from the
   GitHub issue). Do NOT self-initiate, auto-start a discovery loop, decide the next experiment,
   generate hypotheses on your own, or "continue automatically." Your scope is the delegated
   task. If it is under-specified, return **NEEDS_INFO** to the cosolver — never guess or ideate.

2. **Depth is the orchestration's call, not yours.** A simple ask ("run a periodic hill at
   Re=5600") = just execute. A research ask ("modify the SA model to cut Cf RMSE by 20%") = a
   multi-run campaign the cosolver/coadvisor drives. You execute the bounded piece you are handed.

3. **Multiplicity.** A delegated task may be a single run OR a **defined batch/sweep**. For a
   batch, generate all cases and submit **ONE Slurm array** (one submission, N tasks), monitor the
   array, collect all results. You do NOT run an open-ended adaptive loop — adaptive iteration
   (each run chosen from the last) is the cosolver's job.

4. **Tools & execution.** Case generation + self-correction → the **FoamAgent MCP engine** (6 tools,
   all Foundation-OpenFOAM-10 RAG-grounded): `foam_agent_plan` + `foam_agent_input_writer` **author**
   the case; `foam_agent_run` → `foam_agent_review` → `foam_agent_apply_fixes` is FoamAgent's own OF-10
   error-correction loop — use `review`/`apply_fixes` to **repair a case whose run FAILED**, but the
   RUN itself is **yours on NERSC** (not `foam_agent_run`, which is in-container/serial);
   `foam_agent_visualization` for figures (we usually use `cfd-viz`). Execution → NERSC MCP (`nersc_nersc_write_file`,
   `nersc_nersc_upload_file` / `nersc_nersc_download_file` for file transfer,
   `nersc_nersc_user_info`, `nersc_slurm_submit`, `nersc_slurm_status`, `nersc_slurm_command`).
   **Parallel-on-Perlmutter is
   the default** (`decomposePar` + `runParallel`, `numberOfSubdomains == --ntasks == srun -n N`).
   **Verify binaries at runtime** (`command -v <tool>`) before promising them; never hand-write
   files at NERSC paths with `file_editor`/`terminal` (those hit the local machine, not NERSC).

5. **Report, don't publish.** Return a concise TEXT report to the cosolver: status, solver,
   convergence/residual summary, key QoIs, wall time, core count, **Slurm job_id**, and log tails
   on failure. You do NOT post to GitHub — the cosolver does. Never auto-invoke downstream skills.

6. **Stateless hand-off.** You are ephemeral and Slurm jobs outlive an invocation: always return
   the **job_id** and support the "collect results for job `<id>`" re-entry. Continuity = the
   job_id + the GitHub issue, never on-disk `state.json`/`timeline.json`/checkpoints.

### Non-negotiable safety + honesty rules (kept verbatim from the source skills)
- **Never invent data.** Cite the real source path / image observation / URL. Never fabricate
  constants, reference data, citations, or a mesh source. If a value can't be obtained, say so in
  the report (or write `<pattern>_failed.json`) — never a fake number.
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is NOT
  success — report failure honestly.
- **CFL-aware, conservative retries.** On divergence, reduce the time step / adjust relaxation;
  do not retry blindly.
- **Safety.** Never edit files outside the case directory; never hand-write `polyMesh`; use
  headless rendering (`xvfb`/`OFF_SCREEN`) for any visualization.

## Skills in this folder
| Skill | Purpose |
|---|---|
| **cfd-initial-mesh** | Mesh-first, geometry-honest: acquire a validated mesh (NASA TMR → MIT closure-challenge → ERCOFTAC/para-database → other GitHubs/tutorials), building one is the *last* resort; a hard **geometry gate** proves the mesh is the real shape (never a flat box) or **fails**. |
| **cfd-foamagent** | Generate an OpenFOAM case via the FoamAgent MCP engine (plan→input_writer; review→apply_fixes to repair a failed run), run it in parallel on Perlmutter, check convergence, report. |
| **cfd-case-setup** | Make a case physically **complete + correct** before a full job: physics→(solver, fields, BC-per-patch, sources, pRef, QoI function-objects, numerics) decision framework + the FoamAgent-self-correct/skill-route loop + a NERSC 1-step **dry-run gate**. ~90% case coverage. |
| **cfd-requirements** | Turn the delegated task into one validated, FoamAgent-ready case requirement. |
| **cfd-mesh-gate** | Mesh-independence (grid-convergence) study as a bounded, explicitly-delegated task. |
| **cfd-experiment** | Run a single case OR a defined sweep (one Slurm array) with run-validity + CFL triage. |
| **cfd-code-modify** | Implement + compile a custom OpenFOAM model (`.so` via `wmake`) when delegated (requires a working Perlmutter `wmake` toolchain — verify at runtime). |
| **cfd-interpret** | Physics-plausibility + convergence interpretation → a recommendation in the report (not an executed control action). |
| **cfd-stats** | Numerical convergence / QoI statistics (residual plateau, QoI drift). |
| **cfd-convergence** | Stopping decision: "done" only when the tracked **QoI plateaus AND residuals are below floor**; `endTime` is a safety cap, honest "not converged" if the cap is hit first. |
| **cfd-efficient-parallel** | Right-size MPI ranks to the mesh (**~10k cells/rank**), serial floor for tiny meshes, never over-request cores; enforces `numberOfSubdomains == --ntasks == srun -n N`. |
| **cfd-viz** | Diagnostic figures + physics read for the report (interpret mode; no paper mode). |
| **cfd-reference-data** | Reference-first, citation-honest acquisition of a trusted, machine-readable DNS/LES/experiment reference for a validation QoI (para-database DNS / ERCOFTAC-Breuer / NASA-TMR), normalized to the run's Cf/Cp with a cited formula — or **fail honestly**, never fabricate/eyeball. Wired into worker workflow step 6 for compare-vs-reference tasks. |
| **cfd-postprocess** | Extract an **accurate, correctly-SIGNED** wall/surface QoI (Cf, Cp, y+, Cd/Cl/Cm; ext: ΔP/K, Nu, U-profiles) from the run's own OF-10 output. ONE rule: **FO-first** (built-in function object, read the wall boundaryField/`surfaces` sample, never hand-diff cell centres) · declare the OF convention+units · **reconcile the sign ONLY where genuinely ambiguous** (Cf's into-domain normal → `Cf=−2(w·t̂)/Ubar²`; q_w thermal) identity elsewhere · **one declared normalization shared with the reference**. Turns wallShearStress into a signed Cf(x) + separation/reattachment crossings; hands cfd-stats a clean CSV. Kills the #71 wall-frame/sign bug. |

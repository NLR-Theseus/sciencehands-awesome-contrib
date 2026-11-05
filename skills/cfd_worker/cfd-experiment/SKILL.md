---
name: cfd-experiment
description: >
  Execute a delegated CFD experiment on Perlmutter: either ONE case or a
  DEFINED sweep (fixed list of variant x condition specs) submitted as a
  single Slurm array. Generates cases via FoamAgent, runs them in parallel,
  applies run-validity + CFL-aware retry triage, extracts the named QoI, and
  returns a text report. The cosolver delegates this when the GitHub issue
  names a concrete case or a bounded parameter set to run and measure — NOT
  an open-ended "explore" (that adaptive loop stays with the cosolver).
triggers: ["/cfd-experiment", "run this case", "run this sweep", "run these variants", "parameter sweep", "sweep", "enumerated points", "bounded sweep", "collect results for job"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-experiment  (adapted for ScienceHands)
version: 1.1.0
---

# cfd-experiment

**Boundary (what this owns vs the sibling skills).** This is the RUN-ORCHESTRATION step — submit ONE case or a
defined sweep as a single Slurm array, monitor, collect, and gate. Authoring the case is `cfd-foamagent`
(+ `cfd-case-setup` for physical correctness); the tested QoI extraction is `cfd-postprocess-lib`. Site glue
(launcher / MPI / #SBATCH / OF-source / site name) comes from `cfd-hpc-site` — any "Perlmutter" wording here is
ONE example; the ACTIVE site (Perlmutter / Anvil / Kestrel) WINS.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs. The rules that matter most here:

- **Issue-driven, never autonomous.** Run ONLY the case(s) the cosolver hands you. Do NOT
  invent extra variants, extend the sweep, decide the next experiment, or "continue
  automatically." If the task does not pin down the SWEEP list (which parameters, which
  values, the baseline case, and the QoI), return **NEEDS_INFO** to the cosolver — never guess.
- **A PASS needs a possible FAIL.** Before reporting any check as passed, state the outcome that would
  have constituted failure. If no realistic outcome could have failed, the check is not evidence.
- **Never seed a reproduction with the artifact it reproduces.** Re-deriving a published or shipped result
  means starting from the same initial state the original started from — not from the original's answer.
  In OpenFOAM terms: a reproduction canary runs `startFrom startTime`; `startFrom latestTime` on a shipped
  converged field is a **fixed-point stability check** and must be reported under that separate, weaker
  name. The same rule holds wherever a prior answer could be used as a starting point.
- **Agreement that beats the original is a warning, not a triumph.** A reproduction error orders of
  magnitude below what the original author reported means the test was weakened, not that fidelity
  improved. Re-examine what was actually measured before reporting it.
- **Multiplicity = single OR one Slurm array.** One case → one job. A *defined* sweep of N
  specs → generate all N cases and submit **ONE Slurm array** (`--array=0-(N-1)`, one
  submission), monitor the array, collect all. Do NOT run an open-ended adaptive loop
  (each case chosen from the last result) — that is the cosolver's job.
- **Tools = FoamAgent + NERSC MCP.** Case generation → `foam_agent_plan`,
  `foam_agent_input_writer`. Execution → `hpc_hpc_write_file` (stage the case dir +
  the sbatch array script), `hpc_slurm_submit`, `hpc_slurm_status` (one post-submit check),
  `hpc_slurm_command` (log tails / postProcessing). NO local `./Allrun`,
  `subprocess.run`, `&`-sharding, or native Bash-on-local execution.
- **Parallel-on-Perlmutter is the default.** Each case runs `decomposePar` + the solver under the active site's
  launcher (`cfd-hpc-site`: `srun -n N` on Perlmutter, `mpirun -np N` on Anvil); `numberOfSubdomains == --ntasks ==
  N`. Serial only if the case is tiny.
- **Verify binaries at runtime.** `command -v <solver>`, `command -v decomposePar` etc. via
  `hpc_slurm_command` before promising them. Do NOT hard-code that a solver/converter exists.
- **A sweep is recorded in the study** (state SWEEP): write `phases/sweep_result.json` with
  `campaign_lib.py phase-result <STUDY_ROOT> sweep --json '{"producer": "cfd_worker", "points": [...]}'` (or
  `write_phase_result`) — `producer` is required; each point's values, case dir, job id, QoI and gate status —
  before the text report.
- **Report, don't publish.** Return a TEXT report (status, solver, convergence/residuals, key
  QoIs, wall time, cores, **Slurm job_id**, log tails on failure). Do NOT post to GitHub — the
  cosolver does. Do NOT auto-invoke viz / interpret / paper. Always return the **job_id** and
  support "collect results for job `<id>`" re-entry.

## Overview

Execute one or many OpenFOAM cases for a delegated experiment and return a measured result.
"Experiment" here = a bounded run against a physics setup the task already fixed:

- **Single case** — one requirement (or one already-staged case dir) → one solver run.
- **Defined sweep** — a *fixed, enumerated* list of `(variant x condition)` specs that vary one
  or a few dictionary entries (model name, coefficient, ambient condition, fluid property,
  numerical scheme) on a known-good baseline, with a well-known QoI extraction.

Both are submitted to Perlmutter through the NERSC MCP. A defined sweep of N specs becomes a
single Slurm array (`--array=0-(N-1)`) — one submission, N array tasks, each task running one
case in its own directory so there is no contention. The wrapping concerns — Allrun / run
validity, runtime triage, CFL-aware retries — are guidance below, applied per array task via the
sbatch script and post-run inspection.

This is the execution layer. It does NOT decide *which* experiment to run, *how deep* to go, or
what happens next — the cosolver owns all of that.

## When to Use This Skill

The delegated task requires this skill when it hands you a concrete run to execute and measure:

- The task names **one specific case** to run ("run a periodic hill at Re=5600 with kOmegaSST",
  or "run the case staged at `<path>` and report residual convergence + Cf").
- The task defines a **bounded sweep**: a known-good baseline plus an *enumerated* list of
  variants/conditions to vary, and a named QoI ("sweep the SA `Cb1` over {0.128, 0.135, 0.142}
  at Re ∈ {5600, 10595} on the periodic-hill baseline; report Cf RMSE vs the DNS table").
- Re-entry: "**collect results for job `<id>`**" — a prior array/job has finished and the cosolver
  wants the results gathered into a report.

Do NOT use this skill when the task is:
- **Open-ended / adaptive** ("find the best turbulence model", "explore what improves Cf") — that
  is a multi-run campaign the cosolver drives; you only ever execute one bounded piece it hands you.
- **Under-specified** — if the baseline case, the swept parameters+values, or the QoI are not
  pinned down, return **NEEDS_INFO** to the cosolver rather than inventing them.
- **Fresh mesh acquisition** (`cfd-initial-mesh`), **case generation only** (`cfd-foamagent` /
  `cfd-requirements`), or **grid convergence** (`cfd-mesh-independence`) — those are their own skills.

## Inputs (taken from the delegated task)

- **One of:**
  - `requirement_text` — the natural-language case requirement (single case), OR
  - a `SWEEP` list — the enumerated `(variant x condition)` specs for a defined sweep, plus the
    `baseline_case` staging path on NERSC, OR
  - `case_dir` (single) / `job_id` (re-entry) for an already-staged case or a finished array.
- `qoi` — the named quantity to extract (e.g. Cf RMSE vs DNS, drag coefficient, evaporation K).
  For a sweep also the `reference` (correlation / DNS table path / URL) to ratio against, IF the
  cosolver supplied one. **The worker does NOT acquire references** — reference acquisition +
  normalization and the CFD-vs-reference comparison are the **cfd_analyst's** job (via the cosolver).
  If the task asks to compare vs an LES/DNS/experiment reference and no reference was supplied, extract
  and hand off the CFD-side QoI and note that the cosolver must delegate the reference + compare to the
  cfd_analyst — do NOT fetch it here, and never fabricate it.
- `numberOfSubdomains` / core count per case (default from the mesh size; parallel by default).
- `max_time_limit` — wall-clock cap per case for the Slurm `--time` (default 2 h steady RANS;
  raise to 6 h+ for production).

If any required input above is missing or ambiguous, **return NEEDS_INFO** listing exactly what
you need — do not proceed on a guess.

## Output (the report)

Return a concise **text report** to the cosolver. Do NOT write a `run_result.json` as the
deliverable and do NOT post to GitHub. The report contains:

- `status` — `success | failed | timeout | NEEDS_INFO` (per case, and an overall rollup for a sweep)
- **Slurm `job_id`** (the array job id for a sweep) — always present, for re-entry
- `solver` — from `controlDict.application`
- convergence / residual summary (final residuals, whether the solver log reached `End`)
- key **QoI(s)** — the measured value(s); for a sweep, the ratio-vs-reference table
- `wall_time_s` and **core count** per case
- on failure: the FATAL block and `log.*` tails (last ~50 lines)

For a sweep, present the per-variant summary (mean_ratio, mean_abs_err, N) exactly as measured —
show the full table including outliers; do NOT filter rows.

## Procedure

### Step 1 — Resolve scope (or return NEEDS_INFO)

1. Read the delegated task. Determine whether it is a **single case** or a **defined sweep**.
2. For a sweep, materialize the explicit `SWEEP` list of `(variant x condition)` specs from the
   task — one entry per case. If the list is not fully determined (which params, which values,
   which baseline, which QoI/reference), **return NEEDS_INFO** and stop.
3. Confirm the baseline (for a sweep) or the requirement/case (for a single) is real: a staged
   case dir path on NERSC, or a `requirement_text` you will hand to FoamAgent. Never invent a
   mesh source — cite the real path/URL (see `cfd-initial-mesh`).

### Step 2 — Generate the case(s) via FoamAgent

Case generation is FoamAgent's job — do NOT hand-write dictionaries or `polyMesh`.

- **Single case:** `foam_agent_plan` on `requirement_text` (RAG + subtask decomposition), then
  `foam_agent_input_writer` to emit all OpenFOAM files for the case dir.
- **Defined sweep:** generate the baseline once (or reuse the staged baseline), then for each
  spec produce a case dir by copying the baseline and patching ONLY the dictionary entries that
  vary for that spec. Keep patches **surgical** — do not rewrite whole files, do not touch fields
  you did not intend to change. Common patch locations:
  - turbulence model → `constant/momentumTransport` (or `constant/turbulenceProperties`)
  - viscosity / fluid → `constant/transportProperties` (or `constant/physicalProperties`)
  - Lagrangian cloud → `constant/cloudProperties`
  - boundary / IC values → `0/<field>`
  - numerical schemes → `system/fvSchemes` / `system/fvSolution` / `system/controlDict`

  If a variant needs a compiled custom library, activate it with a **case-relative** entry —
  `libs ("customModels/<Class>/lib<Class>.so");` in `system/controlDict` (idempotent: check
  before inserting). Never use a bare `lib<Class>.so` name; the case-relative path keeps the case
  self-contained and reproducible when moved. (Compiling the `.so` itself is `cfd-code-modify`.)

Give **each case its own directory** (e.g. `cases/<spec_id>/`) so array tasks never contend.

### Step 3 — Stage on NERSC + verify binaries

1. Stage every case directory to NERSC with `hpc_hpc_write_file` (the case files and, for a
   sweep, all N case dirs). Do NOT use local `file_editor`/`terminal` — those hit the local
   machine, not Perlmutter.
2. **Verify the toolchain at runtime** before submitting, via `hpc_slurm_command`:
   `command -v <solver>`, `command -v decomposePar`, `command -v <the site's launcher>` (and any mesh
   converter the case needs). If a required binary is missing, report it — do NOT assume it exists.

3. **DRY-RUN GATE — MANDATORY before ANY full solve, and it COVERS the Slurm array (no bypass).**
   Binary checks are NOT the gate. Before Step 4 you MUST run a cheap **1-step PARALLEL** dry-run
   (`endTime = startTime + deltaT`) that runs **`decomposePar` + ONE parallel iteration at the REAL
   `numberOfSubdomains`** (`<solver> -parallel` via the site launcher — `srun -n N` / `mpirun -np N`,
   NOT a serial run). It surfaces setup FATALs (bare-word `libs`, missing `pRefCell`, a FO on a
   non-existent patch, a BC mismatch) AND the **parallel-path** FATALs a serial run cannot see — a
   malformed `decomposeParDict` (the `FOAM FATAL IO ERROR`→`MPI_Abort`), a cyclic-in-parallel
   mismatch, or a Pstream/dummy-library FATAL — for the cost of one step instead of a full parallel
   array. **A serial dry-run never runs `decomposePar`, so it MISSES exactly those.**
   This is the `cfd-case-setup` completeness gate (that skill's Step 12) — invoke it, do not re-derive it.
   - **Single case:** dry-run THAT case.
   - **Defined sweep / multi-case → dry-run at least ONE representative case FIRST.** Every variant
     is a surgical patch on the SAME baseline (same `libs`/FOs/BCs/sources/numerics — Step 2), so a
     setup FATAL in one is a FATAL in ALL. Dry-run the baseline (and any variant that changes a
     dictionary the dry-run would exercise — a new FO, a new BC, a new `libs`). Do NOT dry-run inside
     the array; run the single representative **PARALLEL** dry-run (decomposePar + 1 parallel step at
     the real N) as a tiny sbatch, `-q debug` where the site allows it (`cfd-hpc-site`), so the FATAL is cheap.
   - **HARD GATE:** the representative dry-run MUST end with `End` and **no** `FOAM FATAL ERROR` /
     `FOAM FATAL IO ERROR` / `MPI_Abort` / `nan`/`inf`. On a FATAL, feed the log to
     `foam_agent_review` → `foam_agent_apply_fixes` (or apply the known gotcha), re-stage, and
     **re-dry-run** — never resubmit the identical failing case, and never advance to Step 4 over a
     known FATAL. Common catch: a bare-word `libs (fieldFunctionObjects);` must become the QUOTED
     shared-object **filename** `libs ("libfieldFunctionObjects.so");` (the registry name in quotes,
     `libs ("fieldFunctionObjects");`, is STILL a FATAL — see `cfd-case-setup` A6).

   Dry-run snippet (PARALLEL, one step — a tiny sbatch, the site's dry-run queue, SAME N as the real run):
   ```bash
   # in the representative case dir, with system/controlDict endTime = startTime + deltaT and
   # system/decomposeParDict numberOfSubdomains = N (method scotch), N == --ntasks == launcher -n:
   command -v <solver> >/dev/null      || { echo "MISSING <solver>"; exit 3; }
   command -v decomposePar >/dev/null  || { echo "MISSING decomposePar"; exit 3; }
   [ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ] && blockMesh > log.blockMesh 2>&1
   decomposePar -force > log.decomposePar 2>&1 || { echo "decomposePar FATAL"; tail -20 log.decomposePar; exit 4; }
   srun -n N <solver> -parallel 2>&1 | tee log.dryrun | grep -iE "FOAM FATAL|MPI_Abort|nan|inf|End"
   #  ^ srun -n N → Perlmutter (cray-mpich) / mpirun -np N → Anvil (OpenMPI), per cfd-hpc-site; want End, no FATAL
   ```

### Step 4 — Submit (single job or ONE Slurm array) — ONLY after the Step 3 dry-run PASSED

**PRECONDITION (hard):** do NOT enter this step until the Step 3 dry-run gate has PASSED — a clean
1-step PARALLEL `End` (decomposePar + 1 parallel step at the real N) with no FATAL for the single
case, or for at least one representative case of a sweep/array. Submitting the full solve or a `--array` job without that passing dry-run is
a BUG (it is exactly what let a setup FATAL hit the real parallel array and churn ~16 resubmits).

Parallel-on-Perlmutter is the default: each case runs `decomposePar` then the solver under the active site's
launcher (`cfd-hpc-site`), with `numberOfSubdomains == N == --ntasks`. Not OpenFOAM's `runParallel`: it is a
RunFunctions shell function (undefined unless sourced) that always launches with `mpirun`.

- **Single case:** write one sbatch script (staging → `blockMesh`/mesh prep → `decomposePar` →
  `<launcher> <solver> -parallel` → reconstruct/post) via `hpc_hpc_write_file`, submit with
  `hpc_slurm_submit`. Record the **job_id**.
- **Defined sweep of N specs → ONE Slurm array.** Write a single sbatch script with
  `#SBATCH --array=0-(N-1)`. The script maps `$SLURM_ARRAY_TASK_ID` → the spec's case dir (e.g.
  an indexed list of case-dir paths), then runs the same per-case body inside that dir. Submit
  **once** with `hpc_slurm_submit`; you get **one array job_id**. Do NOT submit N separate jobs
  and do NOT shard with `&`. Read the application name from each `controlDict` at runtime — do not
  hard-code the solver.

Sbatch body sketch (per array task, inside its own case dir):

```bash
#!/bin/bash
#SBATCH --array=0-<N-1>
#SBATCH --ntasks=<numberOfSubdomains>
#SBATCH --time=<max_time_limit>
# ... account / constraint / qos per the NERSC MCP defaults ...
CASE_DIRS=( <path0> <path1> ... )        # one per spec, index == array task id
cd "${CASE_DIRS[$SLURM_ARRAY_TASK_ID]}"
command -v decomposePar >/dev/null || { echo "MISSING decomposePar"; exit 3; }
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)
[ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ] && blockMesh > log.blockMesh 2>&1   # never over an acquired mesh
decomposePar > log.decomposePar 2>&1
<launcher> "$app" -parallel > log.$app 2>&1   # the site row: srun -n <N> | mpirun -np <N>; N == numberOfSubdomains
```

### Step 5 — Monitor the job / array

Wait only as your prompt's hard rule 2 allows, with the bounded wait
`hpc_slurm_command "timeout 240 bash -c 'while squeue -h -j <id> | grep -q .; do sleep 60; done'; echo wait_rc=$?; date -u"`
repeated (`wait_rc=124` = still running); otherwise return the job_id, and the lead collects it later (`collect results for job <id>`).

- **Do not declare timeout prematurely.** Steady RANS may take 30–120 min; transient hours.
- When you check a running job (the one post-submit check, or a collect task), never in a loop, declare a
  stall only when the log mtime is older than ~10 minutes **AND** no new `Time =` line has been written.
- Handing off the **job_id** is the normal path for a job that outlasts your time box: append its
  `progress.log` line (hard rule 3) and put it in your final message; the lead's "collect results for job
  `<id>`" task resumes from those and the files under STUDY_ROOT, never from a private state file.

### Step 6 — Run-validity + honest status check (per case)

For each case (each array task), inspect the logs via `hpc_slurm_command` (`tail`, `grep`):

- If any `log.*` contains **`FOAM FATAL ERROR`** or **`FOAM FATAL IO ERROR`**, that case is
  **NOT** a success — set `status: failed` and capture the FATAL block with ~10 lines of context.
  A FATAL is never an admissible "documented success."
- The solver log (`log.<solver>`) must **exist and end with the `End` line**. If it does not,
  `status` is `failed` or `timeout` — never `success`.
- **`nan` / `inf`** in residuals is a failure, not success.
- A non-zero sbatch exit alone is not decisive either way — always confirm against the actual
  solver log.

Verdict guidance (adapted from the RunValidityAgent runtime-investigation classes) — classify the
root cause to decide whether the fix is in the **harness** (sbatch / decomposition / mesh staging)
or the **model** (the proposed setup is wrong: divergence, blow-up, BC bug):
`code_mod_source_bug | sbatch_bug | of_version | oom | divergence | mesh | bc | other`. If
`patch_target = model`, do NOT silently "fix" physics — report `failed` with the reason and let
the cosolver decide a revision. If `patch_target = harness`, a bounded corrective re-submit is fine.

### Step 7 — CFL-aware retry policy (numerical failures only)

If a case failure looks numerical (`divergence`, `oom`, `bc` with a timestep clue), apply
**conservative CFL tuning** before giving up:

1. In `<case_dir>/system/controlDict` (edit **only** inside the case dir, via `hpc_hpc_write_file`):
   - `adjustTimeStep yes;`
   - `maxCo` between `0.5` and `1.0` (start at 0.7)
   - `maxDeltaT` bounded (e.g. ≤ initial deltaT × 10)
2. Slightly increase the initial `deltaT` (1.1x–1.2x) — too small a deltaT can stall on stiff transients.
3. Keep `endTime` and physics unchanged.
4. Re-submit (single job, or just the failing array indices). **Max 3 retries per case.** Beyond
   that, return `status: failed` with the log tails.

Do NOT make aggressive timestep jumps that would violate CFL. Do NOT silently downgrade physics
(e.g. switching turbulence model) — that is a cosolver-level revision, not a CFL retry.

For a sweep, **trust the solver and do not run per-case reviewer loops**. If many variants FATAL,
that almost always means the shared baseline or the custom-library activation is broken — report
that root cause honestly rather than recording optimistic rows. Never mark a case `success` over a
FATAL log; if a value cannot be measured, say so (or write `<pattern>_failed.json` for that case),
never a fake number.

### Step 8 — Extract the QoI + assemble the report

For each finished, valid case, extract the **named** QoI from `log.<solver>` / `postProcessing/`
via `hpc_slurm_command` (e.g. wall-shear/Cf from a `wallShearStress` function object, drag/lift
from `forceCoeffs`, evaporation K from the droplet mass history, residual plateau / QoI drift for
convergence). Use the QoI the task named — do NOT substitute a different metric.

For a sweep, ratio each case's QoI against the task's `reference` (real correlation / DNS table /
URL — cite it; never fabricate reference data), and roll up per-variant `mean_ratio`,
`mean_abs_err`, and `N`.

Then return the **text report** (see Output): overall + per-case `status`, the Slurm **job_id**,
solver, convergence/residual summary, the QoI value(s) / ratio table, wall time + core count, and
on any failure the FATAL block + `log.*` tails. Stop there — the cosolver posts to GitHub and
decides the next step; do NOT auto-invoke viz / interpret / paper.

## Re-entry: "collect results for job `<id>`"

If the task is a re-entry with a `job_id`:
1. `hpc_slurm_status` on the job_id — confirm it (and all array tasks) completed.
2. Locate each case dir (from the job's staging paths / array index map).
3. Run Steps 6–8 (validity check → QoI extraction → report) against the finished outputs.
4. Return the report with the same `job_id`. Continuity is the job_id + the study record (`progress.log`, the files
   under STUDY_ROOT), never a private state file.

## Safety + honesty rules (verbatim — non-negotiable)

- **Never invent data.** Cite the real source path / image observation / URL. Never fabricate
  constants, reference data, citations, or a mesh source. If a value can't be obtained, say so in
  the report (or write `<pattern>_failed.json`) — never a fake number.
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is NOT
  success — report failure honestly.
- **CFL-aware, conservative retries.** On divergence, reduce the time step / adjust relaxation;
  do not retry blindly.
- **Safety.** Never edit files outside the case directory; never hand-write `polyMesh`; use
  headless rendering (`xvfb`/`OFF_SCREEN`) for any visualization.

## Cross-links

- Operating contract: your system prompt and `../cfd-worker-workflow/SKILL.md`.
- Case generation internals: `../cfd-foamagent/SKILL.md`; requirement shaping:
  `../cfd-requirements/SKILL.md`; mesh acquisition: `../cfd-initial-mesh/SKILL.md`.
- Grid-convergence (mesh independence): `../cfd-mesh-independence/SKILL.md`.
- Custom-model compilation (`.so` via `wmake`): `../cfd-code-modify/SKILL.md`.
- QoI extractors + convergence statistics: the cfd_analyst's cfd-stats (via the cosolver).
- Diagnostic figures + physics read (for the report): the cfd_analyst's cfd-viz / cfd-interpret
  (via the cosolver) — invoked by the **cosolver**, not auto-chained from here.

## DEBUG CADENCE — probe serially, queue only what's proven
While DEBUGGING a model or case, a probe that finishes in **under a minute** (an a-priori check, a few hundred
serial iterations of a small case, a `checkMesh`) may run **directly on the login node, serial, detached, capped
at 60 s** (`<of_source>` is the plan's `environment.of_source`; when that is a bare path such as
`~/OpenFOAM-10/etc/bashrc`, write `source <path>`: a bare path is executed, not sourced, and the probe runs
without OpenFOAM):
`hpc_slurm_command "<of_source>; cd <case> && rm -f done.flag && nohup sh -c 'timeout 60 <command> > log 2>&1; echo $? > done.flag' > /dev/null 2>&1 &"`
Read it with ONE bounded wait, never a poll:
`hpc_slurm_command "timeout 90 bash -c 'until [ -f <case>/done.flag ]; do sleep 10; done'; cat <case>/done.flag; tail -n 40 <case>/log"`
The flag holds the exit code: `0` finished; `124` hit the cap, so the probe is too big for this route (shrink it,
or send it through `sbatch`); anything else is a failure to read in the log. Everything longer, and every
production run, goes through `sbatch`. Measured: the same information at ~1 min per cycle this way vs 15–40 min
through the queue.
- It never replaces the PARALLEL **dry-run gate** (Procedure Step 3 above):
  a serial run never runs `decomposePar`, so it proves nothing about the parallel path.
- It does not relax the never-synchronous-compute rule (`../cfd-hpc-site/SKILL.md`):
  the detach keeps the agent free, and the 60-s cap keeps the shared login node free.

## Bounded sweep (this skill) vs iterative CAMPAIGN (`cfd-evaluator-build`)
Both this skill and `cfd-evaluator-build` answer to "parameter sweep", so pick deliberately:

| The task | Route |
|---|---|
| an **enumerated** list of values decided up front (e.g. SA `Cb1` over {0.128, 0.135, 0.142}) | **this skill** — one array, dry-run gated, report the N results |
| an **iterative** search where the next points depend on the last results (calibration, optimisation, "find the best coefficients") | **`cfd-evaluator-build`** + `cfd-campaign-lib`, planned as **MODE E** by `cfd-campaign-design` |

The distinction is whether the point list is **fixed before you start**. A bounded sweep is one array and done; a
calibration is generations, and running generations through this skill means re-deriving the loop each time and
spending an agent turn per case, which is what makes a long campaign unaffordable.

If the task says *calibrate*, *optimise*, *find the best*, or implies more evaluations than you can enumerate,
it is MODE E — say so and let the architect plan it, rather than starting an open-ended sweep here.

## Where RAS model coefficients live — change them WITHOUT recompiling
A turbulence model's constants (SA `Cb1`, `Cb2`, `sigmaNut`, `kappa`, `Cw2`, `Cv1`; kOmegaSST `a1`, `betaStar`, …)
are **runtime-read dictionary entries**, not compiled constants. In OpenFOAM-10 they are optional entries in the
RAS model's coefficient dictionary inside `constant/momentumTransport`, looked up with a
`lookupOrDefault`-style read — so **adding an entry overrides the compiled default with no `wmake`**.

This matters enormously for a sweep or a campaign: recompiling per evaluation costs minutes each and would
dominate the whole budget. **Never reach for `cfd-code-modify` just to change a model constant** — that skill is
for changing the model's *equations*, not its numbers.

**VERIFY it took effect, do not assume.** The exact key name and nesting vary between OpenFOAM versions and
models, and a mis-named entry is silently IGNORED — the solver runs happily with the compiled default and you
get a sweep in which nothing actually changed. So before the full set:
1. write the entry, run **one** short case at a clearly off-nominal value,
2. confirm the QoI MOVED relative to the baseline (and/or that the solver echoes the value in its header),
3. only then stage the rest.
A sweep whose parameter never reached the solver is the most expensive kind of null result, because every case
converges cleanly and the numbers all look reasonable.

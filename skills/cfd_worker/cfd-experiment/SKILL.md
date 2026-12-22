---
name: cfd-experiment
description: >
  Use this when the task names a concrete case or a bounded parameter set to run and measure (NOT an open-ended
  "explore": that adaptive loop stays with the cosolver): execute a delegated CFD experiment on the active HPC
  cluster, either ONE case or a DEFINED sweep (fixed list of variant x condition specs) submitted as a single Slurm
  array. Generates cases via FoamAgent, runs them in parallel, applies run-validity + CFL-aware retry triage, extracts
  the named QoI, and returns a text report.
triggers: ["/cfd-experiment", "run this case", "run this sweep", "run these variants", "parameter sweep", "enumerated points", "bounded sweep"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-experiment  (adapted for ScienceHands)
version: 2.1.0
---

# cfd-experiment

**Boundary.** This is the run step: submit ONE case or a defined sweep as one Slurm array, monitor, collect and
gate. Authoring is `cfd-foamagent` and `cfd-case-setup`; QoI extraction is `cfd-postprocess-lib`; site glue comes
from `cfd-hpc-site` and the active row of `HPC_SITES.md`. The scripts are in `references/dry-run-and-array.md`.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs. The rules that matter most here:

- **A PASS needs a possible FAIL:** state the outcome that would have failed a check; if none could, it is not
  evidence.
- **Never seed a reproduction with the artifact it reproduces:** a reproduction runs `startFrom startTime`;
  `latestTime` on a shipped converged field is a fixed-point stability check, reported under that weaker name.
- **Agreement that beats the original is a warning:** an error far below the original's means the test was
  weakened; re-examine what was measured.
- **A sweep is recorded:** `campaign_lib.py phase-result <STUDY_ROOT> sweep --json '{"producer": "cfd_worker",
  "points": [...]}'` (each point's values, case dir, job id, QoI and gate status) before the report.

## Inputs (taken from the delegated task)

A `requirement_text` (one case), a `SWEEP` list of `(variant × condition)` specs with its `baseline_case`, or a
`case_dir` / `job_id` (re-entry); the named `qoi`; the rank count (from the mesh, parallel by default);
`max_time_limit` (default 2 h steady RANS). A sweep's `reference` only if the task or study already holds one: the
worker never acquires a reference (that and the comparison are the cfd_analyst's); with none, hand off the CFD-side
QoI and say so. Missing or ambiguous: NEEDS_INFO.

## Output (the report)

Text, never a GitHub post: per case and overall status in your prompt's status words; the `job_id`
(the array's for a sweep); the solver (`controlDict.application`); the residual summary and whether the log reached
`End`; the QoI values (a sweep: the full ratio table with outliers, unfiltered); `wall_time_s` and cores per case; on
failure, the FATAL block and log tails.

## Procedure

### Step 1 — Resolve scope (or return NEEDS_INFO)
Single case or defined sweep. A sweep's spec list (parameters, values, baseline, QoI) must be fully determined, else
NEEDS_INFO. The baseline or case is real (a staged path, or a requirement for FoamAgent); never invent a mesh source.

### Step 2 — Generate the case(s) via FoamAgent
Never hand-write dictionaries or `polyMesh`. One case: `foam_agent_plan`, then `foam_agent_input_writer` (call
shapes: `cfd-foamagent`). A sweep: the baseline once, then per spec a copy with ONLY the varying entries patched
(`constant/momentumTransport`, `constant/physicalProperties`, `0/<field>`, `system/fvSchemes`, ...), never whole
files. A compiled library is activated case-relatively, `libs ("customModels/<Class>/lib<Class>.so");` (compiling:
`cfd-code-modify`). Each case has its own directory.

### Step 3 — Stage on the cluster + verify binaries
1. Stage every case with `hpc_hpc_write_file` (never local tools).
2. `command -v` the solver, `decomposePar`, the site's launcher and any converter, via `hpc_slurm_command`. A site,
   build or recipe new to this run: `hpc-health` PREFLIGHT 1-5 first (step 6: the dry run below).
3. **DRY-RUN GATE — before ANY full solve; it covers the array.** A 1-step dry-run at the REAL rank count (`endTime =
   startTime + deltaT`, restored before Step 4): `decomposePar` and one iteration at the REAL `numberOfSubdomains`
   through the active site's launcher; at N = 1 (the serial floor), the solver alone. It catches setup FATALs
   (bare-word `libs`, no `pRefCell`, a FO on a missing patch, a BC mismatch) and the parallel-path ones (a malformed
   `decomposeParDict`, a cyclic in parallel, Pstream) that a serial run never sees. One case: dry-run it, as a tiny
   sbatch or as the first step of its own production job (the script stops before the solve when the dry run fails;
   weigh that a failed one there costs a submission). A sweep: one representative case (and any variant that changes
   a dictionary the dry-run exercises), as a tiny sbatch on the row's dry-run queue, never inside the array. It must
   reach an `End` line (a parallel run prints `Finalising parallel run` after it, so check for the line, not the last
   line) with no `FOAM FATAL ERROR`, `FOAM FATAL IO ERROR`, `MPI_Abort`, `nan` or `inf`. Your own extra checks are
   welcome; keep them loose until you have seen a clean log of this solver (the dry run is where you see one).
   Example: a clean run prints `floating point exception trapping` in its banner and time labels such as `1s`, `80s`
   or `119.999999999993s`. The reference script's verdict line is a safe start; if a check of yours fails a run that
   looks clean, suspect the check first. On a FATAL: the consult order of `cfd-error-triage` §CONSULT, its fix
   applied yourself; then re-dry-run (the fix counts as one of the 3 hypotheses; a re-dry-run is not a submission:
   `cfd-error-triage` §Rules). Never resubmit an unchanged case; never go to Step 4 over a FATAL. This is
   `cfd-case-setup`'s completeness gate (its §12). The script: `references/dry-run-and-array.md`.

### Step 4 — Submit (single job or ONE Slurm array) — ONLY after the Step 3 dry-run PASSED (in one job: first)
Submitting over a failed or missing dry-run is a bug (a setup FATAL once hit a full array and churned 16
resubmits). Each case runs `decomposePar`, then the solver under the active site's launcher (`cfd-hpc-site`), with
`numberOfSubdomains == N == --ntasks` (N = 1: the solver alone); never `runParallel` (an unsourced function that
always uses `mpirun`). One case: one sbatch via `hpc_slurm_submit`. A sweep: ONE `#SBATCH --array=0-(N-1)` mapping
the task id to its case dir, submitted once (cases of different footprints: one right-sized job each,
`cfd-efficient-parallel`); never `&`. Read the solver from each `controlDict`. Record the `job_id`. Script:
`references/dry-run-and-array.md`.

### Step 5 — Monitor the job / array
Wait only as your prompt's hard rule 2 allows, with the bounded wait
`hpc_slurm_command "timeout 240 bash -c 'while squeue -h -j <id> | grep -q .; do sleep 60; done'; echo wait_rc=$?; date -u"`
(`wait_rc=124`: still running); otherwise return the `job_id` for the lead's "collect results for job `<id>`".
- `hpc_slurm_status` `UNKNOWN` (accounting lag): `hpc_slurm_command("scontrol show job <id>")` and read `JobState=`;
  a pending job's reason: `hpc_slurm_command("squeue -j <id> -o '%T %M %R'")`.
- Steady RANS may take 30–120 min, transient hours. A stall is a log older than about 10 minutes AND no new
  `Time =` line, judged in one check, never a loop.
- A job that outlasts your time box: its `progress.log` line (hard rule 3) and the `job_id` in your final message.

### Step 6 — Run-validity + honest status check (per case)
One gate call per case: `hpc_slurm_command("bash <gate> runcheck <scratch>/<case> <expected_ranks>")` (`<gate>`:
`cfd-worker-workflow` §0). Its rows: `RUNLOG` (a log exists); `RUNPROCS` (decomposed across the planned ranks);
`RUNFLOOR` (the residual floor; without "solution converged" it only WARNs: `residualfloor` and `converged` decide);
`RUNFINAL` (a clean end, not a kill, OOM or wall time); `RUNLATEST` (the run appended last to the log ended too);
`RUNPREP` (a FATAL in `blockMesh`, `decomposePar` or `checkMesh`); `RUNTIME` (a solve of seconds solved nothing);
and `RUNCONS`: conservation over the final steps. On a periodic or closed domain, the global continuity error near
zero and the cumulative one not drifting; it catches an unconserved solve with low residuals and a flat quantity. On
an open domain (a `type patch;` boundary), where that error is not near zero, the inlet/outlet balance of the flux
FOs `conservation` reads, within 1 %; without them it WARNs (`cfd-convergence` Step 2). Read the log yourself only
around a FAIL row.

A FATAL, `nan`/`inf` or no `End` in the log's latest run (`RUNLATEST`) is a failed case (the FATAL block with about
10 lines of context), whatever sbatch says. Then `gate.sh freshcheck <case> <min_iters> <wall_time_s> --qoi
<qoi_table>`, `wall_time_s` being the job's sacct `Elapsed` in seconds, `<qoi_table>` the named QoI's history (the
table `converged` judges; unnamed, the gate picks one and its row names it). `min_iters` is compared with the rows of the case's quantity history, that
file, each time counted once (a continuation repeats some; one row per write; default 200): with a write every k
iterations, pass the fewest iterations a real solve needs divided by k. The final value must be finite (below 1e12)
and the wall time must fit the iterations. Never copy a converged case in place of a solve. Convergence:
`cfd-convergence`.

Classify a failure (`code_mod_source_bug | sbatch_bug | of_version | oom | divergence | mesh | bc | other`): a
harness fault (sbatch, decomposition, staging) gets a corrective resubmit, one of the 3 submissions; a numerical
failure goes to Step 7; a model fault (a wrong set-up, a BC bug) is reported `failed` for the lead to decide, never
silently "fixed".

### Step 7 — CFL-aware retry policy (numerical failures only)
A numerical failure (`divergence`, `oom`, a time-step clue), edited only inside the case dir: in
`system/controlDict`, `adjustTimeStep yes;`, `maxCo` 0.5–1.0 (start 0.7), a bounded `maxDeltaT`, initial `deltaT` ×
1.1–1.2; `endTime` and physics unchanged. A steady solver has no CFL: its lever is relaxation in `system/fvSolution`.
Resubmit the case or the failing array indices. Each retry counts against the repair budget (`cfd-error-triage`
§Rules); beyond it, `failed` with the log tails. Never a blind retry, an aggressive time-step jump or a silent physics
downgrade (a model switch is the lead's revision). For a sweep, trust the solver and run no per-case reviewer loops;
many variants FATAL means the shared baseline or the library activation is broken: report that, never optimistic
rows.

### Step 8 — Extract the QoI + assemble the report
The named QoI from each valid case (`postprocess_lib`; never a substitute metric). A sweep with a reference the task
or study holds (`gate.sh refcheck` on a file first): ratio each case and roll up `mean_ratio`, `mean_abs_err`, `N`,
cited. Then the report (Output). Start nothing else: the lead decides what runs next.

## Re-entry: "collect results for job `<id>`"
Every task COMPLETED in `sacct -j <id> -X -n -P -o JobID,State` (`hpc_slurm_status` shows one); find each case dir;
Steps 6–8; report with the same `job_id`. Continuity is the `job_id` and the study record, never a private file.

## DEBUG CADENCE
While debugging, a probe of under a minute may run on the login node, serial, detached and capped at 60 s: the recipe
is `../cfd-hpc-site/SKILL.md` DEBUG CADENCE. It never replaces the PARALLEL **dry-run gate** (Step 3).

## Bounded sweep (this skill) vs iterative CAMPAIGN (`cfd-evaluator-build`)
A point list fixed before you start (e.g. SA `Cb1` over three values) is this skill: one array, dry-run gated, N
results. A search whose next points depend on the last results (calibrate, optimise, "find the best") is a campaign
(`plan.mode` E: `cfd-evaluator-build`, `cfd-campaign-lib`, planned by `cfd-campaign-design`): say so and let the
architect plan it, never an open-ended sweep here.

## Where RAS model coefficients live — change them WITHOUT recompiling
Model constants (SA `Cb1`, `Cb2`, `sigmaNut`, `kappa`; kOmegaSST `a1`, `betaStar`, ...) are runtime entries in the
model's coefficient dictionary in `constant/momentumTransport`: an entry overrides the compiled default, no `wmake`
(`cfd-code-modify` is for equations, not numbers). A misnamed entry is silently ignored, so before the full set run
ONE short case at a clearly off-nominal value and confirm the QoI moved (or the solver echoes the value).

## Cross-links
`../cfd-foamagent`, `../cfd-requirements`, `../cfd-initial-mesh`, `../cfd-mesh-independence`, `../cfd-code-modify`.

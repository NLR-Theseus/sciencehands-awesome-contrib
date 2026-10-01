---
name: hpc-run
description: >
  Write, submit, monitor, and retrieve an HPC batch job on the ACTIVE site (resolved by hpc-site-profile) via
  the nersc_* MCP tools — for ANY compute: a GPU training / optimization job, or an OpenFOAM parallel run. The
  science agent supplies the PAYLOAD (the commands to run) + the RESOURCE request; this skill turns that into a
  correct Slurm script for the site + job kind, submits it, polls to completion, and stages the results back
  locally. NEVER run compute synchronously in the agent turn — ALWAYS sbatch + poll.
triggers: ["/hpc-run", "submit the job", "sbatch", "run on HPC", "run the training job", "slurm", "monitor the job", "retrieve results", "run on Perlmutter"]
version: 1.1.0
---
# hpc-run — submit + monitor + retrieve, for any compute, on the active site

Domain-agnostic HPC execution. The science agent decides WHAT to run; this skill handles WHERE/HOW.

## Inputs (the science agent supplies)
- **payload** — the commands to run, e.g. `python train.py --config ...` (gpu-train), or the OpenFOAM sequence
  `decomposePar; srun -n N <solver> -parallel; reconstructPar` (cpu-parallel).
- **resource** — nodes, GPUs-or-ranks, walltime.
- **job kind** — `gpu-train | cpu-parallel` (from `hpc-site-profile`).

## Steps
1. **Resolve the site profile** (skill `hpc-site-profile`) → backend, account, partition, modules, launcher, scratch.
2. **Write the batch script** for that site + job kind:
   - `#SBATCH` from the resolved profile (account, partition/constraint, nodes, gpus/ranks, time) — VERBATIM from
     `nersc_user_info` where it gives them.
   - env/module lines from the profile (gpu-train: `module load pytorch` + the venv/conda; cpu-parallel: the OF-10
     source + `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system`).
   - the launcher from the profile (`srun` on Perlmutter, `mpirun` on Anvil) wrapping the payload.
3. **Stage inputs** — upload the script + any data to `$SCRATCH` (`nersc_write_file` / `nersc_upload_file`).
4. **Submit** — `slurm_submit` (sbatch). Capture the job id. **NEVER hold the turn on a synchronous run.**
5. **Poll** — `slurm_status`, falling back to `scontrol show job <id>` when `sacct` lags. For long jobs
   **decouple submit-from-poll**: submit → report the job id → end the turn; a later trigger checks it.
6. **Retrieve** — `nersc_download_file` the results/logs back to local (verify a checksum if one was given) — the
   deliverable is acquired LOCALLY for post-processing.

## Guardrails
- **Always sbatch, never synchronous.** A multi-minute in-turn run hits the ~900 s SSH/API stall AND the SDK
  stuck-detector — the run dies with the traceback lost. Submit + poll, every time.
- **Right-size the request.** GPU-train: 1 node + only the GPUs the model needs (don't over-request). CFD:
  ~10k cells/rank (over-decomposition is slower).
- **cpu-parallel: dry-run the decomposition first** (`decomposePar` + a 1-step solve) — a serial dry-run misses
  parallel/cyclic failures.
- **Size the wall limit to the MEASURED work**, not to a habit. Estimate = units x measured per-unit cost
  + margin. A long campaign submitted under a short wall limit is killed mid-run, and a scheduler timeout is
  indistinguishable from success in every artifact except the scheduler's own record.
- **A job you launch is yours until it terminates.** For work longer than one allocation, make it
  self-continuing (requeue on pre-emption, resubmit-on-exit, or chained jobs) so it advances unattended.
  Then **verify the exit state** — TIMEOUT / CANCELLED / FAILED are outcomes to resume or repair, never to
  report as done. "Submitted" is not a deliverable; the result is.
- **Record provenance** — job id + the exact script + the retrieved paths — in the run manifest.
- If `hpc-site-profile` reports the site un-reachable (stale SFAPI key, dead SSH), STOP and surface it — do not
  fabricate a result.

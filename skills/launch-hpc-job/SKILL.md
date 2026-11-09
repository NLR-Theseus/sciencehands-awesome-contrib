---
name: launch-hpc-job
description: >
  Instructions to help write, submit, monitor, and retrieve an HPC NERSC batch job via the hpc MCP tools for ANY compute: a CPU / GPU training / optimization job, or an OpenFOAM parallel run.
compatibility: Requires an NERSC allocation, SFAPI key, and the sciencehands-awesome-contrib/mcp/hpc MCP stdio server accessible in-process to the agent.
triggers: ["/launch-hpc-job", "submit the job", "sbatch", "run on HPC", "run the training job", "slurm", "monitor the job", "retrieve results", "run on Perlmutter"]
version: 1.1.0
---

# HPC CPU/GPU Execution

## When to Use This Skill

This skill turns a scientific computing or machine learning payload + resource request into a correct Slurm script for the site + job kind, submits it, sleeps+polls to completion, and stages the results back to local storage. NEVER runs compute synchronously.

## Required Inputs

- A **payload** - the commands to run, e.g., `python train.py --config ...` for GPU training, or the OpenFOAM sequence `decomposePar; srun -n N <solver> -parallel; reconstructPar` for CPU parallel runs.


## Steps

1. **Resolve the user profile** by calling the `hpc_user_info` tool. If this fails, abort and report the error to the team.
2. **Write the batch job script**:
   - Consult `references/job-scripts.md` for examples and guidelines.
   - `#SBATCH` from the resolved profile (account, partition/constraint, nodes, gpus/ranks, time) — VERBATIM from
     `hpc_user_info` (the worker sees this as hpc_hpc_user_info) where it gives them.
   - env/module lines from the profile (gpu-train: `module load pytorch` + the venv/conda; cpu-parallel: the OF-10
     source + `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system`).
   - the launcher from the profile (`srun` on Perlmutter, `mpirun` on Anvil) wrapping the payload.
3. **Stage inputs** — upload the script + any data to `$SCRATCH` (`hpc_write_file` / `hpc_upload_file`).
4. **Submit** — `slurm_submit` (sbatch). Capture the job id. **NEVER hold the turn on a synchronous run.**
5. **Sleep+Poll** — `slurm_status`, falling back to `scontrol show job <id>` when `sacct` lags. For long jobs
   **decouple submit-from-sleep+poll**: submit → report the job id → sleep for an internval (usually 3-5 minutes) → poll for completion.
6. **Retrieve** — `hpc_download_file` the results/logs back to local (verify a checksum if one was given) — the
   deliverable is acquired LOCALLY for post-processing.

## Guardrails
- **Always sbatch, never synchronous.** A multi-minute in-turn run hits the ~900 s SSH/API stall AND the SDK
  stuck-detector — the run dies with the traceback lost. Submit + sleep + poll, every time.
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
- **Record provenance** — job id + the exact script + the retrieved paths — in a run manifest.

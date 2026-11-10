---
name: hpc-run
description: >
  Use this when you, the ML Scientist or the Optimizer, first run anything on the cluster, and for every batch job
  after: write, submit, monitor, and retrieve an HPC batch job on the ACTIVE site (resolved by hpc-site-profile) via
  the hpc MCP tools (slurm_*, hpc_*) — for ANY compute: a GPU training or optimization job, or a solver run. The
  science agent supplies the PAYLOAD (the commands to run) + the RESOURCE request; this skill turns that into a
  correct Slurm script for the site + job kind, submits it, polls to completion, and stages the results back locally.
  NEVER run compute synchronously in the agent turn — ALWAYS sbatch + poll.
triggers: ["/hpc-run", "submit the job", "sbatch", "run on HPC", "run the training job", "slurm", "monitor the job", "retrieve results"]
version: 1.1.0
---
# hpc-run — submit + monitor + retrieve, for any compute, on the active site

Domain-agnostic HPC execution. The science agent decides WHAT to run; this skill handles WHERE/HOW. How big and in
what shape (arrays, all GPUs of a node, several nodes, checkpointing): skill `hpc-scale-up`.

## Inputs (the science agent supplies)
- **payload** — the commands to run, e.g. `python train.py --config ...` (gpu-train), or the OpenFOAM sequence
  `decomposePar; <the active row's launcher, {n}=N, {solver}=<solver>>; reconstructPar` (cpu-parallel).
- **resource** — nodes, GPUs-or-ranks, walltime.
- **job kind** — `gpu-train | cpu-train | cpu-parallel` (from `hpc-site-profile`).

## Steps
1. **Resolve the site profile** (skill `hpc-site-profile`) → backend, account, partition, modules, launcher, scratch.
2. **Write the batch script** for that site + job kind:
   - `#SBATCH` from the resolved profile (account, partition/constraint, nodes, gpus/ranks, time) — the account the
     task names for this job kind, else `hpc_user_info`'s (an agent with more than one MCP server sees
     `hpc_hpc_user_info`).
   - env/module lines from the profile (gpu-train: the row's `gpu_train.env_lines` + the venv/conda; cpu-train:
     the venv/conda, threads = cores, no MPI launcher; cpu-parallel: the row's `env_lines`, verbatim).
   - the launcher from the profile (the active row's `launcher`) wrapping the payload.
3. **Stage inputs** — upload the script + any data to scratch (`hpc_write_file` / `hpc_upload_file`) at the absolute
   path from step 1, never a literal `$SCRATCH` or `~`: the file tools and `slurm_submit` take a path as written; only
   `slurm_command` runs through a shell that expands it.
4. **Submit** — `slurm_submit` (sbatch). Capture the job id. **NEVER hold the turn on a synchronous run.**
5. **Poll** — `slurm_status`, falling back to `scontrol show job <id>` when `sacct` lags. For long jobs **decouple
   submit-from-poll**: submit → report the job id → end the turn; a later trigger checks it, so you stay free to
   answer the person. Wait in place only for a short job (requested wall time about 30 minutes or less, RUNNING when
   checked); a cfd_worker waits within its task's time box instead (its hard rule 2). **Wait with a command whose output
   changes**, never the same status call in a loop (identical repeats trip the stuck detector): `slurm_command
   "timeout 240 bash -c 'while squeue -h -j <id> | grep -q .; do sleep 60; done'; echo wait_rc=$?; date -u"`, repeated
   (`wait_rc=124` = still running; a check every ~4 minutes keeps the prompt cache warm).
6. **Retrieve** — `hpc_download_file` the results/logs back to local (verify a checksum if one was given) — the
   deliverable is acquired LOCALLY for post-processing.

## Guardrails
- **Cluster hygiene** (no `pip install --user`, no compute on a login node, every request within the stated cap):
  skill `environment`, "On a cluster: three rules for every role".
- **Always sbatch, never synchronous.** A multi-minute in-turn run hits the ~900 s SSH/API stall AND the SDK
  stuck-detector — the run dies with the traceback lost. Submit + poll, every time. Login nodes are shared: the
  centre kills such processes and can suspend the account.
- **Right-size the request.** GPU-train: only the GPUs the model needs (don't over-request); more than one node
  only after measured scaling (skill `hpc-scale-up`). CFD: ~10k cells/rank (over-decomposition is slower).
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


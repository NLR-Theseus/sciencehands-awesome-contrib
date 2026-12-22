---
name: hpc-site-profile
description: >
  Use this when any compute agent is about to write a batch job or pick its account, partition, modules or launcher:
  resolve the ACTIVE HPC site and its profile — backend (SFAPI/SSH), account, partition/QOS, modules, MPI/job
  launcher, scratch, and (for GPU) the ML stack — instead of hardcoding one cluster. The hpc MCP tools (slurm_*,
  hpc_*) transparently target the active site (tool NAMES never change), but the #SBATCH directives, launcher, and
  modules DO change per site AND per job kind (GPU training vs CPU-parallel). DETECT the active site from
  hpc_user_info; take partition/scratch from that tool and the account the task names for the job kind (else the
  tool's default); take launcher/modules from the active site's row in HPC_SITES.md beside it (verify, don't assume). Domain-agnostic
  (machine_learning_agent and parameter_tuning_agent, for training and searches), used through the shared hpc-run
  skill.
triggers: ["/hpc-site-profile", "which site", "which hpc", "Perlmutter or Anvil", "SFAPI or SSH", "GPU partition", "which modules", "batch directives"]
version: 1.0.0
---
# hpc-site-profile — the active site (and job kind) is DATA, not an assumption

## THE ONE RULE
**Do not hardcode a cluster or a job kind.** Each run has exactly one ACTIVE site; each job is GPU or CPU.
Discover the site at runtime (`hpc_user_info`; an agent with more than one MCP server sees `hpc_hpc_user_info`) and
apply that site's recipe for that job kind. A Perlmutter script on Anvil — or a CPU script for a GPU job — connects
to the right place and then FAILS, and naming the wrong site in a posted comment is a reported defect. Correct
execution AND correct wording both come from here.

## Resolve, in order
1. **DETECT the active site + backend** — `hpc_user_info` gives the backend, a default account, partition/QOS and
   scratch, not a site name: tell the system from those (e.g. the scratch path) or run `hostname` through
   `slurm_command`. The backend is **SFAPI** (NERSC systems) or **SSH** (any other Slurm site, e.g. Anvil or
   Kestrel), from `HPC_BACKEND`. **Account precedence:** the account the task names for this job kind (e.g. a GPU
   account) overrides `hpc_user_info`'s default — write it as `#SBATCH -A <task account>` and record both; use the
   default only when the task names none. **Queue precedence:** the queue the person or the task names for this job
   kind, else the tool's (`hpc_user_info`'s). The row's `queues` are its `cpu_parallel` block's, never yours, and
   `gpu_train` / `cpu_train` give no queue line; a row that forbids a queue change (`queues: none`, or its `never`
   lists the queue flag) makes a named queue a question. A costlier queue (premium, for example) comes only from the
   person or the task (skill `hpc-health`, PREFLIGHT 2). A different SYSTEM than the task names is stop-and-ask.
2. **Pick the JOB KIND** — **gpu-train** (ML / optimization training: N GPUs, on one or more nodes) or
   **cpu-train** (ML / search on CPU nodes: threads, no MPI — e.g. when the task has no GPU hours). Different
   partitions, modules, and launchers; how big and in what shape: skill `hpc-scale-up`. A row's **cpu-parallel**
   block (OpenFOAM: N MPI ranks) is the simulation owner's, for its solver runs: never yours.
3. **Fill the profile from the active site's row in `HPC_SITES.md`** (in this skill's directory): its `gpu_train`
   or `cpu_train` block for the job kind, its `backend` notes and its `never` list. The task names the real system
   and account. VERIFY live where you can (does the module exist? is the path present?); a `must_verify` value is
   unknown until you check it, and never another site's value; one that a manifest's `plan.environment` on this
   site records with its `verified_by` is known. No row matches the site, or the row has no block for this job
   kind: stop and ask (consulted or implementing a piece, NEEDS_INFO to the requester; owning the task, the
   person).

4. **Record the resolved profile** in your manifest's `plan.environment` (`site`, `backend`, `account`,
   `partition`, `modules`, `launcher`, `scratch`, `job_kind`; skill `environment`, DECLARE: an ML or tuning study)
   so `hpc-run` and the science skills stay consistent and narration names the RIGHT site.

## Guardrails
- The site table is **REFERENCE** — verify against `hpc_user_info` + a quick `module avail` / path check; never assume.
- NEVER mix two sites' directives, and never a GPU partition for a CPU job (or vice versa).
- **A backend's auth notes are in its row** (e.g. an SFAPI key that expires): an auth failure on `slurm_*`/`hpc_*`
  calls means stale credentials, and a `not_reachable` is a hard STOP, not a silent fallback.
- A solver (e.g. OpenFOAM) is never yours to load or run: its runs, and the row's `cpu_parallel` block, are the
  simulation owner's.

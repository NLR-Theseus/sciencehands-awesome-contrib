---
name: hpc-site-profile
description: >
  Use this when any compute agent is about to write a batch job or pick its account, partition, modules or launcher:
  resolve the ACTIVE HPC site and its profile — backend (SFAPI/SSH), account, partition/QOS, modules, MPI/job
  launcher, scratch, and (for GPU) the ML stack — instead of hardcoding one cluster. The hpc MCP tools (slurm_*,
  hpc_*) transparently target the active site (tool NAMES never change), but the #SBATCH directives, launcher, and
  modules DO change per site AND per job kind (GPU training vs CPU-parallel). DETECT the active site from
  hpc_user_info; take partition/scratch from that tool and the account the task names for the job kind (else the
  tool's default); take launcher/modules from the reference table here (verify, don't assume). Domain-agnostic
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
   default only when the task names none. A different SYSTEM than the task names is stop-and-ask.
2. **Pick the JOB KIND** — **gpu-train** (ML / optimization training: N GPUs, on one or more nodes) or
   **cpu-parallel** (OpenFOAM: N MPI ranks), or **cpu-train** (ML / search on CPU nodes: threads, no MPI — e.g.
   when the task has no GPU hours). Different partitions, modules, and launchers; how big and in what shape: skill
   `hpc-scale-up`.
3. **Fill the profile from the reference table** (its rows are examples; the task names the real system and
   account) (VERIFY live where you can — does the module exist? is the source path present?):

| Site (backend, account) | gpu-train | cpu-parallel | cpu-train |
|---|---|---|---|
| **e.g. Perlmutter** (sfapi, NERSC; account from the task, e.g. `m4789` for GPU) | `-C gpu`, `--gpus-per-node=N`, `module load pytorch`, launcher `srun`; scratch `$PSCRATCH` | `-C cpu`, cray-mpich, `srun` (NOT `--mpi=pmix`); OF-10 `source /global/cfs/cdirs/<project>/…/OpenFOAM-10/etc/bashrc` (path from the task) + `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system` | `-C cpu`, threads = cores, no MPI launcher |
| **e.g. Anvil** (ssh, Purdue; account from the task, GPU hours on a separate `<acct>-gpu`) | `gpu` partition (A100), conda/module pytorch, `srun`; scratch `/anvil/scratch/<user>` | OpenMPI `mpirun`; OF-10 auto-sourced by the login shell | a CPU partition (e.g. `shared`), threads = cores |

4. **Record the resolved profile** in the run manifest (`site`, `backend`, `account`, `partition`, `modules`,
   `launcher`, `scratch`, `job_kind`) so `hpc-run` and the science skills stay consistent and narration names
   the RIGHT site.

## Guardrails
- The table is **REFERENCE** — verify against `hpc_user_info` + a quick `module avail` / path check; never assume.
- NEVER mix two sites' directives, and never a GPU partition for a CPU job (or vice versa).
- **SFAPI (Perlmutter) needs a valid Superfacility key** (expires ~2 days). If `slurm_*`/`hpc_*` calls 401/auth-fail, the
  key is stale → regenerate at iris.nersc.gov; a `not_reachable` is a hard STOP, not a silent fallback.
- For OpenFOAM: OF-10 from the site's VERIFIED source, NEVER `module load openfoam/<x>` (wrong version → invalid
  physics). (This rule is CFD-specific; irrelevant to a GPU-train job.)

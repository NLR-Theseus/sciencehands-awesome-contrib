---
name: hpc-site-profile
description: >
  Resolve the ACTIVE HPC site and its profile — backend (SFAPI/SSH), account, partition/QOS, modules, MPI/job
  launcher, scratch, and (for GPU) the ML stack — instead of hardcoding one cluster. The hpc MCP tools (slurm_*, hpc_*)
  transparently target the active site (tool NAMES never change), but the #SBATCH directives, launcher, and
  modules DO change per site AND per job kind (GPU training vs CPU-parallel). DETECT the active site from
  hpc_user_info, take account/partition/scratch VERBATIM from that tool, and take launcher/modules from the
  reference table here (verify, don't assume). Domain-agnostic — used by ANY compute agent (cfd_worker for
  OpenFOAM, ml_scientist/optimizer for GPU training) through the shared hpc-run skill.
triggers: ["/hpc-site-profile", "which site", "which hpc", "Perlmutter or Anvil", "SFAPI or SSH", "GPU partition", "which modules", "batch directives"]
version: 1.0.0
---
# hpc-site-profile — the active site (and job kind) is DATA, not an assumption

## THE ONE RULE
**Do not hardcode a cluster or a job kind.** Each run has exactly one ACTIVE site; each job is GPU or CPU.
Discover the site at runtime (`hpc_user_info`; the worker sees this as hpc_hpc_user_info) and apply that site's recipe for that job kind. A Perlmutter
script on Anvil — or a CPU script for a GPU job — connects to the right place and then FAILS, and naming the
wrong site in a posted comment is a reported defect. Correct execution AND correct wording both come from here.

## Resolve, in order
1. **DETECT the active site + backend** — `hpc_user_info` gives account, partition/QOS, scratch (take VERBATIM).
   The backend is **SFAPI** (Perlmutter / NERSC) or **SSH** (Anvil), from `HPC_BACKEND` in the environment.
2. **Pick the JOB KIND** — **gpu-train** (ML / optimization training: 1 node, N GPUs) or **cpu-parallel**
   (OpenFOAM: N MPI ranks). Different partitions, modules, and launchers.
3. **Fill the profile from the reference table** (VERIFY live where you can — does the module exist? is the
   source path present?):

| Site (backend, account) | gpu-train | cpu-parallel |
|---|---|---|
| **Perlmutter** (sfapi, NERSC, acct `m4756`) | `-C gpu`, `--gpus-per-node=N`, `module load pytorch`, launcher `srun`; scratch `$PSCRATCH` | `-C cpu`, cray-mpich, `srun` (NOT `--mpi=pmix`); OF-10 `source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc` + `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system` |
| **Anvil** (ssh, Purdue, acct `mch260003`) | `gpu` partition (A100), conda/module pytorch, `srun`; scratch `/anvil/scratch/<user>` | OpenMPI `mpirun`; OF-10 auto-sourced by the login shell |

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

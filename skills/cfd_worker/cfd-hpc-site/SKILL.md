---
name: cfd-hpc-site
description: >
  Use this when you, the cfd_worker, are about to write ANY batch script or name the cluster in a report: it is
  listed, not injected, so OPEN it. It makes the batch script AND all narration correct for whatever HPC cluster is
  ACTIVE this run, instead of hardcoding one site. The `hpc_slurm_*` / `hpc_hpc_*` tools transparently target the
  active cluster, so tool NAMES never change — but the #SBATCH directives, the MPI launcher (`srun`+cray-mpich vs
  `mpirun`+OpenMPI), the module / OpenFOAM-source lines, and the site NAME you write in comments DO change per site.
  This skill is the single source of truth for those: DETECT the active site from `hpc_hpc_user_info`, take
  account/partition/scratch from that tool VERBATIM, and take launcher/MPI/modules/OF-source/name from the table here.
  NEVER assume a site, never mix two sites' directives, always name the active site correctly. All CFD logic (mesh,
  convergence, gate.sh) is site-independent — every site runs OpenFOAM-10.
---

# cfd-hpc-site — the active cluster is data, not an assumption

## THE ONE RULE
**Do not hardcode a cluster.** Every run has exactly one ACTIVE site. You discover it at runtime and
apply that site's recipe. Writing a Perlmutter `srun`/`m4756`/cray-mpich script on Anvil (or vice
versa) makes the job connect to the right cluster and then FAIL — and even when the *mechanics* are
right, naming the wrong cluster in a posted comment is a reported defect (A task said "NERSC
Perlmutter" while running on Anvil). Correct execution AND correct wording both come from here.

## THE OTHER ONE RULE — OpenFOAM 10, always (NEVER a system module)
Every site runs **source-built OpenFOAM 10**, and OF-10 is what FoamAgent and every case assume. Use ONLY the
site's VERIFIED OF-10 source (Anvil: auto-sourced by the login shell, or `source ~/OpenFOAM-10/etc/bashrc`;
Perlmutter: `source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc`). **NEVER `module load
openfoam/<anything>`** — a system module (e.g. `openfoam/8`) is the WRONG OpenFOAM: its dict syntax + solver
behaviour differ from OF-10 → physically-invalid results (the zero-lift run came from `module load
openfoam/8` despite this skill forbidding it). Enforcement is mechanical: **`gate.sh ofcheck <case>`** FAILs a
`module load openfoam` in any run script OR a solver-log header that is not Version 10 — run it before submit
AND before done; a prose rule alone was not enough.

## STEP 1 — DETECT the active site (always, first thing before any batch script)
Call `hpc_hpc_user_info`. It returns `scratch`, `account`, `partition`, `constraint`, `qos`, `home`,
`username` for the authenticated cluster. Map the **scratch prefix** (and/or the login hostname) to the site:

| scratch prefix / host signature | ACTIVE site | canonical name (use verbatim in narration) |
|---|---|---|
| `/pscratch/...`  · `*.nersc.gov` / `perlmutter` | **perlmutter** | **NERSC Perlmutter** |
| `/anvil/scratch/...`  · `*.anvil.rcac.purdue.edu` | **anvil** | **Purdue Anvil** |
| `/kfs*/... ` or `/scratch/...`  · `*.hpc.nrel.gov` / `kestrel` | **kestrel** | **NREL Kestrel** |

If the scratch prefix matches none of these, STOP and report NEEDS_INFO ("unknown HPC site: <scratch>
— add its profile to cfd-hpc-site") rather than guessing a recipe.

## STEP 2 — TAKE these from `hpc_hpc_user_info` VERBATIM (never from this file, never invented)
`scratch`, `account`, `partition`, `constraint`, `qos`. Write EXACTLY the #SBATCH directives it returns
and **do not add directives it did not return** (the tool already reflects this site + allocation from
`secrets.env`). This file never overrides the account/partition — those are allocation facts. The queue (`qos`)
is the tool's too, except a change the active site's row below allows (Perlmutter: `debug` for a dry run, `shared`
for a job under one node, `regular` for one or more full nodes); a site whose row allows none keeps exactly what
the tool returned.

## STEP 3 — TAKE these from the SITE TABLE below (what `hpc_hpc_user_info` does NOT know)
The launcher, MPI stack, module/OpenFOAM-source lines, and the parallel-Pstream fix are cluster-build
facts, not in the tool. Use the ACTIVE site's row.

### perlmutter (NERSC) — VERIFIED
- **launcher:** `srun -n <N> <solver> -parallel`  ·  **MPI:** cray-mpich
- **env (exact — do not edit):**
  ```bash
  module load PrgEnv-gnu cray-mpich/8.1.30
  source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc
  export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH   # REQUIRED: user-space cray-mpich Pstream, else serial "dummy Pstream" FATAL
  ```
- **#SBATCH extras:** `-C cpu` (constraint) as returned by hpc_hpc_user_info. Queue: the tool's, except `-q debug`
  for a dry run, `-q shared` for a job under one node (billed per core) and `-q regular` for one or more full
  nodes (`cfd-efficient-parallel`).
- **backend:** SFAPI. **Note:** SFAPI does NOT shell-expand `$SCRATCH` in a submit path — substitute the
  absolute scratch from hpc_hpc_user_info.

### anvil (Purdue) — VERIFIED
- **launcher:** `mpirun -np <N> <solver> -parallel`  ·  **MPI:** OpenMPI (already in the modtree)
- **env:** OpenFOAM-10 is **auto-sourced by the login shell** — every tool command already has
  `simpleFoam`/`decomposePar`/`reconstructPar`/`postProcess` on PATH.
  - Do **NOT** `module load openfoam` (the `/8` module is WRONG).
  - Do **NOT** `source /global/cfs/...` (that is Perlmutter).
  - Do **NOT** add the Perlmutter `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system` line (that is cray-mpich; OpenMPI does not need it).
  - Do **NOT** `module load PrgEnv-gnu cray-mpich`.
- **#SBATCH:** ONLY `--account=<from hpc_hpc_user_info>` and `--partition=shared` (as returned). Do NOT add
  `-C cpu`/`--constraint`, `-q`/`--qos`, or a Perlmutter account.
- **`numberOfSubdomains` MUST equal `-np N`.**  **backend:** SSH.

### kestrel (NREL) — TEMPLATE, UNVERIFIED (fill in + mark VERIFIED on first successful run)
- **launcher:** likely `srun -n <N> <solver> -parallel` (Slurm). CONFIRM the MPI (cray-mpich vs OpenMPI) before trusting.
- **env / OF-source:** UNKNOWN — determine the OpenFOAM-10 source line + any module loads from the site
  on first use; do NOT copy Perlmutter's or Anvil's blindly.
- **#SBATCH:** use whatever `hpc_hpc_user_info` returns (account/partition/qos); do not invent.
- Until this row is VERIFIED, if `hpc_hpc_user_info` resolves to Kestrel, run ONE tiny dry-run to discover
  the launcher + OF-source empirically, record it here, THEN scale up. Never fire a full solve on an
  unverified site recipe.

## STEP 4 — ASSEMBLE the batch script (site-parameterized skeleton)
```bash
#!/bin/bash
#SBATCH <the EXACT #SBATCH lines hpc_hpc_user_info returned for this site>
#SBATCH -N 1
#SBATCH --ntasks=<N>
#SBATCH -t <hh:mm:ss>
#SBATCH -J <job_name>

<the ACTIVE site's env block from STEP 3 — verbatim>

RUN=<absolute scratch from hpc_hpc_user_info>/<case>
cd "$RUN" || exit 1
# blockMesh ONLY if a blockMeshDict exists AND no acquired polyMesh (never regenerate an acquired mesh)
if [ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ]; then blockMesh > log.blockMesh 2>&1; else echo "using acquired mesh"; fi
decomposePar -force        > log.decomposePar 2>&1
<the ACTIVE site's launcher> > log.<solver> 2>&1     # srun -n N ... (perlmutter) | mpirun -np N ... (anvil)
reconstructPar             > log.reconstructPar 2>&1
echo "SCRIPT DONE"
```
Keep **`numberOfSubdomains` == `--ntasks` == the launcher's `-n`/`-np` N**.

## STEP 5 — NARRATION
Whenever you name the cluster (STATE block, hand-off, any user-visible text), use the STEP-1 canonical
name for the ACTIVE site — never a different site's name. If you catch yourself about to write
"Perlmutter" on an Anvil run, that is the bug this skill exists to prevent.

## Optional mechanical check
`gate.sh sitecheck <case> <active_site>` (if present) verifies the staged batch script's launcher +
account match the active site before submit — a Perlmutter-flavored script on Anvil FAILs the gate.

## Related
- `../cfd-case-setup/SKILL.md` (physics completeness) and `../cfd-efficient-parallel/SKILL.md` (rank
  sizing) are site-INDEPENDENT — they don't change per cluster.
- `../cfd-error-triage/SKILL.md` — FOAM-FATAL fixes (also site-independent).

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
- It never replaces the PARALLEL **dry-run gate** (`../cfd-experiment/SKILL.md`, Procedure Step 3):
  a serial run never runs `decomposePar`, so it proves nothing about the parallel path.
- It does not relax the never-synchronous-compute rule (the next section):
  the detach keeps the agent free, and the 60-s cap keeps the shared login node free.

## NEVER SYNCHRONOUS COMPUTE ON A LOGIN NODE — ALWAYS sbatch
A real solve is **submitted as a batch job**, never run in the foreground on a login node. This is not a style
preference:
* **Login nodes are shared infrastructure.** The centre monitors them, kills the process, and can suspend the
  account for repeat offences. That is the serious one.
* **You lose the machine.** A login node gives you a couple of cores; a compute node gives the whole node. A
  real case is simply not runnable there.
* **It dies with the connection.** A foreground run is tied to the ssh session; a batch job survives.
* **The allocation is never charged** — `sacct` shows nothing, so the work has no record.
* **It blocks the agent.** Foreground means holding a turn open next to a running solver. With `sbatch` you
  submit, get a `job_id` immediately, and poll cheaply — which is also the only way a campaign's
  `--array` economics work at all.

Observed in one run: the plan said *"foreground, no sbatch"*, `plancheck` had no row for it and PASSed 6/6,
the solve itself took 5.5 minutes, and the conversation hit its 9000-second ceiling **34 minutes after the
science was already finished** — with nothing committed and `sacct` empty. `gate.sh plancheck` now FAILs
**PLANEXEC** on a foreground/login-node launcher unless `environment.foreground_justification` is set, which is
reserved for things that genuinely are not solves (a sub-minute dry-run, a `checkMesh`).

**And the OpenFOAM you name is part of this decision.** `module load openfoam/<x>` is a SYSTEM module: the wrong
version and silently different physics. Use the ACTIVE site's VERIFIED OF-10 source. `gate.sh plancheck` FAILs
**PLANOFVER** on a `module load openfoam` in `environment.of_source` — and note that marking `of_verified: true`
because the module *exists* is not the same as it being the right version. That exact mistake shipped in one case
(`module load openfoam/8-20210316`, `of_verified: true`).

---
name: cfd-hpc-site
description: >
  Use this when you, the cfd_worker, are about to write ANY batch script or name the cluster in a report: it is
  listed, not injected, so OPEN it. It makes the batch script AND all narration correct for whatever HPC cluster is
  ACTIVE this run, instead of hardcoding one site. The `hpc_slurm_*` / `hpc_hpc_*` tools transparently target the
  active cluster, so tool NAMES never change — but the #SBATCH directives, the MPI launcher (`srun`+cray-mpich vs
  `mpirun`+OpenMPI), the module / OpenFOAM-source lines, and the site NAME you write in comments DO change per site.
  This skill is the single source of truth for those: DETECT the active site from `hpc_hpc_user_info`, take
  account/partition/scratch from that tool VERBATIM, and take launcher/MPI/modules/OF-source/name from the active
  site's row in `HPC_SITES.md` (beside this file).
  NEVER assume a site, never mix two sites' directives, always name the active site correctly. All CFD logic (mesh,
  convergence, gate.sh) is site-independent — every site runs OpenFOAM-10.
---

# cfd-hpc-site — the active cluster is data, not an assumption

## THE ONE RULE
**Do not hardcode a cluster.** Every run has exactly one ACTIVE site. You discover it at runtime and
apply that site's recipe. Writing one site's launcher, MPI or OpenFOAM-source lines on another site
makes the job connect to the right cluster and then FAIL — and even when the *mechanics* are
right, naming the wrong cluster in a posted comment is a reported defect (A task said "NERSC
Perlmutter" while running on Anvil). Correct execution AND correct wording both come from here.

## THE OTHER ONE RULE — OpenFOAM 10, always (NEVER a system module)
Every site runs **source-built OpenFOAM 10**, and OF-10 is what FoamAgent and every case assume. Use ONLY the
site's VERIFIED OF-10 source (its row's `of_source` in `HPC_SITES.md`; where that is `must_verify`, the build the
task or the plan names, checked as the table's rule 4 says). **NEVER `module load
openfoam/<anything>`** — a system module (e.g. `openfoam/8`) is the WRONG OpenFOAM: its dict syntax + solver
behaviour differ from OF-10 → physically-invalid results (the zero-lift run came from `module load
openfoam/8` despite this skill forbidding it). Enforcement is mechanical: **`gate.sh ofcheck <case>`** FAILs a
`module load openfoam` in any run script OR a solver-log header that is not Version 10 — run it before submit
AND before done; a prose rule alone was not enough.

## STEP 1 — DETECT the active site (always, first thing before any batch script)
Call `hpc_hpc_user_info`. It returns `scratch`, `account`, `partition`, `constraint`, `qos`, `home`,
`username` for the authenticated cluster. Map the **scratch prefix** (and/or the login hostname) to a site with the
`detect` keys of the rows in **`HPC_SITES.md`** (in this skill's directory); use that row's `name` verbatim in
narration. If no row matches, STOP and report NEEDS_INFO ("unknown HPC site: <scratch> — its row is missing from
HPC_SITES.md") rather than guessing a recipe. The first job on this site in a run, and any job that fails before
the solver starts or ends early: skill `hpc-health` (its PREFLIGHT and TRIAGE).

## STEP 2 — TAKE these from `hpc_hpc_user_info` VERBATIM (never from this file, never invented)
`scratch`, `account`, `partition`, `constraint`, `qos`. Write EXACTLY the #SBATCH directives it returns
and **do not add directives it did not return** (the tool already reflects this site + allocation from
`secrets.env`). This file never overrides the account/partition — those are allocation facts. The queue (`qos`)
is the one exception: for this kind of job, the queue your brief names (a person's or the task's choice, relayed),
else the row's line for it where the active site's row in `HPC_SITES.md` gives `queues` (`dry_run`, `sub_node`,
`full_node`), which replaces the tool's, else the tool's line. A row that forbids a queue change (`queues: none`,
or its `never` lists the queue flag) keeps the tool's line; a queue your brief names for such a site is a question
for your lead (NEEDS_INFO), not a line to add. Where the row's `queues` are `must_verify`, check a named queue once
(`sacctmgr show qos <name>`) before you use it. A queue that costs more than the row's (premium, for example) is
never yours to pick: it comes only from your brief.

## STEP 3 — TAKE these from the ACTIVE site's row in `HPC_SITES.md` (what `hpc_hpc_user_info` does NOT know)
The launcher, MPI stack, module/OpenFOAM-source lines and the parallel-Pstream fix are cluster-build facts, not in
the tool: the row's `cpu_parallel` block (`launcher`, `mpi`, `of_source`, `env_lines` verbatim and in order,
`sbatch_extra`, `cores_per_node`, `cpus_per_task`, `queues` (each value is the `#SBATCH` line to write), `billing`),
its `backend` notes and its `never` list. A `must_verify`
value or a `TEMPLATE` row is not known: find it with the smallest probe (one tiny dry-run for a launcher or an
environment), record what it showed, THEN scale up. Never fire a full solve on an unverified recipe, and never fill
a gap with another site's value. A value `plan.environment` records with its `verified_by` is known for this run:
use it.

## STEP 4 — ASSEMBLE the batch script (site-parameterized skeleton)
```bash
#!/bin/bash
#SBATCH <the EXACT #SBATCH lines hpc_hpc_user_info returned for this site>
#SBATCH <the queue line for this kind of job, by STEP 2; omit it where the row gives no queues>
#SBATCH -N 1
#SBATCH --ntasks=<N>
#SBATCH -c <cpus_per_task of the active row>
#SBATCH -t <hh:mm:ss>
#SBATCH -J <job_name>

<the row's env_lines, verbatim and in order (STEP 3)>

RUN=<absolute scratch from hpc_hpc_user_info>/<case>
cd "$RUN" || exit 1
# blockMesh ONLY if a blockMeshDict exists AND no acquired polyMesh (never regenerate an acquired mesh)
if [ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ]; then blockMesh > log.blockMesh 2>&1; else echo "using acquired mesh"; fi
decomposePar -force        > log.decomposePar 2>&1
<the row's launcher, N ranks> > log.<solver> 2>&1
reconstructPar             > log.reconstructPar 2>&1
echo "SCRIPT DONE"
```
Keep **`numberOfSubdomains` == `--ntasks` == the launcher's `-n`/`-np` N**.

## STEP 5 — NARRATION
Whenever you name the cluster (your report, any user-visible text), use the STEP-1 canonical
name for the ACTIVE site — never a different site's name. If you catch yourself about to write
"Perlmutter" on an Anvil run, that is the bug this skill exists to prevent.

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

## Every solve through `sbatch`
Every solve and production run is a batch job, never a foreground run on a login node (skill `environment`, rule 2:
login nodes are shared, and the centre kills such processes); the DEBUG CADENCE probe above is the only exception.

**And the OpenFOAM you name is part of this decision.** `module load openfoam/<x>` is a SYSTEM module: the wrong
version and silently different physics. Use the ACTIVE site's VERIFIED OF-10 source. `gate.sh plancheck` FAILs
**PLANOFVER** on a `module load openfoam` in `environment.of_source` — and note that marking `of_verified: true`
because the module *exists* is not the same as it being the right version. That exact mistake shipped in one case
(`module load openfoam/8-20210316`, `of_verified: true`).

# HPC sites: the one table

Every run has ONE active cluster. Any role that writes a batch script or names the cluster reads the active site's
row here. This file is installed beside the skills `cfd-hpc-site` (worker), `cfd-site-recon` (architect),
`hpc-site-profile` (machine-learning and tuning agents) and `hpc-health` (every role that submits jobs); no skill or
prompt restates its values, they name the key they need (`launcher`, `env_lines`, `queues`, ...).

## How to use it

1. **Detect the active site** from `hpc_user_info` (`hpc_hpc_user_info` where tools carry the server prefix): match
   its `scratch` path (or `hostname` run through `slurm_command`) against each row's `detect`. No row matches: stop
   and ask (a sub-agent: NEEDS_INFO to its lead, "unknown HPC site: <scratch>"); never borrow another site's row.
2. **Allocation facts come from `hpc_user_info` or the task, verbatim, never from this file:** `scratch`,
   `account`, `partition`, `constraint`, `qos`. Write exactly the `#SBATCH` lines it returns and add none it did not
   return. The queue is the exception: for each kind of job, the person's or the task's choice for it, else the
   row's line for it where the row gives `queues`, else the tool's queue line. The `queues` belong to the
   `cpu_parallel` block: a `gpu_train` or `cpu_train` job keeps the tool's queue line unless the person or the task
   names one. A row that forbids a queue change (`queues: none`, or its `never` lists the queue flag) keeps the
   tool's line: a queue named for such a site is a question, never a line to add. On a row whose `queues` are
   `must_verify`, a named queue is used after one `sacctmgr show qos <name>` (rule 4).
3. **Everything else comes from the active row:** the launcher (`{n}` ranks, `{solver}`), the MPI stack, the
   OpenFOAM-10 source, the environment lines (verbatim, in order), the cores per node, `cpus_per_task` (one rank per
   physical core), the `#SBATCH` queue line (as rule 2 orders it) for a dry run, for a job under one node and for full
   nodes, the largest job the sub-node queue takes, how the site bills, and what never to send there. A value is
   copied into a script as written; a `*_note` key only explains the value beside it.
4. **A value marked `must_verify` is not known.** First look in `plan.environment`: a value the architect recorded
   there with its `verified_by` is known for this run. Otherwise verify it with the smallest probe that shows it (a
   listing, a `sinfo` or `scontrol` query, one tiny dry-run) and record the command (the architect: in
   `plan.environment.verified_by`; any other role: in its notes and report); if you cannot, ask. Never fill it with
   another site's value, and never write `must_verify` into a script. A `TEMPLATE` row is not verified at all: one
   tiny dry-run first, then scale.
5. **Name the site by its `name`** in every comment, report and file you write.
6. **The table changes only by its maintainers.** A run that verifies a value records it (the command and what it
   showed) in the study record (`plan.environment.verified_by`, the report); the people who maintain the team read it
   there and add it here.

The keys under `cpu_parallel` match what `campaign_lib` reads from the site facts (`launcher`, `env_lines`): the
architect copies the active row's verified values into `plan.environment`, with `of_source` and the row's `name` as
`site_name`.

```yaml
perlmutter:
  name: NERSC Perlmutter
  status: VERIFIED
  detect: {scratch_prefix: ["/pscratch/"], host: ["*.nersc.gov", "perlmutter"]}
  backend: sfapi
  backend_notes: "SFAPI does not shell-expand $SCRATCH in a submit path: write the absolute scratch path. A job it
    submits starts in the home folder ($SLURM_SUBMIT_DIR is home): the script cds to the absolute case path itself
    (seen 2026-12-12). Its Superfacility key expires about every 2 days: a 401 or an auth
    failure means a stale key, which a person regenerates at iris.nersc.gov (ask); `not_reachable` is a hard stop,
    never a fallback."
  login_node: {internet: true}
  login_node_note: "raw.githubusercontent.com and the NASA TMR site were reachable from a login node"
  cpu_parallel:
    launcher: "srun -n {n} {solver} -parallel"
    mpi: cray-mpich
    of_source: must_verify
    of_source_note: "a project's own OpenFOAM-10 build, readable by the project's members (e.g. in its community file
      system, /global/cfs/cdirs/<project>/...; a README beside it may hold job scripts). The task gives the path:
      source <path>/etc/bashrc. No path in the task: ask"
    env_lines:
      - module load PrgEnv-gnu cray-mpich/8.1.30
      - must_verify
    env_lines_note: "the second line is the of_source line, source <the task's build>/etc/bashrc. Both lines are needed
      (tested in this order; checked 2026-11-18 that the order itself does not matter). A build's etc/prefs.sh can
      select its Cray-MPICH Pstream (the build this row was tested with does), but a personal ~/.OpenFOAM/10/prefs.sh
      replaces it (OpenFOAM reads only the first prefs.sh it finds): then a parallel run FATALs on a serial dummy
      Pstream or a missing libmpi.so.40. echo $FOAM_MPI must print mpi-system; if it does not, ask the person to
      rename their prefs.sh (their file, not yours). Never run these lines under env -i: a job or command
      started with it has no module command (seen 2026-12-09). An OpenFOAM-10 etc/bashrc is not strict-mode safe
      (a shared build: line 45, ZSH_NAME; seen 2026-12-09 and 2026-12-12): in a script under set -eu, source it
      between set +eu and set -eu, then check command -v blockMesh"
    sbatch_extra: "-C cpu, as hpc_user_info returns it (the constraint)"
    cores_per_node: 128
    cpus_per_task: 2
    cpus_note: "128 physical cores per node, 256 hardware threads: cpus_per_task 2 gives each rank one physical core"
    queues: {dry_run: "--qos=debug", sub_node: "--qos=shared", full_node: "--qos=regular"}
    sub_node_max_ranks: 64
    queues_note: "shared takes at most half a node (64 ranks at cpus_per_task 2) and debug at most 30 minutes; debug is
      also what a job gets when it names no queue. debug takes at most 5 jobs submitted and 2 running per user, and
      each array task counts as one job: a dry-run array of more than 5 cases goes in batches of 5 (or, for cases
      under half a node, to the sub_node queue). premium is never a default: whole nodes at twice the charge (four
      times once the project has spent 20% of its allocation on premium), at most 5 jobs submitted per user (array
      tasks count); it starts sooner, and choosing it is the person's call. preempt: at least 2 h requested and
      charged, may be stopped after 2 h, half the charge after the first 2 h. Check a queue live with sacctmgr show
      qos <name> (docs.nersc.gov/jobs/policy, checked 2026-12-11 and 2026-12-12)"
    billing: "shared is charged only for the fraction of the node used (cores x walltime, with --mem as a second
      dimension); regular and debug charge a whole 128-core node whatever --ntasks or --mem says"
  gpu_train: {constraint: gpu, gpus: "--gpus-per-node={n}", env_lines: ["module load pytorch"], launcher: srun,
              scratch: "$PSCRATCH", account: "the task's GPU account"}
  cpu_train: {constraint: cpu, threads: "as many as the cores", launcher: none}
  train_note: "the gpu_train and cpu_train blocks are references: verify them live"
  never: ["module load openfoam/<any>", "srun --mpi=pmix"]

anvil:
  name: Purdue Anvil
  status: VERIFIED
  status_note: "verified for OpenFOAM-10 CPU runs; the gpu_train and cpu_train blocks are references: verify them live"
  detect: {scratch_prefix: ["/anvil/scratch/"], host: ["*.anvil.rcac.purdue.edu"]}
  backend: ssh
  backend_notes: "the file and submit tools take a path as written: give the absolute scratch path"
  login_node: {internet: must_verify}
  cpu_parallel:
    launcher: "mpirun -np {n} {solver} -parallel"
    mpi: OpenMPI
    of_source: "source ~/OpenFOAM-10/etc/bashrc"
    of_source_note: "the login shell already sources OpenFOAM-10 (every tool command has blockMesh, decomposePar and
      the solvers on PATH); this team's build in the home directory, the line the plan records"
    env_lines: []
    env_lines_note: "nothing to add: OpenMPI is in the module tree and the login shell sources OpenFOAM-10"
    sbatch_extra: "only --account and --partition, as hpc_user_info returns them"
    cores_per_node: must_verify
    cpus_per_task: must_verify
    queues: none
    queues_note: "no queue change: keep the partition and account hpc_user_info returns"
    sub_node_max_ranks: must_verify
    billing: must_verify
  gpu_train: {partition: gpu, gpus: A100, env_lines: must_verify, launcher: srun, scratch: "/anvil/scratch/<user>",
              account: "the task's GPU account (GPU hours are a separate <acct>-gpu)"}
  gpu_train_note: "env_lines: a conda or module PyTorch"
  cpu_train: {partition: "the CPU partition hpc_user_info returns", threads: "as many as the cores", launcher: none}
  never: ["-C / --constraint", "-q / --qos", "a Perlmutter account", "module load PrgEnv-gnu cray-mpich",
          "a source line under /global/cfs", "the cray-mpich LD_LIBRARY_PATH line", "module load openfoam/<any>"]

kestrel:
  name: NLR Kestrel
  status: TEMPLATE
  status_note: "not verified: one tiny dry-run first, record what it showed, then scale"
  detect: {scratch_prefix: ["/kfs"], host: ["*.hpc.nlr.gov", "*.hpc.nrel.gov", "kestrel"]}
  detect_note: "a /scratch/ path counts as Kestrel only together with a Kestrel host"
  backend: ssh
  login_node: {internet: must_verify}
  cpu_parallel: {launcher: must_verify, mpi: must_verify, of_source: must_verify, env_lines: must_verify,
                 sbatch_extra: "what hpc_user_info returns", cores_per_node: must_verify, cpus_per_task: must_verify,
                 queues: must_verify, sub_node_max_ranks: must_verify, billing: must_verify}
  cpu_parallel_note: "Slurm; the launcher is likely srun -n {n} {solver} -parallel: confirm it with the dry-run"
  never: ["another site's env_lines", "module load openfoam/<any>"]
```

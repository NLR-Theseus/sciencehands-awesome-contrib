---
name: hpc-scale-up
description: >
  Use when your own computation outgrows the sandbox — a training run, a search's trials, many seeds or folds,
  a dataset too big to download locally — and must run on the HPC system the task gives you. Covers deciding
  whether to scale at all (measure one unit first), reading the system and allocation the task names, choosing
  the job shape (job array, one node, all GPUs of a node, several nodes, CPU-only), the environment, staging
  large data on the cluster, checkpoint and resume, the budget, and bringing results back. Site-agnostic: the
  task names the system and account; names in this skill are examples only.
triggers: ["/hpc-scale-up", "scale up", "outgrows the sandbox", "multi-GPU", "multi-node", "job array for seeds", "trials in parallel", "checkpoint and resume", "GPU hours", "dataset too big"]
version: 1.0.0
---
# hpc-scale-up — run bigger than the sandbox, on the system the task gives you

## The one rule
**The task's own text says which HPC system, account and limits you may use.** Read them there and confirm them
with the tools (`hpc_user_info`; with more than one MCP server, `hpc_hpc_user_info`). The system must match
(`hpc_user_info` names no site: tell it from the scratch path, or run `hostname`); the account the task names for a
job kind (e.g. a GPU account) overrides the tools' default account. Never assume a system, an account or a
partition, and never copy one from an example. If the task gives no access, or the tools connect somewhere other
than the task names, stop and ask. `hpc_user_info`'s note not to add directives covers the site defaults it
reports; the job shape (arrays, GPUs, `--signal`, `--dependency`) and the account the task names are yours to set.

Submitting, polling and retrieving one job is skill `hpc-run`; the per-system directives are `hpc-site-profile`;
installing packages is `environment`. This skill decides **how big and in what shape**.

## 1. Decide whether to scale at all — measure first
- Run **one unit** in the sandbox: one epoch on a data slice, one trial, one seed. Record wall time and peak memory.
- Total = units × unit cost. If it fits the sandbox (memory, disk, and a run that finishes within your turn or can
  be left running detached with its results on disk), stay there: a scheduler adds queue time and gives the same
  answer.
- Otherwise go to the cluster, and keep the measurement — it sizes everything below.

## 2. Read the system, then choose the shape
Probe before planning (adapt the commands to the system): `hpc_user_info`; the partitions with their GPUs and
time limits (e.g. `sinfo -o "%P %G %l %D"`); the allocation balance the system reports (e.g. `mybalance`,
`sshare`, a web portal). **GPU and CPU hours are often separate accounts — a zero GPU balance means CPU nodes,
or ask the user.**

| the work | the shape |
|---|---|
| independent units (seeds, trials, folds, configurations) | **one** job array, throttled (`--array=0-N%K`), one unit per task |
| one model that fits one GPU or one node | a single-node job |
| one model too slow for one GPU | one node, all its GPUs (data parallel, e.g. `torchrun --nproc_per_node=<gpus>`) |
| one model that needs more than a node | several nodes — only after single-node scaling has been measured |
| no GPU hours, classical ML, POD/SVD, preprocessing | CPU node(s); set thread counts (e.g. `OMP_NUM_THREADS`, `torch.set_num_threads`) to the cores requested |

**Scale one step at a time and re-measure.** Double the resources only when the measured speed-up justifies it
(roughly ≥ 70 % parallel efficiency); otherwise the extra hours buy queue time, not results.

## 3. Environment
- Use what the system provides first (its modules). Otherwise a pinned venv or conda env inside your study's
  directory on scratch, built **once** before any job (skill `environment`, PROVISION rule 2) — never inside an
  array task.
- GPU: the framework's CUDA build must match the node's driver. Check with a one-minute test job (e.g.
  `python -c "import torch; print(torch.cuda.is_available(), torch.cuda.device_count())"`) before the real run.

## 4. Data
- **Large data goes straight to the cluster**: download it on the cluster (a data-transfer node or a transfer job
  where the system has them, a login node otherwise; `wget`/`curl` or the system's transfer tool) into scratch —
  never through the sandbox. Record the source URL, file list, sizes and checksums, and verify them before
  training.
- A long download runs detached (e.g. `nohup wget … > download.log 2>&1 < /dev/null &`) or as a job: a tool call
  that waits on it hits the tool's time limit. Check progress by the file on shared storage (its size, then its
  checksum), not by the process — each connection may land on a different login node.
- Every task reads the same files from fast storage; do not copy a large dataset per task.
- Scratch is purged on many systems: keep what must survive (results, final checkpoints) in the project area,
  or download it.

## 5. Long runs: checkpoint and resume
- Save a checkpoint every N minutes or epochs, **and** on the scheduler's warning (e.g. `#SBATCH
  --signal=B:USR1@300`, with training run in the background — `python train.py & wait` — and a trap that forwards
  the signal so it saves and exits cleanly: a trap in the batch shell does not run while a foreground step is
  running).
- The script resumes from the latest checkpoint when one exists; chain the next job (e.g.
  `--dependency=afterany:<id>`) or requeue until the work is done.
- Check every job's exit state: COMPLETED is not TIMEOUT, FAILED or OUT_OF_MEMORY. A timeout is a resume, never
  a result.

## 6. Waiting on a job longer than your turn
- Within a turn, wait only for a short job (requested wall time about 30 minutes or less, RUNNING when checked; a
  cfd_worker: one that ends inside its task's time box),
  with the time-printing wait command in skill `hpc-run` step 5 — never the same status call in a loop.
- For anything longer, make the job self-completing: it writes its results and a `DONE` (or `FAILED`) marker file
  itself. Record the job id and the expected finish time (UTC) in your study's `progress.log`, and in a comment on
  your issue when a person's message started the turn or the job is a piece you implement for another session
  (then with your `progress.log` path: your prompt's "Long work in steps"), then end the turn: a comment you post
  does not re-invoke you; a person's next comment, or a coadvisor message (`message_cosolver`), does. On that turn,
  check the marker and the scheduler's exit state before anything else.

## 7. Many units: arrays
- One array per sweep. Each task reads its unit from an index file (unit id, configuration, seed) and writes its
  **own** result file — never a shared one — with a status (`ok` / `failed` + reason).
- Throttle (`%K`) to what the allocation and the queue can take. Never `sbatch` in a loop.
- Collect one result per unit. A missing or failed unit is listed as failed, never dropped and never silently
  re-run.

## 8. Budget
- Estimate before submitting: units × measured unit cost × resources, plus ~20 % margin, in the allocation's own
  units (core-hours, GPU-hours, SU). Compare it with the balance and with any limit the task states.
- If the estimate does not fit, shrink the work (fewer seeds or trials, a cheaper model) or ask. Never start a run
  you cannot finish.
- At the end, report what was used (from the scheduler's accounting, e.g. `sacct`).

## 9. Bring results back and verify
- Download the result files (and the trained model if the deliverable needs it) and verify checksums. When the data
  is too big to move, upload the shipped gate unchanged, run it there, then download and commit its verdict file.
- Record in your manifest's `plan.environment` (skill `environment`, DECLARE: an ML or tuning study): system,
  account, partition, resources, the packages, and the job ids and scripts (`jobs`). The data source and checksums
  go with the data they describe (an ML manifest's `data` card), the hours used in `budget_spent`.

## When another identity owns the task
- **Consulted for advice:** your HPC tools are **read-only** — read the owner's files if you need them; submit no
  job and write nothing on the cluster. The owner runs every job.
- **Asked to implement a piece:** run it like your own task, in your own area (never in the requester's files),
  and return the result through the handoff response.

## Examples (only examples — the task gives the real values)
- A national-lab system (e.g. Kestrel): account and partition from the task; the site's PyTorch module.
- A DOE centre (e.g. Perlmutter): GPU nodes selected by a constraint (e.g. `-C gpu`), several GPUs per node; a GPU
  project id from the task, given as `#SBATCH -A <project id>`.
- A university / ACCESS system (e.g. Anvil): separate CPU and GPU accounts (e.g. `<acct>` and `<acct>-gpu`); the
  balance command shows both.

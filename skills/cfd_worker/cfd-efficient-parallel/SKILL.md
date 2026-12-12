---
name: cfd-efficient-parallel
description: >
  Use this when the rank count, node layout or #SBATCH sizing must be chosen for one case or a set: right-size HPC
  parallelism so runs use cores efficiently and never over-request. For ONE case: read the real cell count
  (checkMesh), target ~10,000 cells/rank, drop to SERIAL below ~20k cells, enforce numberOfSubdomains == --ntasks ==
  the launcher's -n/-np N, write decomposeParDict (scotch), and request ONLY N cores, never a whole node unless N
  fills one, on the queue that bills per core when the site has one (the active site's sub_node queue and billing,
  via cfd-hpc-site). For N simulations (model comparison / sweep): size each and PACK them — submit all as
  concurrent right-sized jobs so the per-core queue packs sub-node cases onto common nodes, the full-node queue
  only when a case fills a node; never a whole node per tiny case, never drop a case (N sims => N converged
  results). Emits the sbatch + launcher mapping, hands off to cfd-experiment.
triggers: ["/cfd-efficient-parallel", "how many ranks", "size the decomposition", "how many cores", "numberOfSubdomains", "parallel sizing", "decompose sizing", "cells per rank", "serial or parallel", "run multiple simulations", "pack simulations on nodes", "run N cases in parallel", "how many nodes"]
version: 1.0.0
---

# cfd-efficient-parallel — right-size the decomposition (~10k cells/rank), never over-request

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs; the rules most relevant here:

- **The identity invariant is non-negotiable:** `numberOfSubdomains == --ntasks ==` the launcher's `-n`/`-np` N. All
  three must be the same integer `N`. A mismatch is a hard stop — fix it before submit.
- **Never over-request, and use the queue that bills per core.** Request exactly `N` cores (+ modest
  memory), NOT a whole node unless `N` fills one (`N` reaches `cores_per_node` of the active row). When the site has
  a queue that bills per core, that is the row's `sub_node` queue (read its `billing`; skill `cfd-hpc-site` →
  `HPC_SITES.md`): every case within that queue's size limit (the row's `sub_node_max_ranks`) goes there, unless your
  brief names its queue (`cfd-hpc-site` STEP 2). **Never pick a whole-node queue yourself for a case that does not fill
  one** — a queue the row bills by the whole node charges all `cores_per_node` cores for a 2-core job, whatever
  `--ntasks`/`--mem` says. Over-allocation is a defect to report, not a default.
- **Size on the REAL mesh, never a fabricated one.** If the mesh is not the intended geometry (cell
  count implausibly small, `checkMesh` shows a trivial box), STOP and report it — a rank count computed
  on the wrong mesh is meaningless.

## Overview

This skill answers one bounded question for a delegated run: **how many MPI ranks, and how much to
request from Slurm.** The default is a heuristic tuned for turnaround, not a scaling study:

> Target **~10,000 cells per MPI rank.** `N = clamp(round(nCells / 10000), 1, cap)`.

Below a **floor (~20,000 cells)** the answer is **SERIAL** — no `decomposePar`, run the solver
directly. A tiny case must not burn a node or pay decomposition/reconstruction overhead; the MPI
setup cost dwarfs the solve.

The output is a small, explicit sizing decision — cell count, `N`, cells/rank, `decomposeParDict`
(scotch, `numberOfSubdomains = N`), and the active site's `#SBATCH` header + launcher line requesting
exactly `N` cores on the queue that bills per core (the row's `sub_node` queue) — that `cfd-experiment`
(single case / Slurm array) or `cfd-foamagent` (fresh case) consumes when it submits. This skill does **not**
submit, monitor, or extract QoIs; it right-sizes the parallelism and hands off.

**The queue is load-bearing, not a formality.** A site may sub-allocate a node and **bill per core**
(`cores × walltime`, sometimes with `--mem` as a second dimension) on one queue only, and **charge a whole
node** (`cores_per_node` cores) on the others regardless of `--ntasks`/`--mem` — so a 2-core request on a
whole-node queue still burns a full node. That is exactly the T1 over-allocation this skill exists to
prevent. Setting a modest `N` + modest `--mem` only saves budget **on a queue that bills per core**: read the
active row's `billing` and `queues`, and use its `sub_node` queue for every right-sized run below one node,
its `full_node` queue only when `N` fills a node (unless your brief names the queue: `cfd-hpc-site` STEP 2).

> **Site facts come from the active row, never from another site:** the queue lines (`queues`: `dry_run`,
> `sub_node`, `full_node`; each value is the `#SBATCH` line), `sub_node_max_ranks`, `cores_per_node`,
> `cpus_per_task` and `billing` are read from the active site's row (skill `cfd-hpc-site` → `HPC_SITES.md`), or
> from `plan.environment` where the architect recorded a value it verified. The queue follows the one order in
> skill `cfd-hpc-site` STEP 2 (your brief's queue for this kind of job, else the row's line; a row without `queues`
> keeps the tool's); the partition stays the tool's. Every `<sub_node queue>` and `<full_node queue>` below is the
> row's line, the default when your brief names no queue for that kind of job. A `must_verify` queue, limit or
> billing is not known: probe it first (`sinfo -o '%P %c %D'`, `scontrol show partition`); only if the probe
> cannot settle it, keep the tool's lines and say so in the report, and never move a sub-node case to a
> whole-node queue "to be safe". The **sizing heuristic itself**
> (~10k cells/rank, serial below ~20k cells) is site-agnostic and applies everywhere.

**A formal scaling study is out of scope for a one-off run.** Strong/weak-scaling sweeps are only
justified for a repeated or very large campaign the cosolver explicitly delegates; for a single run,
this ~10k-cells/rank heuristic is the answer. Do not run a benchmark sweep just to pick `N`.

## When to Use This Skill

Do NOT use it to:

- acquire a mesh (`cfd-initial-mesh`) or generate a case (`cfd-foamagent` / `cfd-requirements`);
- run / monitor / extract QoIs (`cfd-experiment`) or run a grid-convergence study (`cfd-mesh-independence`).

## Inputs (from the delegated task / the staged case)

- `case_dir` — the staged case on `$SCRATCH` whose mesh will be sized (required, OR a `nCells` count
  the task supplies and you can trust).
- `cap` (optional) — the max ranks allowed by the QOS / node budget for this run. If unspecified,
  default to a **small, conservative cap** (see Step 2) and NEVER exceed one node of the active
  site (`cores_per_node` of the active row) without an explicit multi-node budget from the cosolver.
- `cells_per_rank_target` (optional) — defaults to **10,000**; only override if the task states a
  different target.
- `serial_floor` (optional) — defaults to **~20,000 cells**; below it, recommend SERIAL.

If the mesh isn't staged and no trustworthy `nCells` is available, **return NEEDS_INFO** naming what
you need — do not size against a guessed or fabricated cell count.

## Output (the sizing decision — TEXT + a staged decomposeParDict + sbatch header)

Return, into your text report (or the running skill's report):

- `nCells` — the real count read from `checkMesh` (cite the log path).
- `mode` — `serial` | `parallel`.
- `N` — `numberOfSubdomains == --ntasks ==` the launcher's `-n`/`-np` N (1 for serial).
- `cells_per_rank` — `nCells / N` (the achieved balance, for the log line).
- the `#SBATCH` request: the queue (by `cfd-hpc-site` STEP 2; by default `<sub_node queue>`), `--ntasks=N`, node
  count, cores, and modest `--mem` — cite that it is **N cores on a queue that bills per core (the row's
  `billing`), not a whole node**.
- the staged `system/decomposeParDict` (scotch, `numberOfSubdomains N`) — for parallel mode only.
- **the efficiency-decision line**, e.g.
  `nCells=24k -> 2 ranks @ 12k cells/rank; requested 2 cores on <sub_node queue> (not a full node).`

## Procedure

### Step 1 — Read the REAL cell count (checkMesh)

The mesh must already be staged (this skill runs after meshing). Via `hpc_slurm_command`:

```bash
command -v checkMesh >/dev/null || { echo "MISSING checkMesh"; exit 3; }
cd "$SCRATCH/<case_dir>"
checkMesh 2>&1 | tee log.checkMesh | grep -E '^\s*cells:'    # e.g. "    cells:            16000"
```

Parse `nCells` from the `cells:` line (fall back to `grep 'cells:' log.checkMesh` if `checkMesh`
already ran). **Sanity-check the geometry**, do not size blindly:

- If `nCells` is implausibly small for the stated physics, or `checkMesh` reports a trivial
  hex box where a curved/complex geometry was expected (the T1 flat-box fallback failure), the mesh
  is probably **wrong** — STOP and report it. A rank count on the wrong mesh is meaningless.
- A `FOAM FATAL ERROR` / missing `Mesh OK.` in `log.checkMesh` is not a usable mesh — report the
  failure honestly; do not fabricate a cell count to proceed.

If the mesh isn't staged but the task supplies a trustworthy `nCells`, you may size on that and say
so in the report. Never invent a cell count.

### Step 2 — Compute N (~10k cells/rank), clamp, apply the serial floor

```
N_raw   = round(nCells / cells_per_rank_target)     # cells_per_rank_target default 10000
N       = clamp(N_raw, 1, cap)
if nCells < serial_floor (~20000):  mode = serial,  N = 1     # SERIAL: no decomposePar
else:                               mode = parallel
```

- **`cap`.** Use the cosolver-supplied `cap` if given. Otherwise default to a **small** cap and
  **never** exceed one node (`cores_per_node` of the active row) without an explicit multi-node
  budget. For typical RANS meshes a cap in the low single/double digits is right — the goal is
  turnaround, not maximum cores. Prefer under-requesting to over-requesting.
- **Serial floor.** Below ~20k cells, `decomposePar` + MPI overhead is not worth it: run the solver
  directly (no `-parallel`, no `decomposePar`, no `reconstructPar`). State the floor in the report.
- **Keep small N inside one node.** If `N` is within the row's `sub_node_max_ranks`, request a single node on
  the `<sub_node queue>` (billed per core). Above that and up to `cores_per_node`: one node on the
  `<full_node queue>`, or, cost first, `N` capped at `sub_node_max_ranks` on the sub-node queue (cells per rank
  rise a little); say which in the report. Only go multi-node when `N > cores_per_node` and the cosolver granted
  the budget; then `--nodes = ceil(N/cores_per_node)`.

Worked examples (target 10k, single-node cap):

| nCells | N_raw | mode | N | cells/rank | request |
|---|---|---|---|---|---|
| 16,000 | 2 | below floor → serial | 1 | 16,000 | 1 core, serial |
| 24,000 | 2 | parallel | 2 | 12,000 | 2 cores (`<sub_node queue>`) |
| 105,000 | 11 | parallel | 11 | ~9,545 | 11 cores (`<sub_node queue>`) |
| 1,200,000 | 120 | parallel | 120 | 10,000 | 120 cores (1 node: above `sub_node_max_ranks`, so `<full_node queue>`, or N capped at the limit) |

(The 16k T1 mesh is **below the ~20k floor → SERIAL, 1 core** — not 256 cores / 8 ranks. That
single line is the whole point of this skill.)

### Step 3 — Enforce the identity invariant + write decomposeParDict (parallel only)

For `mode = parallel`, write `system/decomposeParDict` via `hpc_hpc_write_file` with
`numberOfSubdomains == N` and the **scotch** method (no hand-tuned coefficients needed; scotch
balances automatically):

```c
FoamFile { version 2.0; format ascii; class dictionary; object decomposeParDict; }
numberOfSubdomains  N;      // == --ntasks == the launcher's -n/-np N  (the identity invariant)
method              scotch;
```

Then assert the invariant before handing off: the integer in `numberOfSubdomains`, the `--ntasks`
in the sbatch header, and the `-n`/`-np` in the active site's launcher must be the **same `N`**. A
mismatch is a hard stop.

For `mode = serial`, write **no** `decomposeParDict` and ensure the run skips `decomposePar` /
`reconstructPar` and calls the solver **without** `-parallel`.

### Step 4 — Emit the #SBATCH header + launcher line (request ONLY N cores, on the queue that bills per core)

Give the running skill (`cfd-experiment` / `cfd-foamagent`) the exact header. Request `N` tasks and a
**modest** memory allotment on the queue that bills per core (the active row's `sub_node` queue) — not a
whole node unless `N` fills one. Where the row's `billing` charges `cores × walltime` (with `--mem` as a
possible second dimension), a modest `N` + modest `--mem` is what actually saves budget; on a queue the row
bills by the whole node, the same request would still be billed all `cores_per_node` cores. (The account,
partition and constraint are the lines `hpc_hpc_user_info` returned, verbatim; the queue follows `cfd-hpc-site`
STEP 2; the launcher is the row's — skill `cfd-hpc-site` → `HPC_SITES.md`. The `N`
sizing below is site-agnostic.)

**Parallel (N cores on the per-core queue, single node when N ≤ `cores_per_node`):**

```bash
#!/bin/bash
#SBATCH <the lines hpc_hpc_user_info returned>   # account/partition/constraint/qos, verbatim; add none
#SBATCH <sub_node queue>       # by cfd-hpc-site STEP 2: your brief's queue for this job kind, else the row's
                               # per-core line (omit where the row gives no queues). NEVER pick a whole-node
                               # queue yourself while N <= sub_node_max_ranks: it bills the full node whatever
                               # --ntasks/--mem says
#SBATCH -N 1                   # single node while N <= cores_per_node; ceil(N/cores_per_node) only above
#SBATCH --ntasks=<N>           # == numberOfSubdomains == the launcher's -n/-np N  (identity invariant)
#SBATCH -c <cpus_per_task>     # the active row's `cpus_per_task`: one physical core per task (must_verify:
                               # check it once, e.g. `scontrol show node`; never guess)
#SBATCH --mem=<modest>         # size to the mesh, not the whole node (a billing dimension on some sites)
#SBATCH -t <hh:mm:ss>
#SBATCH -J <case>
cd <absolute case dir> || exit 1   # sbatch starts in the submit dir (on an SSH site the login home), not the case
command -v decomposePar >/dev/null || { echo "MISSING decomposePar"; exit 3; }
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)   # never hard-code solver
decomposePar -force 2>&1 | tee log.decomposePar   # -force: the dry-run left processor* dirs
<the active site's launcher, {n}=<N>, {solver}="$app"> 2>&1 | tee log."$app"   # -n/-np == numberOfSubdomains
reconstructPar 2>&1 | tee log.reconstructPar
```

`--ntasks=N` with `-c` set to one physical core reserves `N` physical cores for pure-MPI OpenFOAM — `N`
counts **tasks**, and because each task takes one physical core, that is also `N` **cores**. On a per-core
queue you are billed `N cores × walltime`, so the reader never has to guess whether `N` is tasks
or cores: here they coincide by construction.

**Serial (below the ~20k floor — 1 core on the per-core queue, no MPI):**

```bash
#!/bin/bash
#SBATCH <the lines hpc_hpc_user_info returned>
#SBATCH <sub_node queue>       # 1 core billed per core, not a whole node (by cfd-hpc-site STEP 2)
#SBATCH -N 1
#SBATCH --ntasks=1
#SBATCH -c <cpus_per_task>     # 1 task = 1 physical core (the row's `cpus_per_task`)
#SBATCH --mem=<modest>
#SBATCH -t <hh:mm:ss>
#SBATCH -J <case>
cd <absolute case dir> || exit 1   # sbatch starts in the submit dir, not the case
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)
"$app" 2>&1 | tee log."$app"        # no decomposePar, no -parallel, no reconstructPar
```

Do NOT request a whole node "to be safe," and do NOT put a right-sized sub-node run on a queue the row
bills by the whole node (the row's `billing` names them) — it pays for all `cores_per_node` cores.
Requesting `--ntasks=<N>` on the per-core `<sub_node queue>` is what keeps a small case cheap and fast;
over-allocation both wastes the budget and can *slow* scheduling. **Before you hand the header off, check
its queue line:** the queue your brief names for this kind of job, kept as named; else, within the row's
`sub_node_max_ranks`, the row's `sub_node` queue (the tool's lines where the row gives none), never a
`full_node` queue you picked yourself.

### Step 5 — The site's environment (reference; the running skill applies it)

The parallel run needs the active site's environment lines (the running skill puts them in the sbatch body;
this skill just points at them so the sizing and the MPI env stay consistent):

```bash
<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
```

A script written through the campaign library takes `env_lines=` from `plan.environment.env_lines`; an empty
list means the site needs none.

**Redirect a module-load line's stderr (`2>/dev/null`)** on any probe: `hpc_slurm_command` currently
misreads a harmless module notice (e.g. cray-mpich's "reloaded with a version change") as a failure, so a
benign notice must not be allowed to reach it as an error.

### Step 6 — Log the efficiency decision + hand off

Fold the sizing into the report (see Output). The **efficiency-decision line is mandatory**, e.g.:

```
nCells=16000 (checkMesh log.checkMesh) -> below ~20k floor -> SERIAL, 1 core (no decomposePar).
```
```
nCells=105000 -> 11 ranks @ ~9,545 cells/rank; requested 11 cores on <sub_node queue>, 1 node (not a full node).
```

State plainly that this is the **~10k-cells/rank heuristic for a one-off run**, and that a formal
scaling study is only warranted for a repeated/large campaign the cosolver explicitly delegates.

Then **hand off** — pass `N`, `mode`, the staged `decomposeParDict`, and the #SBATCH header to
`cfd-experiment` (single case / Slurm array) or `cfd-foamagent` (fresh case), which own submission
and monitoring. Do NOT submit here and do NOT auto-invoke the next skill; the cosolver drives the
chain.

## Running MULTIPLE simulations together (model comparison / sweep / batch) — pack the HPC optimally

Steps 1–6 size ONE case. When the task runs **N simulations** (e.g. "run base SA, k-epsilon, k-omega
and compare their Cf"), do NOT run them one-at-a-time (that drops cases — the bug, where 2 of 3
ran and the third was never launched), and do NOT fire a whole node per tiny case (an array on a queue
the row bills by the whole node burns one full node **per task**). The optimal rule:

> **Size each case → cases of one footprint (a sweep; models compared on one mesh) go in ONE Slurm array
> (`cfd-experiment`), one job id → cases of different footprints get one right-sized job each, submitted together
> → let the scheduler pack them → collect when ALL have converged.** The queue per footprint follows `cfd-hpc-site`
> STEP 2: your brief's queue, else the row's `sub_node` queue below one node and its `full_node` queue only for full
> nodes.

The load-bearing fact: **a queue that bills per core already bin-packs for you** — the scheduler co-schedules
many sub-node jobs on the same node and bills **per core** (the row's `billing` says whether its `sub_node`
queue does). You do not hand-compute a node layout; you right-size each case and let the `<sub_node queue>`
pack the small ones.

1. **Size each case** (Steps 1–2) → per case `i`: `N_i` ranks (or serial), `mode_i`, `cells/rank_i`.
2. **Pick each case's Slurm footprint by `N_i`** (cases that share one: one array, each task that footprint):
   - **`N_i` within the sub-node limit (≤ `sub_node_max_ranks`)** → its own **`<sub_node queue>`, `--ntasks=N_i`** job. The
     scheduler packs several onto one node, billed per core: **3 cases @ 2 cores ⇒ ~6 cores on ~one node,
     NOT 3 nodes.**
   - **`N_i` above that, up to one node (`cores_per_node`)** → its own **`<full_node queue>`, `-N 1`** job → one
     case per node (or, cost first, `N_i` capped at `sub_node_max_ranks` on the sub-node queue; say which).
   - **`N_i` > one node** → its own **`<full_node queue>`, `-N ceil(N_i/cores_per_node)`** job with the
     active site's launcher (`-n`/`-np` N_i) across the nodes (the identity invariant
     `numberOfSubdomains_i == --ntasks_i ==` the launcher's N_i holds **per case**).
3. **Submit ALL N at once** — the one array, or (different footprints) one `hpc_slurm_submit` per case in
   immediate succession;
   **capture every `job_id`**; then the one post-submit check on each (your prompt's hard rule 2), never a
   polling loop, and hand off the running ones. Do NOT wait for one to finish before submitting the next, and
   do NOT proceed to the deliverable (reference / Cf / plot) until **every** case has reached the
   `../cfd-convergence` dual gate (in the collect task, when the jobs outlast yours).
   **N delegated simulations ⇒ N converged results; "2 of
   3 done" is a FAILED multi-sim run, not a partial success.**

**Decision table (the combinations):**

| Scenario | Per-case `N_i` | Strategy | Total footprint |
|---|---|---|---|
| 3 light sims (~15k-cell hills) | 2 cores each | one 3-task array, `<sub_node queue>` | ~1 node (6 cores, per-core billed) |
| 3 medium sims (~1M cells) | ~100 cores each (≈ 1 node) | one 3-task array, `<full_node queue>` `-N 1` per task | 3 nodes, 1/node |
| 1 very heavy sim | 2 nodes of cores | one `<full_node queue>` job, `-N 2`, launcher N = 2 × `cores_per_node` | 2 nodes |
| 5 sims summing to ~2 nodes of cores | mixed sub-node | 5 `<sub_node queue>` jobs | scheduler packs into ~2 nodes |
| 5 sims each ~1 node | ~`cores_per_node` each | one 5-task array, `<full_node queue>` `-N 1` per task | 5 nodes |

**Guaranteed co-location on one node (rare — the whole set on one allocation):** request the packed
node count and launch each case as a backgrounded MPI step, then wait — per case
`<the active site's launcher, {n}=N_i, {solver}=<solver>> > log.<case> 2>&1 &` (a launcher sharing one
allocation must keep each step on its own cores, e.g. `srun --exact` with `-c <cpus_per_task>`), then a final `wait`. This is fiddlier (one step's failure
needs explicit handling) — prefer the **independent per-core-queue jobs** form above unless the task
specifically needs everything on the same node.

## Anti-patterns (do NOT do these — each is a real T1 failure)

- **Over-allocating cores.** 256 cores / 8 ranks on a 16k-cell mesh: gross over-request. Right size
  was **serial, 1 core**. Always request exactly `N` (+ modest memory).
- **Putting a right-sized sub-node run on a queue that bills the whole node.** Where the row's `billing`
  says a queue charges a whole node no matter how small `--ntasks`/`--mem` is, a "small" 2-core request
  there still burns a full node (all `cores_per_node` cores) — the T1 over-allocation in disguise. Use the
  row's `<sub_node queue>`, which bills per core. (Queue names and billing are the active row's, never
  another site's; the ~10k-cells/rank sizing is what generalizes.)
- **Sizing against the wrong (fallback) mesh.** The T1 run sized against a silently-substituted
  flat-box blockMeshDict after the real grid download failed. A rank count on the wrong geometry is
  meaningless — verify the mesh is the intended one (Step 1) before sizing.
- **Breaking the identity invariant.** `numberOfSubdomains=8` but the launcher's `-n`/`-np` 4 (or vice-versa) →
  decomposition/rank mismatch → crash or silent misuse. All three must be the same `N`.
- **Parallelizing below the floor.** `decomposePar` on a < ~20k-cell case pays MPI + decomposition +
  reconstruction overhead for no speedup. Run serial.
- **Running a scaling sweep to pick N for a one-off.** The heuristic is the answer; a benchmark sweep
  is only for a delegated large/repeated campaign.

## Cross-links

- Operating contract: your system prompt and `../cfd-worker-workflow/SKILL.md`.
- Mesh that this skill sizes against: `../cfd-initial-mesh/SKILL.md` (mesh-first; produces the staged
  `constant/polyMesh` + cell count).
- Submitters that consume this sizing: `../cfd-experiment/SKILL.md` (single case / one Slurm array),
  `../cfd-foamagent/SKILL.md` (fresh case). They own submission, monitoring, and QoI extraction —
  this skill only right-sizes the decomposition and hands off.
- FoamAgent call shapes: `../cfd-foamagent/SKILL.md`. Convergence / QoI statistics on the result:
  `../cfd-convergence/SKILL.md` + the cfd_analyst's cfd-stats (via the cosolver).
- Grid-convergence (mesh independence, a different concern from rank sizing): `../cfd-mesh-independence/SKILL.md`.
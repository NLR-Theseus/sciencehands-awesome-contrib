---
name: cfd-efficient-parallel
description: >
  Right-size HPC parallelism so runs use cores efficiently and never over-request. For ONE case: read
  the real cell count (checkMesh), target ~10,000 cells/rank, drop to SERIAL below ~20k cells, enforce
  numberOfSubdomains == --ntasks == srun -n N, write decomposeParDict (scotch), and request ONLY N
  cores under the `shared` QOS (billed per core, not a whole node). For N simulations (model comparison
  / sweep): size each and PACK them — submit all as concurrent right-sized jobs so `shared`
  co-schedules sub-node cases on shared nodes, `-q regular` only when a case fills a node; never a whole
  node per tiny case, never drop a case (N sims => N converged results). Emits the sbatch/srun mapping,
  hands off to cfd-experiment. The cosolver delegates this whenever rank count / node layout / #SBATCH
  sizing must be chosen for one case or a set — never over-allocating.
triggers: ["/cfd-efficient-parallel", "how many ranks", "size the decomposition", "how many cores", "numberOfSubdomains", "parallel sizing", "decompose sizing", "cells per rank", "serial or parallel", "run multiple simulations", "pack simulations on nodes", "run N cases in parallel", "how many nodes"]
version: 1.0.0
---

# cfd-efficient-parallel — right-size the decomposition (~10k cells/rank), never over-request

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs; the rules most relevant here:

- **Issue-driven, never autonomous.** Size the decomposition ONLY for the case the cosolver hands
  you (or the mesh a sibling skill just produced). Do NOT decide which case runs, launch a scaling
  campaign, or auto-submit. If the mesh isn't staged / the cell count can't be read and no count is
  supplied, return **NEEDS_INFO** — never guess a rank count from a hallucinated cell count.
- **Report, don't publish.** Return the sizing decision as TEXT to the cosolver (or fold it into the
  running skill's report): the cell count, chosen `N`, cells/rank, and the #SBATCH request. You do
  NOT post to GitHub and you do NOT auto-invoke the next skill — you feed `cfd-experiment` /
  `cfd-foamagent`, which own the actual submission.
- **Verify binaries at runtime** (`command -v checkMesh`, `command -v decomposePar`) via
  `hpc_slurm_command` before promising them; never hard-code that the toolchain exists.
- **The identity invariant is non-negotiable:** `numberOfSubdomains == --ntasks == srun -n N`. All
  three must be the same integer `N`. A mismatch is a hard stop — fix it before submit.
- **Never over-request, and use the QOS that bills per core.** Request exactly `N` cores (+ modest
  memory) under the **`shared`** QOS, NOT a whole node unless `N` fills one. Small `N` stays inside a
  single node. Over-allocation (the T1 run burned 256 cores / 8 ranks on a 16k-cell mesh) is a defect
  to report, not a default.
- **Never hand-write files at NERSC paths** with local `file_editor`/`terminal` — write
  `decomposeParDict` and the sbatch header via `hpc_hpc_write_file` / `hpc_hpc_upload_file`.
- **Size on the REAL mesh, never a fabricated one.** The T1 run silently fell back to a flat-box
  blockMeshDict when the real grid download failed and sized against that. If the mesh is not the
  intended geometry (cell count implausibly small, `checkMesh` shows a trivial box), STOP and report
  it — a rank count computed on the wrong mesh is meaningless.

## Overview

This skill answers one bounded question for a delegated run: **how many MPI ranks, and how much to
request from Slurm.** The default is a heuristic tuned for turnaround, not a scaling study:

> Target **~10,000 cells per MPI rank.** `N = clamp(round(nCells / 10000), 1, cap)`.

Below a **floor (~20,000 cells)** the answer is **SERIAL** — no `decomposePar`, run the solver
directly. A tiny case must not burn a node or pay decomposition/reconstruction overhead; the MPI
setup cost dwarfs the solve.

The output is a small, explicit sizing decision — cell count, `N`, cells/rank, `decomposeParDict`
(scotch, `numberOfSubdomains = N`), and the Perlmutter `#SBATCH`/`srun` header requesting exactly
`N` cores under the **`shared`** QOS — that `cfd-experiment` (single case / Slurm array) or
`cfd-foamagent` (fresh case) consumes when it submits. This skill does **not** submit, monitor, or
extract QoIs; it right-sizes the parallelism and hands off.

**The QOS is load-bearing, not a formality.** On Perlmutter, `shared` is the ONLY CPU QOS that
sub-allocates a node and **bills per core** (`cores × walltime`), with `--mem` as the second billing
dimension. `regular` and `debug` allocate and **charge a whole node (128 cores) minimum** regardless
of `--ntasks`/`--mem` — so `-q regular --ntasks=2` still burns a full 128-core node. That is exactly
the T1 over-allocation this skill exists to prevent. Setting a modest `N` + modest `--mem` only saves
budget **under `shared`**; use it for every right-sized single-node run here.

> **⚠️ Site-specific:** the QOS *names* and the per-core-vs-whole-node **billing model** above
> (`shared` bills per core, `regular`/`debug` charge a 128-core node) are a **NERSC-Perlmutter**
> fact — Anvil/Kestrel use different partition/QOS names and a different billing model. Take the
> active cluster's partition/QOS + billing rule from skill `cfd-hpc-site`; do NOT hardcode
> Perlmutter's `shared`/128-core node here on another site. The **sizing heuristic itself**
> (~10k cells/rank, serial below ~20k cells) is site-agnostic and applies everywhere.

**A formal scaling study is out of scope for a one-off run.** Strong/weak-scaling sweeps are only
justified for a repeated or very large campaign the cosolver explicitly delegates; for a single run,
this ~10k-cells/rank heuristic is the answer. Do not run a benchmark sweep just to pick `N`.

## When to Use This Skill

Use it when the delegated task (or an in-flight sibling skill) needs the **rank count and #SBATCH
sizing chosen** before a case is submitted:

- A mesh has just been produced/staged (`cfd-initial-mesh`, or FoamAgent's `blockMesh`) and the run
  needs a decomposition sized to it.
- The cosolver asks "how many ranks / cores for this case?" or "serial or parallel for this mesh?"
- A prior run was **over-allocated** (whole node / far more ranks than cells warrant, like the T1
  256-core / 8-rank / 16k-cell case) and the cosolver wants it right-sized before re-running.
- A defined sweep needs a per-case rank count (all cases share a mesh scale → one `N`; if meshes
  differ, size each and note it).

Do NOT use it to acquire a mesh (`cfd-initial-mesh`), generate a case (`cfd-foamagent` /
`cfd-requirements`), run/monitor/extract QoIs (`cfd-experiment`), or to run a grid-convergence study
(`cfd-mesh-independence`). Those are their own skills; this one only produces the decomposition sizing they
consume. If the intended mesh isn't real/staged and no cell count is supplied, return **NEEDS_INFO**.

## Inputs (from the delegated task / the staged case)

- `case_dir` — the staged case on `$SCRATCH` whose mesh will be sized (required, OR a `nCells` count
  the task supplies and you can trust).
- `cap` (optional) — the max ranks allowed by the QOS / node budget for this run. If unspecified,
  default to a **small, conservative cap** (see Step 2) and NEVER exceed a single Perlmutter CPU
  node (128 physical cores) without an explicit multi-node budget from the cosolver.
- `cells_per_rank_target` (optional) — defaults to **10,000**; only override if the task states a
  different target.
- `serial_floor` (optional) — defaults to **~20,000 cells**; below it, recommend SERIAL.

If the mesh isn't staged and no trustworthy `nCells` is available, **return NEEDS_INFO** naming what
you need — do not size against a guessed or fabricated cell count.

## Output (the sizing decision — TEXT + a staged decomposeParDict + sbatch header)

Return, into your text report (or the running skill's report):

- `nCells` — the real count read from `checkMesh` (cite the log path).
- `mode` — `serial` | `parallel`.
- `N` — `numberOfSubdomains == --ntasks == srun -n N` (1 for serial).
- `cells_per_rank` — `nCells / N` (the achieved balance, for the log line).
- the `#SBATCH` request: `-q shared`, `--ntasks=N`, node count, cores, and modest `--mem` — cite that
  it is **N cores under `shared` (billed per core), not a whole node**.
- the staged `system/decomposeParDict` (scotch, `numberOfSubdomains N`) — for parallel mode only.
- **the efficiency-decision line**, e.g.
  `nCells=16k -> 2 ranks @ 8k cells/rank; requested 2 cores under -q shared (not a full node).`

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
  **never** exceed one Perlmutter CPU node (128 physical cores) without an explicit multi-node
  budget. For typical RANS meshes a cap in the low single/double digits is right — the goal is
  turnaround, not maximum cores. Prefer under-requesting to over-requesting.
- **Serial floor.** Below ~20k cells, `decomposePar` + MPI overhead is not worth it: run the solver
  directly (no `-parallel`, no `decomposePar`, no `reconstructPar`). State the floor in the report.
- **Keep small N inside one node.** If `N <= 128`, request a single node under `-q shared` (billed
  per core). Only go multi-node when `N > 128` and the cosolver granted the budget; then
  `--nodes = ceil(N/128)`.

Worked examples (target 10k, single-node cap):

| nCells | N_raw | mode | N | cells/rank | request |
|---|---|---|---|---|---|
| 16,000 | 2 | below floor → serial | 1 | 16,000 | 1 core, serial |
| 24,000 | 2 | parallel | 2 | 12,000 | 2 cores (-q shared) |
| 105,000 | 11 | parallel | 11 | ~9,545 | 11 cores (-q shared) |
| 1,200,000 | 120 | parallel | 120 | 10,000 | 120 cores (1 node, -q shared) |

(The 16k T1 mesh is **below the ~20k floor → SERIAL, 1 core** — not 256 cores / 8 ranks. That
single line is the whole point of this skill.)

### Step 3 — Enforce the identity invariant + write decomposeParDict (parallel only)

For `mode = parallel`, write `system/decomposeParDict` via `hpc_hpc_write_file` with
`numberOfSubdomains == N` and the **scotch** method (no hand-tuned coefficients needed; scotch
balances automatically):

```c
FoamFile { version 2.0; format ascii; class dictionary; object decomposeParDict; }
numberOfSubdomains  N;      // == --ntasks == srun -n N  (the identity invariant)
method              scotch;
```

Then assert the invariant before handing off: the integer in `numberOfSubdomains`, the `--ntasks`
in the sbatch header, and the `-n` in `srun` must be the **same `N`**. A mismatch is a hard stop.

For `mode = serial`, write **no** `decomposeParDict` and ensure the run skips `decomposePar` /
`reconstructPar` and calls the solver **without** `-parallel`.

### Step 4 — Emit the Perlmutter #SBATCH / srun mapping (request ONLY N cores under `shared`)

Give the running skill (`cfd-experiment` / `cfd-foamagent`) the exact header. Request `N` tasks and a
**modest** memory allotment under the **`shared`** QOS — not a whole node unless `N` fills one. Under
`shared` the charge is `cores × walltime` (with `--mem` as the second dimension), so a modest `N` +
modest `--mem` is what actually saves budget; under `regular`/`debug` the same request would still be
billed a whole 128-core node. (**Site note:** `shared` + the per-core billing model are
**Perlmutter-specific** — take the active cluster's partition/QOS + billing rule from `cfd-hpc-site`;
the `N` sizing below is site-agnostic. The `#SBATCH` header below is the **Perlmutter example**.)

**Parallel (N cores under `shared`, single node when N ≤ 128):**

```bash
#!/bin/bash
#SBATCH -C cpu
#SBATCH -q shared            # ONLY QOS that sub-allocates a node + bills per core; regular/debug
                             # charge a whole 128-core node regardless of --ntasks/--mem
#SBATCH -N 1                 # single node while N <= 128; ceil(N/128) only for larger N
#SBATCH --ntasks=<N>         # == numberOfSubdomains == srun -n N  (identity invariant)
#SBATCH -c 2                 # 2 hwthreads/task: N tasks x 2 hwthreads = N physical cores on
                             # Perlmutter CPU (128 physical / 256 hwthreads); charge = cores*walltime
#SBATCH --mem=<modest>       # size to the mesh, not the whole node (second shared billing dimension)
#SBATCH -t <hh:mm:ss>
#SBATCH -J <case>
cd "$SLURM_SUBMIT_DIR"
command -v decomposePar >/dev/null || { echo "MISSING decomposePar"; exit 3; }
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)   # never hard-code solver
decomposePar 2>&1 | tee log.decomposePar
srun -n <N> "$app" -parallel 2>&1 | tee log."$app"          # srun -n == numberOfSubdomains
reconstructPar 2>&1 | tee log.reconstructPar
```

`--ntasks=N` with `-c 2` reserves `N` physical cores (2 hwthreads each) for pure-MPI OpenFOAM — `N`
counts **tasks**, and because each task takes one physical core, that is also `N` **cores**. Under
`shared` you are billed `N cores × walltime`, so the reader never has to guess whether `N` is tasks
or cores: here they coincide by construction.

**Serial (below the ~20k floor — 1 core under `shared`, no MPI):**

```bash
#!/bin/bash
#SBATCH -C cpu
#SBATCH -q shared            # 1 core billed per core, not a whole node
#SBATCH -N 1
#SBATCH --ntasks=1
#SBATCH -c 2                 # 1 task x 2 hwthreads = 1 physical core
#SBATCH --mem=<modest>
#SBATCH -t <hh:mm:ss>
#SBATCH -J <case>
cd "$SLURM_SUBMIT_DIR"
app=$(sed -n 's/^ *application *\([A-Za-z]*\);.*/\1/p' system/controlDict)
"$app" 2>&1 | tee log."$app"        # no decomposePar, no -parallel, no reconstructPar
```

Do NOT request a whole node "to be safe," and do NOT use `-q regular`/`-q debug` for a right-sized
single-node run — either one bills the full 128-core node. Requesting `--ntasks=<N>` under
`-q shared` is what keeps a small case cheap and fast; over-allocation both wastes the budget and can
*slow* scheduling.

### Step 5 — cray-mpich environment (reference; the running skill applies it)

The parallel run needs the container-friendly cray-mpich recipe (the running skill puts this in the
sbatch body; this skill just points at it so the sizing and the MPI env stay consistent):

```bash
module load PrgEnv-gnu cray-mpich/8.1.30 2>/dev/null      # redirect the benign "reloaded with a
                                                          # version change" notice; it is NOT an error
source <OpenFOAM-10>/etc/bashrc
export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH
```

**Redirect the module-load stderr (`2>/dev/null`)** on any probe: `hpc_slurm_command` currently
misreads the harmless cray-mpich "reloaded with a version change" notice as a failure, so a benign
notice must not be allowed to reach it as an error.

### Step 6 — Log the efficiency decision + hand off

Fold the sizing into the report (see Output). The **efficiency-decision line is mandatory**, e.g.:

```
nCells=16000 (checkMesh log.checkMesh) -> below ~20k floor -> SERIAL, 1 core (no decomposePar).
```
```
nCells=105000 -> 11 ranks @ ~9,545 cells/rank; requested 11 cores under -q shared, 1 node (not a full node).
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
ran and the third was never launched), and do NOT fire a whole node per tiny case (a `-q regular` job
array burns one 128-core node **per task**). The optimal rule:

> **Size each case → cases of one footprint (a sweep; models compared on one mesh) go in ONE Slurm array
> (`cfd-experiment`), one job id → cases of different footprints get one right-sized job each, submitted together
> → let the scheduler pack them → collect when ALL have converged.** The queue per footprint is the active site's
> (`cfd-hpc-site`); the `shared`/`regular` choice below is Perlmutter's.

The load-bearing fact: **Perlmutter's `shared` QOS already bin-packs for you** — it co-schedules many
sub-node jobs on the same node and bills **per core**. You do not hand-compute a node layout; you
right-size each case and let `shared` pack the small ones.

1. **Size each case** (Steps 1–2) → per case `i`: `N_i` ranks (or serial), `mode_i`, `cells/rank_i`.
2. **Pick each case's Slurm footprint by `N_i`** (cases that share one: one array, each task that footprint):
   - **`N_i` < one node (≤ ~128 cores)** → its own **`-q shared --ntasks=N_i`** job. The scheduler
     packs several onto one node, billed per core: **3 cases @ 2 cores ⇒ ~6 cores on ~one node, NOT 3
     nodes.**
   - **`N_i` ≈ one node (~128)** → its own **`-q regular -N 1`** job → one case per node.
   - **`N_i` > one node** → its own **`-q regular -N ceil(N_i/128)`** job with `srun -n N_i` MPI
     across the nodes (the identity invariant `numberOfSubdomains_i == --ntasks_i == srun -n N_i`
     holds **per case**).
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
| 3 light sims (~15k-cell hills) | 2 cores each | one 3-task array, `-q shared` | ~1 node (6 cores, per-core billed) |
| 3 medium sims (~1M cells) | ~100 cores each | one 3-task array, `-q regular -N 1` per task | 3 nodes, 1/node |
| 1 very heavy sim | 256 cores | 1 `-q regular -N 2`, `srun -n 256` | 2 nodes |
| 5 sims summing to ~2 nodes of cores | mixed sub-node | 5 `-q shared` jobs | scheduler packs into ~2 nodes |
| 5 sims each ~1 node | ~128 each | one 5-task array, `-N 1` per task | 5 nodes |

**Guaranteed co-location on one node (rare — the whole set on one allocation):** request the packed
node count and launch each case as a backgrounded MPI step, then wait — per case
`srun --exact -n N_i -c 2 <solver> -parallel > log.<case> 2>&1 &`, then a final `wait`. This is fiddlier
(one step's failure needs explicit handling) — prefer the **independent-`shared`-jobs** form above
unless the task specifically needs everything on the same node.

## Anti-patterns (do NOT do these — each is a real T1 failure)

- **Over-allocating cores.** 256 cores / 8 ranks on a 16k-cell mesh: gross over-request. Right size
  was **serial, 1 core**. Always request exactly `N` (+ modest memory).
- **Using `-q regular`/`-q debug` for a right-sized single-node run.** Those QOS charge a whole
  128-core node no matter how small `--ntasks`/`--mem` is, so a "small" 2-core request still burns a
  full node — the T1 over-allocation in disguise. Use `-q shared`, which bills per core. (The
  `shared`/`regular`/`debug` QOS names + this per-core-vs-whole-node billing are **Perlmutter-specific**
  — on Anvil/Kestrel take the partition/QOS + billing model from `cfd-hpc-site`; the ~10k-cells/rank
  sizing is what generalizes.)
- **Sizing against the wrong (fallback) mesh.** The T1 run sized against a silently-substituted
  flat-box blockMeshDict after the real grid download failed. A rank count on the wrong geometry is
  meaningless — verify the mesh is the intended one (Step 1) before sizing.
- **Breaking the identity invariant.** `numberOfSubdomains=8` but `srun -n 4` (or vice-versa) →
  decomposition/rank mismatch → crash or silent misuse. All three must be the same `N`.
- **Parallelizing below the floor.** `decomposePar` on a < ~20k-cell case pays MPI + decomposition +
  reconstruction overhead for no speedup. Run serial.
- **Running a scaling sweep to pick N for a one-off.** The heuristic is the answer; a benchmark sweep
  is only for a delegated large/repeated campaign.

## Safety + honesty rules (verbatim — non-negotiable)

- **Never invent data.** Cite the real `checkMesh` log path for `nCells`. Never fabricate a cell
  count, a rank count, or a #SBATCH request. If the count can't be read, return **NEEDS_INFO** — never
  a fake number.
- **Honest status.** A `FOAM FATAL ERROR` / missing `Mesh OK.` in `log.checkMesh`, or a cell count
  that reveals the wrong (fallback) mesh, is NOT a sizeable mesh — report the failure, do not proceed
  on a substituted geometry.
- **Never over-request, and bill per core.** Prefer under-allocating to over-allocating; request
  exactly `N` cores under `-q shared` (never `-q regular`/`-q debug` for a right-sized single-node run,
  which charge a whole node).
- **Never edit files outside the case directory**, and never write `decomposeParDict` / the sbatch
  header to NERSC paths with local `file_editor`/`terminal` — use `hpc_hpc_write_file` /
  `hpc_hpc_upload_file`.
- **Verify binaries at runtime** (`command -v checkMesh`, `command -v decomposePar`); do NOT
  hard-code that the toolchain exists — the SFAPI key may be expired.
- Redirect benign module-load stderr (`2>/dev/null`) on probes so the cray-mpich "reloaded with a
  version change" notice is not misread as an error.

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
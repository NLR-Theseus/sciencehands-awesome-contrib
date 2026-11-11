---
name: cfd-convergence
description: >
  Decide WHEN a delegated CFD run is actually done, using a "QoI-plateau AND residual-floor" stopping rule. Identify
  the physical QoI(s) from the task (reattachment length via wallShearStress/Cf sign-change, force/force-coeffs,
  bulk-flow rate, probe values), register them as OpenFOAM FUNCTION OBJECTS so they are written every k steps, and
  treat endTime/step-cap as a GENEROUS SAFETY CAP not the target. CONVERGED iff BOTH the governing-field initial
  residuals sit below a field-appropriate floor AND the QoI's relative change over a trailing moving window is below
  tol (a genuine plateau). Reads the log / postProcessing tables off the cluster (hpc_slurm_command), composes
  cfd-stats' residual-plateau + QoI-drift math, and emits a stop / continue recommendation (never autonomous control)
  in the TEXT report. The cosolver delegates this when the task asks "is it converged?", "was endTime long enough?",
  "should we continue this run?", or "did the QoI plateau?".
triggers: ["/cfd-convergence", "is it converged?", "did the qoi plateau", "was endTime long enough", "should we continue this run", "stop the run?", "convergence verdict", "qoi plateau and residual floor"]
version: 2.0.0
---

# cfd-convergence — QoI-plateau AND residual-floor stopping decision

Own the stopping decision for the ONE delegated run: not "did the residuals fall?" but "did the physical quantity of
interest stop moving?" A solver can drive residuals to `1e-6` on a wrong or trivial flow (a flat-box mesh did). The
deliverable is a stop / continue recommendation; this skill executes no control action unless the delegation asks for
one bounded continuation. Blocks and code: `references/` (`fo-and-early-stop.md`, `plateau-math.md`,
`continuation.md`).

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs; the rules most relevant here:

- **The data is the ONE run's log and `postProcessing`**, read with `hpc_slurm_command`.
- **What decides: two gates; run BOTH.** `gate.sh converged <case> <100·qoi_tol> <window_M> <qoi_table> [<col>]`
  (the named QoI's plateau, with Step 6's test on the same window) and `gate.sh residualfloor <case> [floor = 1e-3]`
  (`p` and `U` fell at least 100× to below the floor, Step 5). CONVERGED needs both to PASS; the residual table only
  guides. You own the verdict built on them.
- **Honest verdict.** The cap reached without a QoI plateau is NOT converged; a residual floor alone is never
  success. A `FOAM FATAL ERROR`, `MPI_Abort`, segfault, missing `End` or `nan`/`inf` in the log's latest run
  (`runcheck` RUNLATEST) is a FAILED run even when `sacct` says `COMPLETED`.
- **The QoI function object is required:** fix its syntax (the quoted `.so`, a real patch, a confirmed type), never
  delete or disable it. A run that "converged" only after its QoI FO was removed is NOT converged (QoI
  instrumentation removed).

## Inputs (from the delegated task)

`case_dir` or `job_id`; `qoi`, the named quantity (unnamed and unreadable: NEEDS_INFO); `qoi_tol` (default 0.01
steady, 0.05 exploratory; state it); `window_M` (default `max(5, ceil(0.1·(N−1)) + 1)`, the fewest samples
spanning 10 % of the run); `residual_floor` (default the gate's `1e-3`); the cap, a safety envelope, never the target
(flag a suspiciously round cap set as a goal). A missing QoI or a threshold with no safe default is NEEDS_INFO; never
invent one.

## Typical residual floors (guidance; `residualfloor` decides)

| Field(s) | Typical floor | Notes |
|---|---|---|
| `p`, `p_rgh` | `1e-4` … `1e-5` | slowest; binding for steady RANS |
| `U` | `1e-5` … `1e-6` | usually falls faster than `p` |
| `k`, `epsilon`, `omega`, `nuTilda` | `1e-4` … `1e-5` | SA `nuTilda` can lag |
| `h`, `e`, `T` | `1e-5` … `1e-6` | compressible or buoyant |

Report each solved field against it; one stuck orders above the others is named, never averaged away.

## Procedure

### Step 1 — Resolve the QoI + thresholds (or return NEEDS_INFO)
Take the named QoI, never a substitute. A QoI the case cannot produce (a reattachment length on a mesh with no
lower wall) is a hard stop: report it, `failed` or NEEDS_INFO, never a fabricated value.

### Step 2 — Register the QoI as a function object (so the plateau test has data)
Write the QoI densely (`writeControl timeStep; writeInterval` about 50, at least about 20 samples over the run) and
keep the history (`purgeWrite 0;`); `writeTime` under `purgeWrite 2` leaves 2 samples and the verdict is invalid.
`patches (...)` must exist in `constant/polyMesh/boundary` (a missing one FATALs). Stage with `hpc_hpc_write_file`,
only inside the case. The wall-shear / Cf block is `cfd-case-setup` A6.1's, in
`../cfd-case-setup/references/qoi-function-objects.md`; the QoI-to-FO map, the
`forceCoeffs` block and its column order (by header, never position: `postprocess_lib.py forces`):
`references/fo-and-early-stop.md`. A QoI no function object can produce: say so. A through-flow case, steady or
unsteady (a `type patch;` boundary: an inlet, an outlet), also registers `#includeFunc patchFlowRate(patch=<name>)`
on each open patch: `runcheck` (RUNCONS) and `gate.sh conservation` balance them (Step 7).

### Step 3 — Set the cap as a GENEROUS SAFETY ENVELOPE (not the target)
Measure the settling iteration on an exploratory stretch first (residuals and QoI drift together); then cap at 2–3×
it. Never guess a round `endTime`. Prefer a `runTimeControl` early-stop on the QoI with `satisfiedAction end` (not
`setTrigger`, which does not stop the run), verified to work on this solver; else the generous cap and a post-hoc
verdict, then a bounded continuation if needed. Block: `references/fo-and-early-stop.md`. Report the mode and cap.

### Step 4 — Fetch the residual + QoI history off the cluster
`hpc_slurm_command` on `log.<solver>` and the QoI table under `postProcessing/`; send a module notice on stderr to
`/dev/null` so it is not read as an error.

### Step 5 — Test (a) residual floor
Run `gate.sh residualfloor`, which decides: `p` and `U` fell at least 100× to below its floor (default `1e-3`); the
other fields it reports. Report each field's final residual against the table (guidance, never a FAIL of its own).
Fewer than 50 residual samples is invalid, not a pass. A field flat just ABOVE an over-tight `residualControl` target
(e.g. `p` at `1.2e-5` against `1e-6`) runs to the cap without "solution converged" (`grep -c "solution converged"` is
0): if it is at or below the default floor and the QoI has plateaued, it is CONVERGED with `residualControl` set too
tight (say so). Flat orders above the floor is a real stall: a relaxation or scheme fix, not more time.

### Step 6 — Test (b) QoI plateau over a trailing moving window
Test the named QoI series (state its file and column) with the moving-window test in `references/plateau-math.md`
(`window_M`, `qoi_tol`), and run `gate.sh converged <case> <100·qoi_tol> <window_M> <qoi_table> [<col>]` on the same
table (tolerance in percent; `<col>` 1-based or a header name, the last by default). Without the table the gate judges
a series it picks (the newest `wallShearStress.dat`'s first value, which settles before the reattachment point), as
its row says. It has no net-drift, span or period test, so it never replaces the test on the QoI. Both the window
spread and the net drift must be under tol. Fewer than 5 in-window samples is invalid; the window must span at least
about 10 % of the run; an oscillating QoI needs at least about 10 samples per period (a sparse write on one phase
reads a live cycle as flat); a running-mean QoI needs its instantaneous signal settled too. A QoI that is not a column
is first reduced to one scalar per time, a two-column `time value` table, the table you pass: for a reattachment
length, `postprocess_lib.py reattach-series <case> <patch>` writes it from the A6.1 wall-shear sampler.

### Step 6b — UNSTEADY runs: judge STATIONARITY, not a plateau (+ a conservation check)
An unsteady run (`pimpleFoam`, LES/DES, shedding; a tail whose spread far exceeds its drift) never plateaus. Use
`gate.sh stationary <case_dir> <Cd|Cl|Cm>` (transient removed, trend against noise, an autocorrelation-corrected
mean ± 95 % CI):

| verdict | recommendation |
|---|---|
| `STATIONARY_CONVERGED` | stop; report the time-average and amplitude, never the last instant |
| `STATIONARY_BUT_IMPRECISE` | average more periods, then report |
| `STILL_DRIFTING` | continue (`startFrom latestTime`, raise `endTime`) |
| `NEED_MORE_DATA` | extend, write denser (≥ 10 samples/period, ≥ 8 periods); no value yet |

### Step 7 — Combine into the honest verdict
Steady: CONVERGED iff Step 5 and Step 6 pass. Unsteady: iff `stationary` is `STATIONARY_*` (each time step restarts its residuals, so
the residual floor does not apply).
Either, on a through-flow case: also `gate.sh conservation <case_dir>` (bounded continuity; inlet flux ≈ outlet
within 1 %, from the Step 2 flux FOs); N/A on a periodic or closed domain.

| residual floor | QoI | Verdict | Recommendation |
|---|---|---|---|
| ok | plateau | **CONVERGED** | stop; the QoI and its window drift |
| ok | drifting | **NOT converged** (cap too short) | continue, cap × 1.5–2 |
| flat above a too-tight target, at the default floor | plateau | **CONVERGED** | stop; note the target |
| stuck orders above | plateau | **NOT converged** (stall) | relaxation or scheme fix |
| stuck | drifting | **NOT converged** | continue or fix; both symptoms |
| plateaued at O(0.1–1) (e.g. `p` about 0.5), flow bounded and healthy | locked over the last ~2000 iterations | **QUASI-STEADY** | the plateau value and its window |
| plateaued at O(0.1–1), flow bounded and healthy | oscillating in a band | **QUASI-PERIODIC** | the windowed mean ± scatter over several hundred iterations; never one snapshot |
| FATAL, `MPI_Abort`, segfault, no `End`, `nan` | — | **FAILED** | not a convergence question |

The quasi rows are for a valid solution that cannot reach the floor (a strong closure correction at full strength):
the QoI decides, never a forced floor, and `residualfloor` FAILs on them by design. `complete` counts one, with a
COMPLETEQUASI warning, if its residuals stopped falling and `converged` passed on the named table; it cannot tell
one from a stall, so you decide by this matrix and report it quasi, never CONVERGED. A residual merely orders above
its floor is the stall row, not these. Report drift, oscillation and stall as measured,
with the window spread, the net drift and each field's final residual.

### Step 8 — If NOT converged: recommend (or, if delegated, submit) a continuation
A healthy run (an `End`, no FATAL) that has not plateaued needs time, not a restart: in `system/controlDict` only,
`startFrom latestTime;` and `endTime` × 1.5–2, physics and FOs unchanged; resubmit with the same rank count (a mesh
below about 20k cells runs serial) and the active site's recipe (`references/continuation.md`). Submit it only if
the delegation said "continue the run"; otherwise recommend it. One bounded extension per call.

### Step 9 — Assemble the TEXT report
`verdict` (`CONVERGED | NOT_CONVERGED | QUASI_STEADY | QUASI_PERIODIC | FAILED | NEEDS_INFO`) with its matrix row;
`recommendation`; the QoI (name, last value and units, window, spread, drift, tol, samples, the table and column
`converged` judged); each field's final residual, floor and flatness; the cap, whether it was hit, the stop mode; the
`job_id`; on FAILED, the FATAL block and log tail. Start nothing else: the lead decides what runs next.

## Re-entry: "judge convergence for job `<id>`"
`hpc_slurm_status` (note a `COMPLETED`); find the case; confirm the log's latest run ended cleanly (`runcheck`
RUNLATEST) before any plateau; Steps 4–7 (and 8 if warranted); report with the same `job_id`. Continuity is the
`job_id` and the study record, never a private state file.

## Cross-links
`../cfd-case-setup` (A6: the QoI FO), `../cfd-experiment` (the run and its CFL retries), `../cfd-initial-mesh` (a
wrong mesh makes any verdict meaningless), `../cfd-mesh-independence` (the mesh study).

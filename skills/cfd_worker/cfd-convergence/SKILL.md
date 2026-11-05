---
name: cfd-convergence
description: >
  Decide WHEN a delegated CFD run is actually done, using a "QoI-plateau AND
  residual-floor" stopping rule. Identify the physical QoI(s) from the task
  (reattachment length via wallShearStress/Cf sign-change, force/force-coeffs,
  bulk-flow rate, probe values), register them as OpenFOAM FUNCTION OBJECTS so
  they are written every k steps, and treat endTime/step-cap as a GENEROUS SAFETY
  CAP not the target. CONVERGED iff BOTH the governing-field initial residuals sit
  below a field-appropriate floor AND the QoI's relative change over a trailing
  moving window is below tol (a genuine plateau). Reads the log / postProcessing
  tables off NERSC (hpc_slurm_command), composes cfd-stats' residual-plateau +
  QoI-drift math, and emits a stop / continue recommendation (never autonomous
  control) in the TEXT report. The cosolver delegates this when the task asks
  "is it converged?", "was endTime long enough?", "should we continue this run?",
  or "did the QoI plateau?".
triggers: ["/cfd-convergence", "is it converged?", "did the qoi plateau", "was endTime long enough", "should we continue this run", "stop the run?", "convergence verdict", "qoi plateau and residual floor"]
version: 1.0.0
---

# cfd-convergence — QoI-plateau AND residual-floor stopping decision

Own the **stopping decision** for the ONE delegated run: not "did residuals fall?" alone, but
"did the *physical quantity of interest* stop moving?" A steady solver can drive residuals to
`1e-6` on a geometrically wrong or trivial flow and still be worthless — the T1 periodic-hill
run did exactly that (silent flat-box mesh, residuals "converged" on a channel with no hill).
This skill registers the task's QoI as a function object, judges convergence on **BOTH** a
residual floor **AND** a genuine QoI plateau, and returns a **stop / continue** recommendation
to the cosolver. It executes no control action itself — the recommendation is the deliverable.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs; the rules most relevant here:

- **Issue-driven, never autonomous.** Judge convergence ONLY for the run the cosolver handed
  you, on the QoI the task named. Do NOT self-decide to score extra quantities, refine the mesh,
  extend a sweep, or launch a fresh study. If the task does not name the QoI (or it cannot be
  read from the case) or the tol/window/floor are unstated and undefaultable, return
  **NEEDS_INFO** to the cosolver — never guess a QoI or a threshold.
- **Report, don't publish.** The output is a **stop / continue recommendation** plus the
  residual + QoI numbers, returned as TEXT to the cosolver. You do NOT post to GitHub, you do NOT
  execute the continuation yourself unless the same delegation explicitly asks you to submit it,
  and you NEVER auto-invoke viz / interpret / paper.
- **Verify binaries at runtime.** `command -v <solver>`, `command -v postProcess`,
  `command -v wallShearStress` (function-object availability) via `hpc_slurm_command` before
  promising them. Do NOT hard-code that a solver, `postProcess`, or a function object exists.
- **Data comes from the NERSC-read log / postProcessing of the ONE run.** Pull it with the NERSC
  MCP (`hpc_slurm_command` `tail`/`cat` on `$SCRATCH/<case>/log.<solver>` and
  `$SCRATCH/<case>/postProcessing/<fo>/<time>/<file>`); never hand-write files at NERSC paths
  with local `file_editor`/`terminal`. Stage any new/edited dict (the function object, a raised
  cap) with `hpc_hpc_write_file` / `hpc_hpc_upload_file`.
- **Compose, don't duplicate math.** The residual-plateau and QoI-drift arithmetic (Patterns 1 & 2)
  is the **cfd_analyst's `cfd-stats`** (delegated by the cosolver, not a worker sibling anymore). For
  the worker's OWN convergence decision, the dual gate is now TWO mechanical checks — run **BOTH**:
  **`gate.sh converged`** (the QoI-plateau half: relative change < 2% over ≥5 samples) AND
  **`gate.sh residualfloor`** (the residual half: momentum + pressure Initial-residuals decayed ≥100× to
  a floor; a still-descending residual is WARNED, not failed — the binding plateau is the QoI's).
  CONVERGED requires both to PASS; a flat QoI whose residuals never dropped is NOT
  converged, and a low residual with a still-drifting QoI is NOT converged. This skill OWNS the
  *stopping decision* and the *honest verdict* built on top of those numbers — it does not re-derive
  the statistics.
- **Honest verdict.** Cap reached WITHOUT a QoI plateau ⇒ **NOT converged** — residual-floor
  alone is never success. A `FOAM FATAL ERROR`, `MPI_Abort`, segfault, missing `End` line, or
  `nan`/`inf` is a **failed** run, not a converged one — even if `sacct` says `COMPLETED`
  (T1: `simpleFoam` `MPI_Abort`ed in ~21 s and the job still showed `COMPLETED`; the QoI never
  existed). Report QoI drift / oscillation / residual-stall as they are.
- **The QoI FO is REQUIRED — never delete/disable it to dodge an error; FIX its syntax.** The QoI
  function object is the instrument that makes the (b) plateau gate *measurable*; without it the run
  regresses to residual-only, which is NOT a valid converged verdict. If the QoI FO FATALs, the fix is
  to **repair the offending line**, never to remove/comment-out the FO or strip its `libs`:
  a bare-word `libs (fieldFunctionObjects);` **and** a quoted-registry-name `libs ("fieldFunctionObjects");`
  are BOTH a FATAL IO error — the only correct form is the QUOTED shared-object FILENAME
  `libs ("libfieldFunctionObjects.so");` (`wallShearStress`/`yPlus`/`fieldAverage`/`surfaceFieldValue`;
  `forceCoeffs`/`forces` → `"libforces.so"`, `surfaces`/`probes`/`sets` → `"libsampling.so"`,
  `residuals`/`runTimeControl` → `"libutilityFunctionObjects.so"`). Other QoI-FO FATALs: point
  `patches(...)` at a real name from `constant/polyMesh/boundary`, or use a banana-trick-confirmed FO
  type. A run that reached "convergence" only after its QoI FO was deleted is reported as
  **NOT converged (QoI instrumentation removed)**, not CONVERGED. (This is the failure: to escape
  the libs FATAL the worker deleted the `wallShearStress` FO, silently dropping the QoI dual gate.)

## Overview

"Converged" is a two-part predicate, and residuals are only half of it:

- **(a) Residual floor** — the *initial* residuals of the governing fields have fallen below a
  field-appropriate floor and stopped changing (the `cfd-stats` Pattern-1 plateau). This says the
  *linear solve* is well-behaved. It does **not** say the *physics* is done.
- **(b) QoI plateau** — the physical quantity the task actually cares about (reattachment length,
  drag/lift coefficient, bulk mass-flow, a probe pressure) has stopped moving: its **relative
  change over a trailing moving window of the last M samples** is below `tol` (the `cfd-stats`
  Pattern-2 drift test, evaluated on a moving window rather than a single last-10% slice).

A run is **CONVERGED iff BOTH (a) AND (b)** hold. Residual-floor with a still-drifting QoI means
`endTime` was too short (continue). QoI-plateau with residuals stuck three orders up means the
plateau may be a numerical stall, not a solution (report the stall honestly, do not call it
converged). `endTime` / the step cap is a **generous safety envelope**, chosen so a healthy run
finishes *before* it — never the convergence target itself.

The mechanism that makes (b) trustworthy is a **function object**: OpenFOAM writes the QoI to
`postProcessing/<fo>/<time>/` every `writeInterval` steps, giving a dense history to plateau-test
— far better than reconstructing the QoI from a single final field. Where the solver supports a
`runTimeControl` early-stop condition for this QoI, prefer it (stop *at* the plateau); otherwise
set a generous cap, post-process the history off NERSC, and submit a **continuation** only if the
QoI has not yet plateaued.

## When to Use This Skill

Use it when the **delegated task requires a stopping / convergence verdict** on the run you (or a
prior invocation) executed:

- "**Is it converged?**" / "did the run reach steady state?" — residual floor **and** QoI plateau.
- "**Was `endTime` long enough?** / is the QoI still drifting?" — the QoI-plateau half, decides
  continue-vs-stop.
- "**Should we continue this run?** / how much longer?" — produce a stop/continue recommendation
  (and, if the delegation asks, the continuation sbatch).
- "**Register the QoI so we can watch it converge**" — add the function object before/for a run so
  the plateau test has data.
- Re-entry: "**collect / judge convergence for job `<id>`**" — a finished run whose history the
  cosolver wants judged.

Do NOT use it to decide *what to run next*, to pick a mesh (that is `cfd-mesh-independence`), to author a
case (`cfd-foamagent`), or to run a sweep (`cfd-experiment`). Depth and next-experiment choice are
the cosolver's call — you emit a recommendation, not a campaign.

## Inputs (from the delegated task)

- **One of:** `case_dir` (abs `$SCRATCH` path of the run to judge) OR `job_id` (re-entry on a
  finished/running job).
- `qoi` — the **named** physical quantity to converge on (e.g. reattachment length, `Cd`/`Cl`,
  bulk flow rate, probe-`p`). If unnamed and unreadable from the case, return **NEEDS_INFO**.
- `qoi_tol` — relative-change plateau tolerance over the window (default `0.01` = 1% for a
  steady-state judgment; `0.05` = 5% for exploratory). State the one you used.
- `window_M` — trailing moving-window length in QoI samples (default `max(5, N//10)`; require at
  least 5 real samples in-window or the verdict is invalid).
- `residual_floor` — per-field initial-residual floor (defaults below; state overrides).
- `endTime_cap` / `step_cap` — the generous safety cap (NOT the target). If the task hard-codes a
  suspiciously round cap as if it were the goal (T1: `endTime 3000` on a trivial flow), flag it.

If the QoI, or a tol/window/floor with no safe default, is missing → **return NEEDS_INFO** naming
exactly what you need. Do not fabricate a QoI, a threshold, or a reference.

## Field-appropriate residual floors (defaults — state any override)

Initial-residual floors for **(a)**; these are conventions, not laws — the task may override:

| Field(s) | Typical floor | Notes |
|---|---|---|
| `p` (pressure / `p_rgh`) | `1e-4` … `1e-5` | slowest to converge; the binding field for steady RANS |
| `U` (`Ux`,`Uy`,`Uz`) | `1e-5` … `1e-6` | momentum usually falls faster than `p` |
| `k`, `epsilon`, `omega`, `nuTilda` | `1e-4` … `1e-5` | turbulence fields; SA `nuTilda` can lag |
| energy `h`/`e`/`T` (if present) | `1e-5` … `1e-6` | compressible / buoyant cases |

Use the **loosest binding field** (usually `p`) as the gate. All governing fields the solver
actually solves must be below their floor AND plateaued (Pattern 1) — a single field stuck three
orders high is a residual stall, report it, do not average it away.

## Procedure

### Step 1 — Resolve the QoI + thresholds (or return NEEDS_INFO)

1. Read the delegated task. Extract the **named** QoI, the `case_dir`/`job_id`, and any
   task-supplied `qoi_tol` / `window_M` / `residual_floor` / cap. Do not substitute a different
   metric than the one named.
2. Map the QoI to how OpenFOAM produces it (see the table in Step 2). If the task names a QoI the
   case cannot produce (e.g. reattachment length on a mesh with no bottom wall — the T1 flat-box
   trap), that is a **hard stop**: the QoI is unmeasurable on this geometry → report it, return
   **NEEDS_INFO** / `failed`, never a fabricated length.
3. If the QoI is unnamed and unreadable, or a needed threshold has no safe default, return
   **NEEDS_INFO** listing exactly what's missing. Do not proceed on a guess.

### Step 2 — Register the QoI as a function object (so the plateau test has data)

The plateau test in **(b)** is only as good as its sampling. Register the QoI as an OpenFOAM
**function object** in `system/controlDict` (or `system/functionObjects/`) so it is written every
`writeInterval` (choose `writeInterval` fine enough for ≥ ~20 samples across the run). **Guard the
history against `purgeWrite`:** set `purgeWrite 0;` (or a value large enough to keep ≥20 writes) — a
`writeControl writeTime` FO under `purgeWrite 2` leaves only ~2 surviving samples, and Step 6 needs
**≥5 in-time samples** or the verdict is *invalid* (a real run stopped with only 2 reattachment
samples — the plateau could not be proven, only inferred from a frozen `U`). Prefer
`writeControl timeStep; writeInterval <~50>;` for the QoI FO so the history is dense regardless of the
field-write cadence. Stage the edit with `hpc_hpc_write_file` — **edit only inside the case dir**,
never hand-write at a NERSC path with local tooling.

| Named QoI | Function object | Emits → `postProcessing/…` | QoI extraction |
|---|---|---|---|
| Reattachment length (separated flow, periodic hill / BFS) | `wallShearStress` on the bottom `wall` | `wallShearStress/<t>/…` (τ_w field) or sampled `Cf` line | x where wall-`Cf`/`τ_wx` changes sign (flow reattaches) |
| Drag / lift / moment coefficient | `forceCoeffs` (or `forces`) | `forceCoeffs/<t>/forceCoeffs.dat` (OF-10 Foundation; ESI forks name it `coefficient.dat`) | `Cd`/`Cl`/`Cm` vs time — **parse by header, never by guessed position**: OF-10 Foundation order is `Time Cm Cd Cl Cl(f) Cl(r)` (Cm is col 1, Cd col 2 — the trap). Use `postprocess_lib.py forces <dir> <coeff>` / `extract_forces`; do NOT hand-parse |
| Bulk mass-flow / volumetric flow | `flowRatePatch` / `surfaceFieldValue` (patch integrate `phi`) | `<name>/<t>/surfaceFieldValue.dat` | integrated `phi` at outlet |
| Probe pressure / velocity | `probes` | `probes/<t>/p`, `.../U` | column per probe location |
| Field-average / min/max settling | `fieldAverage` / `volFieldValue` | `<name>/<t>/…` | the averaged/extremal value |

Reattachment-length function object (periodic hill / BFS bottom wall) — sample wall shear so the
sign change is directly readable, written densely:

```c
functions
{
    wallShearStress1
    {
        type            wallShearStress;
        libs            ("libfieldFunctionObjects.so");
        patches         (bottomWall);     // MUST be a real patch in constant/polyMesh/boundary
        writeControl    writeTime;        // or timeStep + writeInterval for a dense history
        writeInterval   1;
    }
    // sample wall Cf along the streamwise line to locate the sign change (reattachment x)
    sampleCf
    {
        type            surfaces;
        libs            ("libsampling.so");
        writeControl    writeTime;
        surfaceFormat   raw;
        fields          (wallShearStress);
        surfaces
        {
            bottom { type patch; patches (bottomWall); interpolate false; }
        }
    }
}
```

Force / drag coefficient (external aero) — writes `coefficient.dat` every step for a dense plateau:

```c
functions
{
    forceCoeffs1
    {
        type            forceCoeffs;
        libs            ("libforces.so");
        patches         (body);           // real patch name from constant/polyMesh/boundary
        rho             rhoInf;  rhoInf  1.0;   // incompressible: reference density
        magUInf         <Uinf>;  lRef    <L>;   Aref <A>;
        liftDir         (0 1 0); dragDir (1 0 0); CofR (0 0 0); pitchAxis (0 0 1);
        writeControl    timeStep;  writeInterval 1;
    }
}
```

Confirm every `patches(...)` name is a **real** patch in `constant/polyMesh/boundary`
(`hpc_slurm_command("cat $SCRATCH/<case>/constant/polyMesh/boundary")`) before staging — a
function object on a non-existent patch FATALs the run. If the QoI cannot be produced by any
function object on this case, say so; do not invent one.

### Step 3 — Set the cap as a GENEROUS SAFETY ENVELOPE (not the target)

**FIRST, DISCOVER the convergence behaviour — do not GUESS `endTime` (an expert measures it).** For the
first/obtained mesh, run an **exploratory stretch** and WATCH both signals together: the governing-field
**residual** history and the tracked **QoI drift** (write the QoI FO every ~50-100 steps). From that, learn
*at roughly which iteration this case settles* — residuals reaching their floor AND the QoI drift falling
below tol. That observed iteration count is what sizes the real run: set the cap generously ABOVE it (2-3x)
and let the early-stop halt at the plateau. Guessing a round `endTime` up front is the recurring error — a
case can need a few thousand or tens of thousands of iterations depending on mesh/model/flow, and only a
short discovery run tells you which. If the exploratory run is still drifting at its end, EXTEND and re-look;
never declare converged on an unexplored guess.

`endTime` / the outer iteration cap is a *safety net*, sized so a healthy run plateaus **before**
it. Prefer an early-stop trigger where the solver supports one; else set a generous cap and decide
continue/stop post-hoc.

- **Preferred — runtime early-stop.** Add a `runTimeControl` function object that watches the
  registered QoI FO and **ends the run** when the QoI stops moving, so the solver halts *at* the
  plateau instead of grinding to the cap. The `satisfiedAction` must be `end` (not `setTrigger`):
  `setTrigger` only flips a trigger index that nothing consumes, so the run would continue to
  `endTime` anyway — `end` is what actually stops the solver.

  ```c
  functions
  {
      stopAtPlateau
      {
          type            runTimeControl;
          libs            ("libutilityFunctionObjects.so");
          conditions
          {
              qoiSteady
              {
                  // 'average' watches the moving mean of a FO output field;
                  // its required keys (functionObject/fields/tolerance/window)
                  // differ from other condition classes such as 'equationMaxIter'
                  // or 'minMax' — those are NOT drop-in swaps under this block.
                  // Pick the condition class that matches THIS QoI, and only if
                  // the solver/version supports a runTimeControl condition for it.
                  type            average;
                  functionObject  forceCoeffs1; // the registered QoI FO above
                  fields          (Cd);
                  tolerance       0.001;        // matched to qoi_tol
                  window          50;           // steps in the moving window
              }
          }
          satisfiedAction end;   // END the run at the plateau — NOT setTrigger
      }
  }
  ```
  Not every solver/version honors every condition (or `runTimeControl` at all) — **verify at
  runtime** (`command -v` / a short probe run) and fall back gracefully to the generous-cap mode
  below if the condition is unsupported.

- **Fallback — generous cap + post-hoc verdict.** Set `endTime`/`stopAt endTime` to a value
  comfortably above where you expect the plateau (do NOT copy a hard-coded round number as if it
  were the goal — T1's `endTime 3000` was judged as the target on a trivial flow). After the run,
  post-process the QoI history off NERSC and, if not yet plateaued, submit a **continuation**
  (`startFrom latestTime`, raised `endTime`) — a fresh short extension, not an open-ended loop.

State in the report which mode you used and what the cap was.

### Step 4 — Fetch the residual + QoI history off NERSC

Pull the text with the NERSC MCP; save to scratch files for the `cfd-stats` snippets. Redirect the
benign cray-mpich reload notice so it is not misread as an error:

```bash
# residual history (governing-field Final residuals per Time)
hpc_slurm_command("tail -n +1 $SCRATCH/<case>/log.<solver> 2>/dev/null")
# QoI history (dense function-object table; OF-10 Foundation file is forceCoeffs.dat, cols: Time Cm Cd Cl Cl(f) Cl(r))
hpc_slurm_command("cat $SCRATCH/<case>/postProcessing/forceCoeffs1/*/forceCoeffs.dat 2>/dev/null")
# reattachment: the sampled wall-Cf line(s) at the latest write time
hpc_slurm_command("ls -1 $SCRATCH/<case>/postProcessing/sampleCf 2>/dev/null | sort -g | tail -1")
```

If a module-load probe is part of the fetch, redirect stderr so the harmless
"module cray-mpich ... reloaded with a version change" notice does not get treated as a failure
(the NERSC `hpc_slurm_command` path can misread that benign stderr as an error).

### Step 5 — Test (a) residual floor  [Pattern 1 residual-plateau math — the cfd_analyst's cfd-stats]

Apply the **Pattern 1 (residual plateau)** test on `log.<solver>` for every governing field the
solver actually solves. Then apply the **floor** on top of the plateau: a field is "at floor" iff
its final initial-residual `< residual_floor[field]` (Step defaults) AND its last-10% spread is
`< 5%` (Pattern-1 plateau). Require **all** solved fields at floor; the binding field is usually
`p`. Fewer than 50 residual samples ⇒ Pattern 1 says "too few samples" ⇒ residual verdict is
**invalid**, not a pass.

`residual_floor_ok = all(field.final < floor[field] and field.plateau for field in solved_fields)`

**Plateau ABOVE an over-tight `residualControl` target (the "grinds to the cap, no converged message"
case).** If a solved field has *plateaued* (last-10% spread `< 5%`) but its final initial-residual sits
**above the case's `residualControl` target** — e.g. `p` flat at `~1.2e-5` while `residualControl` asks
`1e-6` — the solver runs to `endTime` and **never prints its own "SIMPLE solution converged" line**.
This is usually **not** a stall; it means `residualControl` was set *tighter than the physically
achievable floor* (the incompressible SIMPLE `p`-residual commonly floors at `1e-5…1e-6`). Distinguish:

- Plateau is **at/below the field-appropriate default floor** (table above) **and the QoI plateau
  (Step 6) is also confirmed** → **effectively converged**; recommend **stop**, and note
  `residualControl` was set below the achievable floor (or recommend relaxing it to the plateau so a
  healthy run early-stops next time). Do NOT read the missing "converged" message as non-convergence —
  but residual-at-floor **never** converges on its own; the QoI gate (Step 6) still binds.
- Plateau is **orders above** the default floor → a **real residual stall** — recommend a relaxation /
  scheme fix, not more time.

Cheap detector: `grep -c "solution converged" log.<solver>` → **0 hits together with the run reaching
`endTime`/the iteration cap and a flat residual** is the signature of an over-tight `residualControl`
target, *not* necessarily non-convergence — confirm via the QoI plateau (Step 6), never on the residual
message alone. (Note: `p` at `1.2e-5` passes the default `1e-4…1e-5` floor above, so this mismatch is
silent unless you compare the *final residual to the case's own `residualControl` target*.)

### Step 6 — Test (b) QoI plateau over a trailing moving window  [Pattern 2 QoI-drift math — the cfd_analyst's cfd-stats]

Apply the **Pattern 2 (QoI drift)** test to the dense QoI history (Step 4), but evaluate it on a
**trailing moving window of the last `window_M` samples** rather than a fixed last-10% slice, so a
long generous cap doesn't dilute a late transient:

```python
import numpy as np, json
# qoi.dat: whitespace-delimited; first col = time, target col = the named QoI (state which col)
data = np.loadtxt("<QOI_TABLE>")          # NERSC-fetched postProcessing table
t = data[:, 0]; q = data[:, <QOI_COL>]    # e.g. Cd column; NEVER guess the column silently
N = len(q)
M = max(5, min(int("<window_M>"), N))     # trailing window; require >= 5 real in-window samples
if N < 5:
    print(json.dumps({"qoi_plateau": False, "reason": "too few QoI samples", "n_samples": int(N)}))
    raise SystemExit
win = q[-M:]; tw = t[-M:]
# Temporal-span guard: >=5 samples is necessary but NOT sufficient. If those samples are crammed into
# a sliver of run-time (sparse writing) or land on one phase of a limit cycle, a real oscillation reads
# as "flat". Require the window to cover a meaningful stretch of the run before trusting the plateau.
run_span = float(t[-1] - t[0]); win_span = float(tw[-1] - tw[0])
if run_span > 0 and win_span < 0.10 * run_span:
    print(json.dumps({"qoi_plateau": False, "reason": "window spans too little run-time (sparse sampling)",
                      "win_span": win_span, "run_span": run_span}))
    raise SystemExit
scale = np.mean(np.abs(win)) + 1e-30
rel_change = (np.max(win) - np.min(win)) / scale        # window spread (oscillation-aware)
drift      = (win[-1] - win[0]) / scale                 # net directional drift across the window
tol = float("<qoi_tol>")                                # default 0.01 steady, 0.05 exploratory
print(json.dumps({
    "qoi": "<qoi_name>", "window_M": int(M), "n_samples": int(N),
    "qoi_last": float(win[-1]), "window_rel_spread": float(rel_change),
    "window_drift": float(drift),
    "qoi_plateau": bool(rel_change < tol and abs(drift) < tol),
}, indent=2))
```

Notes: report **both** the window spread (catches oscillation the net-drift alone misses) and the
net drift (catches slow monotone creep); the QoI has plateaued iff **both** are `< tol`. For
reattachment length, first reduce the sampled wall-`Cf` line to a scalar-per-time (x of the
sign change), then plateau-test that scalar series. `n_samples < 5` in-window ⇒ **invalid**, not a
plateau (write `qoi_plateau_failed.json` or state it) — never a fake plateau. **≥5 samples is necessary
but NOT sufficient:** the window must also span ≥ ~10% of the run (the temporal guard above), and for an
**oscillatory / vortex-shedding** flow the QoI FO must write often enough to resolve the oscillation
period (≥ ~10 samples/period) — a sparse write that lands on one phase makes a live limit cycle read as
a plateau. If the QoI is a solver-**averaged** quantity (e.g. a `forceCoeffs` running mean), confirm the
*instantaneous* signal is settled too, not just its filtered envelope.

### Step 6b — UNSTEADY runs: judge STATIONARITY, not a plateau (+ a conservation check)

Steps 5–6 assume a **steady** solve whose QoI settles to a fixed plateau. An **unsteady** run
(`pimpleFoam`/`pisoFoam`, LES/DES, vortex shedding, any flow with a limit cycle) NEVER plateaus — the
QoI oscillates forever, and forcing the plateau test on it either falsely fails a converged run or, worse,
a sparse write lands on one phase and a live oscillation reads as "flat." For an unsteady run "converged"
means **statistically STATIONARY**: a flat mean under its own fluctuation, transient removed, time-averaged
with an honest error bar. Route mechanically — if the tail of the QoI **oscillates** (its spread ≫ its net
drift) the run is unsteady; use the stationarity gate instead of `converged`:

```bash
# unsteady convergence = stationarity of the tracked coefficient (Cd/Cl/…) from the run's own forceCoeffs history
gate.sh stationary <case_dir> <coeff>     # coeff = Cd|Cl|Cm (default Cd); flat_tol default 0.02
```

`stationary` (postprocess_lib `assess_stationarity`) removes the transient (reverse-SEM), tests **trend
vs. noise** (`drift/noise`: a limit cycle with a flat mean is DONE; a monotone creep of the *same
amplitude* is NOT — a pure amplitude test cannot tell them apart, this does), and returns the
**autocorrelation-corrected time-average ± 95 % CI** over `N_eff` independent samples. Map the verdict:

| verdict | meaning | recommendation |
|---|---|---|
| `STATIONARY_CONVERGED` | flat mean, CI tight | **stop**; report the **time-average + amplitude**, NEVER the last instantaneous value |
| `STATIONARY_BUT_IMPRECISE` | stationary, CI wide | average **more periods** to tighten the CI, then report |
| `STILL_DRIFTING` | mean trend exceeds its noise | **continue** (`startFrom latestTime`, raise `endTime`) — the unsteady twin of "endTime too short" |
| `NEED_MORE_DATA` | too few periods / transient still in-window / too-sparse writes | extend `endTime` and/or write the QoI denser (≥10 samples/period, ≥8 periods); do not report a value yet |

**Conservation (through-flow only).** For an OPEN-boundary flow (inlet→outlet), also confirm mass is
conserved — a run can be "converged" yet leak mass through a mis-set BC:

```bash
gate.sh conservation <case_dir>           # (1) solver continuity 'sum local' bounded; (2) inlet mass flux ≈ outlet
```

Leg (2) needs a flux FO — register `patchFlowRate` (or a `surfaceFieldValue` `sum(phi)`) on inlet **and**
outlet so the gate can check `|in+out|/throughput` (register it in Step 2 alongside the QoI FO). It is
**N/A for periodic / closed domains** (no open boundaries) — the gate says so and does not fail them.

### Step 7 — Combine into the honest verdict

```
STEADY:    CONVERGED  iff  residual_floor_ok (Step 5)  AND  qoi_plateau (Step 6)
UNSTEADY:  CONVERGED  iff  residual_floor_ok (Step 5)  AND  gate.sh stationary = STATIONARY_* (Step 6b)
           (+ gate.sh conservation PASS for a through-flow domain)
```

Decision matrix — state the case that applies and the recommendation:

| residual floor | QoI plateau | Verdict | Recommendation to cosolver |
|---|---|---|---|
| ok | ok | **CONVERGED** | stop; report the QoI value + its window drift |
| ok | drifting | **NOT converged** (`endTime` too short) | **continue** (`startFrom latestTime`, raise cap by ~1.5–2×) |
| plateaued just above an over-tight `residualControl` target, but at/below the default floor | ok | **CONVERGED** (target set too tight) | stop; note `residualControl` was below the achievable floor (or relax it) — the missing "solution converged" line + full-cap is the signature, not a failure |
| stuck orders above floor | ok | **NOT converged** (residual stall) | report the stall honestly; likely needs relaxation / scheme fix (a `cfd-experiment`/cosolver call), not more time |
| stuck | drifting | **NOT converged** | continue or fix; report both symptoms |
| cap reached, either half not met | — | **NOT converged** | residual-floor alone is NOT success — recommend continue or investigate |
| FATAL / `MPI_Abort` / segfault / missing `End` / `nan`/`inf` | — | **FAILED** | not a convergence question — report the run failed even if `sacct` says `COMPLETED` |

Honesty gates (non-negotiable):
- **Cap reached without a QoI plateau ⇒ NOT converged.** Residuals at floor do not rescue it.
- **A run that FATALed / `MPI_Abort`ed / segfaulted / has no `End` line is FAILED**, regardless of
  the `sacct` state — first confirm the solver log ends with `End` and contains no FATAL before you
  even compute a plateau (T1: 21 s `MPI_Abort`, `sacct` `COMPLETED`, zero QoI). Do not report a
  plateau for a run that never produced a valid QoI.
- **Report drift / oscillation / stall as measured** — show the window spread, the net drift, and
  the per-field final residuals; never round an oscillating QoI up to "converged."

### Step 8 — If NOT converged: recommend (or, if delegated, submit) a continuation

When (b) is unmet but the run is otherwise healthy (log ends `End`, no FATAL), the fix is more
integration time, not a restart:

1. Edit **only** `<case_dir>/system/controlDict` via `hpc_hpc_write_file`:
   `startFrom latestTime;` and raise `endTime` by ~1.5–2× (a bounded extension, not open-ended).
   Keep physics, schemes, and the function objects unchanged so the QoI history is continuous.
2. Re-submit **parallel on Perlmutter** with the **identity invariant**
   `numberOfSubdomains == --ntasks == srun -n N` and the cray-mpich recipe (use the CFS m4756
   OpenFOAM bashrc — the same path `cfd-code-modify` uses verbatim):

   > **⚠️ Site-specific glue** (`#SBATCH` account/partition/constraint/qos, module loads, the
   > OpenFOAM-source line, and the MPI launcher `srun` vs `mpirun`) comes from skill `cfd-hpc-site` for
   > the **ACTIVE** cluster — the Perlmutter lines below (`-A m4756`, `PrgEnv-gnu cray-mpich`, the CFS
   > `m4756` bashrc, `srun -n <N>`) are **ONE example**; do NOT hardcode them on an Anvil/Kestrel run.

   ```bash
   #SBATCH -A m4756
   module load PrgEnv-gnu cray-mpich/8.1.30
   source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc
   export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH
   command -v <solver> >/dev/null || { echo "MISSING <solver>"; exit 3; }
   # continuation: mesh already decomposed; do NOT re-decompose over existing processor dirs
   srun -n <N> <solver> -parallel 2>&1 | tee -a log.<solver>
   reconstructPar -latestTime 2>&1 | tee log.reconstructPar
   ```
   Size `N` to the mesh at ~10k cells/rank (per ../cfd-efficient-parallel), with a **serial floor**: a mesh with fewer cells
   than ~one rank's worth (below ~20k cells) runs **serial** — `N = 1`, do NOT `decomposePar`. Do
   NOT over-allocate (T1 asked 256 cores / 8 ranks for a ~16k-cell mesh; at ~10k cells/rank (per ../cfd-efficient-parallel) a
   16k-cell mesh is below the serial floor ⇒ run it serial, not 8 ranks and certainly not 256
   cores).
3. Capture the new **`job_id`**; re-run Steps 4–7 when it finishes. Only submit the continuation
   yourself if the delegation asked you to "continue the run"; otherwise **recommend** it and return
   the job to the cosolver. Never open an unbounded resubmit loop — one bounded extension per call.

### Step 9 — Assemble the TEXT report

Return a concise report to the cosolver:

- `verdict` — `CONVERGED | NOT_CONVERGED | FAILED | NEEDS_INFO`, with the **decision-matrix row**.
- `recommendation` — `stop | continue (raise endTime to X) | investigate (residual stall) | fix`.
- **QoI** — name, latest value + units, `window_M`, `window_rel_spread`, `window_drift`, `qoi_tol`,
  `n_samples`, and its `postProcessing` source path (cited, never invented).
- **Residuals** — per governing field: final initial-residual, its floor, plateau yes/no.
- `endTime_cap` (and whether it was hit), which stop-mode was used (runtime trigger vs post-hoc).
- **`job_id`** — always, for stateless re-entry ("collect / judge convergence for job `<id>`").
- On FAILED: the FATAL / `MPI_Abort` block + `log.<solver>` tail, and the note that `sacct` may
  falsely show `COMPLETED`.

Stop there — the cosolver posts to GitHub and decides the next step. Do NOT auto-invoke
viz / interpret / paper, and do NOT chain into `cfd-experiment`.

## Re-entry: "judge convergence for job `<id>`"

1. `hpc_slurm_status` on the `job_id` — confirm it finished (and note if `sacct` says `COMPLETED`
   so you can cross-check against the actual solver log, per the T1 false-COMPLETED trap).
2. Locate the `case_dir` from the job's staging path; **first** confirm `log.<solver>` ends with
   `End` and has no FATAL / `MPI_Abort` (Step 7 honesty gate) before computing any plateau.
3. Run Steps 4–7 (fetch → residual floor → QoI plateau → verdict) and Step 8 if a continuation is
   warranted. Return the Step-9 report with the same `job_id`. Continuity is the job_id + the
   GitHub issue — never an on-disk `state.json` / checkpoint.

## Anti-hallucination + honesty rules (verbatim — non-negotiable)

- **Never invent data.** Cite the real `postProcessing` path / log path / reference. Never fabricate
  a QoI value, a plateau, a residual, a reattachment length, or mesh coordinates. If a value can't be
  obtained, say so (or write `qoi_plateau_failed.json` / `residual_floor_failed.json`) — never a fake
  number.
- **Residual-floor alone is NOT convergence.** The verdict requires the QoI plateau too. A cap
  reached without the plateau is **NOT converged**, full stop.
- **QoI FO removed/disabled ⇒ NOT converged.** Never delete, comment-out, or strip the `libs`/
  `writeControl` from the QoI function object to escape a FATAL — that discards the (b) gate. Repair the
  FO's syntax instead (quoted `.so` filename, real patch name, valid FO type). If the QoI FO is absent
  from the run that produced the result, the plateau is unmeasured ⇒ report **NOT converged (QoI
  instrumentation missing)**, never CONVERGED.
- **Bounded, verified-different resubmits — no churn.** ≤ 3 solve submissions per case; a job array is
  ONE submission (do not re-fire the whole array to chase one task's FATAL). Before any resubmit, name
  the root cause, change the exact line, and **re-read that line back off NERSC** to confirm it changed
  — an unchanged line or an unnamed difference is a blind retry (a BUG). The conversation has a hard
  ~1-hour wall: diagnose the root cause once and apply the known fix rather than blind-retrying into the
  timeout; if still failing or low on budget, **STOP and return the diagnosis + `job_id` + log paths**
  as the report rather than churning (~16 resubmits exhausted the 1-hour limit before any
  Cf/plot/report was produced).
- **Honest status.** A `FOAM FATAL ERROR`, `MPI_Abort`, segfault, missing `End` line, or `nan`/`inf`
  is a **failed** run — even if `sacct` shows `COMPLETED`. Confirm the solver log before any plateau
  claim; a run that never produced a valid QoI has no convergence to report.
- **Below-threshold samples ⇒ invalid.** `< 50` residual samples (Pattern 1) or `< 5` in-window QoI
  samples (Pattern 2) ⇒ the verdict is invalid, not a pass.
- **Identity invariant + right-sized allocation with a serial floor.**
  `numberOfSubdomains == --ntasks == srun -n N`; size ranks to the mesh at ~10k cells/rank (per ../cfd-efficient-parallel), and
  below ~one rank's worth of cells (~20k) run **serial** (`N = 1`, no `decomposePar`) — never
  over-allocate a tiny mesh.
- **Edit only inside the case dir**, only `controlDict` / the function-object dicts, via
  `hpc_hpc_write_file` / `hpc_hpc_upload_file` — never hand-write NERSC paths with local
  `file_editor`/`terminal`, never touch `polyMesh`, never edit outside the case.
- **Recommend, don't autonomously control.** The stop/continue decision is a recommendation in the
  report; execute a continuation only when the delegation explicitly asks, and only as one bounded
  extension.
- **Headless viz only** (`xvfb` / `OFF_SCREEN`) if a convergence-history plot is produced.

## Cross-links

- `../cfd-worker-workflow/SKILL.md` and your system prompt — the operating contract.
- the cfd_analyst's **cfd-stats** (via the cosolver) — the residual-plateau (Pattern 1) + QoI-drift
  (Pattern 2) math this skill composes; also the two-extractor agreement smell test for the QoI. The
  worker's own authoritative convergence bar is **`gate.sh converged`**.
- `../cfd-experiment/SKILL.md` — run the case / submit the (continuation) job / sweep; CFL retries.
- `../cfd-foamagent/SKILL.md` — author the case + the `End`/FATAL success criteria.
- `../cfd-initial-mesh/SKILL.md` — mesh-first (a wrong mesh makes any convergence verdict
  meaningless — the T1 flat-box trap).
- `../cfd-mesh-independence/SKILL.md` + the cfd_analyst's cfd-interpret / cfd-viz (via the cosolver) — mesh
  study / physics read / figures, invoked by the **cosolver**, not auto-chained from here.
## The THIRD outcome: quasi-steady / quasi-periodic (residuals plateau HIGH, QoI decides)
Some physically-valid solutions (e.g. a strong anisotropy correction at full strength) never reach the
steady residual floor: residuals plateau (p ~0.4–0.5 initial residual) while the flow is bounded and
healthy. Do NOT misclassify this as "not converged" or force it to a floor it cannot reach. The QoI decides:
- **QoI locked** (tight plateau over the last ~2000 iters) → QUASI-STEADY: report the plateau value,
  state the window.
- **QoI oscillating** (e.g. reattachment breathing over a range) → QUASI-PERIODIC: report the
  **windowed mean ± scatter** over several hundred+ iterations; a single-snapshot "steady value" claim
  is INVALID for this state.
Both are honest, reportable outcomes (observed live: a corrected-model run steady at reatt 5.77 with
p-residual plateaued ~0.5; and a full-strength variant oscillating 4.7–8.2 → windowed 6.97±1.36).

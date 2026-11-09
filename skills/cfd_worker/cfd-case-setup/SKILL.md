---
name: cfd-case-setup
description: >
  Make a delegated OpenFOAM-10 case PHYSICALLY COMPLETE + CORRECT before it burns a full cluster job: a
  physics->settings framework (solver, required fields, BC-per-patch, sources, pRefCell, meanVelocityForce, QoI
  function objects, numerics, properties). Author with FoamAgent plan + input_writer, prove it with YOUR parallel run
  on the cluster, and use FoamAgent review -> apply_fixes ONLY to repair a run that FAILED. Route what authoring can't
  cover (acquired mesh + OF-10 cyclic repair, HPC sizing, y+/wall-function, convergence-on-QoI) to the sibling skills.
  Ends at a COMPLETENESS GATE (a 1-step dry-run on the cluster) that refuses to submit a case with known FATALs;
  returns a TEXT report. The cosolver delegates this to make a case runnable / physically complete from a physics
  description before the full solve — ~90% of standard RANS + common LES external/internal cases.
triggers: ["/cfd-case-setup", "set up the case", "make the case runnable", "complete the case setup", "physics to settings", "which solver / fields / BCs", "case completeness", "is the case set up correctly", "case setup gate"]
source: https://github.com/csml-rpi/AI-CFD-Scientist  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-case-setup — make the OpenFOAM-10 case physically complete + correct, then gate it

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

> **First, the decision layer.** Consult **`cfd-physics-modeling`** (the case-free "which solver / model / y+ /
> schemes / BC families, and why" procedure + its Do-NOTs) to CHOOSE or VERIFY solver + turbulence model + y+ +
> schemes + BCs before wiring the dicts — especially in MODE C (build-from-scratch) or when the plan is thin. It
> does not override a complete plan; it checks the setup against a case-free procedure, so a novel case is
> handled by DECISION, not by copying another case.

Own the **"is this case actually set up right?"** question for the ONE delegated case: the right
**solver** for the physics, **every field** the solver+turbulence model needs, a **boundary
condition on every patch in every field**, the **sources/constraints** a periodic or buoyant or
rotating case needs, a **pressure reference** where the domain is closed, the **function objects**
that produce the task's QoI, **numerics** matched to the regime, and the **physical properties** —
all verified against OpenFOAM-10's actual dictionary syntax. FoamAgent's **plan -> input_writer**
authors the case; **YOU run it parallel on Perlmutter** to prove it; FoamAgent's **review ->
apply_fixes** loop repairs the case ONLY when a run FAILED (per the cfd_worker system prompt). The
cfd_worker LLM then **routes** whatever authoring cannot cover (the acquired real mesh + OF-10 cyclic
repair, the HPC parallel run, y+/wall-function mismatch, convergence-on-QoI) to the sibling skills.
The case leaves this skill only through a **completeness gate** — a NERSC 1-step dry-run — that
refuses to spend a full Perlmutter job on a case with known FATALs.

This is the systematic framework the T1 periodic-hill run lacked: FoamAgent handed back a flat
## FIRST: ask the MESH what the setup requires — do not decide it by eye

```
python3 <this skill>/case_lib.py topology <case_dir>
```

Returns, from `constant/polyMesh/boundary` alone: whether the domain is **closed** (no inlet/outlet patch),
its **cyclic pairs**, whether it therefore needs a **pressure reference** and a **driving force**, whether the
case currently declares them, and any cyclic patch that is unmatched or missing its separation vector. Exit
code is non-zero when the case does not satisfy what its own topology requires.

Two reasons this is a command and not a judgement:

* A closed domain with no pressure reference FATALs on the pressure equation. That is the **cheap** failure —
  it fails loudly and immediately.
* A periodic domain with nothing driving it **does not fail**. It converges to an under-driven flow that
  passes every numerical check while answering the wrong operating point. That is the expensive one, because
  the result looks finished. After the run, compare the ACHIEVED bulk velocity against the intended one.

Run it before authoring, and again after, before you submit.

blockMesh with **no `pRefCell` and no `meanVelocityForce`** — a closed/periodic `simpleFoam` case
that either FATALs (`Unable to set reference cell for field p`) or runs a trivial no-drive flow. The
1-step dry-run gate (Part B, Step 12) catches the missing `pRefCell` before a full job is spent; the
mesh half (Part A4/A5 + `../cfd-initial-mesh`) is what the LLM routes.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs. The rules that bind THIS skill:

- **Issue-driven, never autonomous.** Set up ONLY the case the delegated task describes. Do NOT
  decide follow-up cases, do NOT start a sweep, do NOT auto-invoke mesh/viz/interpret/convergence
  afterward, do NOT "continue automatically." If the physics, geometry, mesh source, solver family,
  Re, BCs, or the QoI are missing or ambiguous and cannot be safely inferred, return **NEEDS_INFO**
  to the cosolver naming exactly what's missing — never guess a solver, a BC, or a constant.
- **Tools = FoamAgent MCP + NERSC SFAPI MCP only.** The authoring + self-correcting engine is the
  six FoamAgent tools — `foam_agent_plan`, `foam_agent_input_writer`, `foam_agent_run`,
  `foam_agent_review`, `foam_agent_apply_fixes`, `foam_agent_visualization`. **Authoring is
  `foam_agent_plan` + `foam_agent_input_writer`; the run is YOURS on Perlmutter — do NOT use
  `foam_agent_run` as the primary run** (it runs the case *serially inside the FoamAgent container*,
  which the system prompt forbids as the run path); `foam_agent_review` / `foam_agent_apply_fixes`
  are for repairing a case whose run FAILED, then re-stage + re-run. Staging + any run on NERSC is
  `hpc_hpc_write_file` (write case files + sbatch under the absolute scratch path from `hpc_hpc_user_info`; a file
  tool never expands `$SCRATCH`), `hpc_hpc_upload_file` /
  `hpc_hpc_download_file`, `hpc_slurm_submit`, `hpc_slurm_status`, `hpc_slurm_command`
  (probes, `command -v`, log tails). There is NO local `./Allrun`, `subprocess.run`, LangGraph, or
  native Read/Write/Bash-on-local for the run; `file_editor`/`terminal` hit the LOCAL machine, not
  NERSC — never hand-write a NERSC path with them, and never hand-write `polyMesh`.
- **Parallel on the active cluster is the default** for any solve submitted from here, sized per
  `../cfd-efficient-parallel` (~10k cells/rank, **SERIAL floor below ~20k cells**, never
  over-request), with the identity invariant **`numberOfSubdomains == --ntasks == launcher -n N`**
  verbatim. The MPI launcher + module/OpenFOAM-source recipe (Step 9) come from skill `cfd-hpc-site`
  for the ACTIVE cluster — `srun` + cray-mpich is the Perlmutter example; Anvil/Kestrel use `mpirun`.
  A 1-step dry-run (endTime = startTime + deltaT) is the only run this skill submits itself; the full
  solve is `../cfd-experiment`'s job.
- **Verify binaries / BC-types / FO-names / solver-names at runtime.** `command -v <solver>`,
  `command -v checkMesh`, `command -v decomposePar` before promising them; the **"banana trick"**
  (feed an invalid BC/FO/model type and read OpenFOAM's printed "Valid options are: ..." list) to
  confirm a name; the closest `$FOAM_TUTORIALS` case as the ground-truth template. Anti-hallucination
  is load-bearing: **never invent a BC, function-object, source, model, or solver name** — find it.
- **Report, don't publish.** Return a concise TEXT report (solver + why, field/BC completeness,
  sources/pRef, QoI FOs, dry-run/gate verdict, and any routed-out items) to the cosolver. You do NOT
  post to GitHub (the cosolver does) and you NEVER auto-chain to a downstream skill. If a Slurm
  dry-run ran, return its **`job_id`** for stateless re-entry.

## Overview

"Set up correctly" is a checklist the case must satisfy **before** a full solve, and it has two
intertwined halves:

- **A) WHAT the case needs** — the physics->settings decision framework: pick the solver, enumerate
  the required fields, put a BC on every (patch × field), add the driving source / pressure reference
  the topology demands, register the QoI function objects, choose numerics for the regime, and set the
  physical properties. Sections A1–A8 are concise decision tables + OF-10-verified snippets + the
  gotchas that crash a run.
- **B) HOW to build + correct it** — the FoamAgent × skills × LLM loop. Author the case with
  FoamAgent's **plan -> input_writer** (RAG-grounded in Foundation OpenFOAM-10 tutorials), stage it to
  `$SCRATCH`, and **prove it with YOUR own NERSC run** — a cheap 1-step dry-run is the primary gate.
  Only if that run FAILS do you drive FoamAgent's **review -> apply_fixes** on the failed logs to
  repair generic OpenFOAM errors (BC mismatch, undefined keyword, wrong entry), then re-stage + re-run.
  The LLM **routes** what authoring cannot cover to the skills / known gotchas, and the **completeness
  gate** (Step 12) refuses to submit a case with any unresolved FATAL.

Together, FoamAgent (authors + repairs generic setup) + these skills (add the mesh/HPC/physics
gotchas authoring can't see) + the LLM (routes each failure to the right one) correctly set up
~90% of standard incompressible/compressible RANS + common external/internal LES cases. This skill
does **not** acquire the mesh (`../cfd-initial-mesh`), compile a custom model (`../cfd-code-modify`),
judge convergence (`../cfd-convergence`), or run the sweep (`../cfd-experiment`) — it makes the case
*correct and complete*, then hands the runnable case to those skills the cosolver drives.

## When to Use This Skill

Use when the delegated task needs a case made **physically complete and runnable** from a physics
description, before the full solve:

- The task describes physics + geometry + solver family in prose and it must become a case with
  correct fields/BCs/sources/numerics ("set up a steady RANS periodic-hill at Re=5600 with kOmegaSST
  and report reattachment length").
- A prior run FATALed on a **setup** error (missing `pRefCell`, a patch with no `boundaryField`, a
  BC type OpenFOAM rejected, a driving source missing on a periodic case) and the cosolver wants the
  case *made correct* before re-running.
- The cosolver asks "is this case set up right / what does it still need before we run it?"

Do NOT use it to acquire/geometry-prove a mesh (`../cfd-initial-mesh`), to author only the requirement
paragraph (`../cfd-requirements`), to compile a custom `.so` (`../cfd-code-modify`), to right-size the
decomposition (`../cfd-efficient-parallel`), to run one case or a sweep (`../cfd-experiment`), or to
judge convergence (`../cfd-convergence`). This skill is the *setup-correctness* layer that feeds them.
If the physics is under-specified, that is `../cfd-requirements`; if you cannot proceed, **NEEDS_INFO**.

## Inputs (from the delegated task)

- `user_requirement` (required) — the physics/geometry/solver description of the case.
- `case_dir` (required) — case name / relative path under the run's `$SCRATCH` case root.
- `mesh` (optional) — a mesh already acquired/geometry-proven by `../cfd-initial-mesh` (its staged
  `constant/polyMesh` + the real patch inventory). If absent and the geometry is non-trivial, route
  meshing OUT to `../cfd-initial-mesh` first (Step 10) — do not let FoamAgent flat-box it.
- `qoi` (optional) — the named quantity the task wants (reattachment length, Cd/Cl, bulk flow,
  probe-p). It decides which function objects A6 registers.
- `y_plus_target` (optional) — decides wall-function vs wall-resolved (A3); infer from the turbulence
  approach if unstated (wall-function RANS ≈ 30–300; low-Re / resolved ≈ y+ ≲ 1).

If `user_requirement` or `case_dir` is missing → **NEEDS_INFO**.

---

## THE ONE ERROR-RECOVERY DISCIPLINE (covers the whole class of OF-version-syntax failures)

You author with **FoamAgent + the verified snippets in this skill** — that is the primary path; do NOT
pre-grep the whole install or re-author from tutorials (FoamAgent's generated case IS your starting
point). The failures come later, when a specific entry is version-wrong. When a **setup FATAL** appears
(`Unknown fvModel X`, `keyword Y is undefined`, `wrong token type`, `unknown patch/BC type`, cyclic
transform, etc.), apply this discipline to the **ONE failing element** — never a rewrite:

1. **DISCOVER the correct version-specific syntax from the install itself — do not guess or invent.**
   - `grep -rl '<feature>' $FOAM_TUTORIALS` → open the matching case and **copy its exact block AND its
     file location** (the path tells you the category: `.../system/fvConstraints/…` vs `…/fvModels/…` vs
     a `0/<field>` BC). This is how `meanVelocityForce` is resolved in one step (→ `ductSecondaryFlow/
     system/fvConstraints`).
   - Not in a tutorial? `find $FOAM_SRC -iname '*<feature>*'` — the source path gives the category
     (`src/fvConstraints/…` = an fvConstraint), and the **banana trick** (Step 11: write a deliberately
     bad keyword, read OF's "valid options are …" list) enumerates the legal entries.
2. **FIX THAT ELEMENT IN PLACE** (move it to the right file, correct the keyword/`.so`, fix the BC type),
   then re-run the 1-step dry-run (Step 12).
3. **NEVER substitute a DIFFERENT MECHANISM that changes the physics just to clear the FATAL.** This is
   the load-bearing rule. Swapping `meanVelocityForce`→a fixed `semiImplicitSource` (under-drives the
   flow), deleting a QoI FO to dodge a `libs` FATAL (A6.2, drops the convergence gate), or swapping
   a BC to a different physical type all "run clean" but produce a **silently wrong** result. The
   physically-correct mechanism has a correct syntax — find it (step 1) and fix it (step 2). A change
   that alters what the case *physically represents* is a bug, not a fix. Physics-level correctness is
   then backstopped by `gate.sh operatingpoint` (achieved bulk velocity ≈ intended `Ubar`; with `--re <Re> --uref
   <U_ref> --lref <L_ref>` from the plan's `Re_definition`, the Re the case runs at ≈ the task's).

---

# PART A — WHAT the case needs (physics -> settings decision framework)

Concise decision tables + gotchas + OF-10-verified snippets. Every NAME here (solver, BC, FO, source,
model) is still **verified at runtime** (`command -v`, the banana trick, the closest tutorial) — the
tables tell you *what to look for*, not permission to hard-code a name that may not exist in OF-10.

### A1 — Solver by physics (`command -v` it before committing)

| Physics in the requirement | Solver | `constant/` properties |
|---|---|---|
| Steady incompressible (RANS) | `simpleFoam` | `physicalProperties` (nu), `momentumTransport` |
| Transient incompressible (URANS/LES) | `pimpleFoam` (or `pisoFoam`) | `physicalProperties`, `momentumTransport` |
| Compressible steady / high-speed | `rhoSimpleFoam` (`rhoPimpleFoam` transient) | `thermophysicalProperties`, `momentumTransport` |
| Buoyant / heat transfer | `buoyantSimpleFoam` / `buoyantPimpleFoam` | `thermophysicalProperties`, `g`, `momentumTransport` |
| Multiphase (VOF, free surface) | `interFoam` | `phaseProperties`, `physicalProperties` (per phase), `g` |
| Potential-flow initialization | `potentialFoam` | (used to seed a field before the real solver) |

The `application` in `system/controlDict` is the **single authority** for the solver name — read it,
never hard-code it. If the planner's solver contradicts the stated physics, prefer the physics and
note the override in the report.

**Compressibility is decided by the MACH number, never by the geometry's name.** Compute
`M = U/a` (a ≈ 340 m/s in air) from the operating point and pick by band:
- **M < 0.3 → INCOMPRESSIBLE** → `simpleFoam` (steady) / `pimpleFoam` (transient). Density varies
  < ~5%, so incompressible is both correct and **far more robust** (no thermo coupling to diverge).
- **M ≥ 0.3 → compressible** → `rhoSimpleFoam` / `rhoPimpleFoam`.
- **⛔ Do NOT choose a compressible solver just because the case is an "airfoil" / "aerodynamics" /
  "external flow."** A low-Mach validation is incompressible. The NACA0012 TMR case runs at **M=0.15**
  (Re=6e6) → `simpleFoam`. Picking `rhoSimpleFoam` for it FATAL-errored on missing
  `thermophysicalProperties` and (once patched) diverged with floating-point exceptions — that was the
  airfoil break. When in doubt at low Mach, incompressible is the safe, convergent default.

### A2 — Required `0/` fields by solver × turbulence model

Write one `0/<field>` per field the solver + model actually solves — a missing field FATALs, an extra
one is ignored but signals a mismatch. Incompressible RANS base is `{U, p}`; add per model:

| Turbulence model | Extra `0/` fields |
|---|---|
| `kOmega` (RAS — Wilcox base, ≠ `kOmegaSST`) | `k`, `omega`, `nut` |
| `kOmegaSST` (RAS — SST variant) | `k`, `omega`, `nut` |
| `kEpsilon` / `realizableKE` (RAS) | `k`, `epsilon`, `nut` |
| `SpalartAllmaras` (RAS) | `nuTilda`, `nut` |
| LES (`WALE`/`Smagorinsky`/`kEqn`) | `nut` (and `nuSgs` / `k` per the specific SGS model) |
| laminar | none (just `U`, `p`) |

Compressible adds `T` (and `p` is absolute); **buoyant** adds `p_rgh` (with `p` derived) and needs
`g`; **VOF** adds `alpha.<phase>`. Verify the exact model NAME with the banana trick in
`constant/momentumTransport` before writing its fields (A3 gotcha).

### A3 — BC decision table per (patch role × field), and the y+ decision

Put a BC on **every patch, in every field**. The role of the patch × the field decides the type:

| Patch role | `U` | `p` | turbulence (`k`/`omega`/`epsilon`/`nut`) |
|---|---|---|---|
| inlet | `fixedValue` (or `flowRateInletVelocity` / `mapped`) | `zeroGradient` | `turbulentIntensityKineticEnergyInlet` (k), `turbulentMixingLengthFrequencyInlet` / `...DissipationRateInlet`, `calculated` (nut) |
| outlet | `inletOutlet` (or `pressureInletOutletVelocity`) | `fixedValue` | `inletOutlet` |
| wall | `noSlip` | `zeroGradient` | **see y+ block below** |
| freestream (external) | `freestreamVelocity` | `freestreamPressure` | `freestream` / `inletOutlet` |
| symmetry | `symmetry` | `symmetry` | `symmetry` |
| cyclic (periodic) | `cyclic` | `cyclic` | `cyclic` |
| empty (2D span) | `empty` | `empty` | `empty` |
| wedge (axisymmetric) | `wedge` | `wedge` | `wedge` |

**Wall functions vs wall-resolved is decided by y+ (A3 gotcha — a mismatch quietly wrecks the wall
solution):**
- **y+ ≈ 30–300 (wall-function RANS):** walls get `kqRWallFunction` (k), `omegaWallFunction` /
  `epsilonWallFunction`, `nutkWallFunction` (or `nutUSpaldingWallFunction`) for `nut`, `noSlip` for U.
- **y+ ≲ 1 (wall-resolved / low-Re):** `k`/`omega` resolved to the wall (fixed/low value, no wall
  function), `nut` = `calculated`, a low-Re-capable model. Handing a wall-function grid (y+~50) to a
  wall-resolved run — or the reverse — is a physics bug: flag it, route the y+ check to
  `../cfd-initial-mesh` (which computes the y+ estimate), do not silently proceed.

The patch NAMES + TYPES come from the mesh's real `constant/polyMesh/boundary`
(`hpc_slurm_command("cat $SCRATCH/<case>/constant/polyMesh/boundary")`) — never assume them.

### A4 — Sources / constraints (`system/fvModels` + `system/fvConstraints`)

In OpenFOAM-10, momentum sources/constraints live in **`system/fvConstraints`** / `system/fvModels`
— **NOT** `fvOptions` (that is the legacy name; do not use it in OF-10). The names below are **what to
look for**, not permission to hard-code: only `meanVelocityForce` is proven on the OF-10 Foundation
path (7 real-run refs, verified on a real OpenFOAM-10 run). The rest are **candidate** entries — several read as
ESI/legacy `fvOptions` names and are NOT guaranteed in OF-10 Foundation — so each is tagged for
runtime confirmation. Do not write an unconfirmed name.

| Physics needing a source | Entry (candidate) | Status |
|---|---|---|
| Periodic / no-inlet driving | `meanVelocityForce` in `system/fvConstraints` | **PROVEN OF-10** (real run) |
| Fixed pressure-gradient drive | `pressureGradientExplicitSource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |
| Rotating frame / turbomachinery | `MRF` / rotating `motion` | confirm via banana trick (exact OF-10 fvModel entry) |
| Porous zone | `explicitPorositySource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |
| Buoyancy | `g` + `p_rgh` split (buoyant solver, not an fvModel) | solver-level, not an fvModel |
| Heat / actuator | heat source / `actuationDiskSource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |

The PROVEN periodic driving force (a streamwise-cyclic case has **no inlet** to drive it) — **OF-10
VERIFIED** (real run). `meanVelocityForce` is an **fvConstraint** (it re-adjusts the pressure
gradient every iteration to HOLD the target bulk velocity `Ubar`):

```c
// system/fvConstraints   <-- an fvCONSTRAINT. NOT fvModels. NOT fvOptions.
momentumSource
{
    type            meanVelocityForce;
    selectionMode   all;
    Ubar            (Ub 0 0);      // e.g. (1 0 0) for the periodic hill — streamwise bulk velocity
}
```

> **⚠️ THE FAILURE — read this (it silently produced a 10×-wrong result):** `meanVelocityForce` is
> a **`Foam::fv::meanVelocityForce` fvConstraint** → it lives in `system/fvConstraints` (or
> `constant/fvConstraints`). Putting it in **`fvModels`** yields the FATAL *"Unknown fvModel
> meanVelocityForce"* (that error means WRONG FILE, not "unavailable"). In one case the worker hit that FATAL
> and **escaped by swapping in a fixed `semiImplicitSource` body force** — which runs clean but CANNOT
> hold `Ubar`: the flow settled at ~10% of `Ubar`, so the effective Re was ~1/10 of target, the bubble
> over-separated, and Cf came out ~10× too small. **A fixed `semiImplicitSource`/`explicit` momentum
> source is NOT a substitute for `meanVelocityForce`** — it does not maintain a bulk velocity. If
> `meanVelocityForce` errors, MOVE it to `fvConstraints` (or grep the tutorial, below) — do **NOT** swap
> to a fixed force. The operating-point gate (`gate.sh operatingpoint`) now catches this if it recurs.

For any other source, **confirm the exact OF-10 entry with the banana trick** (Step 11) and mirror the
closest `$FOAM_TUTORIALS` case that uses it before writing it (e.g. `grep -rl meanVelocityForce
$FOAM_TUTORIALS` → `incompressible/simpleFoam/ductSecondaryFlow/system/fvConstraints`) — do not assume
an ESI/legacy `fvOptions` name carries over to OF-10 Foundation.

### A5 — Pressure-reference gotcha (closed / no-fixed-pressure domain) — OF-10 VERIFIED

If **no patch fixes pressure** (fully periodic, or all walls/symmetry), `p` floats and the solver
FATALs (`Unable to set reference cell for field p`). Pin it in the `SIMPLE` (or `PIMPLE`) sub-dict of
`system/fvSolution` — this is exactly what T1 was missing:

```c
// system/fvSolution
SIMPLE
{
    nNonOrthogonalCorrectors 1;
    pRefCell    0;
    pRefValue   0;
    residualControl { p 1e-5; U 1e-5; "(k|omega|epsilon)" 1e-5; }
}
```

(For a transient closed case use the same `pRefCell`/`pRefValue` in the `PIMPLE` sub-dict.) If a
fixed-pressure outlet BC exists, `pRefCell`/`pRefValue` is unnecessary — add it only when the domain
is genuinely closed.

### A6 — Function objects for the QoI (register them so the QoI is actually produced)

The task's QoI must be **written by a function object**, not reconstructed from a final field. Choose
by QoI (confirm the FO NAME with the banana trick; confirm the `patches(...)` name against the real
`boundary` file — a FO on a non-existent patch FATALs the run):

| Named QoI | Function object | Key entries |
|---|---|---|
| Cd / Cl / Cm (external aero) | `forceCoeffs` (or `forces`) | `rho rhoInf; rhoInf <ρ>; magUInf <U∞>; lRef <L>; Aref <A>; liftDir; dragDir; CofR;` |
| Reattachment length / Cf | `wallShearStress` (+ `surfaces` sampling on the bottom wall) | `patches (bottomWall);` — sign change of wall `Cf`/`τ_wx` |
| Near-wall resolution check | `yPlus` | writes min/mean/max y+ per wall patch |
| LES / unsteady statistics | `fieldAverage` | time-average `U`, `p`, Reynolds stresses |
| Bulk / probe values | `probes` / `surfaces` / `sets` / `flowRatePatch` | per-location column / integrated `phi` |
| Live convergence | `residuals` | governing-field initial residuals per step |

**Every FO MUST carry a QUOTED `libs` loader entry** — the shared-object *filename* in quotes, e.g.
`libs ("libfieldFunctionObjects.so");`. A bare word — `libs (fieldFunctionObjects);` — is a **FATAL IO
error** ("wrong token type - expected string, found the word ...") that the 1-step dry-run will catch,
but write it right the first time. Loader map (or use `#includeFunc <name>` for a shipped preset):

| FO type | `libs (...)` |
|---|---|
| `wallShearStress`, `yPlus`, `fieldAverage`, `surfaceFieldValue` | `"libfieldFunctionObjects.so"` |
| `forceCoeffs`, `forces` | `"libforces.so"` |
| `surfaces`, `probes`, `sets` | `"libsampling.so"` |
| `residuals`, `runTimeControl` (QoI early-stop) | `"libutilityFunctionObjects.so"` |

This map matches OF-10's shipped `$FOAM_ETC/caseDicts` configs (e.g. `residuals.cfg` declares
`libutilityFunctionObjects.so`, not `libfieldFunctionObjects.so`) — but **confirm the pairing for any
other FO** by reading its shipped cfg (`grep -r libs $FOAM_ETC/caseDicts/postProcessing/<fo>*`) or via
`#includeFunc <fo>`, and confirm the `.so` exists: `ls $FOAM_LIBBIN | grep <libname>`.

**A6.1 — WRITE THE QoI FO RIGHT THE FIRST TIME (do NOT ship FoamAgent's generated FO).** FoamAgent's
`input_writer` repeatedly emits a **bare-word** `libs (fieldFunctionObjects);` — a guaranteed FATAL IO
error that has burned real parallel jobs (the bare-word FO FATAL-ed the full array solve, not a
cheap dry-run). So **do NOT stage the writer's FO verbatim.** After `input_writer`, **delete any FO block
it wrote for the QoI and stage THIS block instead**, using the `patches(...)` name from the real
`boundary` file. For the periodic-hill / BFS Cf QoI (wall-shear on the bottom wall), paste **VERBATIM**
into `system/controlDict` `functions { ... }` — change ONLY the patch name and the write cadence,
**never** the `libs` line. ⚠️ **This FO only WRITES the raw `wallShearStress` vector — kinematic (τ/ρ) and
computed with the into-domain normal, so it reads NEGATIVE for attached flow. Do NOT reduce it as raw
`τ_wx`; the signed value is `Cf = −2·(w·t̂)/Ubar²` via skill `cfd-postprocess`** (project on
the downstream wall-tangent `t̂`, flip the OF sign, kinematic → no ρ). This block just makes the
correctly-framed field available at run time (FO-first):

```c
// system/controlDict  ->  functions { ... }   (OF-10 VERIFIED; paste VERBATIM, keep the QUOTED .so)
wallShearStress1
{
    type            wallShearStress;
    libs            ("libfieldFunctionObjects.so");   // QUOTED .so FILENAME — never a bare word, never the registry name
    writeControl    timeStep;
    writeInterval   50;                               // dense history for the convergence plateau
    patches         (bottomWall);                     // MUST match constant/polyMesh/boundary EXACTLY
}
sampleCf                                              // sample wall shear along the streamwise line -> Cf(x)
{
    type            surfaces;
    libs            ("libsampling.so");               // sampling FO -> libsampling.so, NOT libfieldFunctionObjects.so
    writeControl    timeStep;
    writeInterval   50;
    surfaceFormat   raw;
    fields          (wallShearStress);
    surfaces        { bottom { type patch; patches (bottomWall); interpolate false; } }
}
```

Set `purgeWrite 0;` in `controlDict` so the history survives (A6, dense-write note below).

**A6.2 — CORRECT self-repair if a `libs` FATAL still appears** (e.g. the writer's FO slipped through, or
a `#include`d preset). The FATAL text is `wrong token type - expected string, found on line ... the word
'<name>'`. The fix is **map the FO type to its shared-object FILENAME from the A6 table and QUOTE it** —
it is a `.so` file to `dlopen`, not a keyword:

- CORRECT:   `libs ("libfieldFunctionObjects.so");`   ← the shared-object filename, in quotes
- WRONG (bare word, the authoring bug):        `libs (fieldFunctionObjects);`
- WRONG (quoted the REGISTRY NAME, the *repair* bug): `libs ("fieldFunctionObjects");`  ← still FATALs; `fieldFunctionObjects` is not a `.so`

Repair recipe: for each FO, look up its row in the A6 loader map (`wallShearStress`/`yPlus`/`surfaces`
etc.), and rewrite the `libs` entry to the QUOTED `"lib*.so"` from that row (`wallShearStress` ->
`"libfieldFunctionObjects.so"`; `surfaces`/`probes`/`sets` -> `"libsampling.so"`;
`forceCoeffs`/`forces` -> `"libforces.so"`; `residuals`/`runTimeControl` -> `"libutilityFunctionObjects.so"`).
Do NOT hand this class of FATAL to `foam_agent_apply_fixes` blind — it re-authored it wrong (one run churned
~16 submissions and never landed the fix); apply this one-line map yourself, then re-run the grep check
(A6.3) before re-submitting. **Never "fix" a libs FATAL by deleting the QoI FO** — that silently discards
the QoI half of the convergence dual gate (`../cfd-convergence`); the FO must survive with a correct
`libs`, not be removed.

**A6.3 — MANDATORY pre-submit `libs` sanity check (mechanical, on EVERY case before EVERY solve — dry-run,
single, sweep, or job array).** Before you submit ANY job (not just the dry-run), grep the staged
`controlDict` and require every `libs` entry to be a quoted `"*.so"`. A bare word or a quoted non-`.so`
FAILS the check — fix it (A6.2) and re-grep; do NOT submit until it passes:

```bash
# run via hpc_slurm_command against the STAGED case; run once PER case (each array member)
# (quoted "lib*.so"; digits + an optional path prefix for custom wmake libs are OK — matches gate.sh LIBS)
BAD=$(grep -nE 'libs[[:space:]]*\(' $SCRATCH/<case>/system/controlDict \
        | grep -vE 'libs[[:space:]]*\(\s*("([A-Za-z0-9_./-]+/)?lib[A-Za-z0-9_]+\.so"\s*)+\)\s*;')
if [ -n "$BAD" ]; then echo "LIBS CHECK FAIL:"; echo "$BAD"; else echo "LIBS CHECK OK"; fi
# also confirm each STANDARD .so exists in $FOAM_LIBBIN (path-qualified custom wmake libs are built
# INTO the case by cfd-code-modify and are skipped here — they live in the case dir, not $FOAM_LIBBIN):
for so in $(grep -oE '"lib[A-Za-z0-9_]+\.so"' $SCRATCH/<case>/system/controlDict | tr -d '"' | sort -u); do
  ls $FOAM_LIBBIN/$so >/dev/null 2>&1 && echo "have $so" || echo "MISSING $so"; done
```

`LIBS CHECK FAIL` or any `MISSING` = do NOT submit. This mechanical check is what a passive prose rule
did not enforce in one case — it is now a hard pre-submit gate (Step 12) that runs **once per case**, so the
multi-case / job-array path cannot bypass it the way an earlier run did.

**Write the QoI densely so the convergence plateau test is valid.** The FO must emit on a fine cadence
(`writeControl timeStep; writeInterval <~50>;` — or `runTime` with a small interval) and the run must
**keep the history**: `purgeWrite 0;` (or a large value) in `controlDict`. A `writeControl writeTime`
FO under `purgeWrite 2` leaves only ~2 surviving samples — `../cfd-convergence` Step 6 needs **≥5
in-time QoI samples** or the verdict is *invalid* (this exact under-sampling made a real run's
convergence unprovable). Set `residualControl` at a **reachable** floor (A5/A7: p `1e-5`, not a blind
`1e-6` the incompressible p-residual can never reach — that just grinds to `endTime` with no converged
message; see `../cfd-convergence`).

The reattachment/force FO shapes and the `runTimeControl` early-stop live in `../cfd-convergence`
(Step 2) — register the FO here so that skill's plateau test has a dense history; do not duplicate its
stopping math.

### A7 — Numerics by regime (`system/fvSchemes` + `system/fvSolution`)

| Regime | ddtSchemes | div schemes | solution control |
|---|---|---|---|
| **Steady RANS** | `steadyState` | bounded, e.g. `bounded Gauss linearUpwind grad(U)`; `Gauss upwind` for turbulence | `SIMPLE` + relaxation (`U 0.7`, `p 0.3`, turbulence 0.7) + `residualControl` |
| **Transient LES/URANS** | `backward` (or `CrankNicolson 0.9`) | low-dissipation, e.g. `Gauss linear` for U | `PIMPLE` + `adjustTimeStep yes; maxCo <~1>;` + `writeControl adjustableRunTime` |

Steady runs need relaxation + `residualControl`; transient runs need CFL control (`maxCo`,
`adjustTimeStep`). Do not mix a `steadyState` ddt with a transient solver, or vice-versa.

### A7b — HIGH-Re EXTERNAL AERO / SEPARATED FLOW: a startup-robustness recipe is MANDATORY (divergence net)
A cold-started high-Re airfoil / wing / hump / step solve DIVERGES or COLLAPSES without this (a
fresh SA airfoil blew up to **Cl = 5×10⁹ in 12 iterations**; k-ε collapsed to **Cl ≈ 0**; an over-dissipative
first-order run **artificially stalled** the airfoil to Cl≈0). **If `plan.numerics_strategy` specifies these,
APPLY them verbatim; if not, use this recipe for any Re ≳ 1e5 external / separated case:**
- **INITIALIZE with `potentialFoam`** before the RANS solve — run `potentialFoam -writep` on the case, THEN the
  steady solver. It seeds a divergence-free field and removes the cold-start transient that FPE-kills the first
  iterations. **Single highest-leverage anti-divergence step; do not skip it for high-Re external aero.**
- **Conservative under-relaxation** for the stiff start: `U 0.5, p 0.3, turbulence 0.5` (NOT 0.7); loosen only
  after residuals are falling. SIMPLEC (`consistent yes`) tolerates a bit more.
- **Bounded/limited convection everywhere:** momentum `bounded Gauss linearUpwind grad(U)`; turbulence
  `bounded Gauss limitedLinear 1` (or `upwind`). NEVER plain `Gauss linear` on convection at high Re. And do
  **NOT run pure first-order `upwind` on momentum to the end** — it is over-dissipative and ARTIFICIALLY STALLS
  the airfoil (Cl≈0, the analyst's exact diagnosis). Start upwind for stability, move to `linearUpwind`
  once stable; do not stay first-order.
- **Bound the turbulence fields** (`limit`/`bounded` k, omega, epsilon ≥ a small positive) so a first-iteration
  overshoot cannot go negative → FPE.
- **A REAL solve takes real wall-time + many iterations.** A high-Re airfoil converges in ~1000–5000 SIMPLE
  iterations (minutes on ~8 ranks), NOT 4 seconds and NOT 12–45 iterations. A run that "completes" in seconds,
  or in tens of iterations, or with a non-finite / near-zero-when-lift-is-expected QoI, **did NOT solve — it is
  FAILED, not converged** (and NEVER copy a previously-converged case in place of solving — `gate.sh freshcheck`
  rejects both a no-op/copy and a diverged/collapsed run).

### A8 — Physical properties (set the constants the solver reads)

- **Incompressible:** `constant/physicalProperties` — VERIFIED OF-10 form:
  ```c
  // constant/physicalProperties
  viscosityModel  constant;
  nu              [0 2 -1 0 0 0 0] 1.786e-4;   // kinematic viscosity; value from the task, cited
  ```
- **Turbulence model selection:** `constant/momentumTransport` — VERIFIED OF-10 form:
  ```c
  // constant/momentumTransport
  simulationType  RAS;
  RAS { model kOmegaSST; turbulence on; printCoeffs on; }
  ```
  (LES: `simulationType LES; LES { model WALE; turbulence on; }` — confirm the model NAME via the
  banana trick.)

  **Honor the EXACT model the task asked for — never silently substitute a variant.** "base
  k-omega" means the Wilcox **`kOmega`** model, which is a DIFFERENT OF-10 RAS model from the SST
  variant `kOmegaSST` (`$FOAM_SRC/MomentumTransportModels/.../RAS/` ships them as separate parents;
  see `../cfd-code-modify` §parent models). Writing `kOmegaSST` when the task said "base k-omega"
  (or vice-versa) is a **silent physics substitution** that produces the wrong answer with no error
  — the run "succeeds" against the wrong model. Map the requested English name to the exact OF-10
  `RAS { model ... }` string with this table, then confirm it with the banana trick before staging:

  | Requested (English in the task) | Exact OF-10 `RAS { model ... }` | `0/` fields (A2) |
  |---|---|---|
  | "base k-omega", "k-omega", "Wilcox k-omega", "standard k-omega" | `kOmega` | `k`, `omega`, `nut` |
  | "k-omega SST", "SST", "kOmegaSST" | `kOmegaSST` | `k`, `omega`, `nut` |
  | "base k-epsilon", "k-epsilon", "standard k-epsilon" | `kEpsilon` | `k`, `epsilon`, `nut` |
  | "realizable k-epsilon" | `realizableKE` | `k`, `epsilon`, `nut` |
  | "RNG k-epsilon" | `RNGkEpsilon` | `k`, `epsilon`, `nut` |
  | "base SA", "Spalart-Allmaras", "SA" | `SpalartAllmaras` | `nuTilda`, `nut` |

  **Rule:** use the EXACT model the task named. "base"/"standard"/"Wilcox" k-omega ⇒ `kOmega`, NOT
  `kOmegaSST`; only build `kOmegaSST` when the task explicitly says SST. If the requested name is
  not in this table or the banana-trick options list, return **NEEDS_INFO** naming the model — do
  NOT pick the "nearest" variant. If FoamAgent's `input_writer` emits a different variant than the
  task asked for, OVERRIDE it to the exact requested model when you stage (Step 9.3) and note the
  override in the report. Verify each name with the banana trick (feed `model banana;`, read the
  printed "Valid options are: ..." list) — never assume `kOmega`/`kOmegaSST` both exist without it.
- **Compressible / buoyant:** `constant/thermophysicalProperties` (thermo/transport/mixture) + `g`.
- **VOF:** `constant/phaseProperties` + per-phase `physicalProperties` + `g`.

`nu` / any constant comes from the **task**, cited from its source — never a fabricated number.

---

# PART B — HOW to build + correct it (the FoamAgent × skills × LLM loop)

This is the spine, and it follows the cfd_worker system prompt's flow exactly: **author with
FoamAgent -> YOU run it parallel on Perlmutter -> review/apply_fixes ONLY on a failed run**. Route what
authoring cannot cover to the skills, gate before the full job.

### 9. Author with FoamAgent's OF-10 engine, then PROVE it with YOUR own NERSC run

FoamAgent's authoring tools are RAG-grounded in Foundation OpenFOAM-10 tutorials — **exactly**
Perlmutter's OF version. Author, stage, and prove:

1. **`foam_agent_plan`** — NL `user_requirement` -> a case plan (retrieves similar OF-10 tutorials +
   the subtask/file decomposition). Sanity-check its `case_solver` against A1.
2. **`foam_agent_input_writer`** — generate the `0/`, `constant/`, `system/` dictionaries from the
   plan, cross-file-consistent.
3. **Stage to scratch** with `hpc_hpc_write_file` (each generated foamfile to
   `<scratch>/<case>/<folder>/<filename>`, the absolute path from `hpc_hpc_user_info`), applying the
   Part-A completeness edits and any routed fixes (Step 10) the writer did not produce.
4. **PROVE it with YOUR NERSC run — the 1-step dry-run is the primary gate (Step 12).** Submit the
   dry-run (or the first parallel run) yourself on Perlmutter with the cray-mpich recipe. This is the
   authoritative run path.

> **Do NOT call `foam_agent_run` as the run** — per the cfd_worker system prompt, it runs the case
> *serially inside the FoamAgent container*, which is not how ScienceHands runs a case. The run is
> YOURS, parallel on Perlmutter. `foam_agent_run` is at most an **explicitly-optional in-container
> smoke test** you may fire if you want a throwaway "does the writer's output even parse" signal
> before staging — it is **never** the gate and never the case's main error-correction spine. The
> authoritative gate is the NERSC 1-step dry-run in Step 12.

5. **Repair loop — ONLY on a FAILED run (`foam_agent_review` -> `foam_agent_apply_fixes`).** If your
   NERSC dry-run (or run) FAILS — `FOAM FATAL ERROR`, missing `End`, `nan`/`inf`, `MPI_Abort` — drive
   FoamAgent's repair off the **failed run's logs**:
   ```
   collect log tails from NERSC        # hpc_slurm_command: tail log.<solver>, log.checkMesh, slurm-<id>.out
   foam_agent_review                   # analyze the collected FAILED-run errors, suggest fixes (RAG, OF-10)
   foam_agent_apply_fixes              # rewrite ONLY the targeted OpenFOAM files to fix the reviewed errors
   re-stage (hpc_hpc_write_file) + re-run the NERSC dry-run   # repeat, bounded ~3 loops
   ```
   Let FoamAgent auto-fix **generic OpenFOAM setup errors** here — BC-type mismatch, undefined
   keyword, a wrong/missing dictionary entry, an inconsistent field — driven off a real failed NERSC
   run, not an in-container one. `foam_agent_visualization` exists too, but for the report we usually
   use the cfd_analyst's cfd-viz (via the cosolver) instead.

The NERSC dry-run is a **pre-flight, not the solve**: it proves the case is OF-10-valid on the real
cluster; the full parallel solve is on Perlmutter (Step 10 routing + `../cfd-experiment`).

### 10. Route what authoring CANNOT cover — the LLM decides

FoamAgent's authoring sees generic OpenFOAM validity; it does **not** see the acquired real mesh, the
HPC parallel environment, the physics gotchas, or the QoI/convergence intent. The cfd_worker LLM
routes each of those:

| Failure / need authoring can't cover | Route to |
|---|---|
| Acquired real mesh + OF-10 cyclic repair (older-OF `transform unknown;`) | `../cfd-initial-mesh` (mesh-first, geometry gate, Step 6b repair) |
| Periodic driving `meanVelocityForce` not auto-added | apply from **A4** |
| `pRefCell`/`pRefValue` missing on a closed domain | apply from **A5** |
| Wall-function ↔ y+ mismatch | **A3** y+ block (+ `../cfd-initial-mesh` y+ estimate) |
| QoI function objects absent | register from **A6** |
| Rank count / #SBATCH sizing for the run | `../cfd-efficient-parallel` (~10k cells/rank, SERIAL floor below ~20k) + NERSC MCP |
| Convergence-on-QoI (plateau + residual floor) | `../cfd-convergence` |
| Custom solver / model must be compiled | `../cfd-code-modify` |

**Route the mesh, don't let FoamAgent flat-box it.** For a non-trivial geometry, acquire + geometry-
prove the mesh via `../cfd-initial-mesh` FIRST, then constrain the writer to emit ONLY the
dictionaries whose `boundaryField` entries match the mesh's actual patches (no `blockMeshDict`, no
`blockMesh` step). The T1 flat-box is exactly the failure this routing prevents.

### 11. Discovery methods — find, don't guess (anti-hallucination)

Every solver/BC/FO/model/source name is **verified at runtime**, never invented:

- **Closest `$FOAM_TUTORIALS` case as the template.** `hpc_slurm_command("ls $FOAM_TUTORIALS/...")`
  — mirror its `0/`, `constant/`, `system/` + BC/FO structure. (OF-10 on Perlmutter has NO
  periodic-hill tutorial — do not assume one; the periodic-hill mesh comes from `../cfd-initial-mesh`.)
- **The "banana trick."** Put a deliberately invalid type (e.g. `type banana;`) in the field/FO/model
  entry and run a 1-step probe — OpenFOAM aborts and prints the **valid options list**; copy the real
  name from it. This is how you confirm a BC type, a function-object type, a turbulence-model name, or
  an fvModel/fvConstraint source name actually exists in OF-10 Foundation (use it for every A4 source
  tagged "confirm via banana trick").
- **`foamHelp`** for a keyword's expected entries where available (`command -v foamHelp` first).
- Confirm **every** BC/FO/solver/source NAME before staging — an invented name is a guaranteed FATAL.

### 12. COMPLETENESS GATE before the full NERSC job (anti-crash)

Do NOT burn a full Perlmutter job on a case with a known FATAL. The **NERSC 1-step dry-run is the
authoritative gate.** The case passes only if ALL hold (route anything unmet, or return **NEEDS_INFO**):

- **Every patch** in `constant/polyMesh/boundary` has a `boundaryField` entry in **every** `0/` field
  (A3) — a missing/mismatched patch is a hard stop.
- **`pRefCell`/`pRefValue`** present iff the domain is closed / has no fixed-pressure BC (A5).
- **Driving source** present iff the case is periodic / has no inlet (A4 `meanVelocityForce`).
- **Turbulence fields + wall functions** match the model AND the y+ regime (A2 + A3).
- **QoI function objects** for the task's QoI are present and point at real patches (A6), authored from
  the **A6.1 VERBATIM block** (not FoamAgent's generated FO), each with a **quoted `libs ("libXxx.so");`**
  entry and a **dense write + `purgeWrite 0`** so the convergence plateau test has ≥5 in-time samples (A6).
- **The A6.3 `libs` sanity check passes** — grep the staged `controlDict`; every `libs (...)` is a quoted
  `"lib*.so"` that exists in `$FOAM_LIBBIN`. Run it **once per case** (each job-array member), not once for
  the sweep — a bare word or a quoted registry name (`"fieldFunctionObjects"`) FAILS the gate. This is the
  That fix: the bare-word FO bypassed the (single-case-only) dry-run via the job array and FATAL-ed the full
  solve; the check now binds every submission path.
- **`residualControl` targets are reachable** (p `1e-5`, not a blind `1e-6`) so a healthy run stops AT
  its floor with a "solution converged" line instead of grinding to `endTime` (A5/A7 + `../cfd-convergence`).
- **The NERSC 1-step PARALLEL dry-run is clean** (decomposePar + 1 parallel step at the real N — a
  serial run skips decomposePar and misses the parallel-path FATALs, the net) — this is the gate.
  **⚠️ Site-specific glue** (`#SBATCH`
  account/partition/constraint/qos, the module loads, the OpenFOAM-source line, and the MPI launcher
  `srun` vs `mpirun`) comes from skill `cfd-hpc-site` for the **ACTIVE** cluster — the Perlmutter lines
  below (`PrgEnv-gnu cray-mpich`, the CFS `m4756` OpenFOAM bashrc) are **ONE example**; do NOT hardcode
  them on an Anvil/Kestrel run:
  ```bash
  # $SCRATCH/<case>/system/controlDict:  endTime = startTime + deltaT  (ONE step);
  # system/decomposeParDict numberOfSubdomains = N (method scotch), N == --ntasks == launcher -n; then:
  module load PrgEnv-gnu cray-mpich/8.1.30 2>/dev/null
  source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc 2>/dev/null
  export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH
  command -v <solver> >/dev/null      || { echo "MISSING <solver>"; exit 3; }
  command -v decomposePar >/dev/null  || { echo "MISSING decomposePar"; exit 3; }
  # A6.3 libs check FIRST — a bad libs would FATAL the solve; catch it before the mesh/solver step.
  # (quoted "lib*.so"; digits + an optional path prefix for custom wmake libs are OK — matches gate.sh LIBS)
  grep -nE 'libs[[:space:]]*\(' system/controlDict | grep -vE 'libs[[:space:]]*\(\s*("([A-Za-z0-9_./-]+/)?lib[A-Za-z0-9_]+\.so"\s*)+\)\s*;' \
    && { echo "LIBS CHECK FAIL — fix per A6.2 before submitting"; exit 4; } || echo "LIBS CHECK OK"
  checkMesh 2>&1 | grep -iE "Mesh OK|FATAL"
  # PARALLEL dry-run — decomposePar + ONE parallel step at the real N. A serial run skips decomposePar
  # and MISSES the parallel-path FATALs (malformed decomposeParDict / cyclic-in-parallel / Pstream):
  decomposePar -force > log.decomposePar 2>&1 || { echo "decomposePar FATAL"; tail -20 log.decomposePar; exit 5; }
  srun -n N <solver> -parallel 2>&1 | tee log.dryrun | grep -iE "FOAM FATAL|MPI_Abort|End"
  #  ^ srun -n N → Perlmutter (cray-mpich) / mpirun -np N → Anvil (OpenMPI), per cfd-hpc-site; want End, no FATAL
  ```
  A one-step PARALLEL dry-run that ends with `End` and no `FOAM FATAL ERROR` / `MPI_Abort` / `nan`/`inf`
  clears the gate cheaply; a FATAL there is a real setup bug — feed its logs to `foam_agent_review` /
  `foam_agent_apply_fixes` (Step 9.5) and re-run, never spend the full job.

Missing or unresolved → fix it (Part A / route per Step 10, or repair off the failed dry-run per
Step 9) or return **NEEDS_INFO**. **Never** hand a case with a known FATAL to `../cfd-experiment` for
the full solve.

## PROVEN anchor — periodic hill (FoamAgent authors + skills add gotchas + LLM routes)

Perlmutter job **56252104**, a converged periodic-hill RANS, is the combination this skill codifies:

- **`../cfd-initial-mesh` (routed):** acquired the para-database `case_1p0` real hill mesh (~15–16k
  cells, not a flat box) → OF-10 **cyclic repair** (`transform unknown;` → `transformType
  translational; separation (∓Lx 0 0);`) → geometry gate PASS.
- **FoamAgent authors + skills complete it:** `foam_agent_plan` + `input_writer` wrote ONLY the dicts +
  fields for the acquired mesh — `kOmegaSST` (A2 `{U,p,k,omega,nut}`), `physicalProperties` with
  `nu=1.786e-4` (A8), wall functions (A3, y+~30–300).
- **Skills add the gotchas authoring can't cover (Part A, LLM-routed):** `meanVelocityForce`
  `Ubar (1 0 0)` in `system/fvConstraints` (A4 — no inlet to drive it) + `pRefCell 0; pRefValue 0;`
  in `fvSolution SIMPLE` (A5 — closed domain).
- **`../cfd-efficient-parallel` + NERSC MCP (routed):** the historical run used 2 ranks. **Under the
  current serial-floor rule this ~15–16k-cell mesh is BELOW the ~20k floor → SERIAL, 1 core**
  (`numberOfSubdomains == --ntasks == srun -n 1`, no `decomposePar`/`reconstructPar`). The 2-rank
  run predates that floor rule and would now be sized SERIAL per `../cfd-efficient-parallel`; cite the
  floor, not the historical 2 ranks, for any re-run.
- **Result:** **converged, 2964 iters, ~6-order residual drop, ~2 min** (historical 2-rank run).

**T1 failure = the counterexample this skill prevents:** FoamAgent's flat blockMesh **with no
`pRefCell` and no `meanVelocityForce`** — the closed/periodic case FATALs on the pressure reference or
runs a trivial no-drive flow. The NERSC 1-step dry-run (Step 12) catches the missing `pRefCell`
FATAL in-cluster before a full job; if it fails, `foam_agent_review` / `foam_agent_apply_fixes`
(Step 9) repair the generic setup off the failed logs. The flat-box mesh is what the LLM must route
to `../cfd-initial-mesh` (Step 10). The completeness gate is what stops such a case from reaching a
full job.

## Report (return TEXT to the cosolver — do NOT post to GitHub)

Return a concise report containing:

- `status`: `ready` (gate passed) | `needs_routing` (item routed out, name it) | `failed` | `NEEDS_INFO`
- `case_name`, `case_solver` (from `controlDict.application`) + one line on *why* that solver (A1)
- **completeness**: fields present (A2) vs solver+model; per-patch BC coverage (A3) OK?; `pRefCell`
  present iff closed (A5); driving source present iff periodic (A4); wall-function↔y+ consistent (A3)
- **QoI function objects** registered (A6) + the patches they target
- **dry-run outcome**: the NERSC 1-step dry-run verdict (clean `End` / FATAL), and — if a run FAILED —
  how many `review -> apply_fixes` repair iterations were driven off its logs
- **gate verdict** (Step 12): PASS / which item unmet + where it was routed
- routed-out items (mesh → `../cfd-initial-mesh`, sizing → `../cfd-efficient-parallel`, convergence →
  `../cfd-convergence`, compile → `../cfd-code-modify`) with their status
- **`job_id`** if any Slurm dry-run ran (stateless re-entry)
- on failure: the FATAL block + `log.*` tail

Do NOT auto-invoke `../cfd-experiment`, `../cfd-convergence`, or the cfd_analyst's cfd-viz/cfd-interpret
— the cosolver decides what runs next.

## Anti-hallucination + honesty rules (verbatim — non-negotiable)

- **Never invent a BC / function-object / source / solver / model name.** Verify it at runtime — the
  banana trick, the closest `$FOAM_TUTORIALS` case, `foamHelp`, `command -v`. An invented name is a
  guaranteed FATAL. This binds A4's source table: only `meanVelocityForce` is proven for OF-10
  Foundation; `pressureGradientExplicitSource` / `explicitPorositySource` / `actuationDiskSource` may
  be ESI/legacy `fvOptions` names — confirm each before writing it. And always **load** an FO with the
  QUOTED shared-object filename — `libs ("libfieldFunctionObjects.so");` (or `#includeFunc <name>`); a
  bare unquoted `libs (fieldFunctionObjects);` is a guaranteed FATAL IO error (A6).
- **Never invent data.** `nu`, any constant, any reference value comes from the task, cited from its
  source. If a value can't be obtained, say so (or write `<pattern>_failed.json`) — never a fake number.
- **OF-10 syntax, not legacy.** Momentum sources/constraints in `system/fvModels`/`fvConstraints`
  (NOT `fvOptions`); `constant/physicalProperties` + `momentumTransport` (not `transportProperties` +
  `turbulenceProperties` if the case is modern OF-10). Do not mix eras.
- **The run is YOURS on Perlmutter; `foam_agent_run` is not the run.** Per the cfd_worker system
  prompt, `foam_agent_run` runs the case serially inside the FoamAgent container — use it only as an
  optional throwaway smoke test, never as the gate. Use `foam_agent_review` / `foam_agent_apply_fixes`
  only to repair a case whose NERSC run FAILED, then re-stage + re-run.
- **Honest status.** A `FOAM FATAL ERROR`, `MPI_Abort`, missing `End`, or `nan`/`inf` in the dry-run
  is NOT a set-up case — report it, never claim the gate passed over a FATAL.
- **Never edit outside the case dir; never hand-write `polyMesh`; never write NERSC paths with local
  `file_editor`/`terminal`.** Stage with `hpc_hpc_write_file` / `hpc_hpc_upload_file`.
- **Identity invariant** on any solve submitted: `numberOfSubdomains == --ntasks == srun -n N`, sized
  per `../cfd-efficient-parallel` (~10k cells/rank, SERIAL floor below ~20k cells, never over-request).
- **Verify binaries at runtime** (`command -v`); redirect the benign cray-mpich "reloaded with a
  version change" notice (`2>/dev/null`) so it is not misread as a failure.
- **Headless rendering** (`xvfb` / `OFF_SCREEN`) for any figure — but figures are the cfd_analyst's
  cfd-viz job (via the cosolver).

## Cross-links

- `../cfd-worker-workflow/SKILL.md` and your system prompt — the operating contract.
- `../cfd-requirements/SKILL.md` — normalize an under-specified task into a FoamAgent-ready requirement first.
- `../cfd-foamagent/SKILL.md` — the FoamAgent call shapes + the `End`/FATAL success criteria (this skill
  authors with the SAME engine, runs on NERSC, and repairs via review/apply_fixes only on a failed run,
  then gates completeness on top).
- `../cfd-initial-mesh/SKILL.md` — mesh-first acquisition + geometry gate + OF-10 cyclic repair (route
  meshing here; never let FoamAgent flat-box it).
- `../cfd-efficient-parallel/SKILL.md` — right-size the decomposition (~10k cells/rank, SERIAL floor
  below ~20k cells) for any solve.
- `../cfd-code-modify/SKILL.md` — compile a custom solver/model (`.so` via `wmake`) when the case needs one.
- `../cfd-convergence/SKILL.md` + the cfd_analyst's cfd-stats (via the cosolver) — QoI-plateau +
  residual-floor stopping verdict on the result (the QoI FOs registered in A6 feed these).
- `../cfd-experiment/SKILL.md` — run the completed case / submit the sweep (consumes a gate-passed case).
- the cfd_analyst's cfd-viz / cfd-interpret (via the cosolver) — figures / physics read, invoked by the
  cosolver, not auto-chained from here.

The file is written to /work/science_hands_rabi_branch/sciencehands/skills/cfd_worker/cfd-case-setup/SKILL.md (513 lines).
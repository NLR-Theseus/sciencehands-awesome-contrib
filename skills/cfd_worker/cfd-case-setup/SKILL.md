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
version: 2.0.0
---

# cfd-case-setup — make the OpenFOAM-10 case physically complete + correct, then gate it

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

A case leaves this skill only through the completeness gate (§12). Open `references/settings-tables.md` before you
write or check a dictionary Part A names, and `references/qoi-function-objects.md` before you write a QoI function
object. A thin plan: choose solver, model, y+ target, schemes and boundary families with `cfd-physics-modeling`
(never over a complete plan).

## FIRST: ask the MESH what the setup requires — do not decide it by eye

```
python3 <this skill>/case_lib.py topology <case_dir>
```

It reads `constant/polyMesh/boundary` and exits non-zero when the case lacks a pressure reference the mesh needs (a
closed domain FATALs) or a drive (a periodic one converges to an under-driven flow that passes every numerical
check). Run it before authoring and before you submit.

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs. The rules that bind THIS skill:

- Physics, geometry, mesh source, solver family, Re, BCs or QoI missing and not safely inferable: **NEEDS_INFO**
  naming what is missing.
- Never edit `constant/polyMesh` by hand (only `../cfd-initial-mesh` step 6b's cyclic repair).
- Never write into `$WM_PROJECT_DIR`, `$FOAM_TUTORIALS`, `$FOAM_SRC` or a provided case; copy into your case first.

Inputs: `user_requirement` and `case_dir` (required; an under-specified requirement goes through
`../cfd-requirements` first); `mesh`, proved by `../cfd-initial-mesh` (routed in §10); `qoi` (decides A6);
`y_plus_target` (decides A3).

## THE ONE ERROR-RECOVERY DISCIPLINE

A setup FATAL (`Unknown fvModel X`, `keyword Y is undefined`, `wrong token type`, an unknown patch or BC type, a
cyclic transform) is fixed in the **one failing element**, never by a rewrite: discover the version-correct syntax
(§11), fix that element in place (right file, keyword, `.so` or BC type), re-run the dry-run (§12). **Never
substitute a mechanism that changes the physics to clear a FATAL** (a fixed `semiImplicitSource` for
`meanVelocityForce`, deleting a QoI FO, a BC of another physical type): it runs clean and is silently wrong.
`gate.sh operatingpoint` (bulk velocity and Re against the plan's) backstops it after the run. FoamAgent's
generated case is your starting point: never pre-grep the whole install or re-author from tutorials.

# PART A — WHAT the case needs

Confirm every name at runtime (§11). OpenFOAM-10 names only: `system/fvConstraints`, `constant/fvModels`, never
`fvOptions`; `physicalProperties` and `momentumTransport`, not `transportProperties` or `turbulenceProperties`.

### A1 — Solver by physics
`application` in `system/controlDict` is the one authority for the solver. The Mach number decides compressibility,
never the geometry: M < 0.3 incompressible (`simpleFoam`, `pimpleFoam` transient), M ≥ 0.3 compressible
(`rhoSimpleFoam`, `rhoPimpleFoam`); a low-Mach airfoil is incompressible. A plan whose solver contradicts the physics:
follow the physics and say so.

### A2 — Required `0/` fields
One `0/<field>` per solved field (a missing one FATALs): `{U, p}`; `kOmega`, `kOmegaSST`: `k`, `omega`, `nut`;
k-epsilon models: `k`, `epsilon`, `nut`; `SpalartAllmaras`: `nuTilda`, `nut`; compressible `T`; buoyant `p_rgh`
(and `constant/g`).

### A3 — A BC on every patch in every field; y+ decides the wall treatment
Patch names and types come from `constant/polyMesh/boundary`. y+ ≈ 30–300: wall functions (`kqRWallFunction`,
`omegaWallFunction`/`epsilonWallFunction`, `nutkWallFunction`); y+ ≲ 1: resolved to the wall, `nut` `calculated`, a
low-Re model. A wall treatment that does not match the grid's y+ is a physics bug.

### A4 — Sources and constraints
A periodic case with no inlet is driven by `meanVelocityForce` (`Ubar`) in **`system/fvConstraints`**; "Unknown
fvModel meanVelocityForce" means the wrong file. Never a fixed `semiImplicitSource` or explicit force instead: it
cannot hold `Ubar` (Cf came out ten times too small). Other sources: confirm by §11.

### A5 — Pressure reference
`pRefCell 0; pRefValue 0;` in `SIMPLE` (or `PIMPLE`) of `system/fvSolution` if, and only if, no patch fixes pressure.

### A6 — Function objects for the QoI
A function object writes the QoI; never rebuild it from a final field. Its `patches (...)` exist in `boundary`. Each
FO's `libs` is the quoted shared-object filename: `"libfieldFunctionObjects.so"` (`wallShearStress`, `yPlus`,
`fieldAverage`, `surfaceFieldValue`), `"libforces.so"` (`forceCoeffs`, `forces`), `"libsampling.so"` (`surfaces`,
`probes`, `sets`), `"libutilityFunctionObjects.so"` (`residuals`, `runTimeControl`). A bare word or a quoted non-`.so`
is a FATAL IO error. Write densely (`writeControl timeStep; writeInterval` about 50) with `purgeWrite 0;`:
`cfd-convergence` needs at least 5 in-window samples.

- **A6.1 — write the QoI FO yourself; never stage FoamAgent's** (`input_writer` emits a bare-word `libs`). Replace
  it with the verified block in `references/qoi-function-objects.md` (wall shear or Cf: `wallShearStress` and a
  `surfaces` sampler), changing only the patch name and the write cadence. The patch is of type `wall`
  (`wallShearStress` skips others) and the sampler's `surfaceFormat` is `raw`, never `csv`.
- **A6.2 — a `libs` FATAL:** rewrite it yourself to the filename above (FoamAgent's repair got it wrong). Never
  delete the FO: that drops the QoI half of the convergence test.
- **A6.3 — before every submission, on every case:** every `libs (...)` in the staged `controlDict` is a quoted
  `"lib*.so"`: a standard one present in `$FOAM_LIBBIN`, a `customModels/...` path built in the case
  (`cfd-code-modify`). `gate.sh case` LIBS checks the quoting; script: `references/qoi-function-objects.md` A6.3.
  A FAIL is not submitted.

### A7 — Numerics by regime
Steady RANS: `steadyState`, bounded convection, SIMPLE with relaxation and a reachable `residualControl` (p `1e-5`,
not `1e-6`). Transient: `backward`, low-dissipation convection, PIMPLE, `adjustTimeStep yes; maxCo` about 1.

### A7b — High-Re external or separated flow: the startup recipe
Unless `plan.numerics_strategy` sets these, any external or separated case at Re ≳ 1e5 gets: `potentialFoam -writep`
before the solver; relaxation `U 0.5, p 0.3`, turbulence 0.5, loosened once residuals fall; bounded convection
(`bounded Gauss linearUpwind grad(U)`, turbulence `bounded Gauss limitedLinear 1`), never plain `Gauss linear`, and
`upwind` only to start (finishing first-order stalls an airfoil); `k`, `omega`, `epsilon` bounded above zero. A run
that ends in seconds or tens of iterations (such a solve takes about 1000–5000), or with a non-finite QoI (or one
near zero where lift is expected), did not solve (`gate.sh freshcheck` FAILs it); never copy a converged case in its
place.

### A8 — Physical properties and the exact model
`nu` and every constant come from the task, cited: incompressible `constant/physicalProperties` with
`viscosityModel constant;` and `nu`; compressible `thermophysicalProperties` with `thermoType` (blocks:
`references/settings-tables.md`). Use the exact model named, never a variant: "base", "standard" or
"Wilcox" k-omega is `kOmega` (`kOmegaSST` only when the task says SST); k-epsilon `kEpsilon`, realizable
`realizableKE`, RNG `RNGkEpsilon`, SA `SpalartAllmaras`. A name in neither this list nor §11's options is NEEDS_INFO.
Override a FoamAgent variant when staging; say so.

# PART B — HOW to build, prove and gate it

### 9. Author with FoamAgent, then prove it with your own cluster run
0. **A task that names a standard tutorial:** copy it on the cluster with `hpc_slurm_command`, after the active
   site's OpenFOAM source line (it sets `$FOAM_TUTORIALS`): `cp -r $FOAM_TUTORIALS/<path> <scratch>/<case>`; then
   Part A's edits.
1. **`foam_agent_plan`, then `foam_agent_input_writer`** (call shapes: `cfd-foamagent` Steps 1 and 3). Check
   `case_solver` against A1.
2. **Stage** each file with `hpc_hpc_write_file` to `<scratch>/<case>/<folder>/<filename>` (the absolute path from
   `hpc_hpc_user_info`), with Part A's edits and the routed fixes (§10) the writer did not make.
3. **Prove it** with the dry-run (§12). Never `foam_agent_run`: it runs serially inside FoamAgent's container.
4. **A failed run of a case FoamAgent authored:** `foam_agent_review` on the log tails; apply the fix it names
   yourself (`hpc_hpc_write_file`, the only way a fix reaches the run); `foam_agent_apply_fixes` only advances
   FoamAgent's copy; re-run within the repair budget (`cfd-error-triage` §CONSULT, §Rules).

### 10. Route what authoring CANNOT cover
FoamAgent knows OpenFOAM, not the mesh, cluster, physics or QoI. A non-trivial geometry:
the mesh first (`../cfd-initial-mesh`, step 6b's cyclic repair included), then only dictionaries whose
`boundaryField` matches its patches, no `blockMeshDict` (never a flat box). Rank count: `../cfd-efficient-parallel`;
the stopping test: `../cfd-convergence`; a compiled model: `../cfd-code-modify`.

### 11. Discovery methods — find, don't guess
- `grep -rl '<feature>' $FOAM_TUTORIALS`: copy the block, and note its file (`fvConstraints`, `fvModels`, a `0/` BC);
  else `find $FOAM_SRC -iname '*<feature>*'` (the path gives the category); `foamHelp` where it exists.
- **The banana trick:** write `type banana;` (or `model banana;`) and run a 1-step probe; OpenFOAM aborts with the
  valid options.
- Confirm every BC, FO, model and source name before staging: its tutorial, `foamHelp` or the banana trick (always
  for an A4 source).

### 12. COMPLETENESS GATE before the full cluster job
All must hold; fix or route what is unmet, or return NEEDS_INFO:
- `case_lib.py topology` passes (A4, A5, cyclic pairs);
- `gate.sh case <case> '<model as the task wrote it>'` passes (MODEL, LIBS, PATCHBC, QOIPATCH, WALLPATCH,
  SAMPLEFMT, CYCLIC, RESIDCTRL, the property rows), and A6.3 passes on every case;
- fields and wall treatment match the model and y+ (A2, A3); the QoI FOs are A6.1's, dense, `purgeWrite 0`;
- the 1-step PARALLEL dry-run at the real rank count (script: `../cfd-experiment/references/dry-run-and-array.md`)
  ends with `End` and no `FOAM FATAL ERROR`, `MPI_Abort`, `nan` or `inf` (a serial one skips `decomposePar` and its
  FATALs). A FATAL is a setup bug: repair it (§9 item 4), re-run, and never send it to the full solve.

## Report

In your prompt's SUBAGENT_RETURN form: the solver and why; each §12 item, met or routed; the QoI FOs and patches; the
dry-run verdict, `job_id` and repair attempts; on a failure, the FATAL block and log tail. Start nothing else: the
lead decides what runs next.

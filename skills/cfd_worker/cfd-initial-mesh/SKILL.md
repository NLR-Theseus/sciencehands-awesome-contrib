---
name: cfd-initial-mesh
description: >
  Mesh-first, geometry-honest: acquire a VALIDATED, physics-appropriate mesh BEFORE any solver runs,
  because auto/blockMesh meshes are frequently poor — or geometrically WRONG — on the first try.
  Given a delegated CFD task, identify the case + turbulence physics, select a real mesh source
  (NASA TMR / ERCOFTAC / GitHub / OpenFOAM tutorials), download it ON Perlmutter (fetch-in-container +
  hpc_hpc_upload_file/download_file), convert with the correct OpenFOAM converter, verify with
  checkMesh + a y+ estimate, and hand the mesh to FoamAgent so it writes ONLY the dictionaries whose
  boundaryField entries match the mesh's ACTUAL patches. If acquisition fails, BUILD a genuine
  blockMeshDict for the real geometry from a cited reference — NEVER a flat/placeholder rectangle —
  and pass a hard GEOMETRY GATE before any solve. The cosolver delegates this when the task needs a
  trustworthy starting mesh (a new geometry, a V&V case, or a run whose first mesh looked bad).
triggers: ["/cfd-initial-mesh", "initial mesh", "acquire mesh", "validated mesh", "get a mesh", "mesh source", "download mesh", "starting mesh", "mesh-first", "build the geometry", "geometry gate"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-initial-mesh  (adapted for ScienceHands)
version: 1.0.0
---
# CFD Initial Mesh (mesh-first, geometry-honest acquisition)

## Operating rules (cfd_worker)
Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs; the rules most relevant here:
- **Issue-driven, never autonomous.** Do exactly the mesh task delegated by the cosolver. Never
  self-decide a new geometry, sweep, or downstream solve. If the task does not pin down the case,
  turbulence approach, Re, or y+ target well enough to choose a mesh, return **NEEDS_INFO** — do
  not guess or fabricate a source.
- **Report, don't publish.** Return a TEXT report to the cosolver (mesh, cited source, format,
  converter, cell count, checkMesh quality, y+ estimate, GEOMETRY-GATE verdict, staged path, job_id
  if any). Never post to GitHub and never auto-invoke `cfd-foamagent` / `cfd-experiment` / viz next.
- **Verify binaries at runtime** with `command -v` before promising a converter, `blockMesh`,
  `checkMesh`, `foamDictionary`, `postProcess`, or `wmake` — the SFAPI key may be expired and the
  toolchain is not guaranteed. Redirect the benign cray-mpich "reloaded with a version change" notice
  (`module load ... 2>/dev/null`) so a harmless stderr line is not misread as a failure.
- **Tools = NERSC MCP + FoamAgent MCP only.** Download/convert/verify happen ON Perlmutter via
  `hpc_slurm_command` and staged scripts written with `hpc_hpc_write_file`; a refinement family
  that needs compute is submitted with `hpc_slurm_submit` (ONE Slurm array), checked once with
  `hpc_slurm_status` and handed off unless it ends inside the task's time box (worker prompt, hard rule 2); case
  dictionaries come from `foam_agent_plan` + `foam_agent_input_writer`.
  Do NOT use local Read/Write/Bash, `./Allrun`, `subprocess.run`, or `file_editor`/`terminal` on
  NERSC paths (those hit the local machine).
- **Parallel-on-Perlmutter is the default** for anything that submits compute; but mesh acquisition
  (curl/convert/checkMesh) is typically a short login/interactive step — no open-ended loop. If a
  refinement family needs compute, submit **ONE Slurm array** (`hpc_slurm_submit`, `--array=0-N`),
  never a serial per-level loop. When any solve IS submitted from here, **size the decomposition per
  `../cfd-efficient-parallel`** (default **~10k cells/rank**): keep a **serial floor** — do NOT
  `decomposePar` a trivially small mesh (run it on one rank); **never over-request** more ranks than
  the target supports; and enforce `numberOfSubdomains == --ntasks == srun -n N` verbatim.
- **Convergence judgement is OUT OF SCOPE here** and is delegated to `../cfd-convergence` /
  `../cfd-mesh-independence` (the QoI-drift/residual math is the cfd_analyst's cfd-stats, via the cosolver):
  a solver's "converged" verdict (residual plateau AND QoI drift, with `endTime` treated only as a
  cap and an honest "not converged" when neither holds) is decided there, not by this mesh skill —
  this skill only produces and geometry-proves the starting mesh.
- **Acquire real → build real → else FAIL. Never a wrong-geometry mesh.** This is the load-bearing
  rule of this skill (see the T1 bug below): a mesh that is the wrong shape makes every downstream
  QoI meaningless. A flat rectangle for a hill/step/airfoil case is a **FAIL**, not a fallback.
- **A TRUSTED acquired mesh is LOCKED — correct around it, NEVER replace it.** Once a mesh
  is acquired from a trusted source (supplied with the task / para-database / NASA-TMR / ERCOFTAC /
  closure-challenge / the grid of a cited JFM or AIAA study) and passes
  the geometry gate, TRUST it: any cyclic / OF-version / patch / BC problem is fixed **IN PLACE** (step
  6b), not by rebuilding. You may NOT abandon a good acquired mesh and build a replacement to dodge a
  fixable error — if an in-place repair truly can't be made, return NEEDS_INFO, never a rebuild.

## The bug this skill exists to kill (read this)
On a live periodic-hill Re=5600 run, the real mesh download (`grid.p3d`) failed and the worker
**silently fell back to FoamAgent's flat-box `blockMeshDict`** — a plain rectangle
(9.0 × 3.035 × 0.1, `edges ;`, **no hill**). `checkMesh` said `Mesh OK.`, the solve "converged,"
and the reattachment QoI was reported — but it was measured on a **flat channel with no separation**,
so the number was physically meaningless. `Mesh OK` proves topology, **not geometry**. This skill
replaces that silent flat-box fallback with: build the *real* geometry from a cited reference, or
**STOP with `status: failed / NEEDS_INFO`**. A flat/placeholder mesh is **never** passed downstream.

## Overview
This skill produces the **starting mesh** for a delegated CFD case — the single most common source
of a bad (or silently wrong) first result. Instead of letting FoamAgent/`blockMesh` improvise a
grid, it **acquires a validated, physics-appropriate mesh first**; if acquisition fails it **builds a
genuine `blockMeshDict` for the actual geometry from a cited reference profile**; it verifies both
quality **and geometry** on Perlmutter; and only then constrains FoamAgent to write the dictionaries
whose `boundaryField` entries match the mesh's **actual** patches. The output is a staged, checked,
**geometry-proven** `constant/polyMesh` (plus a report), ready for the case-generation / running
skills the cosolver may delegate next.

Mesh-first matters because the physics dictates the resolution: a coarse RANS grid is fine for a
wall-function SST run but is completely wrong for an LES/DNS run that needs far finer near-wall and
spanwise resolution. **Geometry-honest** matters because a topologically valid mesh of the *wrong
shape* passes `checkMesh` and "converges" while producing a meaningless answer. Choosing a
*known-good, correct-geometry* grid up front avoids burning Slurm hours on a solve doomed by its mesh.

## When to Use This Skill
Use this skill when the **delegated task requires** a trustworthy starting mesh, e.g.:
- The task names a canonical V&V / benchmark case (flat plate, 2D bump, NASA hump, backward-facing
  step, airfoil, periodic hill, plane channel) where a published reference grid or profile exists.
- The task is a **new geometry** and the cosolver wants a validated mesh secured before any solve.
- A previous run's mesh looked poor OR **wrong-geometry** (a hill/step case that came out flat, high
  non-orthogonality/skewness, unphysical y+, `checkMesh` failed) and the cosolver delegates
  re-acquiring or re-authoring the mesh.
- The task is the mesh half of a larger plan (the cosolver drives requirements → mesh → run
  separately). You do the mesh piece only.

Do NOT use this skill to run a solver, to decide mesh-independence (that is `cfd-mesh-independence`), or to
launch a research campaign. If the task is only "run case X" and a good mesh already exists staged,
that is `cfd-foamagent`/`cfd-experiment`, not this.

## Procedure

### 1. Identify the physics + the intended geometry from the delegated task
Extract, from the task text only (do not invent):
- **Case / geometry** (e.g. periodic hill, flat plate, NACA 0012) and its **defining shape** —
  the characteristic length `h`, domain extents in units of `h`, and the non-trivial boundary
  (curved lower wall, step, airfoil surface). Write these down; they become the GEOMETRY GATE
  acceptance criteria in step 6.
- **Turbulence approach**: RANS / URANS / DES / LES / DNS.
- **Model**: SA, SA-neg, k-omega SST, k-epsilon, WALE/Smagorinsky (LES), etc.
- **Reynolds number** and any given reference dimensions.
- **Target y+** (or infer from approach: wall-function RANS ≈ 30–300; low-Re / SA / SST-resolved
  ≈ y+ ≲ 1; LES/DNS ≈ y+ ~ 1 with fine spanwise Δz+ and streamwise Δx+).

If any of case / geometry / approach / Re / y+ is missing **and** cannot be safely inferred, STOP and
return `NEEDS_INFO` naming exactly what is missing. Do not pick or build a mesh from a guess.

### 2. Select the source by case + physics (priority order)
**HARD RULE: the mesh physics must match the run.** Never hand a coarse RANS grid to an LES/DNS run,
and never hand a wall-function grid to a wall-resolved model. **Acquire a validated mesh FIRST;
building one yourself is the LAST resort (step 5); FAIL before running a wrong-geometry mesh.**

0. **MESH EXPLICITLY PROVIDED (MODE B / MODE A) — use it, do NOT re-acquire or rebuild.** If the task
   gives a mesh at a path (a ready `constant/polyMesh` in a repo/HPC dir, or a grid file to convert at a
   named location), that IS the mesh: stage it to `$SCRATCH` (a ready polyMesh → copy directly, step 3
   path (0); a grid file → convert per step 4), then prove it with `bash $SCRATCH/gate.sh meshcheck
   <case> --domain-volume <m3>` (the plan's `physics_and_modeling.domain_volume_m3`; a 2D mesh: `--domain-area
   <m2>`; a mesh that fills only part of the domain FAILs), and check its statistics (cell count, first-cell
   height, stretching) against what the task or its source states. Do NOT download a different grid or build a `blockMeshDict` when
   a mesh was provided — that silently swaps the geometry the task asked for. (In MODE A the mesh comes with the
   copied base case — `cfd-adapt-case` — and is reused as-is.) Only fall to the sources below when NO mesh is
   provided (MODE C).
1. **NASA Turbulence Modeling Resource** (`https://turbmodels.larc.nasa.gov`) — canonical RANS V&V
   cases (flat plate, 2D bump-in-channel, NASA wall-mounted hump, airfoils): structured **Plot3D**
   grids at multiple refinement levels with documented reference data. Convert with `plot3dToFoam`.
2. **MIT "Closure Challenge" benchmark** (`https://github.com/rmcconke/closure-challenge-benchmark`)
   — periodic hill (Re=5600 + parametric), square duct, NASA hump, curved backward-facing step, each
   as an **OpenFOAM case with a ready `constant/polyMesh`** + RANS/DNS reference data (a ready polyMesh
   needs **no conversion** — see step 3, path (0)).
3. **ERCOFTAC / published DNS-LES databases** — periodic hill, plane channel, TBL. ERCOFTAC KBwiki
   (periodic hill: UFR 3-30, Breuer et al. 2009) for geometry + reference data; and
   **`https://github.com/xiaoh/para-database-for-PIML`**, which ships **ready OpenFOAM periodic-hill
   cases** (`pehill-5-cases-OpenFOAM/case_1p0/constant/polyMesh`; an α=0.5–1.5 hill-steepness family;
   ~15k cells; correct `cyclic`/`wall`/`empty` patches). **VERIFIED on Perlmutter:** `case_1p0`
   downloads onto `$SCRATCH` and passes the geometry gate as a real hill (bottomWall y-extent = h,
   domain 9h × 3.036h) — this is the mesh the T1 run should have used.
4. **The mesh a published study used** — a JFM or AIAA paper (or the database it deposited) that gives
   the grid itself; cite the paper and the file. This counts as a trusted source.
   **Other maintained tutorials / GitHub cases** — a reputable repo with the geometry's mesh or a
   mesh generator; cite the exact repo + commit/path. Also the closest `$FOAM_TUTORIALS` case (verify
   `echo $FOAM_TUTORIALS` at runtime — **OF-10 on Perlmutter has NO periodic-hill tutorial**, so do
   not assume one exists).
5. **Recreate the literature's mesh** (step 5) when no grid file can be obtained: build it from the
   published mesh statistics (cell/node counts per direction, first-cell height, stretching, block layout)
   of a cited study of this geometry, so the result is comparable to that study.
   **LAST RESORT — build a genuine `blockMeshDict` from scratch** (step 5), only if no mesh statistics are
   published, and only from a cited real geometry profile — never a flat placeholder. A recreated or
   from-scratch mesh is self-built: it needs the full refinement study (`cfd-mesh-independence`).
6. **Else FAIL** (`status: failed / NEEDS_INFO`). A wrong-geometry mesh is never acceptable.

Record the **real** source URL/path now — it goes in the report verbatim and is never invented.

### 3. Acquire the mesh → stage into `$SCRATCH`
**Perlmutter login nodes DO have outbound internet** (VERIFIED: `raw.githubusercontent.com` and
`turbmodels.larc.nasa.gov` are reachable), so the way to fetch a mesh onto Perlmutter is a direct
on-cluster **`curl` run via `hpc_slurm_command`**.
> ⚠️ **Tool direction (this bit a prior run):** `hpc_hpc_download_file` copies a file **FROM
> Perlmutter TO the local container** — it **CANNOT fetch from the internet**. **NEVER** use it (or
> `hpc_hpc_upload_file`) to *acquire* a mesh from a URL. Use `hpc_slurm_command` + `curl`.
> `hpc_hpc_download_file` is only for pulling a file back off Perlmutter for local inspection.

**VERIFY the download landed before doing anything else** (also via `hpc_slurm_command`):
`ls -l "$D/constant/polyMesh" && wc -l "$D/constant/polyMesh/owner"` — proceed only if it lists the
expected non-empty files. **You may take the BUILD path (step 5) ONLY after an `ls` of the download
target has shown the download genuinely FAILED** — never build first and claim the mesh was acquired.

**(0) BEST — the source already ships an OpenFOAM `constant/polyMesh`** (MIT closure-challenge,
para-database). Download the polyMesh files directly — **no converter needed** — then jump to the
GEOMETRY GATE (step 6). VERIFIED recipe (periodic hill, α=1.0), run via `hpc_slurm_command`:
```bash
BASE=https://raw.githubusercontent.com/xiaoh/para-database-for-PIML/master/pehill-5-cases-OpenFOAM/case_1p0
D=$SCRATCH/mesh/periodicHill; mkdir -p "$D/constant/polyMesh"; cd "$D/constant/polyMesh"
for f in boundary faces owner neighbour points; do curl -fsSL -o "$f" "$BASE/constant/polyMesh/$f"; done
# -> real ~15k-cell hill; patches bottomWall/topWall=wall, inlet/outlet=cyclic, defaultFaces=empty
```
(Container-fetch equivalent: download each file in the container, then `hpc_hpc_upload_file` it to
`$SCRATCH/mesh/<case>/constant/polyMesh/`.)

**(a) A raw grid file to convert** (NASA TMR Plot3D, Gmsh, Fluent, …): fetch it (on-cluster curl OR
in-container + `hpc_hpc_upload_file`), then convert in step 4. Always CITE the real URL.
```bash
command -v curl || command -v wget
curl -fL -o "$SCRATCH/mesh/<case>/grid.p3d" "<REAL_SOURCE_URL>" && file "$SCRATCH/mesh/<case>/grid.p3d"
```
Use `hpc_hpc_download_file` to pull a converted mesh / `checkMesh` output back for inspection.

**On acquisition failure — DO NOT flatten.** If neither path yields the real grid, you have exactly
two admissible moves: **(step 5) build a genuine `blockMeshDict` for the real geometry from a cited
reference**, or **STOP** (`status: failed`, write `mesh_acquire_failed.json` with the URL + error).
It is **never** admissible to substitute FoamAgent's/blockMesh's flat-box default (that is the T1 bug).
Never substitute a fabricated file or number.

### 4. Convert an acquired grid → `constant/polyMesh` (RIGHT converter)
Detect the actual format first (`file`, header inspection). VERIFY the converter exists before using
it (2>/dev/null keeps a benign module notice from masking the result):

```bash
command -v plot3dToFoam   2>/dev/null   # Plot3D (.p3d/.xyz)  — NASA TMR grids
command -v fluentMeshToFoam 2>/dev/null # Fluent .msh
command -v gmshToFoam       2>/dev/null # Gmsh .msh
command -v ideasUnvToFoam   2>/dev/null # I-DEAS .unv
command -v cfx4ToFoam       2>/dev/null # CFX .geo
command -v star4ToFoam      2>/dev/null # STAR-CCM+/CD-adapco
```
Run the matching converter inside the case directory. If the source already ships a valid
`constant/polyMesh`, use it directly; do **not** hand-write `polyMesh`. Then go to step 6 (GEOMETRY
GATE) — a converted grid is *still* verified, not trusted.

#### 4a. Plot3D (NASA TMR) — pick flags from the FILE'S OWN HEADER, never the case name (VERIFIED)
The recurring `plot3dToFoam` failures were all a **flag ↔ file-type mismatch**, not a case quirk — so
key the decision on the header, and it fires correctly for every grid:
```bash
head -2 grid_file          # line 1 = nBlocks; line 2 = per-block dims
```
- **2 ints per block** (`449 129`) → a **2D** Plot3D grid → `plot3dToFoam -2D <span> grid` (extrudes 1
  cell thick; `<span>` e.g. `1` airfoil, `0.1` step — it only sets thickness, pick anything sane).
- **3 ints per block** (`2 449 129`, i.e. K≥2) → a **3D** grid → `plot3dToFoam grid` (**NO `-2D`**).
- **⛔ NEVER pass `-2D` to a 3D file.** `-2D` makes plot3dToFoam read the header as 2D pairs, so a
  3D multi-block header (`4  2 129 129  2 49 129 …`) desyncs into wrong block dims → a garbage mesh
  (this produced **6,400 cells + 126 illegal** on the backstep 4-block grid; the fix was to use the
  grid's **2D** `.xyz` with `-2D`, or the 3D file with **no** `-2D`).
- **`-noBlank`:** if the grid carries no iblank column, plot3dToFoam FATAL-IO-errors trying to read
  blanks (`FOAM FATAL IO ERROR` right after `Reading N blocks`). Add **`-noBlank`** and retry. (Many
  TMR `.xyz`/`.p3dfmt` grids have no iblank; the airfoil `.p2d` does have it — so this is per-grid,
  read the error, don't assume.)

**VERIFIED recipes (offline on Anvil, OF-10):**
- **NACA0012 — PREFER the validated pre-converted polyMesh (skip the fragile conversion entirely).** Acquire
  `meshes/naca0012_225x65_polyMesh.tar.gz` from the run repo
  (`https://github.com/rabipathak9/sciencehands-cfd-demo/blob/main/meshes/naca0012_225x65_polyMesh.tar.gz` —
  curl the API contents endpoint with `$GH_TOKEN`, `tar xzf` into `constant/`). It is the PROVEN mesh
  (Cp = CFL3D SST ±1% at α=10°, Re=6e6; patches `airfoil`/`farfield`/`front`/`back`).
  Extract it and author `0/`+`system/` for the case (Re=6e6/α=10°/M=0.15: U∞=(51.121,0,9.012), ν=8.65e-6).
  **If you MUST convert a raw Plot3D grid instead:** use the 2D `.p2d`/`.p2dfmt` (not the `.p3d`) with
  `plot3dToFoam -2D <span>`, set the front/back patches to `empty`, then run **`gate.sh meshcheck <case>
  --domain-area <m2>`** (the 2D area: the span you chose does not count). A very
  large Max aspect ratio is normal for a wall-resolved airfoil grid (y⁺≪1 cells) and is a WARN, not a defect —
  read the Tier-1/non-orth/skew rows (`cfd-error-triage`). An earlier note blamed `-2D 1` for an SA divergence; a
  mesh with the same aspect ratio converges, so that was not the cause.
- **Driver–Seegmiller backstep** — `backstep5_2levdn.p2dfmt` is 2D (older copies are named `…_2d.xyz`):
  `plot3dToFoam -noBlank -2D 0.1 <file>` → **79,872 cells** (128×128 + 48×128 + 192×224 + 64×224, the 4 blocks
  joined), no illegal cells. Name its patches from the `.nmf` (`cfd-examples/mesh/plot3d_convert.md`).

#### 4b. Converted grid has ONE `defaultFaces` patch → SPLIT into named patches by location (VERIFIED)
`plot3dToFoam` puts **every** boundary face into a single `defaultFaces` patch — the run cannot apply
BCs to `inlet`/`outlet`/`walls` until they exist as named patches. Multi-block TMR grids ship a
`.nmf` (Neutral Map File) naming each block face (`farfield_riem`→inlet, `back_pressure`→outlet,
`viscous_solid`→walls, `symmetry_*`→symmetry, `one-to-one`→internal block interfaces that must merge).
plot3dToFoam **cannot read the `.nmf`**, so map its BC types onto patches **by geometric location**
(`createPatch` with `surfaceToPatch`/`topoSet` bounding-box or face-normal selection):
- the **thin (2-plane) direction** faces → `type empty` (2D) — e.g. `frontAndBack`, `backPlane`;
- min-x / farfield → `inlet` (patch); max-x → `outlet` (patch); solid surfaces → `wall`
  (`lowerWall`/`upperWall`); symmetry planes → `symmetry`.
The target: every `.nmf` boundary face in a named patch and `defaultFaces` empty. For the TMR step that means inlet,
outlet, the upstream symmetry segment, the floor and top walls of every block, the step face and the front/back
`empty` planes. Find the floor from the mesh, not by assuming y=0: a box at an assumed wall coordinate catches internal faces
and leaves no floor patch (casebook: search "not an external face").

**Do not proceed on an unverified conversion — run the checkMesh PREFLIGHT GATE (step 6 / `gate.sh
meshcheck`): cell count ≈ Σ(iᵢ-1)(jᵢ-1)(kᵢ-1) over the blocks, ZERO illegal cells, the expected
named patches present, and the total volume ≈ the plan's domain volume (`--domain-volume <m3>`; a 2D mesh:
`--domain-area <m2>`; more than 10% off FAILs).**
Cells ≪ header-product, illegal cells > 0, or a lone `defaultFaces` mean the conversion is WRONG (usually the
`-2D`/`-noBlank` flag) — fix the flag and reconvert; never submit it.

### 5. Acquisition genuinely FAILED → BUILD a genuine `blockMeshDict` for the REAL geometry
**⛔ ENTRY GUARD (read before entering this step).** Enter step 5 ONLY when step 3's `ls`
showed the download did NOT land (no grid on disk). **A mesh that WAS acquired from a trusted source
(supplied / para-database / NASA-TMR / ERCOFTAC / closure-challenge / a cited JFM or AIAA study's grid) and
passes the geometry gate is TRUSTED and LOCKED** — a cyclic / OF-version / patch / BC error on it is a **REPAIR task (step 6b, corrected IN
PLACE), NEVER a rebuild trigger.** Do NOT abandon a good acquired mesh and build a replacement to dodge a
*fixable* error — in one case the worker churned the cyclic separation, then built a **FLAT box** and lost
the hill entirely (the exact anti-pattern). If the in-place repair (6b) genuinely cannot be made within
its bounded attempts, return **NEEDS_INFO** — do NOT fall back to building. Otherwise (a genuine
acquisition failure): the goal is a mesh that is **demonstrably the intended shape**, authored from a
**cited reference**, never a flat placeholder. **Resolution first from the literature:** when a cited study
of this geometry publishes its mesh statistics (cells per direction, first-cell height, stretching, block
layout), reproduce them, so the starting mesh is comparable to that study; size from scratch
(`cfd-mesh-quality`) only when none are published. Either way the mesh is self-built and goes through the
refinement study in `cfd-mesh-independence`.

**5a. Obtain the REAL geometry definition from an authoritative source — do NOT type invented
coefficients.** Most benchmark geometries are published as an exact profile:
- **2D periodic hill** — the lower wall is a known **piecewise-polynomial** profile. Pull the exact
  segment coefficients + break-points from the authoritative reference: **ERCOFTAC KBwiki UFR 3-30**
  (`https://www.kbwiki.ercoftac.org/w/index.php/UFR_3-30_Description` and its Test-Case-Studies
  page), Almeida et al. (1993) / Mellen et al. (2000) / **Breuer et al. 2009**, or a reputable
  periodic-hill repository that reproduces them verbatim. The nominal domain is **≈ 9h × 3.035h**
  (with the hill of height `h`); confirm the exact numbers from the source, do not assume them.
- **NASA hump / bump / airfoil** — take the surface coordinates from the NASA TMR geometry files.
- **Backward-facing step** — step height + expansion ratio from the cited experiment (e.g. Driver &
  Seegmiller).

**Anti-hallucination (hard):** the polynomial coefficients / surface coordinates must be **fetched
from the real source at runtime** (fetch-in-container, then read the file). If you **cannot obtain**
the real profile, that is a **FAIL** (`status: failed`, `mesh_geometry_unavailable.json` with the
source you tried) — it is **NOT** a license to emit a flat rectangle or to guess coefficients.

**5b. Construct the non-trivial boundary as graded `polyLine`/`spline` edges.** Sample the real
profile at enough points, and write a `blockMeshDict` (via `hpc_hpc_write_file`) whose lower wall
follows those points — NOT a straight edge. The `edges` block must be **non-empty** for any curved
geometry. For a genuinely **2D** periodic hill the span is a **single-cell `empty` extrusion**: you
author **one** graded lower-wall spline in the z=0 plane and let the 1-cell extrusion carry it across
the span — there is **no** second spanwise spline to grade (a graded back-plane spline only exists in
a true **3D** span with multiple spanwise cells).
```c
// blockMeshDict — SHAPE-BEARING excerpt (periodic hill lower wall).
// Points below are SAMPLED FROM THE CITED PROFILE, not invented; y = f(x) from the reference.
edges
(
    // lower wall: a spline through the real hill-profile samples (crest -> valley -> crest),
    // in the z=0 plane; a 1-cell `empty` extrusion carries it across the span (no 2nd spline).
    spline 0 1
    (
        ( 0.000  <y@x0>  0 ) ( 0.225 <y@x1> 0 ) ( 0.450 <y@x2> 0 ) /* ... real samples ... */
        ( 8.550 <y@xN-1> 0 ) ( 9.000 <y@xN> 0 )
    )
    // (true 3D span only: repeat the matching graded spline on the back plane at z = span)
);
```
Grade toward the lower wall (`simpleGrading`) to hit the y+ target from step 1 — for the CONCRETE
built-mesh targets (first-cell height `h₁` from a skin-friction correlation, growth ratio ~1.1–1.2,
boundary-layer cell count, and the checkMesh quality bars) follow skill **`../cfd-mesh-quality`**. Those
targets apply to a mesh you BUILD; a downloaded validated mesh is EXEMPT (this build path is exactly where
they apply). Then build it with
the OpenFOAM-10 environment (still guarded by `command -v` at runtime). **⚠️ The module-load and
OpenFOAM-source lines are site-specific glue** — take them from skill `cfd-hpc-site` for the ACTIVE
cluster; the Perlmutter lines below (`PrgEnv-gnu cray-mpich`, the CFS `m4756` bashrc) are **ONE
example**, not a hardcode for Anvil/Kestrel:
```bash
module load PrgEnv-gnu cray-mpich/8.1.30 2>/dev/null
source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc 2>/dev/null
export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH
command -v blockMesh 2>/dev/null && blockMesh 2>&1 | tee log.blockMesh | tail -40
```
A missing `End` line / `FOAM FATAL ERROR` in the log means it FAILED — report that, do not claim
success. **An `edges ;` (empty) block on a curved-geometry case is itself a FAIL signal** — a
flat lower wall means the shape was lost; do not proceed.

### 6. GEOMETRY GATE — PROVE it is the intended geometry (HARD, before any solve)
This gate is the fix for the T1 bug. `checkMesh` reporting `Mesh OK.` proves **topology only**; it
does **not** prove the mesh is the right shape. You must additionally prove **geometry** with
copy-pasteable probes, for **both** converted and built meshes. If any check fails, **STOP** with
`status: failed / NEEDS_INFO` and do NOT hand the mesh downstream. (The `module load` / OpenFOAM-source
lines below are the **Perlmutter example** — take the active cluster's from skill `cfd-hpc-site`.)

```bash
module load PrgEnv-gnu cray-mpich/8.1.30 2>/dev/null
source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc 2>/dev/null
# (i) quality + bounding box (topology + extents)
command -v checkMesh 2>/dev/null && checkMesh 2>&1 | tee log.checkMesh | tail -120
grep -iE "Overall number of cells|bounding box|Mesh OK|Failed|non-orthogonality|skewness" log.checkMesh
```
Assert against the step-1 criteria:
- **Bounding box** matches the intended domain (periodic hill: x-extent ≈ 9h, y-extent ≈ 3.035h,
  z = the chosen span). A box that is exactly `9.0 × 3.035 × 0.1` with a **flat** floor is the T1
  flat-box — reject it.
- **Lower wall is demonstrably NON-FLAT.** This is the load-bearing anti-T1 check, so it must probe
  the **lower-wall patch itself**, NOT a global max. The global maximum y over ALL points is the TOP
  wall (~3.035h) whether or not the hill exists, so a global max would PASS the very flat box it must
  catch. Prove the hill by measuring the y-range of the **lower-wall patch's own face points** — it
  must span ~`[0, h]` with a **non-zero crest**, not min==max==0:
```bash
# Read the actual lower-wall patch NAME + its startFace/nFaces (do NOT assume the name):
cat constant/polyMesh/boundary   # find the bottom wall patch (e.g. "bottomWall"/"hills"/"lowerWall")

# PROVEN, dependency-free probe (python3 is on the login node; no OpenFOAM tool required). It reads the
# lower-wall PATCH's own face points and reports their y-extent. VERIFIED on the para-database hill:
# domain x=[0,9], bottomWall y=[0,1.0] extent=1.0 -> "REAL geometry". A flat box gives extent ~0 -> FAIL.
python3 - constant/polyMesh bottomWall <<'PYEOF'
import sys,re
d,LW=sys.argv[1],sys.argv[2]           # LW = the bottom-wall patch name read from the boundary file
def read_list(fn):
    out=[];started=False;count=None
    for ln in open(fn):
        s=ln.strip()
        if not started:
            if s.isdigit():count=int(s)
            elif s.startswith('(') and count is not None:started=True
        elif s.startswith(')'):break
        elif s:out.append(s)
    return out
pts=[tuple(map(float,e.strip('()').split())) for e in read_list(d+'/points')]
faces=[[int(x) for x in re.search(r'\((.*)\)',e).group(1).split()] for e in read_list(d+'/faces')]
bt=open(d+'/boundary').read()
m=re.search(LW+r'\s*\{.*?nFaces\s+(\d+);.*?startFace\s+(\d+);',bt,re.S)
nf,sf=int(m.group(1)),int(m.group(2))
ys=[pts[j][1] for i in range(sf,sf+nf) for j in faces[i]]
ext=max(ys)-min(ys)
print("  %s y=[%.4f,%.4f] extent=%.4f -> %s"%(LW,min(ys),max(ys),ext,"REAL geometry" if ext>1e-3 else "FLAT -> FAIL"))
PYEOF
# (OpenFOAM-native alternative if you prefer: surfaceMeshExtract -patches "(<LW>)" -o LW.obj ; then
#  awk '$1=="v"{print $3}' LW.obj | sort -g | sed -n '1p;$p'  -> min/max y of the LOWER WALL patch.)
```
If the lower-wall patch's crest y is ~0 (flat), or its y-range does not reach ~`h`, the hill is
missing → **FAIL** (this is exactly the silent flat-box). Do not accept it. Do **not** substitute a
global max-y — that reads the roof and would wrongly pass the flat box.
- **Patch types match the case:** streamwise = `cyclic`, top/bottom = `wall`, spanwise = `empty` (2D
  single-cell extrusion) or `cyclic` (true 3D span). Read them, do not assume:
```bash
cat constant/polyMesh/boundary   # actual patch NAMES + TYPES; assert against step-1 requirements
```
- **y+ estimate** for the chosen model: from the geometry's first-cell wall spacing `Δy`, Re, and a
  flat-plate/pipe skin-friction correlation, compute `y+ ≈ Δy · u_τ / ν` and compare to the target
  from step 1. Flag a mismatch (e.g. a y+~50 grid handed to a wall-resolved SST run) as a problem in
  the report — do not silently proceed.

**Gate verdict:** the mesh passes only if (extents ✓) AND (non-trivial boundary demonstrably present
on the lower-wall patch ✓) AND (patch types ✓) AND (checkMesh OK ✓). Otherwise
`status: failed / NEEDS_INFO`. **A mesh that cannot be proven to be the intended geometry is NEVER
passed downstream.**

### 6b. Repair the mesh for OpenFOAM-10 (acquired-mesh version compat) — PROVEN
A mesh from an **older OpenFOAM version** can pass geometry yet still be **rejected by the OF-10
solver**. VERIFIED on Perlmutter: the OF-2.3.x para-database periodic-hill cyclic patches declare
`transform unknown;`, and OF-10 aborts (`FOAM FATAL ERROR: unknown not found in table. Valid:
unspecified rotational none translational`). Repair the cyclic patches in
`constant/polyMesh/boundary` before any run — an OF-10 transform + an explicit `separation`
(streamwise periodicity = pure translation over the domain length `Lx`):
```bash
# for EACH streamwise-cyclic patch, replace `transform unknown;` with two lines:
#   transformType translational;
#   separation (<∓Lx> 0 0);     # inlet: -Lx ; outlet: +Lx   (Lx = domain x-extent, e.g. 9)
# WRONG sign -> checkMesh FATAL "distance between ... is 2*Lx" (or "patch centers is 2*Lx"); FLIP THE SIGN.
# ⛔ Do NOT chase this with matchTolerance (it MASKS the mismatch, does not fix it) and do NOT rebuild the
#    mesh — the fix is the separation SIGN. This is an IN-PLACE correction to the TRUSTED acquired mesh.
checkMesh 2>&1 | grep -iE "Mesh OK|distance|FATAL"   # must print "Mesh OK." with the repaired cyclics
```
Fix any other version-specific incompatibility `checkMesh`/`decomposePar` surfaces (patch-group /
`inGroups` syntax). Rule: a mesh is not "acquired" until `checkMesh` passes **on OF-10** — repair it,
never silently regenerate a fresh (flat) mesh to sidestep the error.

### 7. Hand to FoamAgent — MESH-FIRST integration (only after the gate passes)
This is the standard OpenFOAM order (mesh, then dictionaries):
1. Read the mesh's real patch inventory (`cat constant/polyMesh/boundary`) — actual patch NAMES +
   TYPES. Do not assume.
2. Call `foam_agent_plan` + `foam_agent_input_writer` to write **ONLY** the dictionaries — `0/`
   fields, `constant/*Properties` (transport/turbulence), `system/*` (controlDict, fvSchemes,
   fvSolution, decomposeParDict) — with `boundaryField` entries that **match those patches**
   (cyclic patches get cyclic BCs, empty patches get empty, walls get the wall BC for the model).
3. **RUN THE ACQUIRED MESH — never `blockMesh`.** FoamAgent must NOT generate/overwrite the mesh and
   must NOT emit a `blockMeshDict`; the run script must **not** call `blockMesh`. The staged,
   gate-passed `constant/polyMesh` is the single source of truth. (In a live re-test the worker
   acquired the real hill, then let FoamAgent build a `blockMeshDict` and ran `blockMesh` — that
   *discarded* the validated mesh and FPE-crashed. If FoamAgent proposes a `blockMeshDict`, delete it;
   go straight `decomposePar → solver`, with **no `blockMesh` step**.)
4. **Periodic / closed-domain solver essentials (PROVEN — omit either and it crashes or runs trivial):**
   - **`meanVelocityForce`** — a streamwise-cyclic case has no inlet to drive it, so add a body force in
     `system/fvConstraints`: `momentumForce { type meanVelocityForce; selectionMode all; Ubar (Ub 0 0); }`.
   - **`pRefCell` / `pRefValue`** — with no fixed-pressure boundary, pressure floats; `simpleFoam`
     FATALs (`Unable to set reference cell for field p`) unless `pRefCell 0; pRefValue 0;` is in the
     `SIMPLE` sub-dict of `system/fvSolution`.
5. **Gate before any run:** verify **every** patch in `constant/polyMesh/boundary` has a matching
   `boundaryField` entry in every `0/` field. A missing/mismatched patch is a hard stop — fix or
   return `NEEDS_INFO`; never run with an incomplete `boundaryField`.

If the delegated task additionally asks for a solve (rare here — usually the cosolver routes running
to `cfd-foamagent`/`cfd-experiment`), size the decomposition per `../cfd-efficient-parallel`
(~10k cells/rank, serial floor, no over-request), write `system/decomposeParDict` with
`numberOfSubdomains == --ntasks == srun -n N`, and submit **ONE** job/array via `hpc_slurm_submit`
whose script runs `decomposePar → srun -n N <solver> -parallel → reconstructPar` (**no `blockMesh`**).
Convergence is judged by `../cfd-convergence` (with the cfd_analyst's cfd-stats math, via the
cosolver), not here.

> **PROVEN end-to-end** (a real OpenFOAM-10 run): para-database `case_1p0` mesh → OF-10 cyclic repair
> (step 6b) → FoamAgent writes only dicts+fields (kOmegaSST, `nu=1.786e-4`) + `meanVelocityForce`
> `Ubar (1 0 0)` + `pRefCell/pRefValue` → 2-rank `simpleFoam` → **converged, 2964 iters, ~6-order
> residual drop, ~2 min**. A flat box, a `blockMesh` rebuild, or a missing force/pRef is the failure mode.

### 8. Report to the cosolver (TEXT, do not publish)
Return a concise report containing:
- **Mesh used** (case + refinement level).
- **SOURCE**: the real URL/path, **cited verbatim, never invented** (for a built mesh: the reference
  the profile coefficients came from, e.g. ERCOFTAC KBwiki UFR 3-30 / Breuer et al. 2009).
- **Provenance**: `acquired+converted` (which converter) OR `built blockMeshDict from cited profile`
  OR `FAILED` (with the reason and the `*_failed.json` written). Never label a built mesh as an
  acquired validated one.
- **Cell count**.
- **checkMesh quality**: max non-orthogonality / skewness / aspect ratio + OK/failed verdict.
- **GEOMETRY-GATE verdict** (step 6): bounding box vs intended extents, the non-flat proof
  (lower-wall-patch crest y ≈ h / y-range ~[0, h]), patch-type check — PASS/FAIL. This is mandatory;
  a mesh reported without a geometry-gate verdict is incomplete.
- **y+ estimate** vs the target for the model (and a flag if mismatched).
- **Staged path** on `$SCRATCH` (the `constant/polyMesh` location) and **job_id** if any Slurm work ran.
- If **no valid geometry could be obtained**: say so explicitly and return `status: failed /
  NEEDS_INFO`. **Never** present a flat/placeholder or wrong-geometry mesh as usable.

## Safety + honesty rules (verbatim — do not relax)
- **Acquire real → build real → else FAIL.** Never emit a flat rectangle / FoamAgent flat-box for a
  case whose geometry is non-trivial. A wrong-geometry mesh is a FAIL, not a fallback.
- **Never invent data / sources / coefficients.** Cite the real mesh source / URL / reference. Never
  fabricate a mesh source, cell count, quality metric, reference grid, or **polynomial coefficients /
  surface coordinates**. If a value can't be obtained, write `mesh_<pattern>_failed.json` — never a
  fake number and never a guessed profile.
- **`Mesh OK` is not geometry.** `checkMesh` proves topology only; the GEOMETRY GATE (step 6) proves
  shape — and proves it on the **lower-wall patch**, never via a global max-y (that reads the roof).
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line in a `blockMesh`/`checkMesh` log, an
  MPI_Abort/segfault, or `nan`/`inf` is NOT success — report failure.
- **Never hand-write `polyMesh`.** Convert with the right tool or author a `blockMeshDict`; mesh
  binary files are generated, never edited by hand.
- **Never edit files outside the case directory**, and never write to NERSC paths with local
  `file_editor`/`terminal`.
- **Verify binaries at runtime** (`command -v ... 2>/dev/null`); do NOT hard-code that a converter,
  `blockMesh`, `checkMesh`, `foamDictionary`, `surfaceMeshExtract`, or `$FOAM_TUTORIALS` exists — the
  SFAPI key may be expired and the toolchain is not guaranteed. Redirect the benign cray-mpich reload
  notice so it is not misread as an error.
- **Decomposition invariant** (if a solve is submitted): `numberOfSubdomains == --ntasks == srun -n N`,
  sized per `../cfd-efficient-parallel` (~10k cells/rank), serial floor for a small mesh, no over-request.
- **Headless rendering** (`xvfb` / `OFF_SCREEN`) if any mesh preview image is produced.

## Stateless re-entry
If the mesh acquisition/convert/build involved a Slurm job, always return its **job_id** and support
the "collect results for job `<id>`" re-entry: re-attach with `hpc_slurm_status` /
`hpc_slurm_command` (log tails, `checkMesh`, the geometry-gate probes), then produce the step-8
report. Continuity is the job_id + the study record (`progress.log`, the files under STUDY_ROOT) — never a
private `state.json`/checkpoint.

## Cross-links
- Operating contract: your system prompt and `../cfd-worker-workflow/SKILL.md`.
- Physical case completeness after the mesh (solver/fields/BC-per-patch/sources/**pRef**/**meanVelocityForce**/QoI FOs + the FoamAgent `review`→`apply_fixes` repair loop): `../cfd-case-setup/SKILL.md`.
- Case generation (mesh routing `custom_mesh`/`copied_case`): `../cfd-foamagent/SKILL.md`.
- RANS near-wall + quality targets for a BUILT mesh (y+ regime, first-cell height, growth ratio, BL cells, checkMesh bars): `../cfd-mesh-quality/SKILL.md` — applies to meshes built from scratch; a downloaded validated mesh is exempt.
- Grid-convergence / mesh-independence study (formal Richardson/GCI): `../cfd-mesh-independence/SKILL.md`.
- Requirement shaping: `../cfd-requirements/SKILL.md`; running: `../cfd-experiment/SKILL.md`.
- Convergence verdict + checkMesh-quality / y+ numerics: `../cfd-convergence/SKILL.md` + the
  cfd_analyst's cfd-stats (via the cosolver) — invoked by the cosolver, not auto-chained.
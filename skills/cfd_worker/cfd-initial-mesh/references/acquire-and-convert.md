# cfd-initial-mesh reference: mesh sources, fetch recipes and converters (steps 2-4)

Open this to pick a source (SKILL.md step 2), to fetch a mesh (step 3) or to convert a grid (step 4, 4a, 4b).
The rules are in SKILL.md; this holds the per-source detail and the verified recipes.

## Sources, in priority order (step 2, after item 0: a provided mesh)

1. **NASA Turbulence Modeling Resource** (`https://tmbwg.github.io/turbmodels/`; the old
   `turbmodels.larc.nasa.gov` redirects) — canonical RANS V&V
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
   `echo $FOAM_TUTORIALS` at runtime — **OF-10 has NO periodic-hill tutorial**, so do
   not assume one exists).
5. **Recreate the literature's mesh** (step 5) when no grid file can be obtained: build it from the
   published mesh statistics (cell/node counts per direction, first-cell height, stretching, block layout)
   of a cited study of this geometry, so the result is comparable to that study.
   **LAST RESORT — build a genuine `blockMeshDict` from scratch** (step 5), only if no mesh statistics are
   published, and only from a cited real geometry profile — never a flat placeholder. A recreated or
   from-scratch mesh is self-built: it needs the full refinement study (`cfd-mesh-independence`).
6. **Else FAIL** (`status: failed / NEEDS_INFO`). A wrong-geometry mesh is never acceptable.

## Fetch recipes (step 3)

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
`<scratch>/mesh/<case>/constant/polyMesh/`, `<scratch>` being the absolute path `hpc_hpc_user_info` returned: the
upload tool never expands a literal `$SCRATCH` (on an SSH site the file lands under `~/$SCRATCH/`).)

**(a) A raw grid file to convert** (NASA TMR Plot3D, Gmsh, Fluent, …): fetch it (on-cluster curl OR
in-container + `hpc_hpc_upload_file`), then convert in step 4. Always CITE the real URL.
```bash
command -v curl || command -v wget
curl -fL -o "$SCRATCH/mesh/<case>/grid.p3d" "<REAL_SOURCE_URL>" && file "$SCRATCH/mesh/<case>/grid.p3d"
```
Use `hpc_hpc_download_file` to pull a converted mesh / `checkMesh` output back for inspection.

## Converters (step 4)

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
  blanks (`FOAM FATAL IO ERROR` right after `Reading N blocks` or `Reading N blanks`). Add **`-noBlank`** and
  retry. (Many TMR `.xyz`/`.p3dfmt` grids have no iblank, nor does the NACA 0012 `n0012_225-65.p2dfmt`; an older
  airfoil `.p2d` had one — so this is per-grid, read the error, don't assume.)

**VERIFIED recipes (offline on Anvil, OF-10):**
- **NACA0012 — a mesh the task names comes first (step 0).** Otherwise convert the TMR 225×65 grid as below: the
  case folder `cfd-examples/cases/naca0012/` records where to get it and the cell count, patches and validation of
  the mesh a validated run converted from it, to check yours against.
  **Converting the 2D TMR grid:** use the 2D `.p2d`/`.p2dfmt` (not the `.p3d`) with
  `plot3dToFoam -2D <span>` (add `-noBlank` for a file with no blanking column, e.g. `n0012_225-65.p2dfmt`), set the front/back patches to `empty`, then run **`gate.sh meshcheck <case>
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

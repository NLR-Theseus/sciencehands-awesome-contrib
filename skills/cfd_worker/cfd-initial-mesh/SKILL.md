---
name: cfd-initial-mesh
description: >
  Mesh-first, geometry-honest: acquire a VALIDATED, physics-appropriate mesh BEFORE any solver runs, because
  auto/blockMesh meshes are frequently poor — or geometrically WRONG — on the first try. Given a delegated CFD task,
  identify the case + turbulence physics, select a real mesh source (NASA TMR / ERCOFTAC / GitHub / OpenFOAM
  tutorials), download it ON the cluster (fetch-in-container + hpc_hpc_upload_file/download_file), convert with the
  correct OpenFOAM converter, verify with checkMesh + a y+ estimate, and hand the mesh to FoamAgent so it writes ONLY
  the dictionaries whose boundaryField entries match the mesh's ACTUAL patches. If acquisition fails, BUILD a genuine
  blockMeshDict for the real geometry from a cited reference — NEVER a flat/placeholder rectangle — and pass a hard
  GEOMETRY GATE before any solve. The cosolver delegates this when the task needs a trustworthy starting mesh (a new
  geometry, a V&V case, or a run whose first mesh looked bad).
triggers: ["/cfd-initial-mesh", "initial mesh", "acquire mesh", "validated mesh", "get a mesh", "mesh source", "download mesh", "starting mesh", "mesh-first", "build the geometry", "geometry gate"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-initial-mesh  (adapted for ScienceHands)
version: 2.0.0
---
# CFD Initial Mesh (mesh-first, geometry-honest acquisition)

The rules are here; the per-source detail, fetch recipes, converter flags, the build recipe and the geometry probes
are in `references/` beside this file (`acquire-and-convert.md`, `build-blockmesh.md`, `geometry-probe.md`).

## Operating rules (cfd_worker)
Your operating contract is your system prompt and skill `cfd-worker-workflow` (the order of your steps); the
prompt wins where this summary differs; the rules most relevant here:
- **Acquire real → build real → else FAIL. Never a wrong-geometry mesh.** A mesh of the wrong shape makes every
  downstream QoI meaningless; a flat rectangle for a hill, step or airfoil is a FAIL, not a fallback. `checkMesh`'s
  `Mesh OK` proves topology, not geometry (one run reported a reattachment length measured on a flat channel).
- **A trusted acquired mesh is LOCKED.** One supplied with the task or from a trusted source (para-database, NASA
  TMR, ERCOFTAC, closure-challenge, a cited study's grid) that passes the geometry gate is corrected IN PLACE (step
  6b), never replaced to dodge a fixable error; a repair that cannot be made is NEEDS_INFO, never a rebuild.
- **Never hand-write `polyMesh`:** convert with the right tool or author a `blockMeshDict`.
- Convergence and mesh independence are decided elsewhere (`../cfd-convergence`, `../cfd-mesh-independence`).

## Procedure

### 1. Identify the physics + the intended geometry from the delegated task
From the task only: the case and its defining shape (the length `h`, domain extents in `h`, the non-trivial
boundary), which become step 6's criteria; the turbulence approach and model; Re; the target y+ (wall-function RANS
about 30–300; wall-resolved about 1; LES/DNS about 1 with fine Δx+ and Δz+). Missing and not safely inferable:
NEEDS_INFO. Never pick or build a mesh from a guess.

### 2. Select the source by case + physics (priority order)
**The mesh physics matches the run:** never a coarse RANS grid for LES/DNS, never a wall-function grid for a
wall-resolved model.

0. **A mesh the task provides is THE mesh** (a `constant/polyMesh` or a grid file at a named path): stage it (step 3;
   a grid file is converted, step 4), then `bash <gate> meshcheck <case> --domain-volume <m3>` (`<gate>`:
   `cfd-worker-workflow` §0; the plan's `physics_and_modeling.domain_volume_m3`; 2D: `--domain-area <m2>`; a mesh
   filling part of the domain FAILs), and check its statistics (cells, first-cell height, stretching) against what
   the task or source states. Never download another grid or build one: that swaps the geometry the task asked for.
   An adapted case reuses its base case's mesh (`cfd-adapt-case`).
1. NASA TMR (Plot3D grids at several levels, with reference data); 2. the MIT closure-challenge benchmark (ready
   polyMesh); 3. ERCOFTAC and published DNS/LES databases, and the para-database (ready OpenFOAM periodic-hill cases);
   4. the grid a published study used (cited), or a reputable repository or the closest `$FOAM_TUTORIALS` case;
   5. recreate the literature's mesh from its published statistics, else build one from a cited profile (step 5;
   self-built: it needs the refinement study of `cfd-mesh-independence`); 6. else FAIL (`failed`/NEEDS_INFO).
   URLs and per-source detail: `references/acquire-and-convert.md`.

Record the real source URL or path now; it goes in the report verbatim and is never invented.

### 3. Acquire the mesh → stage into `$SCRATCH`
Fetch on the cluster with `curl` through `hpc_slurm_command` when the active row's `login_node.internet` is true
(`must_verify`: probe once, `curl -sSI -m 15 <url>`; false or no answer: ask). `hpc_hpc_download_file` copies FROM
the cluster and cannot fetch a URL; never use it (or `hpc_hpc_upload_file`) to acquire a mesh from a URL. A file
already fetched in your container may be uploaded with `hpc_hpc_upload_file`. A source that ships a
`constant/polyMesh` needs no converter. Recipes: `references/acquire-and-convert.md`.

**Verify it landed before anything else:** `ls -l "$D/constant/polyMesh" && wc -l "$D/constant/polyMesh/owner"`.
Only an `ls` that shows the download failed opens step 5. On a failure, either build the real geometry (step 5) or
stop (`failed`, `mesh_acquire_failed.json` with the URL and error); never FoamAgent's or `blockMesh`'s flat box, a
fabricated file or a number.

### 4. Convert an acquired grid → `constant/polyMesh` (RIGHT converter)
Detect the format (`file`, the header) and verify the converter with `command -v` (`plot3dToFoam`,
`fluentMeshToFoam`, `gmshToFoam`, `ideasUnvToFoam`, `cfx4ToFoam`, `star4ToFoam`). A converted grid is still verified
(step 6), not trusted.

#### 4a. Plot3D — the flags come from the file's own header
`head -2 <grid>`: 2 integers per block is 2D (`plot3dToFoam -2D <span>`), 3 is 3D (no `-2D`; `-2D` on a 3D file
desyncs the blocks into a garbage mesh). A grid without an iblank column FATALs after `Reading N blocks`: add
`-noBlank`. Verified recipes (NACA0012, the backstep): `references/acquire-and-convert.md`.

#### 4b. One `defaultFaces` patch → split it into named patches by location
`plot3dToFoam` puts every boundary face in `defaultFaces` and cannot read the `.nmf`. Map the `.nmf` face types onto
patches by location (`createPatch`, `topoSet` boxes or face normals): thin direction `empty`, inlet, outlet, walls,
symmetry, until `defaultFaces` is empty. Find a wall from the mesh, never by an assumed coordinate. The `.nmf` type
map and the target patch lists: `references/acquire-and-convert.md`.

Then `gate.sh meshcheck`: cells ≈ Σ(i−1)(j−1)(k−1) over the blocks, zero illegal cells, the named patches present,
volume within 10 % of `--domain-volume` (2D `--domain-area`). Otherwise the conversion is wrong: fix the flag and
reconvert; never submit it.

### 5. Acquisition genuinely FAILED → BUILD a genuine `blockMeshDict` for the REAL geometry
**ENTRY GUARD:** only when step 3's `ls` showed nothing landed. An acquired trusted mesh with a cyclic, version,
patch or BC error is a step 6b repair, never a rebuild (one worker churned the cyclic separation, then built a flat
box and lost the hill); an impossible repair is NEEDS_INFO. Then:
- the geometry comes from an authoritative source fetched at runtime (an exact profile, surface coordinates, a step
  height), never typed or guessed; unobtainable is `failed` with `mesh_geometry_unavailable.json`;
- reproduce a cited study's mesh statistics when published, else size it with `cfd-mesh-quality`'s targets;
- the curved wall is graded `spline`/`polyLine` edges through the sampled profile: an empty `edges ;` on a curved
  case is a FAIL; a 2D case is a one-cell `empty` extrusion with the same curved edge on its front and back planes;
- `blockMesh` with the active site's environment lines; no `End` or a FATAL in its log is a failure.

Recipe: `references/build-blockmesh.md`. A built mesh goes through `cfd-mesh-independence`.

### 6. GEOMETRY GATE — PROVE it is the intended geometry (HARD, before any solve)
For every mesh, converted or built (probes: `references/geometry-probe.md`):
- `checkMesh` passes, and the bounding box matches step 1's extents;
- **the non-trivial boundary is there:** measure the y-range of the lower-wall PATCH's own face points (name it from
  `constant/polyMesh/boundary`); it must span about `[0, h]`. A global maximum y reads the roof and passes the flat
  box: never use it;
- patch names and types match the case (streamwise `cyclic`, walls `wall`, a 2D span `empty`, a true 3D span
  `cyclic`);
- a y+ estimate (`Δy·u_τ/ν` from a skin-friction correlation) against step 1's target; a mismatch is flagged.

Any failure: `failed`/NEEDS_INFO, and the mesh is not handed on.

### 6b. Repair the mesh for OpenFOAM-10 (acquired-mesh version compat)
An older-version mesh can pass the geometry gate and still be rejected by OpenFOAM-10. A cyclic patch with
`transform unknown;` (`unknown not found in table`) becomes, for each streamwise-cyclic patch,
`transformType translational;` and `separation (<∓Lx> 0 0);` (inlet `-Lx`, outlet `+Lx`, `Lx` the domain length).
`distance between ... is 2*Lx` means the sign is wrong: flip it. Never `matchTolerance` (it masks the mismatch) and
never a rebuild. Fix other version syntax (`inGroups`) the same way, in place. The mesh is acquired only when
`checkMesh` prints `Mesh OK.` on OpenFOAM-10.

### 7. Hand to FoamAgent — MESH-FIRST integration (only after the gate passes)
FoamAgent writes only the dictionaries, with a `boundaryField` for each real patch (`cfd-case-setup`). A
`blockMeshDict` it proposes is deleted, and the run never calls `blockMesh` (one run discarded the validated hill
that way). A periodic case needs `meanVelocityForce`; a periodic or closed one needs `pRefCell` (`cfd-case-setup` A4,
A5).

### 8. Report to the cosolver (TEXT, do not publish)
The mesh (case, level); the source verbatim (for a built mesh, the reference of its profile); provenance
(`acquired`, `acquired+converted` with the converter, `built from a cited profile`, or `FAILED` with its file; never
a built mesh called acquired); cells; checkMesh quality (non-orthogonality, skewness, aspect ratio); the geometry-gate
verdict with its numbers (box, lower-wall range, patch types); the y+ estimate against the target; the staged path
and any `job_id`. A mesh reported without a geometry-gate verdict is incomplete.

## Stateless re-entry
"Collect results for job `<id>`": re-attach with `hpc_slurm_status`/`hpc_slurm_command` (log tails, `checkMesh`, the
probes), then report. Continuity is the `job_id` and the study record, never a private state file.

## Cross-links
`../cfd-case-setup` (case completeness after the mesh), `../cfd-mesh-quality` (targets for a built mesh; a validated
download is exempt), `../cfd-mesh-independence` (the refinement study), `../cfd-error-triage` (checkMesh rows).

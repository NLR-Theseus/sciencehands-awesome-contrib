# cfd-initial-mesh reference: building a blockMeshDict for the real geometry (step 5)

Open this only after SKILL.md step 5's entry guard holds: the download genuinely failed. The geometry comes
from a cited source at runtime, never typed in.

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
geometry. For a genuinely **2D** case (the periodic hill, a hump) the span is a **single-cell `empty`
extrusion**, but blockMesh does not carry a curved edge across it: an edge you do not list stays straight.
Write the **same** curved edge (`spline` or `polyLine`) on **both** planes, the front (z = 0) and the back
(z = span), with the same samples and only z changed, as the case library's
`periodic_hill_re5600_sa/scripts/gen_blockmesh.py` does. A curved edge on the front plane alone gives a
curved front wall and a straight back wall, and the case is no longer 2D.
```c
// blockMeshDict — SHAPE-BEARING excerpt (periodic hill lower wall), for hex (0 1 2 3 4 5 6 7)
// with 4-7 the back-plane copies of 0-3.
// Points below are SAMPLED FROM THE CITED PROFILE, not invented; y = f(x) from the reference.
edges
(
    // lower wall: a spline through the real hill-profile samples (crest -> valley -> crest),
    // on the front plane (z = 0) ...
    spline 0 1
    (
        ( 0.000  <y@x0>  0 ) ( 0.225 <y@x1> 0 ) ( 0.450 <y@x2> 0 ) /* ... real samples ... */
        ( 8.550 <y@xN-1> 0 ) ( 9.000 <y@xN> 0 )
    )
    // ... and the same samples on the back plane (z = span); an edge left out stays straight
    spline 4 5
    (
        ( 0.000  <y@x0>  <span> ) ( 0.225 <y@x1> <span> ) /* ... the same samples ... */
        ( 9.000 <y@xN> <span> )
    )
);
```
Grade toward the lower wall (`simpleGrading`) to hit the y+ target from step 1 — for the CONCRETE
built-mesh targets (first-cell height `h₁` from a skin-friction correlation, growth ratio ~1.1–1.2,
boundary-layer cell count, and the checkMesh quality bars) follow skill **`cfd-mesh-quality`**. Those
targets apply to a mesh you BUILD; a downloaded validated mesh is EXEMPT (this build path is exactly where
they apply). Then build it with
the OpenFOAM-10 environment (still guarded by `command -v` at runtime). **⚠️ The environment lines are
site-specific glue** — take them from the ACTIVE site's row (skill `cfd-hpc-site` → `HPC_SITES.md`):
```bash
# a module line among them: append 2>/dev/null (its benign notice is not an error)
<env_lines of the active site, verbatim and in order (cfd-hpc-site → HPC_SITES.md)>
command -v blockMesh 2>/dev/null && blockMesh 2>&1 | tee log.blockMesh | tail -40
```
A missing `End` line / `FOAM FATAL ERROR` in the log means it FAILED — report that, do not claim
success. **An `edges ;` (empty) block on a curved-geometry case is itself a FAIL signal** — a
flat lower wall means the shape was lost; do not proceed.

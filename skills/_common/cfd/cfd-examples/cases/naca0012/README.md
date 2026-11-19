# NACA 0012 airfoil (Re = 6e6, α = 10°): the validated mesh and where its grid comes from

**What this folder records:** which public grid a validated OpenFOAM-10 run converted, and how the converted mesh was
checked, so a run can rebuild a mesh from the same grid and check it against this record. It is not a template (no
`instantiate.py`). A mesh the task names always comes first (skill `cfd-initial-mesh`, §2 item 0); this one is the
next choice.

- **Grid:** the NASA TMR 225×65 grid, `https://tmbwg.github.io/turbmodels/NACA0012_grids/n0012_225-65.p2dfmt`, and its
  boundary map `n0012_225-65.nmf` in the same folder (grid page: `https://tmbwg.github.io/turbmodels/naca0012_grids.html`).
  225×65 is the second level of the TMR family (113×33, 225×65, 449×129, …).
- **Pin (as fetched 2026-11-18):** `n0012_225-65.p2dfmt` 711,788 bytes, sha256
  `66817d6bbc9353cb0ca9867f958da1bcce6485f7d68ec7038362a341bdb0fa8c`; `n0012_225-65.nmf` 957 bytes, sha256
  `c6c32668f19bbd1a89510dfeb3a43c924137ae90afa7772eeb83875f9d9b34b0`. Check the download with `sha256sum`. A different
  file is a different grid: say so, and do not claim this record's validation for it. (The validated run pinned only
  its converted mesh, not the grid file: this pin was taken when the record moved to the public grid, so a matching
  file means the same TMR grid level and cell count, not a byte-identical mesh.)
- **Plane:** set U, `liftDir` and `dragDir` from the mesh's own plane (the rule: `cfd-examples/case-setup-notes.md`
  §B). A `-2D` conversion of this `.p2dfmt` lies in **x-y** (z is the span); the validated run's mesh lay in x-z.
- **Conversion:** `cfd-initial-mesh/references/acquire-and-convert.md`, "Converting the 2D TMR grid", then name
  the patches (§4b there). This file has no blanking column:
  `plot3dToFoam -noBlank -2D <span> n0012_225-65.p2dfmt` (without `-noBlank` it FATALs after "Reading 14625 blanks").
  Tested 2026-11-18 with OpenFOAM-10 and span 0.01: 14,336 cells, x-y plane, span in z, the whole boundary in one
  `defaultFaces` patch (split it, §4b); `checkMesh` fails only on the maximum aspect ratio, which is normal for a
  wall-resolved airfoil grid (`cfd-error-triage`). The validated conversion was made thin in span.
- **Size:** 14,336 cells, 2D (one cell thick). It is below the ~20k serial floor, so it runs serial (skill
  `cfd-efficient-parallel`).
- **Patches:** `airfoil` (wall), `farfield` (patch), `front` and `back` (`empty`).
- **Validation:** a Spalart–Allmaras run on it matched CFL3D SST's Cp within ±1% at α = 10°, Re = 6e6. A conversion
  with a different cell count or patch set is a different mesh, and this validation does not cover it.
- **Operating point it was used at:** Re = 6e6, α = 10°, M = 0.15 run incompressible: |U∞| = 51.91, ν = 8.65e-6.
  On a converted x-y mesh: `U (51.121 9.012 0)`, `liftDir (-0.1736 0.9848 0)`, `dragDir (0.9848 0.1736 0)`; the
  validated x-z mesh used `(51.121 0 9.012)`. A Cl near 0 at α = 10° means the angle is in the wrong plane
  (`cfd-examples/case-setup-notes.md` §B). Author `0/` and `system/` for the task's own operating point.
- **Reference values:** skill `cfd-case-knowledge` (the NACA 0012 row) and the NASA TMR pages it names.

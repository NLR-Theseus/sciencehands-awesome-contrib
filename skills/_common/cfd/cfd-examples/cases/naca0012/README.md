# NACA 0012 airfoil (Re = 6e6, α = 10°): a validated pre-converted mesh

**What this folder records:** where a validated OpenFOAM-10 mesh for this case came from and how it was checked, so a
run can skip the fragile Plot3D conversion. It is not a template (no `instantiate.py`). A mesh the task names always
comes first (skill `cfd-initial-mesh`, §2 item 0); this one is the next choice. Its source is one team's repository,
which another team may not be able to read: when it cannot be reached, convert the NASA TMR grid
(`cfd-initial-mesh/references/acquire-and-convert.md`, "If you MUST convert a raw Plot3D grid instead") or ask.

- **Mesh:** `meshes/naca0012_225x65_polyMesh.tar.gz` in the team's run repository
  (`https://github.com/rabipathak9/sciencehands-cfd-demo/blob/main/meshes/naca0012_225x65_polyMesh.tar.gz`). Fetch it
  through the GitHub API contents endpoint with a token that can read that repository, then `tar xzf` it into
  `constant/` (it unpacks to `polyMesh/`).
- **Pin:** added in commit `1aac70e285a63fb296ac7c1d905f0b9234066460` (2026-08-04); 704,038 bytes, sha256
  `533be29325e021df1cf3a482f0ebef15aebb1673600df1937f83deb38239abe9`. Check the download with `sha256sum` before use: a
  different file is a different mesh.
- **Size:** 14,336 cells, 2D (one cell thick); 225×65 is the second level of the TMR family (113×33, 225×65, 449×129,
  …). It is below the ~20k serial floor, so it runs serial (skill `cfd-efficient-parallel`).
- **Patches:** `airfoil` (wall), `farfield` (patch), `front` and `back` (already `empty`).
- **Validation:** a Spalart–Allmaras run on it matched CFL3D SST's Cp within ±1% at α = 10°, Re = 6e6 (the commit
  above); the conversion was made thin in span, which keeps the aspect ratios sane.
- **Operating point it was used at:** Re = 6e6, α = 10°, M = 0.15 run incompressible: U∞ = (51.121, 0, 9.012),
  ν = 8.65e-6. Author `0/` and `system/` for the task's own operating point.
- **Reference values:** skill `cfd-case-knowledge` (the NACA 0012 row) and the NASA TMR pages it names.

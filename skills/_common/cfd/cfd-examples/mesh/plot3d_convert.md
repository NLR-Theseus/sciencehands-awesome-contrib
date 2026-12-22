# EXAMPLE (adapt me): NASA-TMR Plot3D → OpenFOAM, keyed on the FILE HEADER (not the case name)

The recurring conversion failures were all a **flag ↔ file-type mismatch**. Read the header, pick the flag:

```bash
head -2 grid_file          # line 1 = nBlocks ; line 2 = per-block dims
```

| header (per block) | grid type | command |
|---|---|---|
| **2 ints** (`449 129`) | 2D | `plot3dToFoam -2D <span> grid`  (extrudes 1 cell thick; span e.g. 1) |
| **3 ints** (`2 449 129`, K≥2) | 3D | `plot3dToFoam grid`  (**NO `-2D`**) |

- **⛔ NEVER pass `-2D` to a 3D file** — it reads the 3D header as 2D pairs → block dims desync → garbage
  (backstep: 6,400 cells + 126 illegal). Use the grid's 2D `.xyz` with `-2D`, or the 3D file with NO `-2D`.
- **`-noBlank`**: if the grid has no iblank column, plot3dToFoam FATAL-IO-errors right after "Reading N blocks".
  Add `-noBlank` and retry. (Per-grid: read the error, don't assume.)

**VERIFIED:** NACA0012 `n0012_449-129.p2d` (2D) → `plot3dToFoam -2D 1 n0012_449-129.p2d`, then set front/back to `empty`.
Backstep `backstep5_2levdn.p2dfmt` (2D; older copies are named `…_2d.xyz`) → `plot3dToFoam -noBlank -2D 0.1 …` → 79,872 cells.

## After conversion: split the lone `defaultFaces` into named patches (multi-block TMR grids)
`plot3dToFoam` puts every boundary face in one `defaultFaces` patch. The `.nmf` (Neutral Map File) names each
block face (`farfield_riem`→inlet, `back_pressure`→outlet, `viscous_solid`→walls, `symmetry_*`→symmetry,
`one-to-one`→internal block interfaces). plot3dToFoam can't read it, so split by geometric location
(`createPatch` + `surfaceToPatch`/`topoSet` bounding-box or normal): thin (2-plane) faces → `empty`; min-x →
`inlet`; max-x → `outlet`; solid surfaces → `wall`. **Read the `.nmf` before splitting: it says which block faces are
walls.** Do not assume a wall's coordinate. On the TMR step the floor is the `viscous_solid` face of blocks 3–4 and
the mesh extends below y=0; a `topoSet` box placed at y=0 caught 17,727 faces, internal ones among them, and `createPatch` failed
(#141), which was misread as a wall "merged" into a block interface. Keep each box tight around its boundary and
check that `defaultFaces` ends up empty. Then verify: `bash gate.sh meshcheck <case> <min_cells> <expected,patches> --domain-volume <m3>` (a 2D grid: `--domain-area <m2>`) (cells vs expected,
0 illegal, named patches present, not a lone defaultFaces, total volume or 2D area vs the plan's).

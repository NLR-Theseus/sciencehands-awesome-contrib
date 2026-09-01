---
name: cfd-mesh-independence
description: >
  Establish that the reported QoI is a property of the PHYSICS, not of the mesh — the spatial-V&V half
  that iteration-convergence (cfd-convergence, temporal) and single-mesh quality (cfd-mesh-quality) do NOT
  cover. Run the SAME case at 2-3 systematically-refined resolutions, extract the SAME QoI each time, and
  confirm it has stopped changing with refinement (relative change between the two finest meshes below a
  declared tolerance). A single mesh gives ONE number with no error bar; reattachment/Cf can drift by tens
  of percent between a coarse and a fine mesh, so a lone value is not yet a result. Reports the QoI-vs-
  resolution trend + a mesh-independence verdict; if still drifting at the finest mesh, says so (the value
  is mesh-DEPENDENT) instead of crowning it converged.
triggers: ["/cfd-mesh-independence", "mesh independence", "grid independence", "grid convergence", "mesh refinement study", "spatial convergence", "GCI", "resolution study", "is the mesh fine enough"]
version: 1.0.0
---
# cfd-mesh-independence — the QoI must be the physics, not the mesh

## Why this exists (the gap it fills)
Three DIFFERENT questions get conflated as "converged":
- **Temporal** — did the iteration settle? → `cfd-convergence` (QoI-plateau AND residual-floor).
- **Single-mesh quality** — is THIS mesh well-formed (non-orthogonality, y+, geometry)? → `cfd-mesh-quality`.
- **Spatial (this skill)** — is the QoI independent of the mesh RESOLUTION? Only answerable by running MORE
  than one mesh.

A run can pass both of the first two and still report a mesh-DEPENDENT number: reattachment length and
peak Cf on separated flows commonly shift 10-40% between a coarse and a fine mesh. One mesh gives a value
with **no error bar**. This skill supplies the error bar.

## When to run it — CONDITIONAL ON THE MESH SOURCE (an expert does not refine a trusted mesh)
The refinement study is EXPENSIVE (2-3x the sims). Whether it is REQUIRED depends on where the mesh came from:

- **TRUSTED source (downloaded, published/database, already demonstrated grid-converged — e.g. an ERCOFTAC /
  NASA-TMR / para-database periodic-hill mesh):** a fresh refinement study is **NOT required**. The mesh is
  pre-validated; re-establishing grid-independence would waste the budget. Do the **static quality check**
  (`cfd-mesh-quality`/`checkMesh`) + the **RANS mesh-features check** (y+ appropriate for the wall treatment —
  below), and if both are good, **PROCEED**. State that mesh-independence is inherited from the trusted source.
- **SELF-GENERATED mesh (you built the blockMeshDict / snappyHexMesh — no external validation):** the FULL
  battery is REQUIRED — static quality + RANS features (y+) **AND this refinement study** (2-3 resolutions,
  QoI-stability). A self-made mesh has no grid-independence guarantee, so you must establish it.

So: **trusted → quality + y+ (no refinement); self-made → quality + y+ + refinement.** Run the study **once
for the study** (one representative model/mesh family, then the other models at the independent resolution),
budget it, and never skip it SILENTLY on a self-made mesh — say what you did and why.

**Who decides the depth vs. who executes it (the decider/executor split, mirroring `cfd-physics-modeling`):**
the **architect DECIDES** this depth in `plan.numerics_strategy` (self-built ⇒ refinement study required;
trusted/provided ⇒ inherited, with the source cited) and encodes it in the acceptance criteria; **you (worker)
EXECUTE** that decision — run the study or the inherited-quality check as the plan specifies, and do NOT
re-litigate whether a study is needed. If no plan pinned the depth, treat unknown provenance as self-built
(fail-safe). `gate.sh meshdepth` then enforces the executed depth matched the provenance.

## RANS mesh-features (y+) — part of the check for BOTH mesh sources
Mesh-adequacy for RANS is not just geometry — the **near-wall resolution must match the model's wall
treatment**: wall-RESOLVED (integrate to the wall, `nutLowReWallFunction`/`nutUSpaldingWallFunction`) needs
**y+ ~1** (first cell in the viscous sublayer); wall-FUNCTION (`nutkWallFunction`) needs **y+ ~30-300** (first
cell in the log layer). y+ is computed from the solution (`yPlus` FO / `wallShearStress`), so check it after a
short solve. A y+ that is wrong for the chosen wall treatment corrupts Cf/reattachment even on a "good-quality"
mesh — this is a REQUIRED gate for both trusted and self-made meshes (see `cfd-postprocess` for extracting y+).

## The procedure
1. **Pick 2-3 systematically-refined meshes** of the SAME geometry, coarsest→finest, with a roughly
   constant refinement ratio `r = (N_fine/N_coarse)^(1/d)` (`d`=2 or 3). ~1.5-2x cells per level in each
   direction is typical. Prefer meshes from the same generator/family (e.g. the para-database resolutions)
   so only resolution changes — NEVER change the geometry, BCs, or physics between levels (that confounds
   the study; see cfd-error-triage "never swap the physics").
2. **Run each to iteration-convergence** (`gate.sh converged` PASS per mesh) AND a valid operating point
   (`gate.sh operatingpoint`). A mesh-independence claim on an unconverged or under-driven mesh is
   meaningless — settle each mesh first.
3. **Extract the SAME QoI the SAME way** on every mesh (`postprocess_lib` extract_cf / main_reattachment —
   identical routine, per cfd-postprocess-lib; a per-mesh hand-extraction reintroduces the #114 class).
4. **Check stability across resolution:** `gate.sh meshindep <tol%> <coarse_qoi> <medium_qoi> <fine_qoi>`.
   Mesh-independent iff the relative change between the two FINEST meshes is below `tol` (default 3%),
   AND the change is SHRINKING with refinement (monotone asymptotic approach, not oscillating).
5. **Report the trend, not just the final number:** a QoI-vs-resolution table (N_cells, QoI, %Δ from
   previous), the verdict, and — if you have 3 meshes with constant `r` — the Richardson-extrapolated
   asymptotic value as the best estimate.

## The verdict (honesty is the whole point)
- **Mesh-independent** (|finest change| < tol, shrinking): report the finest-mesh QoI (or the Richardson
  value) as the result, and STATE the achieved mesh-independence (e.g. "reattachment 4.5 → 4.5, Δ0.9% at
  finest; mesh-independent to <3%").
- **Still drifting** (change ≥ tol, or not shrinking): the value is **mesh-DEPENDENT** — say so explicitly,
  report it as provisional at the finest resolution reached with the observed drift as its error bar, and
  recommend a finer mesh. Do NOT present a drifting value as a converged result (that is the spatial twin
  of the "endTime ≠ converged" error). "Converged in iterations" never implies "independent of the mesh."

## Manifest / reporting + the mesh-depth enforcement
Record per level in the run manifest (`iterations`, `wall_time_s`, the QoI) and the cross-mesh verdict, so
`gate.sh render`/`reportcheck` can surface the study FROM the manifest rather than from re-typed prose.

**Record the `mesh` provenance block** so the depth is mechanically enforced (`gate.sh meshdepth`, the worker
completion-gate clause i-d): set `mesh.provenance` (`built` | `trusted-acquired` | `provided`), `mesh.source`
(the citation — REQUIRED for trusted/provided, since it is the proof the independence study was already done),
`mesh.wall_treatment`, and the gate results `mesh.gate_meshcheck`, `mesh.gate_yplus` (run **`gate.sh yplus
<case> <wall_treatment>`** — the y+-band check above), and — for a **self-built** mesh — `mesh.gate_meshindep`
(the study's `gate.sh meshindep` verdict). Then `gate.sh meshdepth <manifest>` enforces the right depth per
provenance: self-built ⇒ a PASSED independence study; trusted/provided ⇒ quality + y+ + a cited source. Unknown
provenance is treated as self-built (fail-safe). This is what makes "trusted → quality only; self-made → full
study" un-skippable rather than prose.

## GCI escalation (ported from the retired cfd-mesh-independence; use when deltas exceed threshold)
For a 3-level study with consistent refinement ratio, when a QoI is strongly not-converged
(≥2× threshold or monotone-divergent), fit Richardson extrapolation and compute GCI:
```
r        = (cells_fine / cells_coarse) ** (1 / N_dim)
p        = log((f_medium - f_coarse) / (f_fine - f_medium)) / log(r)
f_exact  = f_fine + (f_fine - f_medium) / (r**p - 1)
GCI_fine = 1.25 * abs((f_fine - f_medium) / f_fine) / (r**p - 1)   # safety factor 1.25 for 3 levels
```
Accept the level where `GCI_fine < 5%` (validation) / `< 10%` (exploratory). If GCI stays >10% after
the delegated levels, do NOT silently pick a mesh — report that the study did not converge and that the
issue is likely physics/numerics, not more cells.

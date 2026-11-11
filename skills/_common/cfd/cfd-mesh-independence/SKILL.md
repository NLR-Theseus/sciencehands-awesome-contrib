---
name: cfd-mesh-independence
description: >
  Use when a CFD study must settle its mesh before results or a campaign. Sets the depth by mesh source, runs
  the refinement study (ratio >= 1.3 per direction, tolerance min(2%, claimed improvement / 10), the optimized
  quantity tracked as well as a physical QoI), picks ONE production mesh (the coarser mesh of the passing pair)
  that every later run uses, and runs the final result once on the finer mesh. Trusted meshes (supplied with
  the task, NASA TMR, ERCOFTAC, meshes used in JFM or AIAA papers, curated databases) skip the loop but still
  get quality + y+, plus one finer spot-check when the optimized quantity is not what the source validated.
  Reports the QoI-vs-resolution trend and a verdict; a value still drifting with refinement is reported as
  mesh-dependent, never as converged.
triggers: ["/cfd-mesh-independence", "mesh independence", "grid independence", "grid convergence", "mesh refinement study", "spatial convergence", "GCI", "resolution study", "is the mesh fine enough", "refinement ratio"]
version: 2.0.0
---
# cfd-mesh-independence — one production mesh, chosen by evidence

## Why this exists
Three different questions get called "converged":
- **Temporal**: did the iteration settle? → the worker's `cfd-convergence`.
- **Single-mesh quality**: is THIS mesh well formed (non-orthogonality, skewness, y+)? → the worker's
  `cfd-mesh-quality`.
- **Spatial (this skill)**: does the answer still change with resolution? Only more than one mesh can say.

A run can pass the first two and still report a mesh-dependent number: separated-flow quantities such as
reattachment length and peak Cf commonly shift 10-40% between a coarse and a fine mesh. And a study that checks
only a physical QoI can miss that the quantity being OPTIMIZED moves more than the improvement being claimed.

## The workflow (every CFD task; the architect plans it, the worker runs it, the gates check it)
1. **Mesh source, in this order:** the mesh supplied with the task → a trusted source → recreated from the
   literature's mesh statistics (cell or node counts, first-cell height, stretching, block layout) → built from
   scratch only as a last resort, never blindly (the worker's `cfd-initial-mesh` does the acquisition).
   **Trusted sources:** a mesh supplied with the task (still check its statistics), NASA TMR, ERCOFTAC, the
   meshes used in JFM papers, the meshes used in AIAA papers, curated databases (e.g. the para-database, the
   closure-challenge sets).
2. **Every mesh, trusted or not:** quality (`gate.sh meshcheck <case> --domain-volume <m3>`, 2D: `--domain-area <m2>`)
   and y+ (`gate.sh yplus <case> <wall_treatment>`) on OUR setup: this study's solver, boundary conditions and wall
   treatment, not the source's.
3. **A mesh that is not trusted → the refinement loop:**
   - Refine by a ratio **r >= 1.3 per direction** (about 1.7x the cells in 2-D, 2.2x in 3-D). "Slightly finer"
     shows nothing; the gate FAILs a smaller ratio.
   - Refine in a way that respects the wall treatment. Wall-resolved: keep the first cell at y+ ~1 while the rest
     refines. Wall functions: refine tangentially and away from the wall so y+ stays in 30-300.
   - Track the **quantity being optimized** (when the study optimizes one) **and a physical QoI**, extracted the
     same way, by the same routine, on every mesh.
   - **Tolerance = min(2%, a tenth of the improvement to be claimed)**, fixed before the study. A study that aims
     to cut an error by 30% gets 2%; one that will claim 10% gets 1%.
   - **Pass** when every tracked quantity changes by less than the tolerance between two consecutive meshes.
     **Borderline** (a change of 3/4 of the tolerance or more): add a third, finer mesh and confirm the change
     is shrinking. Otherwise refine again.
   **A trusted mesh skips the loop.** If the study optimizes a quantity the source did not validate, run ONE
   finer spot-check at the same ratio and treat the pair as a study. If the source validated that quantity,
   write why in `mesh.spot_check_waived`. If the spot-check DISAGREES, the trusted mesh is not fine enough for THIS
   quantity: keep its geometry and topology (it stays locked; the worker's `cfd-initial-mesh`) and refine it further; the COARSER
   mesh of the new passing pair becomes production (step 4). Never swap the source for a self-built mesh.
4. **Production mesh = the COARSER mesh of the passing pair.** Record it as `mesh.production` and use ONLY it for
   every later run: baseline, screen, optimizer, sweep. The other meshes are retired. A campaign is then
   single-fidelity: the contract's `screen_fidelity` and `target_fidelity` are both the production mesh's name.
   A second, cheaper fidelity is justified only when it DISAGREES with the production mesh beyond the tolerance;
   the claim is still made on the production mesh. Two meshes that agree are one fidelity, not two.
5. **Final check:** run the final result (e.g. the calibrated parameters) ONCE on the finer mesh of the pair, as a
   results_db row with `phase: "final_check"` and `fidelity` = that mesh's name. The change there must be below
   min(tolerance, claimed improvement / 10). If it is not, report the claim with that change as its error bar.

**Who decides, who runs.** The architect writes the mesh plan into `plan.numerics_strategy.mesh_plan` (source
class, tolerance, tracked quantities, starting resolutions); the worker executes it and records the result; it
does not re-litigate whether a study is needed. If no plan pinned the depth, treat unknown provenance as
self-built (fail-safe).

## y+ is part of the check for every mesh
Near-wall resolution must match the wall treatment: wall-RESOLVED (`nutLowReWallFunction`,
`nutUSpaldingWallFunction`) needs **y+ ~1**; wall-FUNCTION (`nutkWallFunction`) needs **y+ ~30-300**. y+ comes from
the solution (`yPlus` function object or `wallShearStress`), so check it after a short solve. A y+ wrong for the
wall treatment corrupts Cf and reattachment even on a good-quality mesh (extraction: the worker's `cfd-postprocess`).

## Running each level
1. Same geometry, boundary conditions and physics on every level; only the resolution changes. Prefer meshes from
   one generator family. Never swap the physics between levels (the worker's `cfd-error-triage`). Each level gets
   its own case dir: copy only `0/`, `system/` and `constant/` without `polyMesh`, so no old mesh, log or result
   comes along (the run scripts skip `blockMesh` when a mesh is there; `meshcheck` ignores a `log.checkMesh` from an
   earlier mesh and runs checkMesh itself, or FAILs `MESHLOG` where checkMesh is not on PATH), or give it that
   level's converted grid. Then `gate.sh meshcheck <case> <min_cells> --domain-volume <m3>` (2D:
   `--domain-area <m2>`), with min_cells above the previous level's count, FAILs a level still on the old mesh (and one
   that misses part of the domain).
2. Run each level to iteration convergence (`gate.sh converged` on the named QoI table, the worker's
   `cfd-convergence` Step 6) at a valid operating point
   (`gate.sh operatingpoint <case> --re <Re> --uref <U_ref> --lref <L_ref>`). An unconverged level makes the
   comparison meaningless.
3. Extract every tracked quantity with the same library routine (`cfd-postprocess-lib`), never by hand per mesh.
4. Per quantity: `gate.sh meshindep <tol%> <q_level1> <q_level2> [<q_level3>]`.
5. Report the trend, not only the final number: a table of cells, each quantity, and % change from the previous
   level; with three levels at a constant ratio, the Richardson-extrapolated value as the best estimate.

## Record it in the run manifest (`gate.sh meshdepth` reads this block)
```
"mesh": {"provenance": "built | trusted-acquired | provided", "source": "<citation; required when trusted/provided>",
         "wall_treatment": "wall-resolved | wall-function",
         "gate_meshcheck": "PASS", "gate_yplus": "PASS", "gate_meshindep": "PASS",
         "dim": 2,                                   // refined directions: 2 for a 2-D case, 3 for 3-D
         "tolerance_pct": 2.0,                       // min(2, claimed improvement / 10)
         "levels": [{"name": "m1", "cells": 12000, "qoi": {"<optimized quantity>": 0.0, "<physical QoI>": 0.0}},
                    {"name": "m2", "cells": 24000, "qoi": {"<optimized quantity>": 0.0, "<physical QoI>": 0.0}}],
         "production": "m1",
         "spot_check_waived": "<trusted mesh only: why the source already validated the optimized quantity>"}
```
(The names, cell counts and zeros are placeholders.) Level names are the fidelity names the contract and
results_db use. The `qoi` keys are the names in `plan.numerics_strategy.mesh_plan.tracked_quantities`; the optimized
quantity's name there is binding: the contract's `objective.quantity` must use it (gate MESHQTY, `contract-check`).
The whole study is ONE phase, state MESH_SETTLED, before the baseline is declared: submit the levels as one
array; wait for it in the delegation (bounded wait) when the worker's hard rule 2 allows, else hand it off with its job
id; a collect delegation then finishes the study. If production is not the mesh VALIDATE used, point
`models.<m>.case_dir` at the production case and re-run `gate.sh case` / `qoicheck` there. **A suite** (several flows,
each with its own mesh) records one block per flow: `"mesh": {"cases": {"<case id>": {<a block as above>}, ...}}`;
`gate.sh meshdepth` checks each case on its own: every mesh gets quality and y+; only a case NOT on a trusted
mesh runs the refinement study. The suite's fidelities are named `production` (every case on its production mesh)
and, when any case has its own study, `finer` (those cases on their finer mesh: the final check), in the contract
and results_db. A suite on trusted meshes (e.g. the MIT closure sets) whose spot-check is waived has no finer mesh
and no final check; when a calibration needs no finer spot-check, one `"spot_check_waived": "<why>"` beside `cases`
covers every case. A case whose spot-check ran records its finer level, so the final check runs there too.
A suite's design consult carries `inputs.mesh` = `{"production": "production", "cases": {<case id>: {"production":
<mesh>}}}`, every case listed; a case with its own study adds `"finer": <mesh>, "change_pct": {<quantity>: <%>}`,
and then the block has `"finer": "finer", "tolerance_pct": t`.

Gate rows: `gate.sh meshdepth` → MESHDEPTH (depth matches provenance), MESHRATIO, MESHTOL, MESHQTY, MESHPROD,
MESHSPOT (trusted mesh); `gate.sh plancheck` → MESHFID (the campaign searches and claims on the production mesh);
`gate.sh campaigncheck` → MESHFINAL (the final check, read from results_db).

## The verdict
- **Independent** (every tracked quantity within the tolerance, not growing): name the production mesh and state
  the achieved change, e.g. "objective 1.2%, reattachment 0.1% between m1 and m2; tolerance 2%; production m1".
- **Still drifting** (a change at or above the tolerance, or growing with refinement): the value is
  mesh-DEPENDENT. Say so, report it as provisional at the finest mesh reached with the observed drift as its
  error bar, and refine. "Converged in iterations" never implies "independent of the mesh".

## GCI escalation (three levels, constant ratio, a strongly non-converged quantity)
```
r        = (cells_fine / cells_coarse) ** (1 / N_dim)
p        = log((f_medium - f_coarse) / (f_fine - f_medium)) / log(r)
f_exact  = f_fine + (f_fine - f_medium) / (r**p - 1)
GCI_fine = 1.25 * abs((f_fine - f_medium) / f_fine) / (r**p - 1)   # safety factor 1.25 for 3 levels
```
GCI is a diagnostic here, not a second acceptance rule: the pass criterion stays the tolerance above
(min(2%, claimed improvement / 10)), and `GCI_fine` reported next to it is the error bar. If GCI stays above 10% after
the planned levels, do not pick a mesh silently: report that the study did not converge and that the cause is likely
physics or numerics, not cells.

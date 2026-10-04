# periodic_hill_re5600_sa — validated case template (2D periodic hill, Re_H = 5600, Spalart–Allmaras, OpenFOAM-10)

**Use this instead of building the case.** A from-scratch build of this exact case took ~90 minutes and ~$20 of
LLM time before a baseline existed; the template turns that into one `instantiate.py` call. Everything in
`system/`, `0/`, `constant/` is byte-identical (banner line excepted) to the dicts that ran, converged and passed
every gate on Anvil. Change only what a task requires, and record the delta.

## What the case is
- Standard ERCOFTAC / Mellen–Fröhlich–Rodi (2000) / Breuer et al. (2009) periodic-hill geometry, non-dimensional
  with H = 1: one period Lx = 9H, channel top Ly = 85/28 H = 3.0357H, crest at y = 1, trough at y = 0. The hill
  contour is the published piecewise-cubic polynomial, emitted as a `#codeStream` spline in `blockMeshDict`
  (`scripts/gen_blockmesh.py`; the same polynomial is in `scripts/hill_geom.py`).
- Single-block `blockMesh`, **cyclic** `inlet`/`outlet`, no-slip `lowerWall`/`upperWall`, `empty` front/back (2D).
  Wall-resolved: first-cell height 1.287e-3 H (y⁺ ≈ 1), `nutUSpaldingWallFunction` (self-blending, valid at y⁺~1).
- Incompressible steady RANS: `simpleFoam`, SIMPLEC (`consistent yes`), `SpalartAllmaras` with all eight
  runtime-read coefficients declared at OF-10 defaults (`constant/momentumTransport`; **Cw1 is derived and never
  written**; the 7th free coefficient key is `Cs`, not `Ck`).
- Streamwise-periodic forcing: `meanVelocityForce` in **`system/fvConstraints`** (a `constant/` placement is
  silently ignored in OF-10), `Ubar = (0.7210180 0 0)`. That value is the volume-average velocity derived from
  this mesh's own geometry so that the **crest-plane bulk velocity** u_b lands at 1.0: Abar/(Ly−H) = 1.38693 ⇒
  Ubar = 1/1.38693. ν = 1/5600 (`constant/physicalProperties`) ⇒ Re_H = u_b H/ν = 5600. Measured crest u_b at
  convergence: 0.99998742 (fine), 1.000007 (coarse) — use the **measured** u_b (`crestUb` function object) as the
  Cf normalization velocity, never the forcing Ubar.
- Numerics (validated): `bounded Gauss linearUpwind grad(U)` for U, `bounded Gauss upwind` for nuTilda,
  `cellLimited Gauss linear 1` gradients, `Gauss linear corrected` Laplacians, `wallDist { method Poisson; }` with its
  required `yPsi` PCG solver block, GAMG for p, `residualControl p 1e-5 / U 1e-6 / nuTilda 1e-6`, `pRefCell 0`.
- Function objects in `controlDict`: `wallShearStress` on `lowerWall` + raw `surfaces` sampler (Cf extraction),
  `crestUb` surfaceFieldValue area-average of U at x = 0.01, residual monitor for the dual convergence gate.

## Validated by (provenance)
Source: GitHub `rabipathak9/sciencehands-cfd-demo`, branch `sciencehands/issue-208-build-brand-periodic`
(PR #212, open at template-creation time), commit `0d105429c1d5f11753e912de5ba9f88c4f13b3c1`,
path `cases/pehill_issue208_sa_calib/` (dicts under `case_dicts/`, `run_manifest.json`, `results/`).

| resolution | blockMesh | cells | Slurm job (Anvil) | ranks | wall time | iterations to `residualControl` (p 1e-5) | gates |
|---|---|---|---|---|---|---|---|
| fine (`blockMeshDict.fine`) | 200×100, y-ratio 108.484 | 20,000 | 21023317 | 4 | 142 s | 5167 | `gate.sh case` 10/10 PASS; `converged` PASS (QoI last-5 drift 0.056 % < 2 %); `residualfloor` PASS; `qoicheck` 4/4 PASS |
| coarse (`blockMeshDict.coarse`) | 140×70, y-ratio 165.385 | 9,800 | 21023449 | 4 | 72 s | 4202 | same gate set PASS |
| pair | | | | | | | `meshindep` **PASS**: reattachment 7.7699H (fine) vs 7.7622H (coarse), 0.10 % change < 5 % |

checkMesh (both "Mesh OK"): max non-orthogonality 39.84° / 39.82°, max skewness 0.147 / 0.202, max aspect ratio
55.3 / 78.5. Known **false positives** on this case, already adjudicated by the judge — do not re-debug them:
`gate.sh` MESHTOPO FAIL (regex matches checkMesh's benign per-patch "ok (non-closed singly connected)"),
`gate.sh operatingpoint` WARN (keyword mismatch with OF-10 `system/fvConstraints`; forcing Ubar achieved to 6
significant figures in the log), `gate.sh refcheck` REFRE WARN (DNS header has no machine-parseable `Re=` token).

## The relaxation lesson (why fvSolution looks conservative)
The plan's starting numerics — `relaxationFactors U 0.8 / nuTilda 0.7` with **0** `nNonOrthogonalCorrectors` —
**diverged** on this mesh (job 21023190): the `meanVelocityForce` pressure-gradient correction grew from 0.01 at
t = 50 to 10.6 at t = 400 and ran away to ~1e48 (FPE) by t ≈ 4000. Root cause: a periodic/cyclic SIMPLEC case on a
curved-wall mesh with ~40° max non-orthogonality cannot take aggressive relaxation when the pressure equation is
not corrected for non-orthogonality. The fix that ran — **`U 0.5 / nuTilda 0.5` + `nNonOrthogonalCorrectors 2`** —
was first proven on a short stability run (endTime 800, bounded Ubar 0.665–0.798 and pressure-gradient ≤ 2.0,
smoothly decaying residuals) and then converged the full solves in 5167 / 4202 iterations. Keep these settings;
if you must speed up, tighten in steps and watch the "Pressure gradient source" trace in `log.simpleFoam`.
Two earlier dry-run fixes are also baked in: the `yPsi` solver block required by `wallDist Poisson`, and the
`DEPTH` substitution in the `#codeStream` snippet.

## Expected stock-SA results (regression fixtures — re-fetch the reference, never grade against these)
Reference: KKW DNS (Krank, Kronbichler & Wall 2018, DOI 10.1007/s10494-018-9941-3), bottom-wall c_f = τ_w/(½ρu_b²),
x/H = 0 at the crest, Cf = 0 crossings — see `reference/KKW_DNS_Re5600_cf.md` for the repo path (not copied here).

| quantity | stock SA fine (20k) | stock SA coarse (9.8k) | KKW DNS |
|---|---|---|---|
| Cf-RMSE vs DNS (DNS interpolated onto the SA stations) | **2.769e-3** (2.769225e-3) | **2.736e-3** (2.736402e-3) | — |
| reattachment x/H (Cf = 0) | **7.77** (7.7699) | 7.76 (7.7622) | **5.04 ± 0.09** |
| separation x/H (Cf = 0) | **0.223** | 0.239 | **0.17** |
| crest bulk u_b (measured) | 0.99998742 | 1.000007 | 1 by definition |

Stock SA over-predicts the recirculation bubble on this flow — a **structural model limitation** that coefficient
calibration did not remove (the #208 campaign improved Cf-RMSE to 2.431e-3 on the fine mesh with
Cb1 0.159472, Cb2 0.499646, Cv1 6.705965, sigmaNut 0.675482, Cw2 0.155726, Cw3 1.822556, Cs 0.354125; the bubble
shape was not re-verified for that set). Treat over/under-prediction as a finding to report, not a bug to fix.
Consistent with the lab's earlier SA reattachment of ~7.72 on a different periodic-hill mesh
(`cfd-examples/references/periodic_hill.md`).

## How to use it
```bash
# one case, stock coefficients, 4 ranks (as validated); account/partition from the ACTIVE site
python3 instantiate.py --dest $SCRATCH/pehill/fine_stock --resolution fine \
        --account <acct> --partition <part> --ntasks 4
# mesh-independence companion
python3 instantiate.py --dest $SCRATCH/pehill/coarse_stock --resolution coarse --account <acct> --partition <part>
# a coefficient variant (names must be runtime-read OF-10 SA coefficients; Cw1 is refused)
python3 instantiate.py --dest $SCRATCH/pehill/cb1_016 --resolution coarse --coeff Cb1=0.16 --coeff Cs=0.35 ...
cd $SCRATCH/pehill/fine_stock && sbatch run_slurm.sh      # blockMesh+checkMesh if no polyMesh, decomposePar, simpleFoam, reconstructPar
python3 instantiate.py --selftest                        # checks the files, the substitution, the Cw1 refusal
```
Each instance carries `PROVENANCE.json` (`template`, `resolution`, effective `coefficients`, `source_commit`,
`created`, plus the expected stock fixtures) — cite it in the run manifest. Still run the gates
(`gate.sh case/meshcheck/converged/qoicheck`): the template is a validated starting point, not a waiver.

### In a campaign (10–20 cases, MIT closure-challenge shape)
- **Per parameter set**: call `instantiate.py --coeff ...` once per set (coefficients are rewritten in
  `constant/momentumTransport`, which OF-10 reads at runtime — no recompilation; this is exactly how the #208
  Phase A/B/C campaign varied its 7 free coefficients). The coarse mesh was a **trustworthy proxy** there
  (coarse and fine rankings of the candidates matched exactly) at 72 s per evaluation on 4 ranks.
- **Through `cfd-campaign-lib`**: an instantiated directory is a valid `base_case` for
  `campaign_lib.stage_generation(base_case, sets, root, generation, sbatch_header=..., run_cmd=..., ...)`.
  To let `stage_generation` write the coefficients, instantiate the base with tokens,
  `--coeff Cb1=@@Cb1@@ --coeff Cs=@@Cs@@ ...`, and pass `substitutions=["constant/momentumTransport"]`; the
  library raises if a parameter is never substituted. Use `stage_ignore=["reference", "run_slurm.sh",
  "PROVENANCE.json"]` if you do not want those copied into every case. Prove the ruler first with
  `validate_anchor` against the stock fixtures above (tol 2 %), as the #208 campaign did
  (coarse RMSE 2.736393e-3 vs expected 2.736e-3).
- A suite entry: `{"id": "pehill_re5600_sa", "base_case": "<instantiated dir>", "role": "train"|"test",
  "reference": "<DNS path>", "validated_by": "jobs 21023317/21023449, template periodic_hill_re5600_sa v1.0.0"}`.

## What is NOT validated (do not inherit these as facts)
- **Other Reynolds numbers** (e.g. Re_H = 10595, 37000): ν, forcing Ubar, y-grading (y⁺), iteration counts and
  relaxation margins all change; the DNS reference changes too (and Breuer LES is tabulated at other Re).
- **Other turbulence models** (k-ω SST, k-ε, …): `0/` fields, `fvSchemes` div entries, wall functions and the
  relaxation set are SA-specific here. The lab's k-ε / k-ω SST periodic-hill numbers in
  `references/periodic_hill.md` came from a different mesh.
- **Other resolutions** than fine/coarse (regenerate with `scripts/gen_blockmesh.py` and re-solve the y-ratio for
  your y⁺ target; the ratios here came from a brentq solve for y1 = 1.287e-3 H); 3D/spanwise-resolved runs;
  transient (`pimpleFoam`) runs; other clusters' module/`bashrc` paths (set `FOAM_BASHRC`); `mpirun` vs `srun`.
- The calibrated coefficient set quoted above is reported for context only — it is not the template default.

## Files
```
instantiate.py                 stdlib instantiator (+ --selftest)
system/blockMeshDict.fine      200x100, 20000 cells        system/blockMeshDict.coarse  140x70, 9800 cells
system/controlDict fvSchemes fvSolution decomposeParDict fvConstraints
0/U p nut nuTilda              constant/momentumTransport physicalProperties
scripts/gen_blockmesh.py       regenerates both blockMeshDicts (#codeStream hill contour)
scripts/hill_geom.py           hill polynomial + the Abar/(Ly-H) = 1.38693 forcing derivation (numpy)
scripts/run_slurm.sh           Slurm template with @@ACCOUNT@@ @@PARTITION@@ @@NTASKS@@ @@CASE@@
reference/KKW_DNS_Re5600_cf.md pointer to the DNS file (repo path, DOI, normalization) -- data NOT copied
```
Not included (see the source case): `grading_solve.py` (scipy y-ratio solve), `compute_rmse.py`, result CSVs,
logs, the campaign phase directories.

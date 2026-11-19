# mit_closure_challenge — case-library entry (MIT/CCSE Turbulence Closure Challenge, k-ω SST corrections)

**What the task is.** Learn a correction to k-ω SST that lowers mean|U−U_LES|/mean|U_LES| at 1000 fixed cell centres per
test case (8 test cases, mean score; stock SST 0.1036; leaderboard 0.058–0.078). Shape 2 + 5: cases given, campaign
over them, a model learned and embedded in the solver. Never train or validate on the 8 test cases (lockbox).

**Verified base cases (start here, do not rebuild).** 27 stock-SST OpenFOAM-10 cases, run from scratch and verified
(shipped fields reproduced to relL2 ≤ 9e-6; test baseline 0.103634): use the paths the issue names (a workstation copy was laid out as
`<challenge root>/cases/{train,validation,test,guardrail}_base_cases/<name>/`; the verified shared copy for members of
NERSC project m4789, `/global/cfs/cdirs/m4789/theseus_application/closure_challenge`, uses
`base_cases/{train,validation,guardrail}/<name>/` and has no test cases). Each case: `0/ constant/
system/`, the converged run (`<time>/` with U p k omega nut C wallShearStress), `shipped/<time>/` (dataset solution,
also the warm-start state; hills carry `bijDelta`, `kDeficit`, `Pk`), `reference/0/{U_LES,k_LES,tauij_LES,C}`,
`evaluation_points.csv` on test cases. `manifest.json` and `split.json` name every path. Report: `VERIFICATION_REPORT.md`.

**Scorer = the objective recipe.** `score_points.py <case>` → `{"objective": ...}` (nearest cell at the evaluation points,
all cells otherwise). Known answer 0.1036 on the shipped test fields; use it as the manifest `objective.recipe.command`
and as the array `post_cmd` writing `score.json`.

**OpenFOAM-10 compatibility (all eight already applied in the base cases; needed again only when staging from the raw
dataset).** `polyMesh/boundary` `transform unknown` → `unspecified`; drop `libs ("libfrozenIncompressibleTurbulenceModels.so")`;
remove the dataset `functions` block (its `#includeEtc` graph configs do not exist in OF-10 and `#include "../fieldDef"`
resolves against the working directory); evaluate `#calc` offline and point includes at `$FOAM_CASE/caseDef`; hump
`AugmentedkOmegaSST (baseline true)` → `kOmegaSST` (proven identical to 3e-6); `limitVelocity` fvOption → `limitMag` in
**`system/fvConstraints`** (OF-10 reads `system/fvConstraints`; a file in `constant/` is silently ignored; `fvModels` stay
in `constant/`); SA→SST guardrails need `limitedLinear 1` on k/omega; `postProcess -func wallShearStress` needs the
solver form `simpleFoam -postProcess`. Coded sources compile at run time (`dynamicCode/`): a compiler is needed where the
solver runs, or build a library once.

**Model implementation starting points (September 2026, an internal run (issue #120), audited by the operator):**
`yang_fvOptions_template.foam` — Yang's 40-coefficient anisotropy correction as a `coded` momentum source: the eight bounded
features x0..x7, Pope basis T1..T3, wall dyad from `wallDist::n()`, P/ε gate, trace enforcement, ‖b‖≤0.7 cap,
`−∇·(2k b)` source, source telemetry; `COEFF_INSERT_POINT` is where the campaign writes the coefficients. Tested on
OF-10 on the hill; x7 sign corrected in `featureCalc.C` (use that definition). `featureCalc.C` + `Make/` — standalone
utility printing feature statistics per case (wmake it under $FOAM_USER_APPBIN). `two_channel_notes.md` — how to extend
to channel A (g2 T2 + g3 T3 + gw N, momentum) and channel B (R = f_d·cR·G1 in k, γR/ν_t in ω) as coded fvModels, with
the zero-coefficient degeneracy anchor. `warm_start_proxy.md` — the September proxy result and its caveat.

**Guardrails.** `channel_Retau550` (SST Re_tau 545 vs 550; U+ RMS 0.34 vs Lee–Moser; needs 30000 iterations) and
`flatPlate` (SST Cf(x=2) 0.00318, 7.7 % below the dataset's SA run, 14 % below Schlichting; stock-SST reference, not an
absolute threshold). Both are SST conversions of the dataset's SA cases.

**Lockbox.** Test contacts allowed: the baseline check (done) and the final submission; `campaign_lib.py
lockbox-init <study> 2 --test-cases <the 8 names, comma-separated> --allowed-phases baseline_check,final` (add
`submission`, and a contact to the budget, if a score also goes to the organizers).

**Search set (12):** hills alpha_05_7071_{2024,4048}, alpha_10_9000_{2024,4048}, alpha_15_10929_{2024,4048}; ducts
AR_1/3/5/10_Ret_180; CBFS, PH_Breuer. Validation (5): alpha_05_10071_{2024,4048}, alpha_15_7929_{2024,4048}, AR_7_Ret_180.
Class weights 0.5 hills / 0.375 ducts / 0.125 separation match the test composition. Cost: one hill eval ≈ 2.5 core-min
serial at 2500 warm-start sweeps; a full hill convergence ≈ 46 min at 14 concurrent on the workstation.

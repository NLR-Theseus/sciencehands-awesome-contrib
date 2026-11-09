---
name: cfd-case-knowledge
description: >
  Use this when the architect grounds a plan in what is already known: the expected behaviour, the known risks, the
  nearest validated case and the trusted reference source for this case. The architect's GROUNDED memory — the lab's
  validated-case library (proven runs with metadata, expected anchors, and known-risk dictionaries), the trusted
  reference-source registry (URLs, never bare numbers), and the MODE-A nearest-case match_level mechanism. It supplies
  plan.expected_behavior (the converged≠correct tripwire), plan.known_risks (this case's gotchas + fixes), and
  plan.case_selection. Every anchor is CITED and VERIFIED BY RE-FETCH against the actual reference — it is a memory
  aid, never a hardcoded answer key. Where no anchor can be grounded, the plan says "exploratory, no expected value."
triggers: ["/cfd-case-knowledge", "expected answer", "validated case", "nearest case", "match level", "known risks for this case", "which reference source", "reference registry"]
version: 1.0.0
---

# cfd-case-knowledge — the lab's cited memory (library + risks + references)

## When to use
Steps 6 + 9 (and MODE-A step 3) of `cfd-plan`. Supplies the expected-answer anchors, the known-risk dictionary,
and — for MODE A — the graded nearest validated case.

## The one rule (the anti-fabrication discipline, applied to physics)
An expected value is only usable if it carries **{value, definition, source}** AND you have **re-fetched/verified
the reference** at plan time. Quoting a number without its definition, Re and source is how a value our
own pipeline derived (periodic-hill reattachment ≈4.5) came to stand in for the published DNS (≈5.04), and how a
wrong-Re reference happened. A hardcoded anchor with no source is a fabricated physics fact = the same failure as a fabricated cluster default.
No groundable anchor → `expected_behavior.exploratory = true`, and the acceptance criteria carry only a broad
sanity band.

## Validated-case library (the lab's proven runs — anchors are STARTING POINTS to verify, not answer keys)

*This library GROWS from the judge's `run_card` curation stubs: after each run the judge distills a case-family card
(what converged, failures→fixes, confirmed anchors, guidance) and a human promotes the validated card into a row here
(and the case files into `cfd-examples/cases`). Retrieving the nearest entry is how you REUSE what past runs learned —
consult it on every plan and treat it as living, not static.*

| family | Re / conditions | models run (result) | mesh (source) | QoI + reference | expected anchor {value, definition, source} | known risks → fix |
|---|---|---|---|---|---|---|
| **periodic hill** | Re_H=5600 (crest height, bulk velocity at the crest), incompressible, separated | our runs (Cf=0, `postprocess_lib`): k-ε ~3.47 (short bubble), k-ω SST ~5.74, SA ~7.72 | para-database `case_1p0` ~15k (or MIT closure-challenge), cyclic patches | reattachment, lower-wall Cf; KKW DNS | reattach **≈5.0–5.1, Cf=0**: KKW DNS Cf file → 5.04 ± 0.09 (our extraction from the published Cf file); Breuer et al. 2009 LES 5.09 at Re 5600 (4.69 at Re 10595 — never mix Re). Our ≈4.5 from a wall gradient *derived* from the para-database mean field is NOT a reference. Details: `cfd-examples/references/periodic_hill.md` | cyclic-patch repair in-place; `meanVelocityForce` fvConstraint (not a fixed force → under-driven); `pRefCell`; quoted FO libs. Recipe: `cfd-examples/cases/periodic_hill_re5600_sa/README.md` |
| **periodic hill — VALIDATED TEMPLATE** `cfd-examples/cases/periodic_hill_re5600_sa/` (match hints: periodic hill, Re_H 5600, SA / SpalartAllmaras, 2D, cyclic inlet–outlet, `meanVelocityForce`, lower-wall Cf vs DNS) — **instantiate, do not rebuild** (`instantiate.py --dest … --resolution fine\|coarse [--coeff Cb1=…]`) | Re_H=5600 (ν=1/5600, H=1, measured crest u_b≈1.000), incompressible, steady `simpleFoam` SIMPLEC, OF-10 | stock SA with all 8 runtime-read coeffs declared (Cw1 derived, never written; key is `Cs` not `Ck`): converged, every gate PASS; 7-coeff calibration campaign ran on it | self-built `blockMesh` `#codeStream` Breuer/Mellen hill: **fine 200×100 = 20,000 cells (142 s, 4 ranks)**, **coarse 140×70 = 9,800 (72 s, 4 ranks)**; y1≈1.3e-3 H (y⁺≈1), max non-orth ≈40°; `meshindep` PASS (reattach Δ 0.10 %) | lower-wall Cf; KKW DNS (Krank–Kronbichler–Wall 2018, DOI 10.1007/s10494-018-9941-3), c_f = τ_w/(½ρu_b²), x/H=0 at crest, Cf=0 crossings | stock-SA Cf-RMSE **2.769e-3 fine / 2.736e-3 coarse**; reattach **7.77H (SA) vs 5.04±0.09 (DNS)**, sep **0.223H vs 0.17** — both Cf=0; SA over-predicts the bubble (structural, a finding not a bug). Fixtures: `cases/periodic_hill_re5600_sa/README.md` — re-fetch the DNS header each run | **relaxation U 0.8 / nuTilda 0.7 with 0 non-orth correctors DIVERGED** (pressure-gradient source → FPE by t≈4000 on this ~40° mesh) → **U 0.5 / nuTilda 0.5 + `nNonOrthogonalCorrectors 2`** converged (p 1e-5 at 5167 / 4202 it.); `wallDist Poisson` needs a `yPsi` solver block; `fvConstraints` lives in `system/`; normalize Cf by the MEASURED crest u_b, not the forcing Ubar; NOT validated: other Re, other models, other resolutions |
| MIT closure challenge | per case: 27 verified cases (parametric hills, ducts, CBFS, PH_Breuer, NASA hump, 2 guardrails); task shapes 2 + 5 | stock k-ω SST baseline; the challenge is k-ω SST corrections | verified base cases in skill `cfd-examples`, `cases/mit_closure_challenge/` (workstation /work/MITTCL; cluster path per issue) | challenge score via `score_points.py` (known answer: stock SST 0.1036) | stock SST **0.1036**; leaderboard **0.058–0.078** (2026-10) | test hills are confinement extrapolations; OF-10 fixes, Yang coded-source template + featureCalc, two-channel notes, warm-start proxy caveat, lockbox rule — all in the folder's README |
| **NASA wall-mounted hump** | Re_c=936,000, M=0.1 (incompressible), separated | our SA (409×109): sep 0.681, reattach 1.223; our k-ε run diverged (FPE) | NASA TMR no-plenum `.p2dfmt`: 409×109 = 44,064 cells (also 817×217, 1633×433); top = contoured slip wall | Cp, Cf, sep/reattach; Greenblatt exp via NASA TMR | exp: sep **x/c 0.665**, reattach **1.11 ± 0.003** (Cf=0); TMR SA (817×217): sep 0.661, reattach 1.26–1.27 | our k-ε divergence was fixed by potentialFoam init + bounded schemes + low relaxation — a run outcome, not a property of the model |
| **NACA 0012 airfoil** | Re=6e6, M=0.15 (run incompressible; ~1% compressibility effect on Cl), α=10° | our SA: Cl −2.8% vs Ladson; our k-ε: Cd +213% | **validated pre-converted polyMesh** `meshes/naca0012_225x65_polyMesh.tar.gz` (cfd-demo repo, MODE B — acquire it, skip conversion); TMR family 113×33 … 1793×513 | Cl, Cd, Cp; Ladson NASA TM 4074 (tripped) via NASA TMR | Ladson at α≈10.1°: **Cl 1.071–1.081, Cd 0.0117–0.0120**; TMR SA (CFL3D/FUN3D, 897×257): Cl 1.091–1.098, Cd 0.0123–0.0124. Sanity: Cl≈1.0, not ~0.2 | **prefer the validated polyMesh**; if converting, use the 2D `.p2dfmt` with `plot3dToFoam -2D <span>` and set front/back to `empty`; a very large max aspect ratio is normal for a wall-resolved airfoil grid (gate WARN) — read meshcheck's Tier-1/non-orth rows instead (`cfd-error-triage`); use incompressible `simpleFoam` (our `rhoSimpleFoam` attempt failed) |
| **backward-facing step (Driver–Seegmiller)** | Re_H=36,000 (H=step height; Re_θ≈5000 prior to the step; older sources say 50,000, corrected by NASA in 2012), M_ref=0.128, incompressible, separated | a past calibration (self-built mesh + precursor inflow): stock SA x_r 6.06; a Cf-only calibration cut Cf RMSE 9.9% but moved x_r to 6.79 | NASA TMR `backstep5_2levdn.p2dfmt` (2D; 4 blocks 129×129, 49×129, 193×225, 65×225 → 79,872 cells; 5 levels); walls start at x/H=−110; both walls viscous | lower-wall Cf, Cp, reattachment; D&S exp via NASA TMR; Cf and Cp normalized by the centre-channel U_ref near x/H=−4 (Cp shifted to 0 near x/H=40) | reattach **6.26 ± 0.10 (Cf=0, oil-flow interferometry)**; TMR SA ≈6.1 (second-finest grid) | **use the TMR grid**: its 110H upstream wall develops the inflow BL; a short self-built domain needs a precursor and still left Cf +7% at x/H=−4; name patches from the `.nmf` (floor and top = `viscous_solid` faces of every block; step face = block 3 face 5; no wall lies on a block interface), find the floor from the mesh (not y=0) and check `defaultFaces` is empty; normalize Cf by the measured U_ref, not 1.0 (casebook: Measurement); a Cf-only objective can worsen x_r — keep x_r held out or in the objective |

## Reference-source registry (trusted sources — cite the URL/DOI, NEVER a memorized number)
| case family | trusted reference source(s) |
|---|---|
| periodic hill | KKW DNS Re5600 (DOI 10.1007/s10494-018-9941-3; data doi:10.14459/2018mp1415670); ERCOFTAC UFR 3-30 (Breuer et al. 2009 LES, reattachment per Re); xiaoh/para-database (ships OF cases + DNS mean fields) |
| NASA TMR cases (hump, airfoil, flat plate, bump, backward-facing step) | `tmbwg.github.io/turbmodels/` (the old `turbmodels.larc.nasa.gov` now redirects) — grids, `.nmf` boundary maps, exp/CFD reference |
| NACA0012 forces/Cp | Ladson NASA TM 4074 (Cl/Cd/Cp vs α), via NASA TMR |
| backward-facing step | Driver & Seegmiller exp, via NASA TMR `backstep_val.html` |
| general RANS V&V | MIT closure-challenge; ERCOFTAC KBwiki |
Always **re-fetch** the reference file at plan time and read its own header (Re, source, definition) — the
judge's `refcheck`/literature-crosscheck depends on the reference being verified, not recalled.

## MODE-A: grade the nearest validated case (Foam-Agent match_level pattern)
Given the task, find the nearest library entry and grade:
- **high** — same family + same Re/conditions + a model we've run → strong template; small `deltas_to_apply`.
- **medium** — same family, different Re or model → reuse structure, re-verify numbers.
- **low** — related family only → use for gotchas/risks, not for expected values.
- **none** — novel → `case_selection.match_level: none`; do NOT anchor expected values; push toward MODE B/C or `must_ask`.
Emit `match_level` + `use_scope` + `deltas_to_apply` into `plan.case_selection`.

## Filling the plan
- `plan.expected_behavior`: the anchor(s) as `{quantity, expected, definition, source}` — or `exploratory: true`.
- `plan.known_risks`: pull this family's row's risks as `[{risk, trigger, mitigation, source}]`.
- Feed the expected anchor's magnitude into the matching `acceptance_criteria.sanity_bounds`, tagged with the
  reference DEFINITION (so the judge compares like-with-like).

## Anti-patterns (Do NOT)
- **Do NOT quote an expected number without its {definition, source} and a fresh re-fetch** of the reference.
- **Do NOT anchor expected values on a `match_level: none`** case — mark it exploratory.
- **Do NOT treat two references' numbers as interchangeable** — state each one's definition (e.g. Cf=0) and Re.
- **Do NOT let this library become an answer key** — it is the senior's memory that must be reconciled with the
  real reference every run.

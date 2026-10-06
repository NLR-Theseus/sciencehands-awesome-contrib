---
name: cfd-case-knowledge
description: >
  The architect's GROUNDED memory — the lab's validated-case library (proven runs with metadata, expected
  anchors, and known-risk dictionaries), the trusted reference-source registry (URLs, never bare numbers), and
  the MODE-A nearest-case match_level mechanism. It supplies plan.expected_behavior (the converged≠correct
  tripwire), plan.known_risks (this case's gotchas + fixes), and plan.case_selection. Every anchor is CITED and
  VERIFIED BY RE-FETCH against the actual reference — it is a memory aid, never a hardcoded answer key. Where no
  anchor can be grounded, the plan says "exploratory, no expected value."
triggers: ["/cfd-case-knowledge", "expected answer", "validated case", "nearest case", "match level", "known risks for this case", "which reference source", "reference registry"]
version: 1.0.0
---

# cfd-case-knowledge — the lab's cited memory (library + risks + references)

## When to use
Steps 6 + 9 (and MODE-A step 3) of `cfd-plan`. Supplies the expected-answer anchors, the known-risk dictionary,
and — for MODE A — the graded nearest validated case.

## The one rule (the anti-fabrication discipline, applied to physics)
An expected value is only usable if it carries **{value, definition, source}** AND you have **re-fetched/verified
the reference** at plan time. References genuinely disagree by definition — quoting a number without its
definition + a fresh check is how #100 (reattachment 4.5 vs 5.09) and #94 (wrong-Re reference) happened. A
hardcoded anchor with no source is a fabricated physics fact = the same failure as a fabricated cluster default.
No groundable anchor → `expected_behavior.exploratory = true`, and the acceptance criteria carry only a broad
sanity band.

## Validated-case library (the lab's proven runs — anchors are STARTING POINTS to verify, not answer keys)

*This library GROWS from the judge's `run_card` curation stubs: after each run the judge distills a case-family card
(what converged, failures→fixes, confirmed anchors, guidance) and a human promotes the validated card into a row here
(and the case files into `cfd-examples/cases`). Retrieving the nearest entry is how you REUSE what past runs learned —
consult it on every plan and treat it as living, not static.*

| family | Re / conditions | models run (result) | mesh (source) | QoI + reference | expected anchor {value, definition, source} | known risks → fix |
|---|---|---|---|---|---|---|
| **periodic hill** | Re=5600, incompressible, separated | kε (long bubble), kωSST ~5.74, SA ~7.72 | para-database `case_1p0` ~15k (or MIT closure-challenge), cyclic patches | reattachment; KKW/Krank DNS | reattach **~4.5 (Xiao DNS, Cf=0 crossing)** vs **~5.09 (Breuer LES, streamline)** — DEFINITION-DEPENDENT, re-fetch; `[[periodic-hill-re5600-reattachment-truth]]` | cyclic-patch repair in-place; `meanVelocityForce` fvConstraint (not fixed force → under-driven #87); `pRefCell`; quoted FO libs. `[[periodic-hill-of10-recipe]]` |
| **periodic hill — VALIDATED TEMPLATE** `cfd-examples/cases/periodic_hill_re5600_sa/` (match hints: periodic hill, Re_H 5600, SA / SpalartAllmaras, 2D, cyclic inlet–outlet, `meanVelocityForce`, lower-wall Cf vs DNS) — **instantiate, do not rebuild** (`instantiate.py --dest … --resolution fine\|coarse [--coeff Cb1=…]`) | Re_H=5600 (ν=1/5600, H=1, measured crest u_b≈1.000), incompressible, steady `simpleFoam` SIMPLEC, OF-10 | stock SA with all 8 runtime-read coeffs declared (Cw1 derived, never written; key is `Cs` not `Ck`): converged, every gate PASS; 7-coeff calibration campaign (#208) ran on it | self-built `blockMesh` `#codeStream` Breuer/Mellen hill: **fine 200×100 = 20,000 cells (job 21023317, 142 s, 4 ranks)**, **coarse 140×70 = 9,800 (job 21023449, 72 s, 4 ranks)**; y1≈1.3e-3 H (y⁺≈1), max non-orth ≈40°; `meshindep` PASS (reattach Δ 0.10 %) | lower-wall Cf; KKW DNS (Krank–Kronbichler–Wall 2018, DOI 10.1007/s10494-018-9941-3), c_f = τ_w/(½ρu_b²), x/H=0 at crest, Cf=0 crossings | stock-SA Cf-RMSE **2.769e-3 fine / 2.736e-3 coarse**; reattach **7.77H (SA) vs 5.04±0.09 (DNS)**, sep **0.223H vs 0.17** — both Cf=0; SA over-predicts the bubble (structural, a finding not a bug). Fixtures: `cases/periodic_hill_re5600_sa/README.md` — re-fetch the DNS header each run | **relaxation U 0.8 / nuTilda 0.7 with 0 non-orth correctors DIVERGED** (pressure-gradient source → FPE by t≈4000 on this ~40° mesh) → **U 0.5 / nuTilda 0.5 + `nNonOrthogonalCorrectors 2`** converged (p 1e-5 at 5167 / 4202 it.); `wallDist Poisson` needs a `yPsi` solver block; `fvConstraints` lives in `system/`; normalize Cf by the MEASURED crest u_b, not the forcing Ubar; `gate.sh` MESHTOPO FAIL + `operatingpoint` WARN are known false positives here (verify with raw `checkMesh` / log). NOT validated: other Re, other models, other resolutions |
| MIT closure challenge (k-ω SST corrections, 27 verified cases: parametric hills, ducts, CBFS, PH_Breuer, NASA hump, 2 guardrails) | shape 2+5 | `_common/cfd-examples/cases/mit_closure_challenge/` — verified base cases (workstation /work/MITTCL; cluster path per issue), scorer `score_points.py` (known answer 0.1036), OF-10 fixes, Yang coded-source template + featureCalc, two-channel notes, warm-start proxy caveat, lockbox rule | stock SST 0.1036; leaderboard 0.058–0.078; test hills are confinement extrapolations; every entry lost on the gentle hills |
| **NASA wall-mounted hump** | Re_c=936,000, incompressible, separated | SA (within ~10%), **kε FPE-diverges** | 409×109 `.p2dfmt` ~44k (NASA TMR) | Cp, Cf, sep/reatt; NASA TMR exp | sep x/c **~0.665–0.75**, reatt **~1.1** (exp); our SA: sep 0.681/reatt 1.223. `[[trial-2026-08-03-outcomes]]` | high-Re separated **kε → FPE** → potentialFoam init + bounded schemes + low relax + bounded turbulence |
| **NACA 0012 airfoil** | Re=6e6, **M=0.15 (INCOMPRESSIBLE)**, α=10° | SA (Cl −2.8%, excellent), kε (Cd +213%, poor) | **validated pre-converted polyMesh** `meshes/naca0012_225x65_polyMesh.tar.gz` (cfd-demo repo, MODE B — acquire it, skip conversion) | Cl, Cd, Cp; Ladson exp | **Cl≈1.07, Cd≈0.012 at α=10° (Ladson exp)** — sanity: Cl≈1.0 not ~0.2. `[[trial-2026-08-03-outcomes]]` | **PREFER the validated polyMesh** (link above); if converting `.p2d`, the `-2D <thickness>` must be THIN — **`plot3dToFoam -2D 1` on the fine grid → 3e7 aspect ratio → SA divergence (#159)**, always `gate.sh meshcheck` (aspect ratio ≪1e6); **incompressible `simpleFoam`** (rhoSimpleFoam FATAL'd, #139). `[[naca-mesh-aspectratio-rootcause]]` |
| **backward-facing step (Driver–Seegmiller)** | Re_h≈36,000, incompressible, separated | (in progress) | `backstep5_2levdn_2d.xyz` 4-block → 79,872 cells (NASA TMR) | Cf, Cp, reattach; D&S exp | reattach **~6–7 step-heights (D&S exp)** — re-fetch to confirm definition | multi-block Plot3D: **2D `.xyz` + `-noBlank -2D`** (NOT `-2D` on the 3D file → 6,400 garbage cells); downstream wall MERGED to internal faces at a block interface → recover via `topoSet` faceSet + `createPatch`. `[[trial-2026-08-03-outcomes]]` |

## Reference-source registry (trusted sources — cite the URL/DOI, NEVER a memorized number)
| case family | trusted reference source(s) |
|---|---|
| periodic hill | KKW/Krank DNS Re5600; ERCOFTAC UFR 3-30 Breuer LES; xiaoh/para-database (ships OF cases + DNS) |
| NASA TMR cases (hump, airfoil, flat plate, bump) | `turbmodels.larc.nasa.gov` (+ `tmbwg.github.io` mirror) — grids + exp/CFD reference |
| NACA0012 forces/Cp | Ladson NASA TM (Cl/Cd/Cp vs α) |
| backward-facing step | Driver & Seegmiller (NASA) exp |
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
- **Do NOT treat two references' numbers as interchangeable** — reattachment by Cf=0 ≠ by streamline; state which.
- **Do NOT let this library become an answer key** — it is the senior's memory that must be reconciled with the
  real reference every run.

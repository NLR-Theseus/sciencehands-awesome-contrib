# GUIDANCE, NOT DICTATION — verified per-case-family setup + plotting notes

**Read this first.** These are **worked gotchas extracted and VERIFIED from our own validated OpenFOAM-10 SA
cases** (a local case library, not shipped with this repo, laid out as `<case library>/<case>_SA_v10/`, each a
converged case with its `system/` + `constant/` + `0/` + `ref/`; case paths below such as `naca0012/0/U` are short
for `naca0012_SA_v10/0/U` in it). They
exist so that when you hit a *similar* case you can recognise a known trap instead of rediscovering it the hard
way. They are **inspiration + a checklist to VERIFY against**, never a script to copy blindly:

- **Your task is the authority.** If the issue states a geometry / BC / model / operating point that differs from
  a note here, **follow the issue** — a note that contradicts the job is a note that does not apply to the job.
- **Re-verify, never an answer key.** Numbers here are for sanity-checking a *method*, not for grading a run.
  The yardstick is always the reference you fetch + recompute THIS run with the tested library.
- **Cited to source.** Each gotcha names the case + file it was verified in, so you can open it and confirm.
- Use it like the rest of `cfd-examples`: retrieve the nearest, adapt minimally, then gate it.

---

## A. Periodic / cyclic internal flows — periodic hill, plane channel, wavy wall, rectangular ducts

- **The bulk flow is DRIVEN BY A BODY FORCE, not an inlet.** A streamwise-periodic domain has no inlet, so a
  `meanVelocityForce` constraint supplies the pressure gradient. Without it the flow never develops.
  - Location matters: **`system/fvConstraints`** (verified in `periodicHill_Re5600`, `wavyWall`, `rectDuct_AR5/AR7`).
    `rectDuct_AR5/README.md` explicitly warns *"a `constant/fvConstraints` placement is ignored by OpenFOAM 10 and
    makes the duct decay."* If a driven internal flow **decays instead of developing, the force isn't being
    applied** — check the placement (prefer `system/`) and confirm it ran.
  - Two keyword dialects both appear — read the one in your case, don't mix:
    - old: `meanVelocityForce { type meanVelocityForce; selectionMode all; U U; Ubar (8 0 0); }` (`periodicHill_Re5600/system/fvConstraints`, `wavyWall`)
    - new: `momentumSource { type meanVelocityForce; fields (U); Ubar (0.72 0 0); relaxation 0.3; }` (`periodicHill_alpha05/system/fvConstraints`, `channelFlow`)
  - The `meanVelocityForce` `Ubar` is the **DOMAIN-AVERAGE (volume-mean) forcing velocity** — it sets Re with `nu`.
    It is NOT automatically the velocity the wall-coefficient reference uses (see next bullet).
- **⚠️ Cf/Cp REFERENCE velocity ≠ the forcing `Ubar` for the periodic hill.** The DNS/experiment and the paper
  normalize skin friction by the **crest bulk velocity `u_b`** (bulk through the narrowest section at the hill
  crest), while `meanVelocityForce` enforces the *domain-average*. For the α=1 hill these differ by the
  crest/domain area ratio, **`u_b ≈ 1.39·Ubar_forcing`** (verified against the AI-CFD-Scientist T5 run:
  `Ubar_forcing = 0.0202`, `u_b = 0.028`; and the Krank-2018 DNS header `c_f = τ_w/(0.5 u_b²)`). So pass **`u_b`**
  (not the forcing `Ubar`) as the reference velocity to `cfd-postprocess-lib` `extract_cf`/`extract_cp`.
  Normalizing Cf by the forcing `Ubar` instead of `u_b` **inflates Cf by `≈1.39² ≈ 1.9×`** and silently corrupts
  the DNS comparison — it made a real Cf improvement look like a +24% regression until the reference velocity was
  corrected. Either set the forcing so `u_b = 1`, or normalize by `u_b`. (The general "match the reference's
  reference-velocity" rule lives in `cfd-postprocess-lib`; the hill-specific `≈1.39` factor lives here.)
- **Streamwise BCs are `cyclic`; pressure floats → set a reference.** `0/U` inlet/outlet `type cyclic;`, and
  `system/fvSolution` needs `pRefCell 0; pRefValue 0;` (verified periodic hill, wavy wall). Inlet/outlet-driven
  cases (backStep, nasaHump, convDivChannel) do **not** need pRef.
- **QoI = signed wall Cf; reattachment = Cf sign change.** BUT the **sign convention is stated in each output
  file's header and differs**: signed `-tau_w_x/(½U_ref²)` (hills, nasaHump, AR7 duct) vs magnitude
  `|tau_w|/(½U_ref²)` (curvedBackStep) — read the header, don't assume. Extract Cf + reattachment with the tested
  `cfd-postprocess-lib`, never hand-authored.
- **Case-specific result to REPORT, not "fix" — and NOT to generalize:** on THIS case (periodic hill Re5600),
  base SA gave reattachment ≈7.76 vs DNS ≈4.7 (`periodicHill_Re5600/VALIDATION.md`). Report that as the observed
  outcome for this case; do not "fix" it, and do **not** turn it into a blanket claim like "SA over-predicts
  separation" — a model's error direction/size is case-dependent (a model that misses here can be fine elsewhere),
  so re-verify per case rather than carrying an expectation in. What IS general (structural, not a performance
  claim): a **linear eddy-viscosity closure** (SA, k-ε, k-ω) cannot produce stress-driven **secondary corner
  flow** in a duct (`rectDuct_AR5/AR7` — cross-plane velocity ≈0) — validate ducts on streamwise-U / Cf /
  pressure-drop and name the missing secondary flow as a closure-form limitation, not a tuning failure.
- Curved / skewed-grid cases (wavy wall, both ducts) use `wallDist { method Poisson; }` in `system/fvSchemes`.

## B. External aerodynamics / airfoils — NACA 0012, NACA 4412, S809

- **⚠️ Angle of attack is encoded in the FREESTREAM VELOCITY VECTOR, and the PLANE comes from the MESH, not the
  case name or an earlier run.** This is the exact trap that produced CL≈0 on issue #31.
  - **Find the plane first:** in `checkMesh`'s `Overall domain bounding box`, the thin direction is the span (the
    `empty` front/back patches face it); the other two axes are the flow plane, chord along x.
  - **X-Y mesh (span in z):** `U = (U∞·cosα, U∞·sinα, 0)`, `liftDir (−sinα, cosα, 0)`, `dragDir (cosα, sinα, 0)`.
    Examples: `s809/0/U` `(29.6933 4.2789 0)` at α=8.2°; any TMR `.p2dfmt` converted with `plot3dToFoam -2D` (it
    extrudes in z), e.g. `cases/naca0012/` → `(51.121 9.012 0)` at α=10°.
  - **X-Z mesh (span in y):** `U = (U∞·cosα, 0, U∞·sinα)`, `liftDir (−sinα, 0, cosα)`, `dragDir (cosα, 0, sinα)`.
    Examples: `naca0012/0/U` `(51.121 0 9.012)` at α=10° (also `naca4412`, `naca4412_TEsep`); a TMR 3D `.p3dfmt`
    with one cell in y (its `.nmf` names those faces `symmetry_y_*`).
  - **Check before the run:** U has no component along the span, and lift points to +y (X-Y) or +z (X-Z) at α > 0.
    Put the angle in the **wrong plane** and the effective α is ≈0 → **CL≈0 and the Cp suction peak comes out ~16×
    too weak.** If a run gives near-zero lift at nonzero α, suspect the plane first.
- **`liftDir`/`dragDir` must be ROTATED to the freestream AND in the same plane.** Verified-correct example
  (`s809/system/controlDict`): `liftDir (-0.1426 0.9898 0)` = (−sinα, cosα, 0), `dragDir (0.9898 0.1426 0)` =
  (cosα, sinα, 0). **Counter-example (a real bug to learn from):** `naca4412_TEsep/system/controlDict` uses
  axis-aligned `liftDir (0 0 1); dragDir (1 0 0)` that are NOT rotated to its 13.87° AoA → the produced
  `forceCoeffs.dat` reports a **negative Cd** (non-physical). Axis-aligned dirs only equal true lift/drag at α=0.
- **2D span-scaling:** for a 2D airfoil `Aref` must include the extruded span. `s809/s809_wf` have span 0.1 m but
  `Aref 1.0` → **raw Cl/Cd are 10× too small; ×10 (or set Aref=0.1)** (`s809/VALIDATION.md`). `s809_verifiedmesh`
  is consistent (`Aref 1.0`, physical Cl=0.952).
- **forceCoeffs.dat columns (OF-10 Foundation):** `Time  Cm  Cd  Cl  Cl(f)  Cl(r)` — **Cm is column 1, Cd is
  column 2** (parse by header; use `postprocess_lib.py forces`, never a guessed position).
- **Cp plotting has TWO composing traps — both must be handled:**
  1. **Split upper/lower surfaces.** Upper (suction) and lower (pressure) share the same x/c, so a naive
     `plot(x, Cp)` interleaves them into a **sawtooth**. Use `plots/cp_surface.py` or
     `cfd-postprocess-lib.plot_comparison` (both split by x-bin: upper=min Cp, lower=max Cp). *(Validated: running
     `cp_surface.py` on the real interleaved `naca0012_SA_cp.dat` yields clean split curves, no sawtooth.)*
     A sawtooth is an ARTIFACT, never "expected" — fix it, don't rationalise it (the #31 lesson).
  2. **Select the matching α-zone if the reference is multi-zone.** Verified live: `naca0012/ref/n0012cp_cfl3d_sst.dat.dat`
     contains **two ZONEs** (α=10 and α=15); its global min Cp is **−10.877** (the α=15 peak), not the α=10 value
     ≈−5.6. Splitting surfaces on the whole file shows the wrong peak. Pick the zone matching your α FIRST — see
     `references/multizone_tecplot.md` — then split surfaces. The two fixes compose.
  - Some references carry a surface tag: `naca4412_TEsep/ref/naca4412_cp_expt_tmr.dat` has a `y` column → split by
    sign of y (y>0 upper, y<0 lower) instead of by x-bin.
- **Match the reference Reynolds number.** Within S809 the gmsh-mesh cases run Re≈2e6 while the OSU/XFOIL refs are
  Re=1e6; only `s809_verifiedmesh` (nu=1.47e-5, U=14.607) actually matches — don't grade a 2e6 run against a 1e6 ref.

## C. Boundary layers, flat plates, bumps, separated BLs — flat plate, NASA hump, Driver (axisymmetric separated BL, not the Driver–Seegmiller step), reθ bumps, curved BL

- **The top boundary is usually `slip` or `symmetryPlane`, NOT a no-slip wall.** `nasaHump/0/U` `upperSlip {type
  slip;}`; `flatPlate`/`NASAFlatPlate`/`ercoftac_C033` use `symmetryPlane`/`slip` tops with the plate as the only
  no-slip wall. A no-slip top would spuriously grow a second boundary layer. Exception: the NASA TMR backward-facing step treats both walls as viscous.
- **Inflow is either a uniform freestream or a PRESCRIBED BL profile.** Uniform: hump `(34.6 0 0)`, flat plate
  `(16.77 0 0)`. Precursor profile: `backStep`, `reTheta{2500,4000}_bump` inlets are `nonuniform List<vector>`
  turbulent-BL profiles (don't overwrite them with a uniform value).
- **Cp needs a DATUM shift, stated per case:** nasaHump shifts +0.0061 to match CFL3D-SA at x=−2.14
  (`nasaHump/…cp.dat`); Driver references p at x=−0.4572 m. Reconcile datums before comparing Cp curves.
- **QoI forms:** Cf(x) (hump, bumps, Driver — separation/reattachment from Cf sign), Cf-vs-Re_θ + Cf-vs-Re_x (flat
  plates, Coles–Fernholz / Schlichting), and wall-scaled **U⁺(y⁺)** inner profiles (channel, C033, C021). Wall-scale
  each station by its OWN achieved u_τ, not the target.
- Curved / contoured cases (nasaHump, Driver, smits convex BL) use `wallDist { method Poisson; }`. Driver is
  axisymmetric via a 5° `wedge` (front/back `type wedge;`), not a planar 2D empty.

## D. Free shear / mixing layers — Delville 2D mixing layer (the #32 case)

- **Two parallel streams with DIFFERENT inlet velocities** (verified `delville/0/U`): `upperInlet (41.54 0 0)`
  (high-speed, y>0), `lowerInlet (22.40 0 0)` (low-speed, y<0) → ΔU=19.14 m/s. The tunnel `topWall`/`bottomWall`
  are `slip`; only the splitter `plate` is `noSlip`.
- **QoI = self-similar profiles, per station.** Mean velocity `(U−U₁)/ΔU` vs `y/δ_ω` and shear stress `u'v'/ΔU²`,
  at x = 200/650/950 mm, each **normalized by that station's own vorticity thickness δ_ω** (13.771/35.894/50.547 mm
  from `ref/delville_exp_u.dat`). The experimental y is corrected `y − 0.00688·x`.
- **Plot = one panel per station** (wall-normal on the y-axis) — use `cfd-postprocess-lib.plot_profiles` with the
  `profile_plot` manifest block; never hand-author multi-station profiles (that reintroduces the sawtooth class).

## Cross-cutting gotchas (verified across the dataset)

- **Trust the FILE, not the README/comments.** `periodicHill_Re5600/0/nut` is actually `nutUSpaldingWallFunction`,
  contradicting its README's `nutLowReWallFunction`. When docs and dicts disagree, the dict is what ran.
- **Stale legacy turbulence files are IGNORED by OF-10.** `curvedBackStep`, `convDivChannel`, `naca4412_TEsep`
  ship `constant/RASProperties` (`RASModel kOmega88`) + `constant/turbulenceProperties` that OF-10 does not read —
  the authoritative model is **`constant/momentumTransport` (`model SpalartAllmaras`)**. Don't report the model
  from RASProperties.
- **`nu` may live in `constant/physicalProperties` (OF-10) OR a legacy `constant/transportProperties`** — some
  cases carry both; the `physicalProperties` value is authoritative for OF-10.
- **Momentum divergence is stabilized** on these separated/APG flows: `div(phi,U) bounded Gauss linearUpwind
  grad(U)` (or `linearUpwindV`), often with SIMPLEC (`consistent yes;`) and a limited gradient — a plain
  `Gauss linear` on U tends to diverge (the FPE class, e.g. #31's k-ω crash).
- **Base-SA limitations are FINDINGS to report, not bugs to hide:** over-predicts separation-bubble length,
  no duct secondary flow, doesn't relaminarize in strong favourable pressure gradient (ERCOFTAC C021), high-Re
  channel wake U⁺ falls short of DNS. "Converged" on these is correct; the physics gap is the honest result.

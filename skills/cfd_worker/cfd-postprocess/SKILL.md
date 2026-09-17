---
name: cfd-postprocess
description: >
  Extract an ACCURATE, correctly-SIGNED wall/surface QoI from the run's own OpenFOAM-10 output
  BEFORE any reference plot or metric — a wrong-signed or wrong-frame Cf/Cp is worse than none.
  ONE rule: FO-first (compute via the built-in function object, read the wall boundaryField /
  surfaces sample, never hand-diff cell centres), declare the OF convention+units, reconcile the
  sign ONLY where a genuine hidden ambiguity exists (Cf, and q_w in the thermal extension) and
  identity everywhere else, and use ONE declared normalization shared with the reference. Core
  quantities: Cf (skin friction), Cp (pressure coeff), y+ (mesh QC), Cd/Cl/Cm (forceCoeffs);
  documented extensions: pressure-drop/K, Nu/wallHeatFlux, wall U-profiles. Turns wallShearStress
  into a signed Cf(x), locates separation/reattachment as Cf=0 crossings, and hands cfd-stats a
  clean CSV. The cosolver delegates this when a task needs Cf/Cp/y+/forces extracted or plotted.
triggers: ["/cfd-postprocess", "extract cf", "skin friction", "pressure coefficient", "cp plot", "cf plot", "wall shear stress", "y+", "yplus", "force coefficients", "cd cl", "reattachment", "separation point", "wall quantity", "postprocess"]
source: https://github.com/csml-rpi/AI-CFD-Scientist  (adapted for ScienceHands; new for the #71 post-processing gap)
version: 1.0.0
---

# cfd-postprocess — accurate, correctly-signed wall/surface QoI extraction

## The bug this skill exists to kill (read this)

Issue #71 produced a *complete, confident, and WRONG* Cf plot: all three RANS curves put their
**strongest NEGATIVE Cf on the windward hill face**, where attached accelerating flow demands the
**strongest POSITIVE** Cf. Two compounding errors, one class — **geometry-blind wall-shear extraction**:

1. **Raw x-component.** The extractor read `wallShearStress_x` (a global axis component). On a wall
   sloped ~58° that is not the wall-tangential friction — it mixes in the wall-normal and is
   systematically wrong wherever the wall is inclined.
2. **Missing sign flip.** OF-10 `wallShearStress` is computed with the normal pointing **INTO the
   fluid** (`(-Sf/|Sf|) & tau`, header: *"n = patch normal into the domain"*), so its streamwise
   component is **NEGATIVE for attached forward flow** — inverted from the physical convention.

Both are invisible on a flat, x-aligned wall and only bite on curved/inclined walls — which is why
they survived to a published plot. This skill makes the extraction **frame-correct and sign-correct
by construction**, and generalizes the discipline to Cp, y+, forces, and beyond.

## The #114 bug: NEVER author the extraction — ALWAYS call the tested lib (read this too)

Issue #114 shipped a **garbage sawtooth Cf plot** (the RANS curves were a growing zigzag; the DNS was
smooth) with confabulated, unstable reattachments. Root cause: an agent **bypassed `postprocess_lib`
and wrote its own `extract_cf.py`** that (a) read `wallShearStress`'s **`internalField`** — which is
~0/uniform, because wall shear lives on the **BOUNDARY**, not the interior — and (b) hand-rolled the
polyMesh face parse, collapsing ~55% of the points to `x=0`. Result: a checkerboard profile that passed
every OTHER gate (non-degenerate, both signs, magnitude OK) yet was physically meaningless. Verified
fix: reading the wall **boundary** field with the same tangent projection gave smooth profiles and real
reattachments (DNS 4.47, k-ε 6.57, SA 7.29, k-ω 7.68 — all over-predicting the bubble, as RANS should).

**The rules (both mechanical now):**
1. **NEVER author the Cf extraction.** Run `postprocess_lib.py extract_cf <wall.xy> <Ubar> [out.csv]` —
   it reads columns by header, applies the tangent + into-domain sign flip, and sorts by x. If you find
   yourself parsing `polyMesh/faces`/`points` or reading `internalField` by hand, **STOP** — that is the
   #114 bug.
2. **Sample the wall PATCH, not the interior.** The `wall.xy` you feed it must come from a `sampledSurface`
   of **`type patch; patches (bottomWall); interpolate false;`** on `wallShearStress` — patch/boundary
   values, never an interpolated internal-field sample (that also gives a constant/garbage Cf).
3. **`gate.sh qoicheck` now has a SMOOTHNESS net** (`QOISMOOTH`): a Cf with >30% of points as local extrema
   FAILs as a sawtooth/broken-extraction. A physical wall Cf reverses only a few times. This catches the
   #114 class mechanically — do not try to "smooth past" it; fix the extraction to use the wall patch.

## Operating rules (cfd_worker)

- **Issue-driven, never autonomous.** Extract only the QoI the delegated task names. Under-specified
  (no reference velocity, no patch, ambiguous QoI) → return **NEEDS_INFO**, never guess.
- **Report, don't publish.** Return the CSV path(s) + a short text summary (QoI, sign convention
  used, separation/reattachment if asked, self-check verdict) to the cosolver. Do NOT post to
  GitHub, do NOT auto-chain into cfd-viz/cfd-stats — the cosolver orchestrates.
- **Run where the data is.** All extraction runs on Perlmutter via the NERSC MCP
  (`nersc_slurm_command` on a login node; `<solver> -postProcess` for FO-that-need-the-model).
  Never hand-write NERSC files with local `file_editor`/`terminal`.
- **Never invent data.** Cite the real field path. If a field/patch is missing or degenerate, say so
  (status failed) — never a fabricated number. A wrong-but-well-formed number is the failure mode
  this skill exists to prevent.

## When to use this skill

The cosolver delegates here when a task needs a **wall/surface QoI extracted or plotted** from a
finished run: "plot Cf at the lower wall", "compare Cp vs x/c", "report y+", "get Cd/Cl",
"find the reattachment length". It is the step **between the solve and** the cfd_analyst's
cfd-reference-data (which acquires+normalizes the *reference*), cfd-stats (which *scores*
CFD-vs-reference), and cfd-viz (diagnostic figures) — all owned by the cfd_analyst and delegated by
the cosolver. This skill produces the **CFD-side** signed QoI curve/scalar.

## Inputs (from the delegated task)

- **Case dir(s)** on `$SCRATCH` and the **latest converged time** (confirm convergence first via
  cfd-convergence/cfd-stats — a QoI off an unconverged run is meaningless).
- **QoI**: Cf | Cp | y+ | Cd/Cl/Cm | ΔP/K | Nu | U-profile.
- **Patch** (e.g. `bottomWall`/`lowerWall`) and, for coefficients, the **reference scales**:
  `Ubar` (bulk/freestream — MATCH the reference's definition), `rho` (or kinematic-consistent), and
  for forces `Aref`/`lRef`/`dragDir`/`liftDir`/`CofR`. If a scale is unstated, ask (NEEDS_INFO).

---

## THE ONE RULE (covers every quantity)

> **FO-first · declare the OF convention+units · reconcile the sign ONLY where a genuine hidden
> ambiguity exists (identity elsewhere) · ONE declared normalization shared with the reference.**

1. **FO-first.** Compute the field with the built-in OF-10 function object (`wallShearStress`,
   `pressure`, `yPlus`, `forceCoeffs`, `wallHeatFlux`, `surfaceFieldValue`). Read the **wall
   `boundaryField` / a `surfaces` patch sample at face centres** — never hand-differentiate cell
   centres, never hand-parse `polyMesh`.
2. **Declare** in the output metadata, for every quantity: the OF field/units (esp. *incompressible
   OF fields are KINEMATIC* — `p` is p/ρ, `wallShearStress` is τ/ρ, units m²/s²) and its sign
   convention (esp. *`wallShearStress` uses the into-domain normal*).
3. **Reconcile the sign ONLY where a genuine hidden ambiguity exists** — that is **Cf** (and **q_w**
   in the thermal extension). For Cp, y+, forceCoeffs the reconciliation is the **identity** (do
   nothing — but for forceCoeffs *validate the user-supplied direction vectors*).
4. **One declared normalization.** Fix and STATE a single `(ρ, U_ref, A_ref, l_ref, x-origin,
   ½-vs-bare-ρU², Fanning-vs-Darcy)` tuple; ensure **ρ appears exactly once or cancels**. Use the
   SAME tuple the reference uses (cfd-reference-data reports it) before any overlay.

---

## SECTION A — the general procedure (same shape for every wall QoI)

**A1. Write the field with its FO** (add to `system/controlDict` `functions{}` at case-setup, OR run
after the fact). `wallShearStress`/`yPlus` **need the turbulence model** → run inside the solver:
`simpleFoam -postProcess -func wallShearStress -latestTime` (bare `postProcess` fails "Unable to
find turbulence model"). The wall patch MUST be `type wall` in `constant/polyMesh/boundary` or the
FO silently skips it.

**A2. Sample the patch to a raw `.xy` at face centres** with the `surfaces` FO (OF-10 has **NO `csv`
surfaceFormat** for surfaces — use `raw`; `interpolate false` gives per-face boundary values +
face-centre coords for free):

```
functions
{
    wallSample
    {
        type            surfaces;
        libs            ("libsampling.so");
        writeControl    writeTime;
        surfaceFormat   raw;                 // -> postProcessing/wallSample/<time>/<patch>.xy
        interpolate     false;               // face-centre coords + per-face boundary values
        interpolationScheme cell;            // required key, ignored when interpolate=false
        fields          (p wallShearStress); // add yPlus etc. as needed
        surfaces ( bottomWall { type patch; patches (bottomWall); interpolate false; } );
    }
}
```
Output columns: `x y z <field components…>`. **Always SORT rows by x** — the parallel patch merge
does not preserve serial/monotone order.

**A3. Reduce in the wall frame in Python** (steps per quantity in Section B). Emit a CSV with a
header block that **states the normalization + sign convention used** (so the number is auditable
and cfd-stats/cfd-viz can trust it), then run the Section D self-check.

---

## SECTION B — per-quantity recipes (the core four)

### B1 — Cf (skin friction) — THE sign-reconciliation quantity

OF-10 `wallShearStress` (kinematic, incompressible) `w = (-Sf/|Sf|) & (-nuEff·dev(twoSymm(∇U)))`.
Its streamwise component is **negative for attached forward flow**. For each sampled wall face:

1. **Downstream wall-tangent `t̂`.** For a 2D-in-xy wall, reconstruct it from the **sorted (x,y)
   wall polyline**: `t = normalize( P[i+1] − P[i-1] )`, oriented so its projection on the mean flow
   (+x here) is positive. (Equivalently `t̂ = normalize(e_stream − (e_stream·n̂)n̂)` with `n̂ = Sf/|Sf|`
   the outward face normal — sample `Sf` if you need it exactly.) **Never a raw Cartesian component
   on a sloped wall.**
2. **Signed kinematic tangential stress** — **flip OF's into-fluid convention with a leading minus**:
   `tau_t = −( w · t̂ )`.
3. **Signed Cf** (kinematic → **no ρ**; compressible field is Pa → divide by ρ):
   **`Cf = 2·tau_t / Ubar² = −2·( w · t̂ ) / Ubar²`.**

**Diagnose by LOCATION (the honesty check):** Cf<0 *only* inside recirculation = **physical** (keep
it — it marks separation & reattachment). Cf<0 *everywhere including clearly attached flow* =
**convention artifact** → you projected on −flowDir or dropped the leading minus; fix it. **Never
`mag()`** — it destroys the sign and the separation/reattachment information.

**Derived metrics:** separation `x_sep` = first `+→−` crossing; reattachment `x_reatt` = the `−→+`
crossing that ends the main bubble (interpolate the zero between bracketing faces; ignore tiny
secondary crossings near the next hill foot). Report as x/H with the declared origin.

### B2 — Cp (pressure coefficient) — NO sign reconciliation (identity)

Native `pressure` FO. **OF-10 uses the REQUIRED booleans `calcTotal`/`calcCoeff`** — NOT the ESI
`mode staticCoeff` string (that fatals on OF-10). Incompressible `p` is kinematic → set `rho rhoInf`
so the FO scales p→Pa before the coefficient:

```
pressureCoeff
{
    type        pressure;
    libs        ("libfieldFunctionObjects.so");
    field       p;
    rho         rhoInf;      // kinematic p -> scale to Pa
    rhoInf      1.0;         // kg/m^3 (use the real fluid density, or 1 kinematic-consistent)
    calcTotal   no;          // REQUIRED bool
    calcCoeff   yes;         // REQUIRED bool -> Cp
    pInf        0;           // Pa, the freestream/datum pressure (NOT 101325 by default)
    UInf        (Ubar 0 0);  // VECTOR
    result      Cp;
    writeControl writeTime;
}
```
`Cp = (p − pInf)/(0.5·rhoInf·|UInf|²)`, denominator ≥ 0 ⇒ **sign(Cp) = sign(p − pInf)** — the textbook
convention, no flip. (The aero "−Cp upward" is a *plot-axis* choice, not a data sign.) Sample the
`Cp` field on the wall patch exactly as in A2. Use the SAME `Ubar`/`pInf`/`rho` datum as the reference.

### B3 — y+ (mesh adequacy QC, not a physics deliverable) — no sign, but a DEFINITION trap

`yPlus` FO (needs the model → `simpleFoam -postProcess -func yPlus -latestTime`). Report per-patch
**min / mean / max** (not just the average). **y+ is strictly ≥ 0**; →0 at stagnation/separation
(τ_w→0) is not a sign flip. Two traps to surface in the report:
- **On `nutWallFunction` patches the FO returns `y* = Cμ^¼√k·y/ν`, NOT shear-stress y+** — they
  coincide only in local equilibrium. State *which* per patch (the #1 "my y+ doesn't match").
- **`y` is the wall-to-cell-CENTRE distance = ½ the first-cell height** — don't compare to a y+
  calculator fed the full cell height.

Target: wall-resolved ≲1 (max), wall-functions 30–300; **flag the 5–30 buffer band.** *(yPlus FO
exact keywords are confirmed by a live Perlmutter test — see Section E note.)*

### B4 — Cd/Cl/Cm (force & moment coefficients) — sign is USER-EXPLICIT (validate, don't reconcile)

`forceCoeffs` FO. Sign is set by your `dragDir`/`liftDir`/`pitchAxis`/`CofR` vectors — a wrong sign
means a **misaligned vector**, not a solver convention. **Validate**: dirs orthonormal and aligned
with the true freestream; `CofR` at the real moment reference. Incompressible → `rho rhoInf` + real
`rhoInf`. Denominator `0.5·rhoInf·magUInf²·Aref` (`lRef` for moments). **2D: `Aref` must include the
extruded span thickness** or Cd/Cl are off by the span factor.

```
forceCoeffs1
{
    type        forceCoeffs; libs ("libforces.so");
    patches     (body);
    rho         rhoInf; rhoInf 1.0;
    magUInf     Ubar;   lRef  <c>;  Aref <A>;
    liftDir     (0 1 0); dragDir (1 0 0); pitchAxis (0 0 1); CofR (<x> 0 0);
    writeControl timeStep;   // also the standard convergence monitor
}
```

---

## SECTION C — documented extensions (same one-rule; add when the case type calls for it)

- **Pressure drop ΔP / loss coefficient K** (internal flow): `surfaceFieldValue` area- (better
  **mass-flow-**) weighted average of `p` on inlet vs outlet patches. No sign ambiguity (it's a
  difference — state direction in−out). Multiply kinematic ΔP by ρ for Pa; decide **static vs total**
  explicitly; `K = ΔP/(0.5·ρ·V_ref²)` with stated `V_ref`.
- **Wall heat flux q_w / Nusselt Nu** (thermal only): `wallHeatFlux` FO. **SECOND genuine hidden
  sign — undocumented AND version-dependent** (the convention CHANGED at the OF-9 refactor;
  current org-v12/ESI `-q()` ⇒ **positive = into the wall**). **Verify the sign from the release's
  `wallHeatFlux.C` or a known hot/cold case; subtract `qr` consistently.** `Nu = |q_w|·L/(k·(T_w−T_ref))`.
  **Gate on solver type**: incompressible solvers have no thermophysical model → the stock FO is
  invalid (needs ρ0/Cp0/Pr/Prt or a purpose-built utility).
- **Wall U-profile / U+ vs y+** (boundary-layer validation): line-sample along a wall-normal ray
  (`sets`/`graphUniform`, `setFormat csv`) — different machinery (a *set*, not a surface). Inner-scale
  with `u_tau = sqrt(|τ_w|)` (kinematic) only for U+ vs y+ plots.

---

## SECTION D — self-check (generalizable integrity — run before handing off)

These need NO external reference (that's the cfd_analyst's cfd-reference-data + cfd-stats, via the
cosolver) and hold for any QoI/geometry:

1. **Non-degenerate.** Not all-zero, not constant, no NaN/inf; row count ≈ wall face count; x spans
   the full patch. A silent all-zero/constant wall series = wrong patch / wrong time / FO didn't run
   = **FAIL**, not a datum. (This alone would have caught #71's 206/512 all-zero DNS derivation.)
2. **Declared-sign present & applied.** The CSV header states the OF convention, the analysis
   convention, and the reconciliation step used; a signed QoI on a case *known a priori to separate*
   that never changes sign is a smell — inspect.
3. **Units coherent.** Confirm kinematic-vs-Pa from the written field dimensions; Cf/Cp come out
   **dimensionless**; ρ is not double-counted.
4. **Cross-consistency (two-path smell test).** Where a metric is derivable two ways (reattachment
   from the Cf=0 crossing vs. a near-wall reversed-U region), they should agree loosely (~50%, cf.
   cfd-stats Pattern 4); gross disagreement ⇒ one path is blind — reject, don't average.

**NOT this skill's job** (delegate): the **case-specific expected-shape / expected-value** check
(a case-specific expected reattachment/shape — references for the same case legitimately disagree,
so never a single ground-truth number; "Cf ∼ O(1e-2)", "RMSE vs Breuer") needs a trusted
cited reference — that is the cfd_analyst's **cfd-reference-data** (acquire+normalize the curve) → the
cfd_analyst's **cfd-stats** (ratio/RMSE), via the cosolver. This skill guarantees the number is
*structurally sound and correctly signed*; whether it is *right for this case* is judged against a
real reference, never a hard-coded expectation.

## SECTION E — gate.sh backstop + live-test note

The **generalizable** setup faults are caught statically by `gate.sh` (three new rows: `WALLPATCH`
wall-typed patch, `SAMPLEFMT` raw-not-csv, `CPKEYS` calcTotal+calcCoeff). The **sign-reconciliation
logic runs in Python on written values** and is NOT greppable — it lives here in the skill and in
the Section D self-check, never as a gate. **No numeric physics expectation is ever gated** (that
would reward a well-formed wrong number in-range). *Live-test note:* the `yPlus` FO's exact OF-10
keywords/output were confirmed by a Perlmutter run before this skill was trusted for B3.

## Anti-patterns (do NOT do these)

- Read the sign off `wallShearStress_x` (or any single global component) on a non-flat wall.
- Drop the **leading minus** in `tau_t = −(w·t̂)` (⇒ attached reads negative — the #71 bug).
- `mag(wallShearStress)` "to avoid the sign problem" (destroys separation/reattachment).
- `surfaceFormat csv` for a `surfaces` FO (OF-10: use `raw`); a `patch`-typed wall (silently skipped).
- Bare `postProcess -func wallShearStress`/`yPlus` (fails — needs `<solver> -postProcess`).
- Multiply a kinematic OF field by ρ *and* divide by ρ in the coefficient (double-count).
- Overlay CFD vs reference with a mismatched **x/H origin** (crest-at-0 vs inlet-at-0), `U_ref`
  (U_inf vs U_bulk), ½-vs-bare-ρU², or Fanning-vs-Darcy — reconcile BEFORE plotting.

## Anti-hallucination + honesty rules (verbatim — non-negotiable)

- **Never invent data.** Cite the real field path / FO output. If a field/patch is missing or the
  self-check FAILs, report failure honestly — never a fabricated or "looks-right" number.
- **Honest status.** A degenerate/all-zero series, a missing patch, or a sign that contradicts the
  declared convention is NOT success — report it.
- **Sign convention is DECLARED, not silent.** Every emitted QoI CSV states the OF convention, the
  analysis convention, and the exact reconciliation applied.

## Cross-links

- **cfd-case-setup** — add the FO blocks (`wallShearStress`/`pressure`/`yPlus`/`forceCoeffs` +
  `surfaces` sampler) at case-setup so the correctly-framed fields are written natively at run time.
- **cfd_analyst's cfd-reference-data** (via the cosolver) — acquires + normalizes the *reference* QoI;
  this skill MUST use the same declared normalization tuple it reports.
- **cfd_analyst's cfd-stats** (via the cosolver) — scores this skill's CFD QoI vs the reference
  (ratio/RMSE/agreement).
- **cfd_analyst's cfd-viz** (via the cosolver) — turns this skill's CSV into the publication
  Cf/Cp-vs-x figure (diagnostic figures are cfd-viz's own; the *validation* plot consumes this CSV).
- **cfd-convergence** — confirm the run is converged (dual-gate) BEFORE extracting a QoI.

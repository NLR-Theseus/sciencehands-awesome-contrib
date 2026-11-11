---
name: cfd-physics-modeling
description: >
  Use this when the architect must choose the turbulence model, wall treatment and numerics for a CFD case, with each
  model's known limits and divergence risks: the modeling-strategy layer. Characterize the flow regime (Re/Ma/Pr,
  steady vs unsteady, compressible vs incompressible, wall-resolved vs wall-functions) and commit the turbulence model
  + wall treatment + numerical game plan — INCLUDING each model's known limitation for this flow and the divergence
  risks to pre-warn. These are case-FREE CFD decision tables (established turbulence-modeling knowledge + the lab's
  verified runs); case-specific expected numbers come from cfd-case-knowledge. Fills plan.physics_and_modeling and
  plan.numerics_strategy. The architect DECIDES the strategy; the worker implements it.
triggers: ["/cfd-physics-modeling", "which turbulence model", "modeling strategy", "y+ wall treatment", "numerics strategy", "will it diverge", "relaxation schemes"]
version: 1.0.0
---

# cfd-physics-modeling — regime → modeling + numerical strategy

## When to use
- The **worker** does NOT override a complete plan with it; it verifies the plan against it.
- The **analyst** and **judge** use only the per-model "known limitation for this flow" rows, to interpret a
  result; they do NOT decide or change the modeling (the architect's).

## 1. Characterize the regime (compute, don't eyeball)
- **Re** = U·L/ν (pick the case's reference length). Sets turbulent vs transitional; near-wall stiffness.
- **Ma** = U/a (a≈340 m/s air). **Ma < 0.3 → INCOMPRESSIBLE** (`simpleFoam`/`pimpleFoam`); ≥0.3 → compressible
  (`rhoSimpleFoam`/`rhoPimpleFoam`). Decide by Ma, NEVER by the geometry's name (a low-Mach "airfoil" is
  incompressible — the rhoSimpleFoam break).
- **Pr / heat transfer?** — buoyant/conjugate solver only if the task involves temperature.
- **Steady vs unsteady** — massive separation, vortex shedding, or a time-dependent QoI → transient (URANS/LES)
  + time-averaging; otherwise steady RANS. State which, and whether the QoI needs averaging.

## 2. Wall treatment + y+ target (this sets the mesh)
| approach | y+ target | when | note |
|---|---|---|---|
| wall-resolved (low-Re) | y+ ≲ 1 | separation, Cf/heat-flux QoI, kωSST/SA | first cell in the viscous sublayer; needs fine near-wall mesh |
| wall-functions (high-Re) | 30 ≤ y+ ≤ 300 | attached, bulk quantities, standard kε | AVOID the buffer layer 5–30 (worst accuracy) |
Match y+ to BOTH the model and the reference's mesh. Record the target in `physics_and_modeling.wall_treatment`.

## 2b. Boundary-condition selector (pick the family by patch role; never invent a type)
Choose the BC family per patch role; `cfd-case-setup` supplies the exact OF-10 syntax.
| patch role | U | p (incompressible) | turbulence (k, ω/ε, νt) |
|---|---|---|---|
| inlet | `fixedValue` / `flowRateInletVelocity` | `zeroGradient` | fixed from intensity + length-scale |
| outlet | `inletOutlet` / `zeroGradient` | `fixedValue` (reference p) | `inletOutlet` / `zeroGradient` |
| no-slip wall | `noSlip` | `zeroGradient` | wall-functions if y+ 30–300, else low-Re wall BCs |
| symmetry / empty / cyclic | `symmetry` / `empty` / `cyclic` | (same type) | (same type) |
- **`p` vs `p_rgh`:** incompressible non-buoyant → `p`; buoyant/multiphase → `p_rgh` — never mix.
- Use ONLY OpenFOAM's enumerated BC types; never invent a patch/BC type name.

## 3. Turbulence model — match physics AND the reference, and STATE the known weakness
| model | strengths | KNOWN LIMITATION (name it in the plan) | needs |
|---|---|---|---|
| **Spalart–Allmaras (SA)** | robust; attached/mildly-separated external aero (airfoils, wings) | weaker for free-shear & massive separation; 1-eqn | `nuTilda` |
| **standard k-ε** | robust bulk; cheap | **under-predicts separation & adverse-pressure-gradient recovery; poor near-wall (needs wall functions)** | `k`, `epsilon` |
| **k-ω-SST** | separation + APG; near-wall + freestream blend; the RANS validation workhorse | mild over-prediction of separation onset | `k`, `omega` |
| **k-ω (Wilcox)** | near-wall | sensitive to freestream `omega` | `k`, `omega` |
| **RSM / LRR** | anisotropy: secondary flow, square duct | stiff, expensive, convergence-fragile | 6 stresses + scale |
Rule: run the model(s) the TASK names; but record the physics-appropriate expectation so "converged ≠ correct"
is catchable (e.g. standard k-ε on a separated flow is likely to mispredict the bubble). How far this run's model
over- or under-predicts is a finding to report, not a bug and not a number to aim for.
Set the inlet turbulence BCs the model needs (intensity + length-scale → k, and ε/ω) — flag `must_ask` if the
task gives no inlet turbulence level and none can be grounded from the reference.

## 4. Numerical game plan (fill plan.numerics_strategy) — bias toward ROBUST for high-Re/separated
- **Initialization:** `potentialFoam` to seed the velocity field (removes the startup transient that FPE-kills
  high-Re starts).
- **Discretization (`fvSchemes`):** momentum convection `bounded Gauss linearUpwind grad(U)` (2nd-order + bounded);
  turbulence convection `bounded Gauss upwind`/`limitedLinear 1` (bounded — pure `linear` on convection is
  unbounded and FPE-prone at high Re); `Gauss linear corrected` for laplacian.
- **Under-relaxation (steady SIMPLE):** start conservative — `U 0.5, p 0.3, turbulence 0.5`; loosen once stable.
  (SIMPLEC allows higher.) Transient PIMPLE: keep `maxCo < 1` (or adjustable dt).
- **Ramp:** for a stiff/separated high-Re case, start first-order upwind + low relaxation for a few hundred
  iterations, THEN switch to second-order — do not open with second-order on a cold start.
- **Bound the turbulence fields** (limit k/ω/ε ≥ small positive) so a transient overshoot doesn't go negative → FPE.
- **Convergence target:** residuals reach their reachable floor (field-dependent, ~1e-4…1e-6) **AND** the tracked
  QoI plateaus (< 2% peak-to-peak over ≥5 samples). `endTime` is a CAP discovered by running, never the criterion.
- **Mesh plan:** skill `cfd-mesh-independence` (the source order, the refinement study for a mesh that is not
  trusted, the spot-check on a trusted one, the production mesh and the final check).

## 5. Pre-warn the divergence risk (the plan's `divergence_warning`)
If the case is **high-Re + separated** (hump, step, stalled airfoil), a cold start risks FPE divergence whatever
the model — say so and pre-load the mitigation: `potentialFoam` init + bounded/limited schemes + low relaxation +
bounded turbulence + first-order ramp. A divergence is a run outcome to report, not a property of the model: a
past k-ε hump run diverged, and this mitigation made it converge (the architect's `cfd-case-knowledge`). A senior
warns the junior instead of letting it thrash. (The mechanical recovery, if it still diverges, is the worker's
`cfd-error-triage` — but the strategy to AVOID it is planned here.)

## Exclusion criteria (Do NOT — each choice paired with its forbidden counterpart)
- **Do NOT pick a model/scheme the task did not ask for** to "get convergence" — that changes the experiment;
  record the robust numerics, keep the requested model.
- **Do NOT choose compressible for a low-Mach case** because it's an "airfoil"/"aerodynamics" (Ma decides);
  do NOT use `rhoSimpleFoam`/`rhoPimpleFoam` for Ma < 0.3.
- **Do NOT invent an inlet turbulence level or a coefficient** — read it from the task/reference or `must_ask`.
- **Do NOT mismatch the wall treatment to y+** — no low-Re (wall-resolved) model on a y+ ≈ 30–300 mesh, and no
  wall-functions with y+ in the buffer layer (5–30).
- **Do NOT invent a boundary-condition or patch type** — use only OpenFOAM's enumerated types; do NOT use `p`
  where `p_rgh` is required (buoyant/multiphase).
- **Do NOT open with second-order convection on a cold high-Re start**, and do NOT use unbounded `linear` on
  convection at high Re (FPE) — ramp first-order → second-order with bounded schemes.

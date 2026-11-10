# cfd-case-setup reference: the Part A settings tables

Open this before you write or check a dictionary that a Part A item of `SKILL.md` names. Each section holds the
full table, the OpenFOAM-10 snippet and the failure behind the rule; the rule itself is in SKILL.md.

Concise decision tables + gotchas + OF-10-verified snippets. Every NAME here (solver, BC, FO, source,
model) is still **verified at runtime** (`command -v`, the banana trick, the closest tutorial) — the
tables tell you *what to look for*, not permission to hard-code a name that may not exist in OF-10.

### A1 — Solver by physics (`command -v` it before committing)

| Physics in the requirement | Solver | `constant/` properties |
|---|---|---|
| Steady incompressible (RANS) | `simpleFoam` | `physicalProperties` (nu), `momentumTransport` |
| Transient incompressible (URANS/LES) | `pimpleFoam` (or `pisoFoam`) | `physicalProperties`, `momentumTransport` |
| Compressible steady / high-speed | `rhoSimpleFoam` (`rhoPimpleFoam` transient) | `thermophysicalProperties`, `momentumTransport` |
| Buoyant / heat transfer | `buoyantSimpleFoam` / `buoyantPimpleFoam` | `thermophysicalProperties`, `g`, `momentumTransport` |
| Multiphase (VOF, free surface) | `interFoam` | `phaseProperties`, `physicalProperties` (per phase), `g` |
| Potential-flow initialization | `potentialFoam` | (used to seed a field before the real solver) |

The `application` in `system/controlDict` is the **single authority** for the solver name — read it,
never hard-code it. If the planner's solver contradicts the stated physics, prefer the physics and
note the override in the report.

**Compressibility is decided by the MACH number, never by the geometry's name.** Compute
`M = U/a` (a ≈ 340 m/s in air) from the operating point and pick by band:
- **M < 0.3 → INCOMPRESSIBLE** → `simpleFoam` (steady) / `pimpleFoam` (transient). Density varies
  < ~5%, so incompressible is both correct and **far more robust** (no thermo coupling to diverge).
- **M ≥ 0.3 → compressible** → `rhoSimpleFoam` / `rhoPimpleFoam`.
- **⛔ Do NOT choose a compressible solver just because the case is an "airfoil" / "aerodynamics" /
  "external flow."** A low-Mach validation is incompressible. The NACA0012 TMR case runs at **M=0.15**
  (Re=6e6) → `simpleFoam`. Picking `rhoSimpleFoam` for it FATAL-errored on missing
  `thermophysicalProperties` and (once patched) diverged with floating-point exceptions — that was the
  airfoil break. When in doubt at low Mach, incompressible is the safe, convergent default.

### A2 — Required `0/` fields by solver × turbulence model

Write one `0/<field>` per field the solver + model actually solves — a missing field FATALs, an extra
one is ignored but signals a mismatch. Incompressible RANS base is `{U, p}`; add per model:

| Turbulence model | Extra `0/` fields |
|---|---|
| `kOmega` (RAS — Wilcox base, ≠ `kOmegaSST`) | `k`, `omega`, `nut` |
| `kOmegaSST` (RAS — SST variant) | `k`, `omega`, `nut` |
| `kEpsilon` / `realizableKE` (RAS) | `k`, `epsilon`, `nut` |
| `SpalartAllmaras` (RAS) | `nuTilda`, `nut` |
| LES (`WALE`/`Smagorinsky`/`kEqn`) | `nut` (and `nuSgs` / `k` per the specific SGS model) |
| laminar | none (just `U`, `p`) |

Compressible adds `T` (and `p` is absolute); **buoyant** adds `p_rgh` (with `p` derived) and needs
`g`; **VOF** adds `alpha.<phase>`. Verify the exact model NAME with the banana trick in
`constant/momentumTransport` before writing its fields (A3 gotcha).

### A3 — BC decision table per (patch role × field), and the y+ decision

Put a BC on **every patch, in every field**. The role of the patch × the field decides the type:

| Patch role | `U` | `p` | turbulence (`k`/`omega`/`epsilon`/`nut`) |
|---|---|---|---|
| inlet | `fixedValue` (or `flowRateInletVelocity` / `mapped`) | `zeroGradient` | `turbulentIntensityKineticEnergyInlet` (k), `turbulentMixingLengthFrequencyInlet` / `...DissipationRateInlet`, `calculated` (nut) |
| outlet | `inletOutlet` (or `pressureInletOutletVelocity`) | `fixedValue` | `inletOutlet` |
| wall | `noSlip` | `zeroGradient` | **see y+ block below** |
| freestream (external) | `freestreamVelocity` | `freestreamPressure` | `freestream` / `inletOutlet` |
| symmetry | `symmetry` | `symmetry` | `symmetry` |
| cyclic (periodic) | `cyclic` | `cyclic` | `cyclic` |
| empty (2D span) | `empty` | `empty` | `empty` |
| wedge (axisymmetric) | `wedge` | `wedge` | `wedge` |

**Wall functions vs wall-resolved is decided by y+ (A3 gotcha — a mismatch quietly wrecks the wall
solution):**
- **y+ ≈ 30–300 (wall-function RANS):** walls get `kqRWallFunction` (k), `omegaWallFunction` /
  `epsilonWallFunction`, `nutkWallFunction` (or `nutUSpaldingWallFunction`) for `nut`, `noSlip` for U.
- **y+ ≲ 1 (wall-resolved / low-Re):** `k`/`omega` resolved to the wall (fixed/low value, no wall
  function), `nut` = `calculated`, a low-Re-capable model. Handing a wall-function grid (y+~50) to a
  wall-resolved run — or the reverse — is a physics bug: flag it, route the y+ check to
  `cfd-initial-mesh` (which computes the y+ estimate), do not silently proceed.

The patch NAMES + TYPES come from the mesh's real `constant/polyMesh/boundary`
(`hpc_slurm_command("cat $SCRATCH/<case>/constant/polyMesh/boundary")`) — never assume them.

### A4 — Sources / constraints (`system/fvModels` + `system/fvConstraints`)

In OpenFOAM-10, momentum sources/constraints live in **`system/fvConstraints`** / `system/fvModels`
— **NOT** `fvOptions` (that is the legacy name; do not use it in OF-10). The names below are **what to
look for**, not permission to hard-code: only `meanVelocityForce` is proven on the OF-10 Foundation
path (7 real-run refs, verified on a real OpenFOAM-10 run). The rest are **candidate** entries — several read as
ESI/legacy `fvOptions` names and are NOT guaranteed in OF-10 Foundation — so each is tagged for
runtime confirmation. Do not write an unconfirmed name.

| Physics needing a source | Entry (candidate) | Status |
|---|---|---|
| Periodic / no-inlet driving | `meanVelocityForce` in `system/fvConstraints` | **PROVEN OF-10** (real run) |
| Fixed pressure-gradient drive | `pressureGradientExplicitSource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |
| Rotating frame / turbomachinery | `MRF` / rotating `motion` | confirm via banana trick (exact OF-10 fvModel entry) |
| Porous zone | `explicitPorositySource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |
| Buoyancy | `g` + `p_rgh` split (buoyant solver, not an fvModel) | solver-level, not an fvModel |
| Heat / actuator | heat source / `actuationDiskSource` (fvModels?) | confirm via banana trick — may be ESI/legacy, not guaranteed in OF-10 Foundation |

The PROVEN periodic driving force (a streamwise-cyclic case has **no inlet** to drive it) — **OF-10
VERIFIED** (real run). `meanVelocityForce` is an **fvConstraint** (it re-adjusts the pressure
gradient every iteration to HOLD the target bulk velocity `Ubar`):

```c
// system/fvConstraints   <-- an fvCONSTRAINT. NOT fvModels. NOT fvOptions.
momentumSource
{
    type            meanVelocityForce;
    selectionMode   all;
    Ubar            (Ub 0 0);      // e.g. (1 0 0) for the periodic hill — streamwise bulk velocity
}
```

> **⚠️ THE FAILURE — read this (it silently produced a 10×-wrong result):** `meanVelocityForce` is
> a **`Foam::fv::meanVelocityForce` fvConstraint** → it lives in `system/fvConstraints` (OF-10
> reads no `constant/fvConstraints`; a copy there is silently ignored). Putting it in **`fvModels`** yields the FATAL *"Unknown fvModel
> meanVelocityForce"* (that error means WRONG FILE, not "unavailable"). In one case the worker hit that FATAL
> and **escaped by swapping in a fixed `semiImplicitSource` body force** — which runs clean but CANNOT
> hold `Ubar`: the flow settled at ~10% of `Ubar`, so the effective Re was ~1/10 of target, the bubble
> over-separated, and Cf came out ~10× too small. **A fixed `semiImplicitSource`/`explicit` momentum
> source is NOT a substitute for `meanVelocityForce`** — it does not maintain a bulk velocity. If
> `meanVelocityForce` errors, MOVE it to `fvConstraints` (or grep the tutorial, below) — do **NOT** swap
> to a fixed force. The operating-point gate (`gate.sh operatingpoint`) now catches this if it recurs.

For any other source, **confirm the exact OF-10 entry with the banana trick** (SKILL.md §11) and mirror the
closest `$FOAM_TUTORIALS` case that uses it before writing it (e.g. `grep -rl meanVelocityForce
$FOAM_TUTORIALS` → `incompressible/simpleFoam/ductSecondaryFlow/system/fvConstraints`) — do not assume
an ESI/legacy `fvOptions` name carries over to OF-10 Foundation.

### A5 — Pressure-reference gotcha (closed / no-fixed-pressure domain) — OF-10 VERIFIED

If **no patch fixes pressure** (fully periodic, or all walls/symmetry), `p` floats and the solver
FATALs (`Unable to set reference cell for field p`). Pin it in the `SIMPLE` (or `PIMPLE`) sub-dict of
`system/fvSolution` — this is exactly what T1 was missing:

```c
// system/fvSolution
SIMPLE
{
    nNonOrthogonalCorrectors 1;
    pRefCell    0;
    pRefValue   0;
    residualControl { p 1e-5; U 1e-5; "(k|omega|epsilon)" 1e-5; }
}
```

(For a transient closed case use the same `pRefCell`/`pRefValue` in the `PIMPLE` sub-dict.) If a
fixed-pressure outlet BC exists, `pRefCell`/`pRefValue` is unnecessary — add it only when the domain
is genuinely closed.

### A7 — Numerics by regime (`system/fvSchemes` + `system/fvSolution`)

| Regime | ddtSchemes | div schemes | solution control |
|---|---|---|---|
| **Steady RANS** | `steadyState` | bounded, e.g. `bounded Gauss linearUpwind grad(U)`; `Gauss upwind` for turbulence | `SIMPLE` + relaxation (`U 0.7`, `p 0.3`, turbulence 0.7) + `residualControl` |
| **Transient LES/URANS** | `backward` (or `CrankNicolson 0.9`) | low-dissipation, e.g. `Gauss linear` for U | `PIMPLE` + `adjustTimeStep yes; maxCo <~1>;` + `writeControl adjustableRunTime` |

Steady runs need relaxation + `residualControl`; transient runs need CFL control (`maxCo`,
`adjustTimeStep`). Do not mix a `steadyState` ddt with a transient solver, or vice-versa.

### A7b — HIGH-Re EXTERNAL AERO / SEPARATED FLOW: a startup-robustness recipe is MANDATORY (divergence net)
A cold-started high-Re airfoil / wing / hump / step solve DIVERGES or COLLAPSES without this (a
fresh SA airfoil blew up to **Cl = 5×10⁹ in 12 iterations**; k-ε collapsed to **Cl ≈ 0**; an over-dissipative
first-order run **artificially stalled** the airfoil to Cl≈0). **If `plan.numerics_strategy` specifies these,
APPLY them verbatim; if not, use this recipe for any Re ≳ 1e5 external / separated case:**
- **INITIALIZE with `potentialFoam`** before the RANS solve — run `potentialFoam -writep` on the case, THEN the
  steady solver. It seeds a divergence-free field and removes the cold-start transient that FPE-kills the first
  iterations. **Single highest-leverage anti-divergence step; do not skip it for high-Re external aero.**
- **Conservative under-relaxation** for the stiff start: `U 0.5, p 0.3, turbulence 0.5` (NOT 0.7); loosen only
  after residuals are falling. SIMPLEC (`consistent yes`) tolerates a bit more.
- **Bounded/limited convection everywhere:** momentum `bounded Gauss linearUpwind grad(U)`; turbulence
  `bounded Gauss limitedLinear 1` (or `upwind`). NEVER plain `Gauss linear` on convection at high Re. And do
  **NOT run pure first-order `upwind` on momentum to the end** — it is over-dissipative and ARTIFICIALLY STALLS
  the airfoil (Cl≈0, the analyst's exact diagnosis). Start upwind for stability, move to `linearUpwind`
  once stable; do not stay first-order.
- **Bound the turbulence fields** (`limit`/`bounded` k, omega, epsilon ≥ a small positive) so a first-iteration
  overshoot cannot go negative → FPE.
- **A REAL solve takes real wall-time + many iterations.** A high-Re airfoil converges in ~1000–5000 SIMPLE
  iterations (minutes on ~8 ranks), NOT 4 seconds and NOT 12–45 iterations. A run that "completes" in seconds,
  or in tens of iterations, or with a non-finite / near-zero-when-lift-is-expected QoI, **did NOT solve — it is
  FAILED, not converged** (and NEVER copy a previously-converged case in place of solving — `gate.sh freshcheck`
  rejects both a no-op/copy and a diverged/collapsed run).

### A8 — Physical properties (set the constants the solver reads)

- **Incompressible:** `constant/physicalProperties` — VERIFIED OF-10 form:
  ```c
  // constant/physicalProperties
  viscosityModel  constant;
  nu              [0 2 -1 0 0 0 0] 1.786e-4;   // kinematic viscosity; value from the task, cited
  ```
- **Turbulence model selection:** `constant/momentumTransport` — VERIFIED OF-10 form:
  ```c
  // constant/momentumTransport
  simulationType  RAS;
  RAS { model kOmegaSST; turbulence on; printCoeffs on; }
  ```
  (LES: `simulationType LES; LES { model WALE; turbulence on; }` — confirm the model NAME via the
  banana trick.)

  **Honor the EXACT model the task asked for — never silently substitute a variant.** "base
  k-omega" means the Wilcox **`kOmega`** model, which is a DIFFERENT OF-10 RAS model from the SST
  variant `kOmegaSST` (`$FOAM_SRC/MomentumTransportModels/.../RAS/` ships them as separate parents;
  see `cfd-code-modify` §parent models). Writing `kOmegaSST` when the task said "base k-omega"
  (or vice-versa) is a **silent physics substitution** that produces the wrong answer with no error
  — the run "succeeds" against the wrong model. Map the requested English name to the exact OF-10
  `RAS { model ... }` string with this table, then confirm it with the banana trick before staging:

  | Requested (English in the task) | Exact OF-10 `RAS { model ... }` | `0/` fields (A2) |
  |---|---|---|
  | "base k-omega", "k-omega", "Wilcox k-omega", "standard k-omega" | `kOmega` | `k`, `omega`, `nut` |
  | "k-omega SST", "SST", "kOmegaSST" | `kOmegaSST` | `k`, `omega`, `nut` |
  | "base k-epsilon", "k-epsilon", "standard k-epsilon" | `kEpsilon` | `k`, `epsilon`, `nut` |
  | "realizable k-epsilon" | `realizableKE` | `k`, `epsilon`, `nut` |
  | "RNG k-epsilon" | `RNGkEpsilon` | `k`, `epsilon`, `nut` |
  | "base SA", "Spalart-Allmaras", "SA" | `SpalartAllmaras` | `nuTilda`, `nut` |

  **Rule:** use the EXACT model the task named. "base"/"standard"/"Wilcox" k-omega ⇒ `kOmega`, NOT
  `kOmegaSST`; only build `kOmegaSST` when the task explicitly says SST. If the requested name is
  not in this table or the banana-trick options list, return **NEEDS_INFO** naming the model — do
  NOT pick the "nearest" variant. If FoamAgent's `input_writer` emits a different variant than the
  task asked for, OVERRIDE it to the exact requested model when you stage (SKILL.md §9 item 2) and note the
  override in the report. Verify each name with the banana trick (feed `model banana;`, read the
  printed "Valid options are: ..." list) — never assume `kOmega`/`kOmegaSST` both exist without it.
- **Compressible / buoyant:** `constant/thermophysicalProperties` (thermo/transport/mixture) + `g`.
- **VOF:** `constant/phaseProperties` + per-phase `physicalProperties` + `g`.

`nu` / any constant comes from the **task**, cited from its source — never a fabricated number.

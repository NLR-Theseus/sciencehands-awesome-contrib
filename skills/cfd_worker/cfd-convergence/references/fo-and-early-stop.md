# cfd-convergence reference: QoI function objects and the runtime early-stop (Steps 2-3)

The QoI-to-function-object map, the force-coefficient block and the `runTimeControl` early-stop block. The
wall-shear / Cf block is cfd-case-setup's A6.1 block (`cfd-case-setup/references/qoi-function-objects.md`):
one form, a `surfaces` LIST with `interpolationScheme cell;`.

## QoI → function object (Step 2)

| Named QoI | Function object | Emits → `postProcessing/…` | QoI extraction |
|---|---|---|---|
| Reattachment length (separated flow, periodic hill / BFS) | `wallShearStress` on the bottom `wall` | `wallShearStress/<t>/…` (τ_w field) or sampled `Cf` line | x where wall-`Cf`/`τ_wx` changes sign (flow reattaches) |
| Drag / lift / moment coefficient | `forceCoeffs` (or `forces`) | `forceCoeffs/<t>/forceCoeffs.dat` (OF-10 Foundation; ESI forks name it `coefficient.dat`) | `Cd`/`Cl`/`Cm` vs time — **parse by header, never by guessed position**: OF-10 Foundation order is `Time Cm Cd Cl Cl(f) Cl(r)` (Cm is col 1, Cd col 2 — the trap). Use `postprocess_lib.py forces <dir> <coeff>` / `extract_forces`; do NOT hand-parse |
| Bulk mass-flow / volumetric flow | `flowRatePatch` / `surfaceFieldValue` (patch integrate `phi`) | `<name>/<t>/surfaceFieldValue.dat` | integrated `phi` at outlet |
| Probe pressure / velocity | `probes` | `probes/<t>/p`, `.../U` | column per probe location |
| Field-average / min/max settling | `fieldAverage` / `volFieldValue` | `<name>/<t>/…` | the averaged/extremal value |

Force / drag coefficient (external aero) — writes `forceCoeffs.dat` (OF-10 Foundation) every step for a dense plateau:

```c
functions
{
    forceCoeffs1
    {
        type            forceCoeffs;
        libs            ("libforces.so");
        patches         (body);           // real patch name from constant/polyMesh/boundary
        rho             rhoInf;  rhoInf  1.0;   // incompressible: reference density
        magUInf         <Uinf>;  lRef    <L>;   Aref <A>;
        liftDir         (0 1 0); dragDir (1 0 0); CofR (0 0 0); pitchAxis (0 0 1);
        writeControl    timeStep;  writeInterval 1;
    }
}
```

## The runtime early-stop (Step 3)

- **Preferred — runtime early-stop.** Add a `runTimeControl` function object that watches the
  registered QoI FO and **ends the run** when the QoI stops moving, so the solver halts *at* the
  plateau instead of grinding to the cap. The `satisfiedAction` must be `end` (not `setTrigger`):
  `setTrigger` only flips a trigger index that nothing consumes, so the run would continue to
  `endTime` anyway — `end` is what actually stops the solver.

  ```c
  functions
  {
      stopAtPlateau
      {
          type            runTimeControl;
          libs            ("libutilityFunctionObjects.so");
          conditions
          {
              qoiSteady
              {
                  // 'average' watches the moving mean of a FO output field;
                  // its required keys (functionObject/fields/tolerance/window)
                  // differ from other condition classes such as 'equationMaxIter'
                  // or 'minMax' — those are NOT drop-in swaps under this block.
                  // Pick the condition class that matches THIS QoI, and only if
                  // the solver/version supports a runTimeControl condition for it.
                  type            average;
                  functionObject  forceCoeffs1; // the registered QoI FO above
                  fields          (Cd);
                  tolerance       0.001;        // matched to qoi_tol
                  window          50;           // steps in the moving window
              }
          }
          satisfiedAction end;   // END the run at the plateau — NOT setTrigger
      }
  }
  ```
  Not every solver/version honors every condition (or `runTimeControl` at all) — **verify at
  runtime** (`command -v` / a short probe run) and fall back gracefully to the generous-cap mode
  (SKILL.md Step 3) if the condition is unsupported.

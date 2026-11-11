# cfd-case-setup reference: QoI function objects (A6)

Open this before you write a QoI function object (A6.1's verified block), to repair a `libs` FATAL (A6.2), or to
run the A6.3 check. The rules are in SKILL.md A6.

### A6 — Function objects for the QoI (register them so the QoI is actually produced)

The task's QoI must be **written by a function object**, not reconstructed from a final field. Choose
by QoI (confirm the FO NAME with the banana trick; confirm the `patches(...)` name against the real
`boundary` file — a FO on a non-existent patch FATALs the run):

| Named QoI | Function object | Key entries |
|---|---|---|
| Cd / Cl / Cm (external aero) | `forceCoeffs` (or `forces`) | `rho rhoInf; rhoInf <ρ>; magUInf <U∞>; lRef <L>; Aref <A>; liftDir; dragDir; CofR;` |
| Reattachment length / Cf | `wallShearStress` (+ `surfaces` sampling on the bottom wall) | `patches (bottomWall);` — sign change of wall `Cf`/`τ_wx` |
| Near-wall resolution check | `yPlus` | writes min/mean/max y+ per wall patch |
| LES / unsteady statistics | `fieldAverage` | time-average `U`, `p`, Reynolds stresses |
| Bulk / probe values | `probes` / `surfaces` / `sets` / `flowRatePatch` | per-location column / integrated `phi` |
| Live convergence | `residuals` | governing-field initial residuals per step |

The quoted `libs` rule and the loader map are in SKILL.md A6. That map matches OF-10's shipped `$FOAM_ETC/caseDicts` configs (e.g. `residuals.cfg` declares
`libutilityFunctionObjects.so`, not `libfieldFunctionObjects.so`) — but **confirm the pairing for any
other FO** by reading its shipped cfg (`grep -r libs $FOAM_ETC/caseDicts/postProcessing/<fo>*`) or via
`#includeFunc <fo>`, and confirm the `.so` exists: `ls $FOAM_LIBBIN | grep <libname>`.

**A6.1 — WRITE THE QoI FO RIGHT THE FIRST TIME (do NOT ship FoamAgent's generated FO).** FoamAgent's
`input_writer` repeatedly emits a **bare-word** `libs (fieldFunctionObjects);` — a guaranteed FATAL IO
error that has burned real parallel jobs (the bare-word FO FATAL-ed the full array solve, not a
cheap dry-run). So **do NOT stage the writer's FO verbatim.** After `input_writer`, **delete any FO block
it wrote for the QoI and stage THIS block instead**, using the `patches(...)` name from the real
`boundary` file. For the periodic-hill / BFS Cf QoI (wall-shear on the bottom wall), paste **VERBATIM**
into `system/controlDict` `functions { ... }` — change ONLY the patch name and the write cadence,
**never** the `libs` line. ⚠️ **This FO only WRITES the raw `wallShearStress` vector — kinematic (τ/ρ) and
computed with the into-domain normal, so it reads NEGATIVE for attached flow. Do NOT reduce it as raw
`τ_wx`; the signed value is `Cf = −2·(w·t̂)/Ubar²` via skill `cfd-postprocess`** (project on
the downstream wall-tangent `t̂`, flip the OF sign, kinematic → no ρ). This block just makes the
correctly-framed field available at run time (FO-first):

```c
// system/controlDict  ->  functions { ... }   (OF-10 VERIFIED; paste VERBATIM, keep the QUOTED .so)
wallShearStress1
{
    type            wallShearStress;
    libs            ("libfieldFunctionObjects.so");   // QUOTED .so FILENAME — never a bare word, never the registry name
    writeControl    timeStep;
    writeInterval   50;                               // dense history for the convergence plateau
    patches         (bottomWall);                     // MUST match constant/polyMesh/boundary EXACTLY
    objects         ();                               // writes no field folders of its own; the sampler reads it in memory
}
sampleCf                                              // sample wall shear along the streamwise line -> Cf(x)
{
    type            surfaces;
    libs            ("libsampling.so");               // sampling FO -> libsampling.so, NOT libfieldFunctionObjects.so
    writeControl    timeStep;
    writeInterval   50;
    surfaceFormat   raw;
    fields          (wallShearStress);
    interpolationScheme cell;                         // required key in OF-10, ignored when interpolate is false
    surfaces        ( bottomWall { type patch; patches (bottomWall); interpolate false; } );   // a LIST
}
```

Set `purgeWrite 0;` in `controlDict` so the history survives (A6, dense-write note below).

Keep `objects ();`. Without it the FO writes a time folder holding only `wallShearStress` every 50 steps. When
`endTime` is not on a write step, the newest folder is one of those, and a continuation (`startFrom latestTime`)
FATALs: `cannot find file ".../p"`. Do not use `writeControl writeTime` instead: it thins `wallShearStress.dat` to the
field writes, too few samples for `converged`. Checked on OpenFOAM-10 (pitzDaily, serial and 2 ranks): the `.dat`
and the sampler keep a row every 50 steps, and the only time folders are the full field writes.

**A6.2 — CORRECT self-repair if a `libs` FATAL still appears** (e.g. the writer's FO slipped through, or
a `#include`d preset). The FATAL text is `wrong token type - expected string, found on line ... the word
'<name>'`. The fix is **map the FO type to its shared-object FILENAME from SKILL.md A6's loader map and QUOTE it** —
it is a `.so` file to `dlopen`, not a keyword:

- CORRECT:   `libs ("libfieldFunctionObjects.so");`   ← the shared-object filename, in quotes
- WRONG (bare word, the authoring bug):        `libs (fieldFunctionObjects);`
- WRONG (quoted the REGISTRY NAME, the *repair* bug): `libs ("fieldFunctionObjects");`  ← still FATALs; `fieldFunctionObjects` is not a `.so`

Repair recipe: for each FO, look up its row in the A6 loader map (`wallShearStress`/`yPlus`/`surfaces`
etc.), and rewrite the `libs` entry to the QUOTED `"lib*.so"` from that row (`wallShearStress` ->
`"libfieldFunctionObjects.so"`; `surfaces`/`probes`/`sets` -> `"libsampling.so"`;
`forceCoeffs`/`forces` -> `"libforces.so"`; `residuals`/`runTimeControl` -> `"libutilityFunctionObjects.so"`).
Do NOT hand this class of FATAL to `foam_agent_apply_fixes` blind — it re-authored it wrong (one run churned
~16 submissions and never landed the fix); apply this one-line map yourself, then re-run the grep check
(A6.3) before re-submitting. **Never "fix" a libs FATAL by deleting the QoI FO** — that silently discards
the QoI half of the convergence dual gate (`cfd-convergence`); the FO must survive with a correct
`libs`, not be removed.

**A6.3 — MANDATORY pre-submit `libs` sanity check (mechanical, on EVERY case before EVERY solve — dry-run,
single, sweep, or job array).** Before you submit ANY job (not just the dry-run), grep the staged
`controlDict` and require every `libs` entry to be a quoted `"*.so"`. A bare word or a quoted non-`.so`
FAILS the check — fix it (A6.2) and re-grep; do NOT submit until it passes:

```bash
# run via hpc_slurm_command against the STAGED case; run once PER case (each array member)
# (quoted "lib*.so"; digits + an optional path prefix for custom wmake libs are OK — matches gate.sh LIBS)
BAD=$(grep -nE 'libs[[:space:]]*\(' $SCRATCH/<case>/system/controlDict \
        | grep -vE 'libs[[:space:]]*\(\s*("([A-Za-z0-9_./-]+/)?lib[A-Za-z0-9_]+\.so"\s*)+\)\s*;')
if [ -n "$BAD" ]; then echo "LIBS CHECK FAIL:"; echo "$BAD"; else echo "LIBS CHECK OK"; fi
# also confirm each STANDARD .so exists in $FOAM_LIBBIN (path-qualified custom wmake libs are built
# INTO the case by cfd-code-modify and are skipped here — they live in the case dir, not $FOAM_LIBBIN):
for so in $(grep -oE '"lib[A-Za-z0-9_]+\.so"' $SCRATCH/<case>/system/controlDict | tr -d '"' | sort -u); do
  ls $FOAM_LIBBIN/$so >/dev/null 2>&1 && echo "have $so" || echo "MISSING $so"; done
```

`LIBS CHECK FAIL` or any `MISSING` = do NOT submit. This mechanical check is what a passive prose rule
did not enforce in one case — it is now a hard pre-submit gate (SKILL.md §12) that runs **once per case**, so the
multi-case / job-array path cannot bypass it the way an earlier run did.

**Write the QoI densely so the convergence plateau test is valid.** The FO must emit on a fine cadence
(`writeControl timeStep; writeInterval <~50>;` — or `runTime` with a small interval) and the run must
**keep the history**: `purgeWrite 0;` (or a large value) in `controlDict`. A `writeControl writeTime`
FO under `purgeWrite 2` leaves only ~2 surviving samples — `cfd-convergence` Step 6 needs **≥5
in-time QoI samples** or the verdict is *invalid* (this exact under-sampling made a real run's
convergence unprovable). Set `residualControl` at a **reachable** floor (A5/A7: p `1e-5`, not a blind
`1e-6` the incompressible p-residual can never reach — that just grinds to `endTime` with no converged
message; see `cfd-convergence`).

The reattachment/force FO shapes and the `runTimeControl` early-stop live in `cfd-convergence`
(Step 2) — register the FO here so that skill's plateau test has a dense history; do not duplicate its
stopping math.

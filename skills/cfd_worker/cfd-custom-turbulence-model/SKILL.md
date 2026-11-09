---
name: cfd-custom-turbulence-model
description: >
  Use this when a turbulence model's stress or nut must change, or a closure is embedded (tensor-basis b^Delta,
  field-inversion beta, modified nut/production, custom RAS/LES/DES/DDES, any custom OF library): AUTHOR, COMPILE,
  VALIDATE and RUN it as a runtime-loadable .so. RULE: codedSource/fvModels add SOURCE TERMS but CANNOT change the
  constitutive stress or nut — those need a compiled model. DECISION RULE: if the change fits the base model's virtual
  hooks (correctNut/Pk/kSource/omegaSource/divDevSigma/dTilda) DERIVE and override hooks only — never correct(); copy
  the full source only beyond hook granularity. Covers both build traps, the EXACT shift-projection for realizability,
  REQUIRED in-model instrumentation, the verify ladder (test-validity, activity, reported-stress), serial-probe debug
  cadence, and both SpaRTA worked examples. Loading is just controlDict libs.
triggers: ["/cfd-custom-turbulence-model", "custom turbulence model", "compile turbulence model", "compile openfoam", "wmake libso", "spartaKOmegaSST", "tensor basis closure", "b delta correction", "data-driven RANS", "field inversion", "custom DDES", "custom LES", "makeRASModel", "makeLESModel", "undefined symbol", "symbol lookup error", "NoRepository", "libs controlDict", "modify Reynolds stress", "custom nut", "a-priori validation", "realizability", "model collapse", "wall shear collapse", "a-posteriori coupling", "eigenvalue projection", "wall shear zero"]
version: 1.3.0
---
# cfd-custom-turbulence-model — author, compile, VALIDATE, and run a deployable custom closure

Use this whenever a task needs a closure the standard dictionaries can't express: a learned/algebraic
anisotropy correction (`b^Δ = Σ gₙ(λ)Tₙ`), a field-inversion `β` on production, a modified `νt`, custom
constants, a new LES SGS, or a custom DES/DDES hybrid. The deliverable is a compiled `lib<name>.so` that
**compiles, loads, constructs, is a-priori valid, is demonstrably ACTIVE, runs healthily, and REPORTS its
QoI non-degenerately** — every one of those is a separate rung that has failed in practice.

## 0. Decide first: do you even need a compiled model?
`codedSource`/`fvModels` add **source terms to transport equations**. They **cannot** change the model's
**constitutive relation** — the Reynolds/deviatoric stress that feeds the momentum predictor, or `νt`.
- Modify a transport-equation **source** (β·Pk) → `codedSource`/`fvModels` may suffice.
- Modify the **stress / anisotropy / νt / length-scale** → **compile a model** (this skill).

## 1. AUTHOR — the decision rule (proven in practice)
**FIRST CHOICE — derive + override virtual hooks only (never `correct()`).** The RAS/LES bases expose
virtual hooks: `correctNut()`, `Pk()`, `kSource()`, `omegaSource()`, `epsilonByk()`, `divDevSigma(U)`,
DES `dTilda()`/`fd()` (grep the base `.H` — names drift by version). If your modification is expressible
through them:
```cpp
template<class Basic> class myModel : public kOmegaSST<Basic> { ... };
// override divDevSigma(U) and/or Pk(G) etc.; DO NOT override or call correct()
```
- The inherited `correct()` runs the stock k/ω solve and calls YOUR hooks by virtual dispatch.
- Links against the installed library's instantiation — no template re-instantiation traps at all.
- A full tensor-basis correction fits this: momentum coupling via
  `divDevSigma(U) = base + fvc::div(namedCorrField)`, production via `Pk(G) = base + R`.
- ~200 lines total; this pattern compiled and ran correctly on the second attempt in live use.

**FALLBACK — copy the full base source in-place** ONLY when the change exceeds hook granularity (editing
the transport equations themselves): copy ALL of the base's `.H/.C` from
`$FOAM_SRC/MomentumTransportModels/momentumTransportModels/{RAS,LES}/<base>/`, rename class + `TypeName`,
edit in place. Keep the constructor signature identical to the base's.

**⚠️ ANTI-PATTERN (compile trap A):** deriving AND overriding `correct()` with a call to
`base::correct()` re-instantiates the base body in your TU → errors **inside OpenFOAM's own files**
(`fvMatrix<double>` incomplete / `no matching solve(...)` / `epsilonByk` `[-fpermissive]`). Errors in
`*Base.C` ⇒ you are in this trap; switch patterns.

**Two mechanical gotchas that WILL bite:**
- Any new explicit `fvc::div(expr)` term needs a **NAMED field** — build
  `volSymmTensorField::New("corrName", expr)` then `fvc::div(...)`, and add `div(corrName) Gauss linear;`
  to `fvSchemes`. An unnamed product embeds coefficient VALUES into the scheme keyword
  (`div(((0.0067*k)*dev(b)))`) which can never be matched.
- Momentum-coupling sign (incompressible): total σ_dev = 2ν_eff·S − 2k·b^Δ, and `divDevSigma` returns
  −∇·σ_dev, so the correction enters as **`+ fvc::div(xi*2*k*dev(bDelta))`** added to the base return.

## 2. REALIZABILITY — the exact shift-projection (canonical; do not iterate clip↔detrace)
For an anisotropy correction, enforce eigenvalues λ ∈ [−1/3, 2/3] with tr = 0 **exactly**:
- Per cell: eigen-decompose; find the scalar shift `t` such that `Σᵢ clip(λᵢ − t, −1/3, 2/3) = 0`.
  The clipped sum is **monotone in t** → bisection (≈60 steps = machine precision); reconstruct from the
  clipped eigenvalues + original eigenvectors.
- **Do NOT alternate clip→detrace passes**: on extreme tensors the alternation CYCLES (ending on a
  detrace re-violates the box; observed stuck at λ=−2/3 after 20 passes). The shift-projection is exact
  in one solve.
- The acceptance criterion is **in-bounds DURING the coupled run, everywhere, after the full operation**
  — not on the frozen field only, and never "improved". (−0.491 after "correction" is a FAIL, not a
  39%-better PASS: **a criterion is a threshold state, not a delta**.)

## 3. INSTRUMENT THE MODEL — required, not optional
The model itself must print its own black box every ~100 iterations (`Info<<`):
**applied ξ, post-projection λ_min/λ_max, max|correction|** (and cells-projected count if cheap).
These lines make every failure mode in this skill visible LIVE (dormant correction, projection escape,
blow-up) instead of requiring post-hoc forensics. Add an `xiFinal 0;` path so the same code doubles as
the a-priori tool (compute + report, apply nothing).

## 4. VALIDATE A-PRIORI — before you burn compute
On the frozen converged **baseline** field (seconds, not hours):
- **Well-formed:** traceless, symmetric, realizable (post-projection λ in bounds), finite, bounded.
- **Matches its source:** reproduces the declared reference (paper equation / DNS anisotropy /
  field-inversion target) to tolerance. If not, the implementation is wrong — fix NOW.
- **Magnitude sane:** a correction (≲ the baseline stress), not a dominating term.
If a-priori passes and the coupled run still fails, the cause is coupling/stability — you have isolated it.

## 5. THE VERIFY LADDER — with the three rungs that were learned the hard way
Never pay for a rung until the cheaper one passes; **each PASS must state its threshold condition and
what would make the test VACUOUSLY pass** (the TEST-VALIDITY rule — see §7).
1. **Compiles + constructor resolvable:** `nm -DC lib<name>.so` — no **undefined** `...<name>...C1E...`
   symbols (build trap B: `Make/files` dropping the `.C` compiles+selects then dies at construction —
   fix: `#include "<name>.C"` in the instantiation unit / `-DNoRepository` / restore to `Make/files`).
2. **Loads + selects:** `libs ("lib<name>.so");` in `controlDict`, `model <name>;` in
   `momentumTransport` → log `Selecting RAS turbulence model <name>`. Loading is ONLY this.
3. **Constructs:** past model construction with no `symbol lookup error`.
4. **ACTIVE — not vacuously passing:** at the ξ the test claims to test, report max|correction| (expect
   O(0.1+) in the bulk for a real anisotropy correction) and the applied ξ. **A probe inside the ramp
   foot (ξ≈2%) validates NOTHING** — "realizable-because-dormant" is the observed failure. Verify the
   flow measurably differs from baseline at matched iterations.
5. **Healthy probe:** few-hundred-iteration probe at meaningful ξ — QoI within ~an order of baseline,
   fields not collapsed/NaN; abort-and-diagnose on degeneracy (converged-but-dead costs the same as good).
6. **REPORTED-STRESS CONSISTENCY (the zero-tau net):** after the FIRST write, cross-check the written
   wall QoI (e.g. `wallShearStress`) against an independent recompute — temporarily select the stock
   base model and `simpleFoam -postProcess` on the saved fields, or check near-wall ∂U/∂y directly.
   **The momentum path and the FO-visible stress path (`devSigma` at patches) can diverge silently**: a
   healthy flow can carry a written wall-shear of EXACTLY ZERO if `sigma()`/`devSigma()` overrides or
   blending break the patch evaluation. If the FO reports ~0 while the flow moves, the REPORTING path is
   broken, not the flow. Prefer coupling hooks that leave the FO-visible stress untouched
   (`divDevSigma`/`correctNut`/`Pk`); if you do override `sigma()`/`devSigma()`, you own proving the
   patch values are non-degenerate at first write.
7. **Converged + extracted:** dual gate (residual floor AND QoI plateau — with the quasi-steady branch
   from `cfd-convergence` when residuals plateau high), then run `gate.sh qoicheck` on the extracted QoI
   **before declaring the run complete** — the completion report quotes the qoicheck row and the QoI
   min/max (numbers you cannot type without having looked).

## 6. COUPLE + STABILIZE (the a-posteriori hard part)
- **ADD, don't replace:** `stress = baseline + correction` — a collapsed wall-QoI with a moving bulk
  flow is the signature of replaced/zeroed baseline stress.
- **Ramp** ξ 0→1 (or to the operating value) over a few hundred iterations; **clip/bound** every
  evaluation; **recompute from the evolving field** every outer iteration.
- **ξ is a physical operating parameter of the deployed model, not just a startup ramp.** If the
  full-strength solution won't sit still (residuals plateau, QoI oscillates), that is a QUASI-PERIODIC
  state: characterize with windowed statistics, then run a short ξ-sweep (2–3 reduced values, cheap
  serial probes) and report the QoI as a function of ξ. An extrapolated correction that must be
  attenuated to be usable is a valid, reportable finding.
- **Wall blending is optional physics, with two caveats:** it must multiply ONLY the correction (never
  the total stress), and it changes the effective deployed model — record it in the manifest.
- Divergence/collapse is a numerics problem to fix — never silently weaken/drop the correction to
  "make it run", and never report a degenerate field as physics.

## 7. TEST-VALIDITY RULE (applies to every PASS in this skill)
Before accepting any validation as PASS, state:
(i) the exact **threshold condition** (a state, not a delta),
(ii) what would make this test **vacuously pass** (thing absent/dormant/measuring the wrong tensor —
     validate the tensor you APPLY, at the point of use, not an intermediate), and
(iii) the evidence the tested thing was **ACTIVE** during the test.
A validation that can pass while the thing validated is absent or inactive is void.

## 8. DEBUG CADENCE — probe serially, queue only what's proven
While DEBUGGING a model or case, a probe that finishes in **under a minute** (an a-priori check, a few hundred
serial iterations of a small case, a `checkMesh`) may run **directly on the login node, serial, detached, capped
at 60 s** (`<of_source>` is the plan's `environment.of_source`; when that is a bare path such as
`~/OpenFOAM-10/etc/bashrc`, write `source <path>`: a bare path is executed, not sourced, and the probe runs
without OpenFOAM):
`hpc_slurm_command "<of_source>; cd <case> && rm -f done.flag && nohup sh -c 'timeout 60 <command> > log 2>&1; echo $? > done.flag' > /dev/null 2>&1 &"`
Read it with ONE bounded wait, never a poll:
`hpc_slurm_command "timeout 90 bash -c 'until [ -f <case>/done.flag ]; do sleep 10; done'; cat <case>/done.flag; tail -n 40 <case>/log"`
The flag holds the exit code: `0` finished; `124` hit the cap, so the probe is too big for this route (shrink it,
or send it through `sbatch`); anything else is a failure to read in the log. Everything longer, and every
production run, goes through `sbatch`. Measured: the same information at ~1 min per cycle this way vs 15–40 min
through the queue.
Here, `grep` the log for the section-3 instrumentation lines too (applied ξ, λ_min/λ_max, max|correction|): they
print every ~100 iterations, so the tail can miss them.
- It never replaces the PARALLEL **dry-run gate** (`../cfd-experiment/SKILL.md`, Procedure Step 3):
  a serial run never runs `decomposePar`, so it proves nothing about the parallel path.
- It does not relax the never-synchronous-compute rule (`../cfd-hpc-site/SKILL.md`):
  the detach keeps the agent free, and the 60-s cap keeps the shared login node free.

## Worked examples (both from live deployments of SpaRTA M⁽¹⁾ on the periodic hill)
- **Wall-shear collapse (Cf→1e-11..1e-30):** unrealizable b^Δ (component b_zz=−0.807 < −1/3 slipping
  past component-wise clipping) → negative effective viscosity → self-reinforcing collapse + FPE. Caught
  by a-priori + eigen-projection; masked earlier by three vacuous validations ("improved"=pass; "probe
  too short"; "realizable" at ξ=1.8% dormancy).
- **Zero reported τ over a HEALTHY flow:** `sigma()`+blending overrides zeroed the FO-visible wall
  stress while the implicit momentum path carried real friction — flow steady with reattachment 5.77,
  but every written Cf identically zero. Only rung 6 catches this class.

## Related
- `cfd-code-modify` — a *source term you add to an equation* → that skill; anything changing the
  returned stress/νt or needing a new model type → THIS skill.
- `cfd-error-triage` — fix the ONE wrong element; never swap the physics to dodge an error.
- `cfd-convergence` — dual gate + the quasi-steady/quasi-periodic windowed-statistics branch.

## 9. REFERENCE-MATH DISCIPLINE (the wrong-"CORRECT"-template failure)
- **One spec source.** Transcribe the model math from exactly ONE authoritative spec document; never write
  freehand "reference pattern" files — a hand-authored template with a confident filename becomes the thing
  future runs copy (observed: a committed CORRECT_IMPLEMENTATION_PATTERN.C encoding a DIFFERENT model with
  sign and dimension errors).
- **Dimensional-consistency pass is mandatory:** every tensor-basis term T⁽ⁿ⁾ must carry the SAME
  dimensions before they are summed (mixing normalized S̃ with raw Ω is an OpenFOAM dimension error at
  best, silently wrong scaling at worst).
- **Invariant SIGNS are part of the math:** for antisymmetric Ω̃, tr(Ω̃²) = −Ω̃:Ω̃ ≤ 0 — "I₂ = tr(Ω̃²)"
  and "I₂ = Ω̃ᵢⱼΩ̃ᵢⱼ" differ by SIGN and flip every coefficient multiplying I₂. If the spec is ambiguous,
  resolve it against the paper and RECORD the resolution in the manifest.
- **Consult OpenFOAM's own prior art first:** for tensor-basis / nonlinear-stress corrections the stock
  tree already contains sign-verified patterns (`nonlinearEddyViscosity`, e.g. `ShihQuadraticKE`: an
  explicit `fvc::div(nonlinearStress_)` added to the stock split). Copy a canonical pattern; don't
  re-derive coupling signs freehand.
- **Validators must exercise the ARTIFACT, not a replica:** a Python re-implementation of your C++
  validates the replica, not the library (observed: two phases spent chasing a buggy validator's false
  verdicts). Use a utility that links the actual `.so` (or in-solver instrumentation output), and give any
  validator ONE known-answer self-test before its verdicts count.

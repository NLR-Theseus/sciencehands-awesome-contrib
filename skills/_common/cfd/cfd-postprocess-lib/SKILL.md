---
name: cfd-postprocess-lib
description: >
  Use this when a cfd_worker, cfd_analyst or cfd_judge extracts a wall QoI (signed Cf, reattachment, crossings) from
  OpenFOAM output or a DNS/LES mean field, or gates one: the ONE tested, uniform, data-format-robust wall
  post-processing library — CALL it, never re-author the numerics. Ships `postprocess_lib.py` with validated
  primitives: extract_cf (signed Cf from an OpenFOAM wallShearStress wall sample, columns located BY HEADER, immune to
  per-model sampler layouts), derive_cf_from_meanfield (Cf from a DNS/LES mean field via the wall-NORMAL gradient),
  main_reattachment (separation-anchored — the primary bubble's end, not the windward-foot secondary crossing),
  all_crossings, and qoicheck (degeneracy + sign-structure gate). Every recurring correctness bug (SA Cf 40x,
  sign-flip, misread columns, wrong "DNS reattachment") came from an LLM authoring these numerics fresh per model/run;
  this library replaces that with one routine run IDENTICALLY for every model AND the reference.
triggers: ["/cfd-postprocess-lib", "postprocess_lib", "postprocess lib", "derive dns cf", "compute cf", "wall shear to cf", "cf from wallShearStress", "uniform extraction", "tested qoi extraction"]
version: 1.0.0
---
# cfd-postprocess-lib — call the tested primitives; do NOT re-derive Cf/reattachment by hand

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

## The rule (this is the whole point)
When you need Cf, a DNS-derived reference, a reattachment length, or a sign/degeneracy sanity check, **run
`postprocess_lib.py` (or import it) — do not write your own extraction/gradient/crossing code.** The recurring
failures (SA 40× vs the others, curves flipped so Cf is positive in the recirculation bubble, k-eps/k-omega
corrupted because their sampler emitted different columns than SA's, "DNS reattachment 7.08" that was really
4.47) all came from each model/run getting its OWN hand-authored copy of the math. This file is the single,
tested, uniform copy. One number is computed here once; the CSV, the plot, and the report all use THAT number.

## Where it is
`postprocess_lib.py` sits next to this SKILL.md. Run it where the data is. On the cluster that is the study's
staged copy, `<STUDY_ROOT>/tools/postprocess_lib.py` (`plan.environment.tools.postprocess_lib`; before a plan exists,
the copy the worker uploaded to its `<tools>`): never upload another. This skill's copy is for data in your own
sandbox.
```bash
LIB=<STUDY_ROOT>/tools/postprocess_lib.py   # on the cluster, through slurm_command; in your sandbox, this skill's copy
python "$LIB" extract_cf <wall_sample.xy> <Ubar> cf.csv <H>
```
`H` is the length the reference normalizes x by (the hill height, a step height, a chord): the CSV then holds x/H and
says so in its header, and the printed reattachment is in x/H. Without H the CSV declares the sample's own x, and
`seriescheck` will not join it to an x/H reference. Give H whenever the curve is compared with an x/H series.

## The primitives + when to use each
| call | input | returns | use it for |
|---|---|---|---|
| `extract_cf(wall_xy, Ubar)` (CLI `extract_cf <sample> <Ubar> <out.csv> <H>`: x/H) | an OpenFOAM wall **surface sample** of `wallShearStress` (`x y z [p] wSSx wSSy wSSz`) | `(x, cf)`, x in the sample's units | the Cf of a RANS/LES **model** at a wall |
| `derive_cf_from_meanfield(meanfield, Re, Ubar)` | a **structured DNS/LES mean field** (`x y U V …`) | `(x, cf)` | deriving the Cf **reference** when it is not tabulated (the hard case) |
| `read_wall_table(file, quantity)` (CLI `wall_table <file> <Cf\|Cp> <Re> <out.csv>`) | a **published wall table** (`%`/`#` comments, a column-name line; e.g. the KKW DNS `…_cf_cp_bottom.dat`) | `(x, values, coord, header)` | a reference that SHIPS the wall quantity: the numbers as given, the column by name, written with the declared header; refuses a table stating another Re, or an HTML page |
| `extract_cp(wall_xy, Ubar, p_ref)` (CLI `extract_cp <sample> <Ubar> <p_ref> <out.csv> <H>`: x/H) | a wall sample containing `p` | `(x, cp)`, x in the sample's units | Cp of a model OR a DNS/LES mean-p wall (identity sign) |
| `main_reattachment(x, cf)` | a Cf curve | `x_r` or `None` | the reattachment length: the first neg→pos crossing downstream of the global Cf minimum (primary bubble end) |
| `all_crossings(x, cf)` | a Cf curve | `[(x, dir)…]` | auditing which crossing was picked |
| `qoicheck(x, cf, quantity)` | a curve (ANY quantity) | `(ok, reasons)` | gating a degenerate / wrong-signed / **sawtooth** curve BEFORE trusting it. Cf = STRICT (both signs, band, sawtooth = hard FAIL); Cp / profiles / Reynolds stresses = same degeneracy+smoothness net but ADVISORY, and NO forced sign (a signed stress crosses zero, a pressure-side Cp is single-signed) |
| `write_series_csv(...)` | a curve + convention | writes CSV | emit a curve with a DECLARED-convention header |
| `read_convention(csv)` | a CSV | `{quantity, normalization, …}` | read a curve's declared convention |
| `seriescheck(csvs, quantity)` | a set of CSVs to overlay | `(ok, reasons)` | verify a comparison **series** is comparable (below) |
| `magnitude_advisory(csvs)` | model + reference CSVs | `(verdict, notes)` | RELATIVE magnitude sanity: sibling-outlier → mis-extraction FAIL; reference-dominated → RMSE-is-magnitude-dominated advisory (below) |
| `sample_profile(field, x, col)` | structured DNS/LES field + x-station | `(y/h, value)` | DIRECT-sample a wall-normal profile (mean-U, Reynolds stress, TKE) — no gradient, no sign trap (the robust path; only Cf must be *derived*) |
| `extract_reynolds(rms, x, comp)` | DNS rms field + x + `uu\|vv\|ww` | `(y/h, stress)` | Reynolds-stress profile (para-database `rms_files.dat` verified; pass `col=` for other datasets — never guess) |
| `plot_comparison(manifest, out, quantity)` (CLI `plot_comparison <manifest.json> [out.png] [Cf\|Cp]`) | the run manifest.json | `(png, summary, seriescheck)` | **THE** canonical WALL-CURVE figure (Cf/Cp) — the manifest's models ONLY + reference; no glob, no hardcoded list, no bespoke matplotlib. The quantity defaults to the one the curves declare; a reattachment marker only on Cf |
| `plot_campaign(results_db)` (CLI `plot_campaign <results_db.jsonl> [out.png]`) | the study's results_db.jsonl | `(png, summary, check)` | a campaign's objective by generation (each feasible row, the best so far per fidelity; the anchor and screen rows as `start`) and the failure rate per generation, from the record |
| `plot_profiles(manifest)` | the run manifest.json (`profile_plot` + per-curve `profile_csv{station:csv}`) | `(png, summary, checks)` | **THE** canonical MULTI-STATION PROFILE figure (mean-U / Reynolds-stress profiles) — one panel per station, every model + reference overlaid, each curve run through `qoicheck`; the fix for the hand-authored-profile bug. Never hand-author a profile plot |
| `extract_forces(force_dir, coeff)` | a case's `forceCoeffs` FO dir (OF-10 `forceCoeffs.dat`) | `(t, values)` | force-coefficient time-series (`Cd`/`Cl`/`Cm`/…). Columns BY HEADER (`Time Cm Cd Cl Cl(f) Cl(r)` — **Cm is col 1, the trap**); restart sub-dirs merged + deduped |
| `forces_summary(t, v)` | a force series | `{mode, value, amplitude, converged, …}` | reduce a force series to a reported value: STEADY → last-window plateau; UNSTEADY → stationary time-average + amplitude |
| `assess_stationarity(t, q)` | an unsteady QoI time-series | `{verdict, mean, ci95, N_eff, …}` | UNSTEADY convergence: trend-vs-noise + transient removal + autocorrelation-corrected time-average (STATIONARY_CONVERGED / STILL_DRIFTING / …). Backs `gate.sh stationary` |

## "Uniform" = a comparable SERIES, not identical files (the generalization)
A comparison **series** is one quantity, N curves overlaid, all sharing the SAME declared convention —
quantity, normalization, coordinate, origin, sign, Re. That shared convention is what must hold; the
**extraction PATH is chosen per (quantity × source) and legitimately differs**:

| quantity × source | routine | note |
|---|---|---|
| Cf, RANS/LES solved field | `extract_cf` | into-domain-normal sign flip applied |
| Cf, DNS/LES mean field | `derive_cf_from_meanfield` | wall-normal gradient (the hard derived case) |
| Cp, any wall p sample | `extract_cp` | identity sign — no trap |
| mean-U / Reynolds-stress / TKE, DNS/LES | **sample the shipped profile directly** | robust; add `sample_profile` with a declared header |
| forces Cd/Cl/Cm | read the `forceCoeffs` FO table | identity sign; declare normalization |

Consequences to internalize:
- **LES + RANS in one plot:** the LES Cf may be *derived* while the RANS Cf is *extracted* — different
  method, but both land in the same convention, so they overlay. `seriescheck` confirms it.
- **Cp and Cf are DIFFERENT series** (different extraction, axes, normalization) — never one uniformity
  check across them, never one plot.
- **Same-source same-quantity models** (e.g. SA/kε/kω Cf) should also be *sampled* identically
  (belt-and-suspenders) — a subset of the rule, not the rule.

**Run `seriescheck` before plotting and before trusting a comparison:**
```bash
python postprocess_lib.py seriescheck Cf cf_sa.csv cf_kepsilon.csv cf_komega.csv cf_dns.csv
# PASS, or FAIL naming: a normalization/coordinate/sign/Re mismatch (overlay would be meaningless),
# a missing declared header (comparability unprovable), or a cross-curve |value|max ratio >10x
# (a curve is mis-extracted — the SA-40x net, now source-agnostic). Exit code 1 on FAIL.
```
Every extractor emits its convention via `write_series_csv`, so `seriescheck` can do this mechanically.

## Relative magnitude sanity — `magnitude_advisory` (task-aware, NEVER a hardcoded threshold)
Independent runs can have ANY magnitude, so an absolute cap ("Cf must be < 0.1") would break generalization.
This check uses only RATIOS between the curves in THIS comparison, classifying each by its declared `source`:
- **Sibling outlier (worker-facing, a FAILURE):** if one MODEL's peak is `>~8×` its siblings, it is almost
  certainly mis-extracted (the SA-40× net) — bad data, re-extract before trusting the comparison.
- **Reference-relative (analyst/judge-facing, an ADVISORY not a failure):** if the REFERENCE peak differs
  from the models' median peak by `>~3×` either way, any whole-curve/**RMSE** ranking is **magnitude-dominated**
  (it measures the magnitude offset, not shape) → rank by **shape/reattachment**, treat RMSE as comparative-only.
  This is the **lesson**: the DNS-derived Cf came out ~6× weaker than the RANS, so "SA best by RMSE" was
  really "SA smallest in magnitude." A reference-relative gate flags this automatically instead of relying on
  the analyst to remember to caveat it in prose.
- **Constant-offset / normalization suspect (ADVISORY):** if a MODEL tracks the reference SHAPE (correlation
  `>0.9`) yet sits at a near-constant multiplicative offset (best-fit scale `<0.75` or `>1.33`), the whole curve
  is likely rescaled by a `U_ref`/normalization mismatch, not physics → verdict `NORM_SCALE_SUSPECT`. Verify the
  reference velocity/convention (Conventions section) before trusting magnitude or RMSE. This is what the
  **peak-ratio legs MISS** when the mis-normalized peak happens to land near the reference peak (the periodic-hill
  Cf-by-forcing-Ubar bug). Secondary aid — a model's OWN error blurs the correlation, so matching `U_ref` up
  front is the real fix, not this detector.
```bash
python postprocess_lib.py magnitude cf_sa.csv cf_kepsilon.csv cf_komega.csv cf_dns.csv   # verdict + notes
gate.sh magnitude cf_sa.csv cf_kepsilon.csv cf_komega.csv cf_dns.csv                     # PASS / WARN / FAIL row
```
**Who runs it:** the **worker** runs it on the sibling model CSVs (no reference needed) before reporting a
comparison — catches a broken sub-run EARLIER/cheaper than the judge. The **analyst/judge** run it WITH the
reference included, and must surface any `REF_MAGNITUDE_DOMINATED` advisory in the deliverable (downweight RMSE,
lead with reattachment). `SIBLING_OUTLIER` is a hard gate FAIL; `REF_MAGNITUDE_DOMINATED` is a WARN (gate still
passes) that MUST appear in the write-up.

### CLI (the normal way an agent uses it)
```bash
python postprocess_lib.py extract_cf  bottomWall.xy 1.0 cf_sa.csv <H>   # CSV and reatt in x/H; -> n, |Cf|max, range, reatt, crossings, qoicheck
python postprocess_lib.py derive_cf   mean_files.dat 5600 1.0 cf_dns_re5600.csv
python postprocess_lib.py reattach    cf_sa.csv 0.5
python postprocess_lib.py qoicheck    cf_sa.csv Cf
python postprocess_lib.py forces      <case>/postProcessing/forceCoeffs1 Cd   # -> Cd, steady/unsteady mode, amplitude
python postprocess_lib.py stationary  <case>/postProcessing/forceCoeffs1 Cd   # -> stationarity verdict + time-avg ± CI
python postprocess_lib.py plot_comparison manifest.json cf.png Cf              # -> wall-curve overlay + seriescheck (Cp: give Cp)
python postprocess_lib.py plot_campaign  results_db.jsonl campaign.png        # -> objective by generation + failure rate
python postprocess_lib.py plot_profiles  manifest.json profiles.png           # -> multi-station profile figure + per-curve checks
```

## Conventions this library OWNS (do not redefine them anywhere else)
- **Cf normalization:** `Cf = tau_w/(0.5·U_ref²)`, kinematic. Declare `/0.5·U_ref²` in every CSV header + plot.
- **The reference velocity `U_ref` must MATCH the reference dataset's convention — it is NOT automatically the
  flow's forcing/driving velocity.** The `Ubar` you pass to `extract_cf`/`extract_cp`/`derive_cf` is the velocity
  the *comparison* is defined against, and the driving velocity is frequently a DIFFERENT quantity: a
  `meanVelocityForce` `Ubar` is a *domain/volume average*, an inlet BC is a *local* inlet speed, a periodic
  internal flow's reference is often a *bulk velocity at one plane*. Using the driving velocity when the reference
  used a different one silently rescales the WHOLE curve by a constant and produces a false verdict. Before
  extracting: get `U_ref` from the reference's declared normalization (or compute the bulk velocity at the
  reference plane) and pass THAT — never assume it equals the forcing `Ubar`. Case-specific reference velocities
  (e.g. the periodic hill's crest bulk `u_b ≈ 1.39·Ubar_forcing`) are recorded in `cfd-examples`; this rule is
  the general form.
- **Constant-offset signature = normalization mismatch, not physics (check this before reporting agreement).**
  If a solved curve tracks the reference's SHAPE closely yet sits at a near-constant multiplicative offset
  (best-fit scale `s` with `|s−1|` large while shapes agree), suspect a `U_ref`/normalization mismatch and
  re-verify the reference velocity/convention BEFORE trusting any magnitude or RMSE conclusion — a uniform scale
  across the whole curve is almost always a normalization choice, not model physics. (A curve that differs from
  the reference in SHAPE is a physics difference; a curve that differs by a flat factor is a units/convention
  bug. The `magnitude` check flags the latter mechanically as a `NORM_SCALE_SUSPECT` advisory — below.) This is
  a secondary aid: it fires cleanly on a whole-curve rescale, but a model with its OWN error blurs the
  correlation, so the reference-velocity verification above is the primary defense, not this detector.
- **Cf sign:** positive where the flow is attached/forward, negative in reversed (recirculation) flow. For an
  OpenFOAM `wallShearStress` sample (into-domain normal) the library applies the required tangential flip
  `Cf = -2·(wSS·t̂)/Ubar²` — you do NOT re-apply or second-guess the sign.
- **Reattachment:** the end of the PRIMARY bubble, the one holding the most negative Cf: from that global Cf
  minimum, the first neg→pos crossing downstream — never the widest bubble, never an early crossing after a small
  blip on the lee slope, never the windward-foot secondary crossing. No geometry hint is used: `sep_hint` is
  accepted and ignored. `all_crossings` lists every crossing, to audit the pick.

## Why extract_cf reads columns BY HEADER
The worker's per-model samplers are NOT guaranteed identical — in one case SA's sampler emitted `x y z p wSSx…`
while k-eps/k-omega emitted `x y z wSSx…` (no `p`). Fixed-position parsing then read the wrong columns for two
of three models and corrupted their curves. `extract_cf` finds the `wallShearStress` columns by header token,
so it is correct regardless of layout. **Corollary for the worker:** still prefer to sample all models the
SAME way (identical FO/sampleDict) — uniform input + uniform extraction is the belt-and-suspenders that makes
a cross-model comparison trustworthy.

## The wall sample MUST be a PATCH/boundary sample
`extract_cf` expects **wall-face BOUNDARY values**. The `wall.xy` you feed it MUST come from a `surfaces`
FO sampling the wall **patch** — `type patch; patches (bottomWall); interpolate false;` on `wallShearStress`
(the `## SECTION A` recipe in cfd-postprocess). Two ways to get this wrong, both fatal and both seen in one case:
- **Reading `internalField`** (or `interpolate true` interior interpolation). Wall shear lives on the
  **boundary**, not the cell interiors — the interior `wallShearStress` is ~0/uniform, so the "Cf" is a flat
  or checkerboard artifact, not a wall quantity.
- **Hand-parsing `polyMesh/faces`+`points`** to reconstruct the wall yourself. In one case this collapsed ~55% of
  the points onto `x=0` and produced the sawtooth. **Never** reconstruct the wall from the mesh — let the FO
  sample the patch.
The result of either is a Cf with >30% of points as local extrema, which **`qoicheck`/`gate.sh qoicheck` now
FAIL mechanically (`QOISMOOTH`)** — a physical wall Cf reverses only a few times. The fix is ALWAYS "sample the
wall patch," never "smooth the curve." Whoever produces the sample owns this: the worker samples; if the
analyst/judge ever re-extract, feed `extract_cf` a **patch** sample and never re-author the parse (that is the
bug where the analyst wrote its own `extract_cf.py` reading `internalField`).

## Extending to other quantities (Cp, Reynolds stress, forces, TKE) — for the maintainers
An agent never edits this file (the gates import it): a quantity it lacks goes through the novel-quantity protocol
below, and a human promotes the script. The maintainers' rule: add a sibling `extract_<qty>` with the SAME contract: read a real file, locate columns BY HEADER, return
`(coord, value)` in ONE declared normalization, document the sign convention at the top of the function, and
add its degeneracy signature to `qoicheck`. Direct DNS quantities (mean-U, Reynolds stresses, TKE) ship in the
reference file — SAMPLE them, do not derive (no gradient, no sign trap). Cf is the one sign-contradictory
derived case, which is why it is the primitive that is fully worked out here. Do NOT overload `extract_cf`
with other quantities — keep each quantity a named, separately-tested function.

## When no primitive exists — the novel-quantity protocol (spec §3.1)
The library will always lag the tasks. For a quantity it lacks, the analyst (and independently the judge) may author a
script, under discipline: define the quantity in the manifest `objective.definition` (formula, normalisation, where
evaluated, sign); implement it as a script in the study's `tools/`, never inline in prose; pass a known-answer test
before use (a published value, a case where a primitive exists, or a planted synthetic field); record
`objective.recipe` so `campaign_lib judge-checks` re-executes it (`metric_recompute`); the judge re-implements from the
same definition and the two must agree. A script that served a verified deliverable is nominated in the judge's run
card as a candidate primitive here, and a human promotes it with a known-answer selftest.

## Honesty
- If `qoicheck` FAILs, the curve is not usable — surface it (fix the extraction/derivation or report the
  gap), never plot or report a degenerate/wrong-signed curve as valid.
- Never edit `postprocess_lib.py` (the gates import it). If the library is genuinely wrong for a new geometry,
  report it with the input that shows it and the expected result (your report, the judge's run card): a human
  fixes it generally, with a test that pins the correct behavior. Never work around it case by case.

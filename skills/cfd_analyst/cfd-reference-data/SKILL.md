---
name: cfd-reference-data
description: >
  Use this when a CFD validation needs the reference to compare against (Cf, Cp, Cd/Cl/Cm, velocity profiles, Reynolds
  stresses, TKE, reattachment length), BEFORE any comparison plot or error metric: reference-first, citation-honest
  acquisition of a TRUSTED, MACHINE-READABLE DNS/LES/experiment reference (a plot against a fabricated one is worse
  than none). Consult the QUANTITY REGISTRY per quantity: what it is, common examples, whether the DNS ships it
  DIRECTLY (mean-U + Reynolds stresses = robust) or it must be DERIVED (Cf = the one hard case: wall-NORMAL gradient,
  never vertical FD), its normalization, and its degeneracy signature. Walk the trusted-source ladder (e.g. KKW or
  para-database DNS / ERCOFTAC-Breuer / NASA-TMR), fetch with curl on a login node, NORMALIZE to the run's exact
  non-dimensional quantity, run gate.sh qoicheck, return a cited CSV. If NO trusted source can be fetched or derived,
  STOP (failed / NEEDS_INFO) — NEVER invent numbers or digitize a plot by eye.
triggers: ["/cfd-reference-data", "LES reference", "compare to reference", "vs DNS", "vs LES", "trusted source", "validation reference", "benchmark data", "Cf reference", "Cp reference", "reynolds stress reference", "velocity profile reference", "tke reference", "force coefficient reference", "reattachment reference", "get the reference"]
source: https://github.com/csml-rpi/AI-CFD-Scientist  (adapted for ScienceHands)
version: 2.0.0
---
# CFD Reference Data (reference-first, citation-honest acquisition)

Own the question "where does the trusted comparison curve come from?" for ONE validation QoI: a real,
machine-readable reference, fetched, cited and normalized to the same non-dimensional quantity the run produces,
before any comparison plot or error. Acquire it or fail honestly; never manufacture the curve. This skill does not
plot, compute the error or run cases: the step that called it does, with the CSV it returns.

The detail is in `references/` beside this file: `quantity-registry.md` (the full registry), `sources.md` (portals,
and where to look first per case), `periodic-hill.md` (that case's ladder and fetch recipes) and
`derive-wall-quantity.md` (B2).

## FIRST — read the literature review (`literature/review.md`)
If the study has it, read it before acquiring anything: the reference's Re, geometry and convention (normalization,
reference velocity, sign), how far its source can be trusted, the target values it cites and the metric the study
reports. Use it to normalize like-with-like and to answer the requested PRIMARY metric (a reattachment "win" once hid
a worse Cf error the task asked for). It tells you which reference; you still fetch the file.

## Operating rules (cfd_analyst)
Your role's system prompt is the contract. Acquire only the reference for the QoI and case the task names (not other
QoIs, Reynolds numbers or a whole benchmark family), and write only under `<STUDY_ROOT>/reference/`.

## Inputs (from the delegated task)
`case` (geometry), `qoi`, `Re` (it pins the admissible dataset: an Re=5600 DNS and an Re=10595 LES are different
references) and the run's normalization scales: for Cf the reference velocity `U_ref` measured in the run as B1 says
(never the `meanVelocityForce` `Ubar`), `rho` (1 when incompressible) and the length `h` of `x/h`. Missing and not
deducible: **NEEDS_INFO**.

# THE QUANTITY REGISTRY — understand WHAT you are comparing before you fetch it

The quantity decides how its reference is obtained. Cf is the hard one (a wall-normal gradient); most others a DNS
ships directly, and those are more robust: prefer them when the task allows. An unlisted quantity: use the nearest
archetype (wall, profile, integral, field); an unclear definition or normalization: NEEDS_INFO. Full table:
`references/quantity-registry.md`.

| Quantity | Acquire | Normalize | A bad reference looks like |
|---|---|---|---|
| Cf | derive (B2) unless a wall-shear or Cf file ships | `2·τ_w,kin/U_ref²` | many exact zeros; no sign change on a separated flow |
| Cp | direct, or wall p and the formula | `(p−p∞)/(0.5·ρ·U_ref²)` | constant, all zero, a wrong datum p∞ |
| Cd, Cl, Cm | cited scalars; the run's by header from `forceCoeffs.dat` (`postprocess_lib.py forces`), time-averaged if unsteady | `F/(0.5·ρ·U²·A)`, 2D A with the span; Cm `·l` | wrong sign, no span, Cm/Cd swapped, a last-instant value |
| mean U profile | direct, sampled at the stations | `U/U_ref` or `U+`; `y/h` or `y+` | constant, all zero, a wrong station |
| Reynolds stresses, k | direct; k is half their trace | `/U_ref²` or `/u_τ²` | all zero, negative k (a negative ⟨u'v'⟩ is physics) |
| reattachment `x_r/h` | a cited scalar from the matched source, same definition | `/h` | a recalled number |

Apply `gate.sh qoicheck` (all-zero, constant, NaN) and the quantity's own signature; never flag a physically signed
reference as degenerate.

# SECTION A — the trusted-source ladder (acquire machine-readable, cite verbatim)

**HARD RULE: the reference is a real, fetched, machine-readable file whose Re and geometry match the run.** Record its
URL or DOI now; it goes in the report verbatim and is never invented. A reference without a verbatim citation (URL
or DOI, author, year) is incomplete and is not handed downstream.

1. **The task governs:** a named fidelity (DNS, LES, experiment), dataset, paper or source is used exactly.
2. **Otherwise the highest fidelity that exists** for this case, Re, geometry and quantity: DNS, then LES, then
   experiment; where no DNS or LES exists, a well-cited experiment is the standard.
3. **Where to look:** `references/sources.md` before you pick; then the case's papers and benchmark-workshop data;
   then your own knowledge. Every source is fetched and cited, never recalled as a number. A portal is an entry
   point: list its real files (directory index, GitHub contents API), then fetch the exact one; a guessed filename
   is a FAIL. A periodic hill: `references/periodic-hill.md`.
4. **Admissible:** a dataset's file, or a journal supplement or author data page with a DOI or permanent URL; never
   a blog or forum table.
5. **Another Re or geometry** is handed back only as a secondary cross-check, labelled with its own Re, saying the
   matching reference was not found. Never relabel it.
6. **Nothing fetchable or derivable: FAIL** (`failed` or NEEDS_INFO) with `reference_acquire_failed.json` (QoI, Re,
   every URL tried and its error). Never an invented, digitized-by-eye or hard-coded curve.

**Multi-zone files** (Tecplot `VARIABLES`/`ZONE` blocks, a zone per condition): read the header first; take the ONE
zone whose label matches this run (angle, station, Re), never by position and never a cross-zone statistic; select
columns by name, never by position; record `reference.zone` and `reference.columns`. `gate.sh refcheck <ref> <Re>`
FAILs a raw multi-zone file and lists its zones; the selection is yours. Two worked traps:
`cfd-examples/references/multizone_tecplot.md` (re-verify, not an answer key).

# SECTION B — normalize to the run's EXACT non-dimensional QoI (cited formula)

Same quantity, same axes: normalize with a short script and cite the formula.

### B1 — the source tabulates the QoI
Check the axis (`x/h`, not metres) and the scale. Cf's reference velocity must be the run's: the hill convention is
the bulk velocity through the crest plane, which the `meanVelocityForce` `Ubar` (a volume average) is not; measure it
in the run (a surface-average function object; `cfd-postprocess-lib` owns the convention). A reference on another
`U_ref` is rescaled: `Cf_run = Cf_ref·(U_ref,reference/U_ref,run)²`. A mismatched `U_ref` is the silent Cf bug.

### B2 — derive a wall quantity from a mean field (the exception)
Only when the source ships fields but not the wall quantity; a direct table (B1) wins. `Cf = 2·ν·(dU_t/dn)|wall /
U_ref²`, the wall-NORMAL gradient of the tangential velocity, never a global `dU/dy` (it collapses to zero on an
inclined wall). Inspect the file first. The method, a tested example and direct sampling (B2b: profiles, stresses,
TKE): `references/derive-wall-quantity.md`. The derived magnitude is stencil-sensitive: trust the crossing, run
`postprocess_lib.py sensitivity derive_cf …`, label the curve derived, and `gate.sh qoicheck <csv> cf`.

### B2c — Cp and force coefficients
Cp: a tabulated wall Cp (check the `U_ref` and `p∞` datum), else wall `p` and the formula; the sign is sign(p−p∞).
Cd, Cl, Cm: cited scalars, with `Aref`, span and `U_ref` matched to the run's `forceCoeffs`.

### B3 — sanity checks before handing over
The signature and `gate.sh qoicheck`. Cf: the x-range covers the wall; the sign goes negative in a recirculation
and back after reattachment (never changing sign on a separated flow is a red flag); the magnitude is plausible (e.g. a
hill's lower-wall Cf runs from O(1e-2) down to small negative values); at least about 20 points. Never adjust,
smooth, reshape or interpolate a reference beyond the cited normalization; report what looks wrong.

## Procedure (end to end)
1. **Resolve inputs** (case, QoI, Re, normalization scales) from the task + the run's case dict
   (`slurm_command("cat $SCRATCH/<case>/constant/physicalProperties")` for `nu`; `U_ref` measured in the run
   where the reference defines it, B1 — never the `meanVelocityForce` `Ubar`; `h` from the geometry). Missing +
   undeducible → **NEEDS_INFO**.
2. **Pick the rung** (Section A) that MATCHES Re + geometry + QoI; record the URL/DOI verbatim.
3. **Fetch** on a login node that reaches the internet (`plan.environment.login_internet`; otherwise probe once,
   `curl -sSI -m 15 <url>`, no answer is NEEDS_INFO; `command -v curl` first; `hpc_download_file` cannot fetch a
   URL). Verify the file landed (`ls -l`, non-empty) before anything else; a failed rung drops to the next. The
   periodic-hill recipes: `references/periodic-hill.md`.
4. **Normalize** (Section B) to `<STUDY_ROOT>/reference/reference_<qoi>.csv`, the source and formula in its header.
5. **Sanity-check** (B3), then go back to the step that called this skill (the analyst's comparison, the judge's
   re-fetch check) with the fields below, and carry on there.

## What you carry back (into the manifest's `reference` block and your notes)
`status` (`acquired`, `derived` with the formula, `failed`, `NEEDS_INFO`); the QoI, case and Re; the source verbatim
(URL or DOI, authors, year; another Re labelled); provenance (the file, or the field file and formula, or the
failure file); the normalization (`U_ref` and how measured, `rho`, `h`, the axis, any rescale); the CSV path and
point count. `failed` or `NEEDS_INFO`: the reason goes in `reference.note`, the only place the deliverable gate reads
a gap from.

## Re-entry
"Collect the reference for job `<id>`": `ls <STUDY_ROOT>/reference/`, re-read the CSV and report; the rest is in the
study record (shared rule 6).

## Cross-links
`../cfd-stats` (the error metric). The analyst's comparison plot (`plot_comparison`) overlays this CSV from the
manifest, never a line without it. A converged QoI far from the reference is a model or mesh finding for the
worker, not an iteration problem.

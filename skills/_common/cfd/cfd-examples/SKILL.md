---
name: cfd-examples
description: >
  Use this when a task needs a plot, a mesh conversion, a case setup or a reference comparison: FIND THE NEAREST
  worked example in this growing LIBRARY of adaptable CFD example scripts + case setups (by task, and by case family:
  airfoil, periodic hill, NASA hump, backstep) and ADAPT it — do not author from scratch. This is the "retrieve the
  nearest validated case and minimally perturb it" mechanism (the field's #1 generalization lever): the general skills
  + gates decide WHAT/WHY (case-free); these examples show HOW, concretely. Copy the closest one, change only what the
  task requires, keep the rest, and note the deltas. Also holds VALIDATED CASE TEMPLATES
  (`cases/<case>/instantiate.py`) that turn a from-scratch build into an instantiation.
triggers: ["/cfd-examples", "example script", "how do I plot", "worked example", "nearest example", "adapt an example", "plot recipe", "conversion recipe", "case template"]
version: 1.0.0
---

# cfd-examples — retrieve the nearest worked example, then adapt

## The one rule
When you need to make a plot, convert a mesh, set up a case, or compare against a reference: **look here for
the closest worked example, copy it, and change ONLY what the task needs.** Authoring bespoke matplotlib /
conversion / dict scripts from scratch is how sign-flips, zigzag plots, and diverged solves happen. The
general decision (which model, which scheme, which QoI) is made by the case-free skills; this library supplies
the concrete, tested "how." If no example is close, adapt the nearest one and **add your result back here** as
a new example (grow the library from every successful run).

## How to use
1. **Identify the task type + case family** (plot Cp on an airfoil? convert a multi-block Plot3D? set up steady
   RANS?). 2. **Open the nearest example** below. 3. **Copy + adapt** — same structure, change the paths /
   numbers / model the task specifies. 4. **Verify** with the general gate (`gate.sh meshcheck`/`freshcheck`/
   `qoicheck`) — the example is a starting point, still gated. 5. **Contribute back**: a genuinely new,
   validated script/config goes into the matching folder as a new example.

**Something went wrong, rather than "how do I do this"?** That is the `casebook` skill, not this one — grep
`casebook/CASEBOOK.md` by the symptom you observed. This library is for BUILDING; the casebook is for
DIAGNOSING.

## Index (what's here — grows over time)
- **`case-setup-notes.md`** — verified per-case-family SETUP + plotting gotchas extracted from our validated
  dataset cases (periodic/driven internal flows; airfoil AoA-plane + liftDir + span + Cp surface-split;
  boundary-layer datum shifts; mixing-layer two-stream + self-similar profiles) + cross-cutting traps
  (trust-the-file, stale RASProperties, base-SA limitations). **Guidance to verify against, never a directive.**
- **`plots/`** — surface-quantity plots the analyst adapts:
  - `cp_surface.py` — surface C_p vs x/c, auto-splitting upper/lower surfaces (airfoils; the anti-zigzag pattern). VALIDATED on real interleaved naca0012 data.
  - `uplus_yplus.py` — wall-scaled U⁺(y⁺) "law of the wall" semilog plot (channel / flat-plate / BL inner profile) with the analytic sublayer + log-law overlaid; the inner-profile companion to `plot_profiles`. VALIDATED on Lee–Moser channel DNS.
  - (add: `cf_wall.py`, `forces_polar.py` as runs produce them; multi-station OUTER profiles → prefer `cfd-postprocess-lib.plot_profiles`.)
- **`mesh/`** — mesh acquisition + conversion recipes:
  - `plot3d_convert.md` — file-type-keyed `plot3dToFoam` recipe (2D vs 3D header, `-noBlank`, multi-block patch split).
- **`cases/`** — worked `system/`+`constant/`+`0/` setups per case-family (steady-RANS airfoil, periodic hill,
  hump, backstep) with robust numerics baked in. Populated from validated runs' dicts; entries with an
  `instantiate.py` are **validated templates** (see below). Currently:
  - `periodic_hill_re5600_sa/` — 2D periodic hill, Re_H=5600, Spalart–Allmaras, OF-10, cyclic +
    `meanVelocityForce`, fine 20k / coarse 9.8k cells. VALIDATED on Anvil (jobs 21023317 / 21023449, all gates PASS).
  - `naca0012/` — NACA 0012 at Re=6e6, α=10°: where a validated pre-converted mesh came from (one team's repository,
    a record with the fallbacks when it cannot be reached), its patches, validation and operating point. Not a
    template.
- **`references/`** — how each benchmark's reference data is read + which column is which (Ladson Cp/Cl-Cd,
  Krank/DNS periodic hill, NASA-TMR hump), so comparisons are like-with-like. Also the per-case **regression
  fixtures** (the concrete validated numbers our runs produced, in ONE place so they stop drifting across
  skills) — e.g. `references/periodic_hill.md`; `references/multizone_tecplot.md` (the multi-zone /
  multi-variable Tecplot trap — split by ZONE, match the run's condition by label, columns by NAME).
  Framed as *re-verify, never an answer key*.

## Validated case templates (instantiate, don't rebuild)
A template is a case that **ran, converged and passed every gate**, lifted byte-for-byte into `cases/<name>/`
with an `instantiate.py` (stdlib only) and a README that records its provenance (job ids, cell counts, wall
times, gates), the hard-won numerics lessons, the expected results as *fixtures*, and what is **not** validated.
When the architect's `cfd-case-knowledge` match is **high** (same family, Re, model), the build step collapses to:
```bash
python3 <this skill's directory>/cases/<name>/instantiate.py --dest <dir> --resolution fine|coarse \
        [--coeff NAME=VALUE ...] [--account A --partition P --ntasks N]   # --selftest to check the template
```
It copies the dicts, picks the mesh, writes runtime-read coefficient overrides (refusing unknown or derived
names), fills the Slurm placeholders from the ACTIVE site, and writes `PROVENANCE.json` to cite in the run
manifest. The instance is still gated (`gate.sh case/meshcheck/converged/qoicheck`) — a template is a validated
starting point, not a waiver — and anything outside its README's validated envelope (other Re, other model) is a
**medium** match: reuse the structure, re-verify the numbers. For a campaign, an instance is a valid `base_case`
for `cfd-campaign-lib.stage_generation` (instantiate per parameter set, or with `@@NAME@@` tokens + `substitutions`).
Promote a new template only from a run whose gates all PASSed, and copy its dicts unchanged.

## Relationship to the general skills (keep the split clean)
- `cfd-postprocess-lib` = the TESTED functions you CALL (deterministic; `plot_comparison`, `extract_cf`). Prefer it.
- `cfd-examples` = worked SCRIPTS you COPY + ADAPT for the cases/tweaks the library doesn't cover.
- `cfd-case-knowledge` (architect) = the CITED expected answers + known risks per case-family.
- The GATES stay case-free; the case-specific "how" lives here, as adaptable data.

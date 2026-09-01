---
name: cfd-examples
description: >
  A growing LIBRARY of worked, adaptable CFD example scripts + case setups, organized by task
  (plotting, mesh conversion, case setup) and case-family (airfoil, periodic hill, NASA hump, backstep).
  When a task needs a plot, a mesh conversion, a case setup, or a reference comparison, FIND THE NEAREST
  worked example here and ADAPT it — do not author from scratch. This is the "retrieve the nearest validated
  case and minimally perturb it" mechanism (the field's #1 generalization lever): the general skills + gates
  decide WHAT/WHY (case-free); these examples show HOW, concretely. Copy the closest one, change only what the
  task requires, keep the rest, and note the deltas.
triggers: ["/cfd-examples", "example script", "how do I plot", "worked example", "nearest case", "adapt an example", "plot recipe", "conversion recipe", "case template"]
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
  hump, backstep) with robust numerics baked in. (Populate by copying a validated run's dicts.)
- **`references/`** — how each benchmark's reference data is read + which column is which (Ladson Cp/Cl-Cd,
  Krank/DNS periodic hill, NASA-TMR hump), so comparisons are like-with-like. Also the per-case **regression
  fixtures** (the concrete validated numbers our runs produced, in ONE place so they stop drifting across
  skills) — e.g. `references/periodic_hill.md`; `references/multizone_tecplot.md` (the multi-zone /
  multi-variable Tecplot trap — split by ZONE, match the run's condition by label, columns by NAME).
  Framed as *re-verify, never an answer key*.

## Relationship to the general skills (keep the split clean)
- `cfd-postprocess-lib` = the TESTED functions you CALL (deterministic; `plot_comparison`, `extract_cf`). Prefer it.
- `cfd-examples` = worked SCRIPTS you COPY + ADAPT for the cases/tweaks the library doesn't cover.
- `cfd-case-knowledge` (architect) = the CITED expected answers + known risks per case-family.
- The GATES stay case-free; the case-specific "how" lives here, as adaptable data.

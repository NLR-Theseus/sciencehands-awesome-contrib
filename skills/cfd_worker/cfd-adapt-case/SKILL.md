---
name: cfd-adapt-case
description: >
  MODE A of the worker: adapt a PROVIDED, complete, working base case (given at a git/local/HPC path
  with system/ constant/ 0/ + plotting + a DNS/LES/exp reference) by changing ONLY what the task asks
  — a dictionary/settings edit, or a custom-equation change via cfd-code-modify — while REUSING its
  mesh, BCs, numerics, plotting, and reference verbatim. The cosolver delegates this when the task
  names an example/base case at a location and asks to run "the same thing with a specific change"
  (e.g. "base SA case + DNS are at <path>; modify the SA production term and re-run + compare"). This
  is the copy-then-minimally-perturb path: it does NOT rebuild from scratch and does NOT let FoamAgent
  generate the case (FoamAgent is info/repair only here). Output a text report + a DELTA of what changed.
triggers: ["/cfd-adapt-case", "adapt existing case", "base case is at", "example case is at", "use the provided setup", "modify and re-run the same case", "reuse the base case", "same setup with a change", "MODE A"]
version: 1.0.0
---

# cfd-adapt-case — reuse a validated base case, change only what's asked

## When to use
The task PROVIDES a complete working case at a path (git URL, a repo already cloned at
`/workspace/project/<repo>`, or an HPC path on `$SCRATCH`) — mesh + `0/` + `system/` + `constant/`,
usually with plotting scripts and a DNS/LES/exp reference — and asks you to make a SPECIFIC change and
re-run + compare. This is the field's strongest generalization pattern: **retrieve a validated case and
perturb it minimally**, never regenerate. Do NOT use this when no base case is provided (that is Mode
B/C — `cfd-case-setup` / `cfd-initial-mesh`).

## The one rule
**Copy the base case, change ONLY the one thing the task specifies, keep everything else byte-identical,
reuse the base's mesh/BC/numerics/plotting/reference, and report the exact delta.** A change to a dict
you were not asked to touch is a bug. If you cannot tell what to change (the requested equation/model
change is under-specified), return NEEDS_INFO — do not guess a modification.

## Steps

### 1. Locate + VERIFY the base case is real (never assume the path)
- Resolve the provided path: a **git repo** → it is (or clone it) at `/workspace/project/<repo>/<subpath>`;
  a **local/HPC path** → on `$SCRATCH` (or upload it there). Record the real path verbatim for the report.
- Verify it IS an OpenFOAM case before trusting it: `system/controlDict` exists, `constant/` (with
  `polyMesh/` or a mesh source) exists, `0/` (or `0.orig/`) exists. If any is missing, it is not a usable
  base case → NEEDS_INFO naming what's missing. Note the base's solver (`controlDict.application`), model
  (`constant/momentumTransport`), and any plotting/reference files present.

### 2. COPY it to a fresh working dir — do not edit the base in place
```bash
cp -r "<BASE_CASE>" "$SCRATCH/<study>/<variant>"   # preserves mesh, 0/, system/, constant/, plotting
```
The copied `constant/polyMesh` is your mesh — **REUSE it, do NOT re-download or re-mesh.** Prove it is
intact once: `bash $SCRATCH/gate.sh meshcheck $SCRATCH/<study>/<variant> --domain-volume <m3>` (2D: `--domain-area
<m2>`; a copied valid
mesh must still PASS — same cells, patches, volume, no illegal). Grid-independence is INHERITED from the base (no
refinement study).

### 3. Classify the requested change → apply ONLY that
- **(a) Settings / dictionary change** (a different turbulence model, a coefficient, a scheme, a BC value,
  an endTime): edit the ONE entry, ideally with `foamDictionary -entry <key> -set <val> <file>` so the
  rest of the file is untouched. Examples: `constant/momentumTransport` `model`; a `divSchemes` entry; a
  `0/<field>` `boundaryField` value; an `fvSolution` relaxation. Change nothing else.
- **(b) Custom-equation / model-code change** (modify the SA production/destruction term, add a source to
  k/ε, a custom viscosity law): **route to `cfd-code-modify`** — copy the model's `.C/.H` into a
  case-local lib, edit ONLY the term the task specifies, `wmake libso`, and add the lib to
  `controlDict.libs`. The base's solver binary and case stay; only the model library changes.
- Either way: **the task supplies the formula/constants/model name — never a self-driven hypothesis.**

### 4. Reuse the harness (this is what makes the comparison valid)
- Keep the base's **BCs, numerics (`fvSchemes`/`fvSolution`), decomposition, QoI function objects, and
  `sampleDict`** unchanged — an apples-to-apples comparison requires identical everything-except-the-change.
- Reuse the base's **plotting scripts and DNS/LES/exp reference file** for the comparison; record the
  reference path for the cfd_analyst (do not re-fetch or re-derive a reference the base already ships).
- **FoamAgent = INFO/REPAIR only** here: `foam_agent_review`/`apply_fixes` if the adapted run crashes,
  or a knowledge query for OF-10 syntax. Never `foam_agent_input_writer` to regenerate the case.

### 5. Run + gate (same gates as any case)
Submit via the active HPC site (`cfd-hpc-site`), then the COMPLETION GATE applies unchanged:
`gate.sh case` (the change is present + model matches the request), `gate.sh converged`,
`gate.sh operatingpoint <case> --re <Re> --uref <U_ref> --lref <L_ref>` (the Re the variant runs at; |U| vs Ubar if driven),
`gate.sh qoicheck`, and update `cfd-run-manifest`. If the run
crashes, drive FoamAgent `review`→`apply_fixes` in a bounded loop (`cfd-error-triage`); if it won't
converge, extend endTime — do NOT start silently changing base settings to force it (that breaks the
apples-to-apples contract; if a base setting is genuinely wrong, report it, don't quietly alter it).

### 6. Report the DELTA (the audit trail)
Return a TEXT report to the cosolver with a **delta table**: for each artifact, `changed` (with the exact
old→new, or the code diff summary) or `reused-from-base`. Everything not in the "changed" list must be
"reused-from-base." Plus the base-case path, the `job_id`(s), the gate record paths, the reused
reference path, and the manifest path.

## Anti-patterns (Do NOT)
- **Do NOT rebuild the case from scratch** or let FoamAgent `input_writer`/`plan` generate it — the base
  is the ground truth; you perturb it.
- **Do NOT re-mesh or re-download the mesh** — reuse the base's `constant/polyMesh`.
- **Do NOT touch any dict you were not asked to change** — minimal edit only; unrelated "improvements"
  destroy the comparison and hide what caused the difference.
- **Do NOT re-derive or swap the reference** — reuse the DNS/LES/exp the base ships.
- **Do NOT guess an under-specified modification** — NEEDS_INFO with the exact question instead.

---
name: cfd-requirements
description: >
  Use this when a CFD task is stated in plain physics language and must become an unambiguous case spec before
  generation or execution: turn the ONE delegated task into a single, validated, FoamAgent-ready case requirement — a
  self-contained English paragraph specifying geometry, solver, BCs, mesh, and run-control that FoamAgent can execute
  as-is. If the task omits something FoamAgent needs (solver, BCs, mesh size, run controls, fluid properties), return
  NEEDS_INFO rather than inventing it.
triggers: ["/cfd-requirements", "requirements", "make it foamagent-ready", "case spec", "normalize the case"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-requirements  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-requirements

Convert the single delegated task into **one** concrete FoamAgent `user_requirement` (the
field of `foam_agent_plan`'s request): a single self-contained English paragraph specifying
geometry, solver, boundary conditions, mesh, and run-control — directly executable by
`cfd-foamagent` / `cfd-experiment` without further user input.

**If the architect wrote a plan (`plan.*` in `run_manifest.json`), DERIVE this requirement FROM the plan —
do NOT re-derive it from the raw task.** The plan already fixed the MODE, solver, turbulence model,
wall-treatment/y+, mesh source, and numerics (grounded + gated); your job is to translate those into the
FoamAgent paragraph verbatim, not to re-decide them (re-deriving risks drifting from the senior's grounded
choices). Build a requirement from scratch here ONLY when NO plan exists (the no-plan case of `cfd-worker-workflow` §0).

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`.

## Overview

FoamAgent generates an OpenFOAM case from a single natural-language `user_requirement`.
For that to succeed the paragraph must be **unambiguous and complete**: it must name a
solver, give a BC for every patch implied by the geometry, give a mesh resolution, and give
run controls. This skill takes the (often terse or physics-flavored) delegated task and
produces that paragraph, then validates it against a fixed checklist so FoamAgent does not
have to ask follow-up questions.

## When to Use This Skill

- Do NOT use it to decide *which* cases to run or to produce a set of experiments (the cosolver's/coadvisor's
  scoping); a defined batch or sweep → `cfd-experiment`.

## Inputs

- **The delegated task** (the issue text / the cosolver's instruction). This is the sole
  source of scope. Read it fully.
- Optional: a `starter-dir` / existing case path the cosolver points at. If present, the
  requirement may say "based on the starter case at `<path>`" but must still state every
  deviation explicitly.

## Output

To the step that called this skill (inside a build: `cfd-foamagent` Step 1, `cfd-case-setup` §9), and in your
report:

1. `user_requirement` — one self-contained English paragraph for FoamAgent.
2. A one-line validation summary (which Step 3 checks passed).
3. Any `#ASSUMPTION` tags you applied for a routine gap (a standard scheme, a conventional wall condition: your
   workflow's documented defaults), so the lead can confirm.

If the task is under-specified beyond a routine gap (a fluid property, a boundary, a mesh size, a run control it
never gives), return **NEEDS_INFO: <list of exactly what is missing>** instead of a requirement.

## Procedure

### Step 1 — Extract the task's physical spec

From the delegated task, pull out:
- **Geometry / topology** — 2D or 3D, domain shape and dimensions (SI units), and the set
  of patches it implies (inlet, outlet, walls, `frontAndBack` for a 2D case, symmetry, etc.).
- **Regime & solver** — incompressible/compressible, laminar/turbulent, steady/transient.
  Map to a concrete OpenFOAM solver: `icoFoam` (transient laminar incompressible),
  `simpleFoam` (steady incompressible, optionally RANS), `pimpleFoam` (transient
  incompressible), etc. Only use a solver the task's regime actually calls for.
- **Boundary conditions** — one BC per patch.
- **Mesh** — cell count or `nx×ny×nz`. FoamAgent requires this.
- **Run controls** — `endTime`, `deltaT`, `writeInterval`.
- **Constraints** — any stated cap (e.g. "≤10000 cells", "CFL ≤ 0.5", fixed ρ/ν).

If a *required* item is missing, stop and return **NEEDS_INFO** naming the missing item(s);
only a routine gap (Output item 3) takes a tagged default.

### Step 2 — Draft the requirement paragraph

Write ONE English paragraph that a reader could hand to FoamAgent with no further questions.
State, explicitly and in order: the geometry and dimensions; the solver; the fluid properties
(ρ, ν) from the task, cited; the BC for **every** patch; the mesh
(`nx×ny×nz` or total cell count); and the run controls (`endTime`, `deltaT`, `writeInterval`).
Keep it to a single paragraph; do not include any visualization/post-processing instruction
(that is a separate skill).

### Step 3 — Validate the requirement (Step-6 checklist, kept from source)

Verify the paragraph:

- Mentions a **concrete solver** (`simpleFoam`, `pimpleFoam`, `icoFoam`, …).
- Mentions **concrete BCs for every patch** implied by the geometry (inlet, outlet, walls,
  `frontAndBack` for 2D, etc.).
- Mentions **cell count** (or nx×ny×nz) — required by FoamAgent.
- Mentions **`endTime`, `deltaT`, `writeInterval`**.
- Does **not** contain any `Visualize…` instruction.
- **Respects task constraints:** if the task said "≤10000 cells", the cell count is ≤10000;
  if it said "CFL ≤ 0.5", the `deltaT` / cell-spacing / velocity combination satisfies it
  (CFL = U·deltaT/Δx). Compute it; do not assert it.

If any check fails, regenerate the paragraph with the failed constraint written in as an
explicit "DO NOT VIOLATE: …" line, then re-validate. If a check fails because the task
genuinely never supplied the value, that is a **NEEDS_INFO**, not a guess.

### Step 4 — Return the paragraph to the calling step

Hand the validated `user_requirement`, the validation summary and any `#ASSUMPTION` tags back to
the step that opened this skill (a build continues with `foam_agent_plan`, `cfd-foamagent` Step 1)
and carry them into your report. A NEEDS_INFO stops the build: report it.

## Constraints

- Produce **exactly one** case requirement from the delegated task. This skill does not
  expand a task into multiple cases.
- The requirement must be **executable as-is** by FoamAgent without further user input.
- If a `starter-dir` is provided, the requirement may reference it but must still state
  every deviation explicitly.
- Never contradict the task's stated mesh size, CFL cap, or fluid properties — ever.

## Anti-hallucination rules (kept verbatim from the source skill)

- Do not invent fluid properties beyond the task. If the task doesn't specify ν (or the ρ a
  compressible case needs), that is **NEEDS_INFO** (`cfd-case-setup` A8), never a standard
  fluid's value.
- Do not invent benchmark data values inside the requirement text. The requirement is for
  FoamAgent to *run* the simulation, not to repeat known answers.
- Do not contradict the user's stated mesh size or CFL constraint, ever.

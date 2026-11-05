---
name: cfd-requirements
description: >
  Turn the ONE delegated CFD task (from a GitHub issue) into a single, validated,
  FoamAgent-ready case requirement — a self-contained English paragraph specifying
  geometry, solver, BCs, mesh, and run-control that FoamAgent can execute as-is.
  The cosolver delegates this when a task is stated in plain physics language and
  must be normalized into an unambiguous case spec before generation/execution.
  If the task omits something FoamAgent needs (solver, BCs, mesh size, run controls),
  return NEEDS_INFO to the cosolver rather than inventing it.
triggers: ["/cfd-requirements", "requirements", "make it foamagent-ready", "case spec", "normalize the case"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-requirements  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-requirements

Convert the single delegated task into **one** concrete FoamAgent `user_requirement_text`
string: a single self-contained English paragraph specifying geometry, solver, boundary
conditions, mesh, and run-control — directly executable by `cfd-foamagent` /
`cfd-experiment` without further user input.

**If the architect wrote a plan (`plan.*` in `run_manifest.json`), DERIVE this requirement FROM the plan —
do NOT re-derive it from the raw task.** The plan already fixed the MODE, solver, turbulence model,
wall-treatment/y+, mesh source, and numerics (grounded + gated); your job is to translate those into the
FoamAgent paragraph verbatim, not to re-decide them (re-deriving risks drifting from the senior's grounded
choices). Build a requirement from scratch here ONLY when NO plan exists (the STEP-0a fallback).

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs. The rules most relevant here:

- **Issue-driven, never autonomous.** Render exactly the ONE case the delegated task
  describes. Do NOT ideate a study, propose alternative experiments, generate a set of
  N cases, or score novelty. There is no IdeationAgent/HypothesisAgent chain here.
- **NEEDS_INFO if under-specified.** If the task does not pin down what FoamAgent
  requires — solver, every patch's BCs, cell count (or nx×ny×nz), and `endTime`/`deltaT`/
  `writeInterval` — and it cannot be filled by an *explicit, tagged* standard assumption
  (see Anti-hallucination), return **NEEDS_INFO** to the cosolver listing what is missing.
  Do not guess.
- **Multiplicity is the cosolver's call.** This skill produces ONE requirement. If the
  cosolver hands you a *defined batch/sweep*, it delegates that to `cfd-experiment`
  (which fans a defined parameter list into ONE Slurm array). This skill does not expand
  a task into multiple cases on its own.
- **Tools.** This skill authors a text requirement; it does not run OpenFOAM. Downstream,
  case generation is FoamAgent MCP (`foam_agent_plan`, `foam_agent_input_writer`) and
  execution is NERSC MCP (`hpc_hpc_write_file`, `hpc_slurm_submit`,
  `hpc_slurm_status`, `hpc_slurm_command`) — parallel-on-Perlmutter by default.
- **Report, don't publish.** Return the requirement text plus a short validation summary
  to the cosolver. Do NOT post to GitHub and do NOT auto-invoke the next skill.
- **Stateless.** No `state.json`, `checkpoints/`, `requirements_done.json`, or
  `timeline.json`. The task (the issue) is the input; the returned requirement is the output.

## Overview

FoamAgent generates an OpenFOAM case from a single natural-language `user_requirement_text`.
For that to succeed the paragraph must be **unambiguous and complete**: it must name a
solver, give a BC for every patch implied by the geometry, give a mesh resolution, and give
run controls. This skill takes the (often terse or physics-flavored) delegated task and
produces that paragraph, then validates it against a fixed checklist so FoamAgent does not
have to ask follow-up questions.

## When to Use This Skill

Use when the delegated task **requires** normalizing a plain-language CFD request into a
FoamAgent-ready case spec before generation, e.g. the cosolver hands you:

- "Run a lid-driven cavity at Re=100 on a 40×40 mesh and report the centerline velocity."
- "Flow over a backward-facing step, laminar, and give me the reattachment length."
- "Set up a periodic hill at Re=5600" and the issue leaves BCs/controls implicit.

Do **not** use this skill to invent a research program, to decide *which* cases to run, or
to produce a set of experiments — that scoping belongs to the cosolver/coadvisor.

## Inputs

- **The delegated task** (the issue text / the cosolver's instruction). This is the sole
  source of scope. Read it fully.
- Optional: a `starter-dir` / existing case path the cosolver points at. If present, the
  requirement may say "based on the starter case at `<path>`" but must still state every
  deviation explicitly.

## Output

Return to the cosolver (as TEXT in your report):

1. `user_requirement_text` — one self-contained English paragraph for FoamAgent.
2. A one-line validation summary (which Step-6 checks passed).
3. Any `#ASSUMPTION` tags you applied (see Anti-hallucination), so the cosolver can confirm.

If the task is under-specified beyond what a tagged standard assumption can fill, return
**NEEDS_INFO: <list of exactly what is missing>** instead of a requirement.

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

If a *required* item is missing and cannot be supplied by an explicit tagged standard
assumption, stop and return **NEEDS_INFO** naming the missing item(s).

### Step 2 — Draft the requirement paragraph

Write ONE English paragraph that a reader could hand to FoamAgent with no further questions.
State, explicitly and in order: the geometry and dimensions; the solver; the fluid properties
(ρ, ν) — tagging any standard-fluid assumption; the BC for **every** patch; the mesh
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

### Step 4 — Return to the cosolver

Report the validated `user_requirement_text`, the validation summary, and any `#ASSUMPTION`
tags. Stop here. Do **not** call `foam_agent_plan`, do **not** submit anything, do **not**
auto-invoke `cfd-foamagent`/`cfd-experiment`/`cfd-mesh-independence` — the cosolver decides the next
step.

## Constraints

- Produce **exactly one** case requirement from the delegated task. This skill does not
  expand a task into multiple cases.
- The requirement must be **executable as-is** by FoamAgent without further user input.
- If a `starter-dir` is provided, the requirement may reference it but must still state
  every deviation explicitly.
- Never contradict the task's stated mesh size, CFL cap, or fluid properties — ever.

## Anti-hallucination rules (kept verbatim from the source skill)

- Do not invent fluid properties beyond the task. If the task doesn't specify ρ or ν, use
  water-at-20°C (`ρ=1000, ν=1e-6`) for incompressible / air-at-20°C (`ρ=1.225, ν=1.5e-5`)
  for external flow, and **tag with `#ASSUMPTION`** so the cosolver can confirm.
- Do not invent benchmark data values inside the requirement text. The requirement is for
  FoamAgent to *run* the simulation, not to repeat known answers.
- Do not contradict the user's stated mesh size or CFL constraint, ever.

## Non-negotiable safety + honesty rules (kept verbatim)

- **Never invent data.** Cite the real source path / image observation / URL. Never
  fabricate constants, reference data, citations, or a mesh source. If a value can't be
  obtained, say so in the report (or write `<pattern>_failed.json`) — never a fake number.
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is
  NOT success — report failure honestly. (Relevant when this requirement is later executed.)
- **CFL-aware, conservative retries.** On divergence, reduce the time step / adjust
  relaxation; do not retry blindly.
- **Safety.** Never edit files outside the case directory; never hand-write `polyMesh`; use
  headless rendering (`xvfb`/`OFF_SCREEN`) for any visualization.

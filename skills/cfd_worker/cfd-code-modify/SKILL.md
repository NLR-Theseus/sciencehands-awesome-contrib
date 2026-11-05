---
name: cfd-code-modify
description: >
  Implement ONE custom OpenFOAM-10 model (custom viscosity law, in-family turbulence-closure
  tweak, or fvModels source term) as a case-local compiled library — write .H/.C + Make/, build
  with `wmake libso` in a bounded compile-fix loop, smoke-test, and return a text report.
  The cosolver delegates this when a GitHub issue asks to "implement / modify / add" a specific
  model with a given formula + constants (e.g. Bingham/power-law/Carreau viscosity, a Cmu(function)
  or extra k/epsilon term, an SA closure change). The model + formula + constants come from the
  DELEGATED task, never from a self-driven hypothesis. Requires a working Perlmutter `wmake`
  toolchain — verified at runtime; if absent, return BLOCKED (never fake a build).
triggers: ["/cfd-code-modify", "implement custom model", "modify viscosity model", "custom viscosity model", "compile custom OpenFOAM library", "codedSource", "Bingham", "power-law viscosity", "custom fvModels source"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-code-modify  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-code-modify — implement + compile one custom OpenFOAM-10 model (cfd_worker)

## Operating rules (cfd_worker)

Your operating contract is your system prompt and skill `cfd-worker-workflow`, which win where this summary
differs. The rules most relevant to THIS skill:

- **Issue-driven, never autonomous.** Implement the ONE model named in the delegated task, with
  the formula + constants the task gives you. There is **no** literature→hypothesis→requirements
  chain to run first and **no** stage-gate/preflight — the requirement text is the delegated task.
  If the model, formula, dimensional constants (with units), parent-model family, or insertion
  site are missing/ambiguous, return **NEEDS_INFO** to the cosolver — never guess the physics.
- **Tools = FoamAgent MCP + NERSC SFAPI MCP, executing on Perlmutter.** The custom `.so` is built
  case-local on NERSC with `wmake libso`; stage source with `hpc_hpc_write_file`, build/inspect
  with `hpc_slurm_command`, run the smoke test via `hpc_slurm_submit` (a real batch job — the
  build is NOT done on your local machine). **Verify the toolchain at runtime** (`command -v wmake`,
  `command -v wmakeLnInclude`, a C++ compiler) before promising a build.
- **Parallel-on-Perlmutter is the default** for the smoke run (`decomposePar` + `srun -n N`,
  `numberOfSubdomains == --ntasks == srun -n N`). Compilation itself is a single serial `wmake`.
- **Single vs Slurm array.** One model = one compile + one smoke run. If the task hands you a
  DEFINED batch (e.g. the same closure over several constant values), generate all cases and submit
  **ONE Slurm array** (`--array=0-N`) for the smoke runs; do NOT loop adaptively — that is the
  cosolver's job.
- **Return a report, do not publish.** End with a concise TEXT report (status, mode, parent model,
  class name, build result, smoke-run convergence, wall time, cores, Slurm `job_id`, build.log tail
  on failure). You do NOT post to GitHub and NEVER auto-invoke a downstream skill (mesh-gate / viz /
  interpret / paper). The cosolver posts and decides what runs next.
- **Stateless.** Always return the smoke-run `job_id`; support "collect results for job `<id>`"
  re-entry (skip build+submit, read the job's final state + logs, report).

## Overview

Implement one small, literature-style modification to an **already-existing** OpenFOAM-10 case by
generating **one** custom compiled user library plus the exact dictionary patches that activate it.
The base case already exists (staged on NERSC by an upstream skill or handed to you as dictionaries);
you do NOT create the base case, you do NOT edit solver source, and you do NOT edit the OpenFOAM
installation. You always follow one fixed compiled-library path.

All custom code goes in **`<case>/customModels/<ClassName>/`** and is compiled **case-local** with
`wmake libso`, linked via `system/controlDict` `libs (...)` and one activation dictionary. The
compiled `.so` travels with the case — it is never installed into `$FOAM_USER_LIBBIN` and never
loaded from another case's directory.

## When to Use This Skill

Use this skill when **the delegated task requires** implementing a specific, named model change with
a given formula, for example:
- **custom_viscosity** — replace laminar kinematic viscosity `nu` with a formula of existing/derived
  fields + constants (Bingham, power-law, Carreau, `nu = f(gammaDot)`, `nu = f(T)`, `nu = f(gammaDot,T)`).
- **custom_turbulence_model_modification** — an **in-family** closure change to one supported parent
  model: a coefficient turned into a function, an extra term added to `nuTilda`/`k`/`epsilon`/`omega`,
  or a production/destruction/dissipation/cross-diffusion/blending/limiter/nut-closure change.
- **custom_source** — add a source/sink/forcing to a solver-level equation the solver exposes through
  `fvModels`.

For an open-ended turbulence-model design study, this skill is the per-candidate implementation the
cosolver invokes once per candidate; it does **not** decide the candidate set.

**Do NOT use this skill** when the task is under-specified, or when it asks for something out of scope
(§ "Unsupported requests") — return NEEDS_INFO / UNSUPPORTED instead.

## Runtime toolchain gate (HARD — do this first)

The NERSC SFAPI key may be expired and the Perlmutter OpenFOAM build image is not guaranteed to ship
`wmake`. **Before drafting any C++**, verify the compile toolchain exists on the target, inside the
same environment the build will use:

```bash
# in a batch/interactive step, AFTER sourcing the OpenFOAM bashrc
# ⚠ ONE example (Perlmutter / m4756) — take the ACTIVE cluster's modules + OF-10 bashrc from `cfd-hpc-site`; do NOT hardcode on Anvil/Kestrel.
module load PrgEnv-gnu cray-mpich/8.1.30
source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc
command -v wmake && command -v wmakeLnInclude && command -v wclean && (command -v CC || command -v mpicxx || command -v g++)
```

- If **any** of `wmake` / `wmakeLnInclude` / a C++ compiler is missing (or the OpenFOAM bashrc can't
  be sourced), **STOP and return a clear BLOCKED report** — state exactly which binary/step is
  missing and that no build was attempted. **Do NOT fake a build, invent a `lib*.so`, or write a
  fabricated `build_result.json`.**
- Never hard-code "wmake exists" or "the converter is present" — verify with `command -v` at runtime.

## Scope (in-family only)

A request is in scope only if it keeps the **same parent model family** or is a **pure viscosity-law
change**. One custom change per invocation (see "One request per invocation").

**Supported turbulence parent models (only these):** `SpalartAllmaras`, `kEpsilon`, `RNGkEpsilon`,
`realizableKE`, `kOmega`, `kOmegaSST`. Standard parent-owned fields:
- SpalartAllmaras → `nuTilda`, `nut`
- kEpsilon / RNGkEpsilon / realizableKE → `k`, `epsilon`, `nut`
- kOmega / kOmegaSST → `k`, `omega`, `nut`

**Supported modes and where each is activated:**
- `custom_source` → `constant/fvModels`
- `custom_viscosity` → `constant/momentumTransport` (fallback `constant/turbulenceProperties` only if
  `momentumTransport` is absent; viscosity laws may instead live in `constant/transportProperties`
  depending on the case — resolve from the actual staged case, do not assume)
- `custom_turbulence_model_modification` → `constant/momentumTransport` (fallback
  `constant/turbulenceProperties` only if `momentumTransport` is absent)

**Mandatory inheritance (resolve the EXACT OpenFOAM-10 base from installed headers — never guess):**
- `custom_source` → inherit from `Foam::fvModel`
- `custom_viscosity` → inherit from the exact resolved OpenFOAM-10 viscosity-model base for the case
- `custom_turbulence_model_modification` → inherit from the exact resolved supported parent class

A fully standalone class with no proper inheritance is invalid.

### Unsupported requests (return UNSUPPORTED / UNSUPPORTED_WITHOUT_SOLVER_EDIT)
- adds a new transported variable / new case field / new state variable
- requires solver edits, or a boundary-condition-framework redesign
- thermophysical work outside kinematic viscosity: density, Cp, conductivity, EOS, chemistry,
  combustion, radiation, multiphase (dynamic viscosity `mu` is NOT auto-converted to `nu`)
- mesh generation / mesh editing
- multiple alternative implementations, or multiple simultaneous unrelated changes
- a turbulence parent model outside the six supported ones
- symbols/quantities that cannot be mapped unambiguously, or a formula available only as an
  untranscribed image

For `custom_source`: if `supports_fvModels` is false, or the target equation is not in the solver's
`fvModels`-supported fields, return **UNSUPPORTED_WITHOUT_SOLVER_EDIT**.

## One request per invocation
Handle exactly one custom change. **Must split** (return NEEDS_INFO, tell the cosolver to split):
viscosity + turbulence change; source + viscosity; source + turbulence. **May stay combined:** one
mathematically unified multi-equation modification within one parent model (e.g. one new term added
to both `k` and `epsilon`, or one coefficient function used in several places in the same parent model).

## Symbol mapping (before any code generation)
Map every symbol in the formula and every term spec to exactly one of: existing case field /
parent-model field / derived quantity / declared constant. If even one symbol cannot be mapped
unambiguously, **return NEEDS_INFO**. Do not guess paper notation; do not guess whether a symbol
means `k`, `epsilon`, `omega`, `nuTilda`, `nut`, `y`/`d`, `nu`, `mu`, `S`, `Omega`, `F1`, `F2`,
`CDkOmega`, `chi`, `Stilda`, or anything else; do not guess dimensions; do not guess whether wall
distance exists. Examples: `gammaDot` → derived from `U`; `T` → existing field `T`; `Cmu` → declared
constant unless explicitly made a function; `y`/`d` → derived only if explicitly available.

**Validation checks (each failure → NEEDS_INFO/UNSUPPORTED, stop):** `openfoam_version` must be `10`;
`case_path` + `controlDict` must exist; a math request needs a normalized `formula_text`; every
dimensional constant needs `units`; required fields must be present (`U` for strain-rate quantities,
`T` for temperature-dependent viscosity, the parent-owned fields for the chosen family); a requested
`cellZone` must exist; a turbulence change must state an explicit `insertion_site`; the exact
base/parent class signatures + headers must be resolvable — if not, NEEDS_INFO. **Never guess.**

## Procedure

Work in this exact order. If any step fails, stop and return NEEDS_INFO / UNSUPPORTED /
UNSUPPORTED_WITHOUT_SOLVER_EDIT — do not generate code from an incomplete spec.

### Step 0 — Resolve NERSC account + paths, verify toolchain
1. Call `hpc_hpc_user_info` for the real `$HOME`, `$USER`, `$SCRATCH` (never use placeholder
   paths, never a literal `$SCRATCH` in a submitted script — SFAPI does not shell-expand it).
2. Run the **Runtime toolchain gate** above. If it fails → BLOCKED report, stop.

### Step 1 — Build the payload from the DELEGATED task + the staged case
1. Take the model + formula + constants **from the task**. If the task references a paper, cite the
   real path/URL and use the transcribed formula verbatim — never invent a formula or constant.
2. Inspect the staged case on NERSC (read-only) with `hpc_slurm_command` (e.g. `cat`/`foamDictionary`):
   `system/controlDict` (→ `application`/solver + existing `libs`), `constant/momentumTransport` (→
   turbulence model; else `constant/turbulenceProperties`), `constant/transportProperties`,
   `constant/fvModels`, `0/` (existing fields), `constant/polyMesh/cellZones` if present, and
   `customModels/` (existing custom libs, to avoid class-name collisions).
3. Construct the structured payload (openfoam_version, case_path, solver, case_snapshot,
   solver_capabilities, openfoam_api_context, request{formula_text, mode_hint, target_equations,
   region, parent_model_hint, symbol_table, constants, term_specs}, build_policy). If any required
   field is missing → **NEEDS_INFO**.

### Step 2 — Resolve OpenFOAM-10 API grounding (read-only)
Read the parent/base class header signatures from the installed OpenFOAM on NERSC (read-only, via
`hpc_slurm_command`):
- viscosity bases: `$FOAM_SRC/transportModels/...`
- turbulence parents: `$FOAM_SRC/MomentumTransportModels/momentumTransportModels/RAS/<Parent>/`
- fvModel base: `$FOAM_SRC/finiteVolume/cfdTools/general/fvModels/`

Pull constructor signatures + virtual-method declarations. If the exact base API cannot be resolved
from the installed tree or provided context → **NEEDS_INFO** (never guess class names, template
params, or virtual signatures). **Never modify these files.**

### Step 3 — Classify + derive class name
Classify into exactly one mode (`custom_source` / `custom_viscosity` /
`custom_turbulence_model_modification`); if ambiguous → NEEDS_INFO. Derive a deterministic class name
`<prefix><ParentOrMode><ShortChangeName>` (alphanumeric, stable across reruns, no collision with
existing custom libs).

### Step 4 — Generate the four files (agentic, TAIL-biased, no perfectionism)
Stage these under `<case>/customModels/<ClassName>/` on NERSC with `hpc_hpc_write_file`:
- `<ClassName>.H` — declarations (members, virtual overrides).
- `<ClassName>.C` — definitions + `addToRunTimeSelectionTable` registration if needed.
- `Make/files` — source list + a **case-local** target: **`LIB = lib<ClassName>`** (a bare relative
  name so `wmake libso` writes the `.so` *inside* the case). **Do NOT** use
  `LIB = $(FOAM_USER_LIBBIN)/lib<ClassName>` — installing into the global user libbin makes the case
  non-portable and is the root cause of the cross-case `.so` load defect.
- `Make/options` — use **verified** `$LIB_SRC` include paths and `-l<name>` libs resolved from the
  installed tree; do NOT invent paths.

Generate complete, compilable file contents (no placeholders, no omitted required includes). Do not
add files beyond these four unless impossible otherwise (in which case return NEEDS_INFO instead of
widening scope). Write each file **at most 3 times** — get all four to "good enough", then let the
build errors drive edits. The build is the only authority on correctness; do not re-read and polish
your own writes.

### Step 5 — Compile with `wmake libso` (bounded compile-fix loop, max 5 attempts)
Build case-local inside a NERSC step (interactive or a small batch job), with the OpenFOAM bashrc
sourced first:

```bash
# ⚠ Perlmutter/m4756 example — take the ACTIVE cluster's env from `cfd-hpc-site`; do NOT hardcode on Anvil/Kestrel.
module load PrgEnv-gnu cray-mpich/8.1.30
source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc
cd $SCRATCH/<case>/customModels/<ClassName>
wmake libso 2>&1 | tee build.log
```

**TAIL bias:** compile errors land at the END of `build.log`. Each retry: read the last ~300 lines
(`tail -300 build.log`), pre-extract `error:` / `undefined reference` / `make: ***` / `Failed wmake`
lines with 2 lines of context, and fix the **specific** offending line — do NOT rewrite the whole
file. Most wmake failures are: missing `#include`, wrong namespace, wrong virtual signature for the
resolved OpenFOAM-10 base, a missing `Make/options` `EXE_INC`/`LIB_LIBS` entry, or a wrong basename
in `Make/files` `LIB`. None of those need a full-file rewrite. **Do not change the model's
mathematics/physics** while fixing compile errors — smallest patch that compiles, preserving class
name, file names, and activation patches.

Verify `$SCRATCH/<case>/customModels/<ClassName>/lib<ClassName>.so` exists. If `wmake` instead wrote
it to `$FOAM_USER_LIBBIN`, fix `Make/files` (`LIB = lib<ClassName>`) and rebuild — the library must
live inside the case.

**If still failing after 5 attempts:** write `<ClassName>_build_failed.json` (status
`NEEDS_INFO`, `reason: "compile failed after 5 attempts"`, last `build.log` tail) and stop. Do NOT
report success and do NOT fabricate a `.so`.

### Step 6 — Activate the library (controlDict + one activation dict only)
Patch exactly two files (idempotent merge — do not duplicate existing entries), via
`hpc_hpc_write_file`:
1. `system/controlDict` — add a **case-relative** libs entry:
   `libs ("customModels/<ClassName>/lib<ClassName>.so");` — **never** a bare `lib<ClassName>.so`
   name and never an absolute path. OpenFOAM `dlopen`s a `libs` token containing a `/` relative to
   the case directory, so the case-relative form is self-contained.
2. The one activation dictionary for this mode (`constant/fvModels` |
   `constant/momentumTransport` | `constant/transportProperties`/`constant/turbulenceProperties`).

Do NOT patch `fvSchemes`, `fvSolution`, mesh files, initial/boundary fields, or any file outside
these two.

### Step 7 — Smoke-test on Perlmutter (parallel, honest)
Confirm the library loads and the model executes without crashing. Write a batch script with
`hpc_hpc_write_file` and submit with `hpc_slurm_submit`; capture the `job_id`. Use the proven
parallel Perlmutter recipe (the `LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:...` line is REQUIRED
for parallel Pstream — without it the run falls back to the serial dummy Pstream):

> **⚠️ Site-specific glue** (`#SBATCH` account/partition/constraint/qos, module loads, the
> OpenFOAM-source line, and the MPI launcher `srun` vs `mpirun`) comes from skill `cfd-hpc-site` for
> the **ACTIVE** cluster — the Perlmutter lines below (`-A m4756`, `-C cpu`, `PrgEnv-gnu cray-mpich`,
> the CFS `m4756` OpenFOAM bashrc, `srun -n <N>`) are **ONE example**; do NOT hardcode them on an
> Anvil/Kestrel run.

```bash
#!/bin/bash
#SBATCH -A m4756
#SBATCH -C cpu
#SBATCH -q debug
#SBATCH -N 1
#SBATCH --ntasks=<N>
#SBATCH -t 00:15:00
#SBATCH -J <case>_smoke

module load PrgEnv-gnu cray-mpich/8.1.30
source /global/cfs/cdirs/m4756/theseus/OpenFOAM-10/etc/bashrc
export LD_LIBRARY_PATH=$FOAM_USER_LIBBIN/mpi-system:$LD_LIBRARY_PATH

RUN=$SCRATCH/<case>
cd "$RUN" || exit 1
foamDictionary system/controlDict -entry libs   > log.libs         2>&1   # should list customModels/<ClassName>/lib<ClassName>.so
# ensure system/decomposeParDict numberOfSubdomains == <N>, method scotch
if [ -f system/blockMeshDict ] && [ ! -f constant/polyMesh/points ]; then   # never over an acquired mesh
  blockMesh                     > log.blockMesh      2>&1 && echo "blockMesh OK"
else echo "using the existing mesh"; fi
decomposePar -force             > log.decomposePar   2>&1 && echo "decomposePar OK"
# short run: temporarily cap endTime (e.g. startTime + ~5*deltaT) via a smoke controlDict, restore after
srun -n <N> <solver> -parallel  > log.<solver>       2>&1 && echo "<solver> OK"
reconstructPar                  > log.reconstructPar 2>&1 && echo "reconstructPar OK"
echo "SCRIPT DONE"
```

Keep `--ntasks == srun -n <N> == numberOfSubdomains`. Wait for the smoke job only as your prompt's hard rule 2 allows,
with the bounded wait
`hpc_slurm_command "timeout 240 bash -c 'while squeue -h -j <id> | grep -q .; do sleep 60; done'; echo wait_rc=$?; date -u"`
repeated (`wait_rc=124` = still running), never the same status call in a loop; if `sacct`
returns `UNKNOWN`, fall back to `hpc_slurm_command("scontrol show job <id>")`. For a DEFINED batch
of smoke cases (same closure, several constants), submit ONE Slurm array (`--array=0-N`) instead of
looping.

Success signatures (all must hold — honest status): `log.libs` lists the case-relative `.so`;
`nProcs : N` in the solver log (parallel really worked); a convergence line or final residuals below
tolerance; `Finalising parallel run` (clean parallel shutdown). A `FOAM FATAL ERROR`, a missing `End`
line, or `nan`/`inf` residuals is **NOT** success — report failure honestly. On divergence, be
CFL-aware and conservative (reduce time step / adjust relaxation); do not retry blindly. On the
`dummy Pstream` error, the `LD_LIBRARY_PATH` line is missing/wrong — fix and resubmit (up to 3 times
with concrete fixes).

### Step 8 — Record runtime dependencies (case must be self-contained)
Declare every `.so` the case's `controlDict` loads, with source + sha256, so the dependency is
explicit. Run on NERSC via `hpc_slurm_command`:

```bash
python3 - <<'PY'
import hashlib, json, re, pathlib, os
case = pathlib.Path(os.environ["SCRATCH"]) / "<case>"
cd = (case / "system/controlDict").read_text(errors="replace")
m = re.search(r"\blibs\s*\(([^)]*)\)", cd)
libs = re.findall(r'"([^"]+)"', m.group(1)) if m else []
deps = []
for lib in libs:
    p = case / lib
    inside = case.resolve() in p.resolve().parents
    deps.append({"lib": lib, "resolved": str(p),
                 "case_local": bool(inside and p.is_file()), "exists": p.is_file(),
                 "sha256": hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None,
                 "source": "customModels/<ClassName>/ (built case-local)" if inside else "EXTERNAL — reproducibility risk"})
(case / "runtime_dependencies.json").write_text(json.dumps(
    {"case": str(case), "libraries": deps,
     "all_case_local": all(d["case_local"] for d in deps)}, indent=2))
print(json.dumps(deps, indent=2))
PY
```

If any entry is `case_local: false`, the case loads a library from outside itself — **stop and fix**:
rebuild that library case-local under `customModels/` and repoint `controlDict.libs`. A case that
depends on another case's compiled `.so` is not reproducible.

### Step 9 — Return the report (do not publish)
End with a concise TEXT report as your final message (the cosolver relays it to GitHub). Cover:
- status (`OK` | `NEEDS_INFO` | `UNSUPPORTED` | `UNSUPPORTED_WITHOUT_SOLVER_EDIT` | `BLOCKED`),
  mode, parent model, class name.
- build result: `wmake libso` succeeded?, compile attempts, `lib<ClassName>.so` present + path.
- activation: `controlDict.libs` case-relative entry + which activation dictionary was patched.
- smoke run: Slurm `job_id`, final job state, wall time, cores (`N`), `nProcs`, convergence status,
  `Finalising parallel run` confirmed; **build.log / solver-log tail on any failure**.
- run-dir + log paths on NERSC (`$SCRATCH/<case>/`, `.../customModels/<ClassName>/build.log`).
- `runtime_dependencies.json.all_case_local`, and any warning + a recommended next step (a
  recommendation only — you do not execute it).

Include the originating issue URL verbatim so the cosolver can post to the right thread. Always
return the smoke-run `job_id`; support "collect results for job `<id>`" re-entry (skip build+submit,
read the job's final state + logs, report).

## Safety + honesty rules (verbatim — non-negotiable)
- **Never invent data.** Cite the real source path / image observation / URL. Never fabricate
  constants, reference data, citations, or a mesh source. If a value can't be obtained, say so in the
  report (or write `<pattern>_failed.json`) — never a fake number. Never guess class names, headers,
  or virtual signatures; if API context is incomplete, return NEEDS_INFO.
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is NOT
  success — report failure honestly. Never report a build as OK without a real `lib<ClassName>.so`.
- **CFL-aware, conservative retries.** On divergence, reduce the time step / adjust relaxation; do
  not retry blindly.
- **Never silently convert `mu` ↔ `nu`.** This skill implements kinematic viscosity `nu`; if the task
  supplies `mu` without an explicit, supported density conversion, return NEEDS_INFO.
- **Never widen scope** (do not add a second equation modification because "it might help").
- **Safety.** `$WM_PROJECT_DIR` / `$FOAM_SRC` are read-only — read source and tutorials there but
  never write, and never run `wmake` inside them. All writes go inside the case directory; the custom
  library is built case-local at `<case>/customModels/<ClassName>/`. Never hand-write `polyMesh`.
  Never edit files outside `<case>/customModels/<ClassName>/` and the two activation dictionaries. Use
  headless rendering (`xvfb`/`OFF_SCREEN`) for any visualization.

## Stop conditions
- **Success:** `lib<ClassName>.so` exists AND the smoke run reaches `End` / `Finalising parallel run`
  cleanly. Report `status: OK` with the `job_id`.
- **BLOCKED:** the runtime toolchain gate failed (`wmake`/compiler/bashrc missing). Report which
  binary is missing; no build attempted; no fabricated artifacts.
- **NEEDS_INFO:** payload/API/symbol validation returned NEEDS_INFO, or compile failed after 5
  attempts. Surface the missing pieces + `build.log` tail; do not guess.
- **UNSUPPORTED / UNSUPPORTED_WITHOUT_SOLVER_EDIT:** the request is out of scope. Do not work around it.

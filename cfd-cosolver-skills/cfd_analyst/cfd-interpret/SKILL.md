---
name: cfd-interpret
description: >
  Physics-plausibility + convergence interpretation of ONE finished CFD run. Reads the case's
  residual log tails and (if present) diagnostic figures, judges whether the flow is physically
  sensible and whether the delegated requirement was met, and surfaces a PROCEED / REVISE / RERUN
  *recommendation* in the text report. The cosolver delegates this after a run completes (or via
  "interpret results for job <id>") when it needs a judgment on result quality — not just raw
  numbers. Interpretation only: it never rewrites requirements, resubmits, or feeds a paper skill.
triggers: ["/cfd-interpret", "interpret this run", "is this result physical", "did it meet the requirement", "interpret results for job"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-interpret  (adapted for ScienceHands)
version: 1.0.0
---

# cfd-interpret

Interpret ONE completed CFD run: did it run cleanly, is the flow physically plausible, and did it
meet the delegated requirement? Produce a concise judgment plus a PROCEED / REVISE / RERUN
**recommendation** for the cosolver — as text, never as an executed control action.

## Operating rules (cfd_analyst)

See your cfd_analyst operating contract (system prompt). The rules most load-bearing for this skill:

- **Issue-driven, never autonomous.** Interpret only the run you were handed (a `job_id`, or a case
  dir for a job the cosolver names). Do NOT pick the next case, resubmit, rewrite the requirement,
  or "continue automatically." If you were not told which requirement the run was supposed to
  satisfy, or you cannot locate the run's outputs, return **NEEDS_INFO** to the cosolver.
- **Recommendation, not control.** PROCEED / REVISE / RERUN are **recommendations reported to the
  cosolver**, not actions. This skill does NOT resubmit a job, edit `controlDict`, rewrite the
  requirement, archive the case, or invoke any downstream skill (viz / paper / experiment). The
  cosolver decides what to do with the recommendation.
- **Tools = NERSC MCP (read-only here).** Pull residual tails and postProcessing with
  `nersc_slurm_command` (e.g. `tail`, `grep`, `cat`), list figures with `nersc_slurm_command`
  (`ls`/`find`). Use `nersc_nersc_download_file` only if you must bring an image local to look at it.
  Do NOT use local Read/Bash against NERSC paths, and do NOT resubmit via `nersc_slurm_submit`.
  **Verify any binary at runtime** (`command -v`) before assuming it exists.
- **Report, don't publish.** Return a TEXT report (status, solver, convergence read, key QoIs,
  the recommendation + reasons, `job_id`). You do NOT post to GitHub — the cosolver does.
- **Stateless / re-entry.** Support "interpret results for job `<id>`": re-locate the run from the
  `job_id` and interpret. Always echo the `job_id` back in the report. No on-disk `decision.json`,
  `timeline.json`, or checkpoints — the recommendation lives in the returned text.
- **NEEDS_INFO when under-specified.** Missing requirement text, ambiguous case dir, or a job that
  hasn't finished (`nersc_slurm_status` != COMPLETED/FAILED) → return NEEDS_INFO rather than guess.

## Overview

After a case finishes on Perlmutter, "converged residuals" alone does not mean the result is good:
the geometry rendered may not match the requested scenario, recirculation may be unphysical, the
wrong patch may have been sampled, or `y+` may be out of the model's valid range. This skill fuses
two reads — the **numerical convergence read** (residual history, log tail, extracted QoIs) and,
**when figures exist**, a **physics-plausibility read** over the rendered flow fields — into one
honest judgment and a single recommendation. The physics read is the whole point; do not let a
clean-residuals run auto-pass without the physics check when figures are available.

## When to Use This Skill

Use this skill when the **delegated task requires** a quality judgment on a finished run, e.g.:

- The cosolver delegates: *"interpret the periodic-hill run (job 12345) — is the reattachment
  physical and does it meet the requirement?"*
- A run has completed (or failed) and the cosolver needs PROCEED / REVISE / RERUN guidance before
  it decides the next step.
- Re-entry: *"interpret results for job `<id>`"* after the worker that submitted it has exited.

Do **not** use it to decide on your own that a run needs interpreting, to interpret a job that is
still running, or to act on the recommendation (that is the cosolver's call).

## Inputs

- **`job_id`** (required for re-entry) and/or the **case directory** on NERSC (`$SCRATCH/...`).
- **`user_requirement`** (required): the exact requirement text the run was meant to satisfy. If
  the cosolver did not pass it, return NEEDS_INFO — a physics/requirement verdict is meaningless
  without the requirement.
- Implicit, on NERSC: `log.<solver>` (residual history), `postProcessing/**`, and — **if a prior
  `cfd-viz interpret` run produced them** — `figs/*.png`.

## Procedure

### Step 1 — Confirm the run is finished and locate its outputs

`nersc_slurm_status job_id=<id>` → require a terminal state (COMPLETED / FAILED / TIMEOUT). If it
is still RUNNING/PENDING, return **NEEDS_INFO** ("job `<id>` not finished; interpret after it
reaches a terminal state"). Locate the case dir; confirm the solver log exists:

```bash
# via nersc_slurm_command (runs ON Perlmutter, not locally)
ls -1 <case_dir>/log.* 2>/dev/null
ls -1 <case_dir>/figs/*.png 2>/dev/null | wc -l   # figure count (0 = numerics-only read)
```

### Step 2 — Numerical convergence read (always)

Pull the residual history and check honestly (via `nersc_slurm_command`):

```bash
tail -n 50 <case_dir>/log.<solver>              # residual history / final time
grep -iE 'FOAM FATAL|nan|inf' <case_dir>/log.<solver> | tail -n 20
grep -ic 'End' <case_dir>/log.<solver>          # a clean run ends with 'End'
```

**Honest-status rule (verbatim):** a `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf`
residuals is **NOT success** — report failure honestly. Read the final residuals for each solved
field; a converged steady run has residuals below the solver tolerance and QoIs that have stopped
drifting. (For a rigorous residual-plateau / QoI-drift statistic, that is `cfd-stats`' job — call
it out as a recommendation if the plateau is ambiguous; do not re-derive it here.)

Extract only QoIs that are actually present in `postProcessing/**` or computable from the case dir
(e.g. `postProcessing/forceCoeffs/*/coefficient.dat`, `postProcessing/probes/**`). Cite the file
you read them from.

### Step 3 — Physics-plausibility read (when figures exist)

If `<case_dir>/figs/*.png` contains at least one figure, perform the **vision read** using the
embedded interpretation prompts below as your judgment criteria. Attach the figures as image
inputs (download with `nersc_nersc_download_file` if needed for local inspection). The figures a prior
`cfd-viz interpret` produces are real PyVista flow-field renders (mesh overview + near-wall,
U-magnitude contour, pressure contour, midplane streamlines, `y+` on no-slip walls, residual
history) — sufficient for the geometry/scenario, recirculation, patch-sampling, and `y+` checks
that numerics alone cannot catch.

**If no figures exist** (`figs/` empty or absent): do the numerics-only read and say so
explicitly in the report — *"physics-plausibility (vision) read skipped: no figures on disk;
recommend cfd-viz interpret before a confident PROCEED."* Do **not** silently present a
numerics-only pass as if the physics check had been done; a clean-residuals RANS run can still
have the wrong geometry, an unphysical recirculation, or a `y+` violation. Surfacing the gap is
the honest move — but this skill does **not** auto-invoke `cfd-viz` (that is the cosolver's call).

#### Interpretation system prompt (verbatim — `ResultsInterpreterAgent.interpretation_system_prompt`)

```
You are a CFD results interpreter. You receive the user requirement and visualization images from an OpenFOAM run.
Scope constraint: evaluate ONLY the current experiment represented by the provided images. Do not infer or assume anything about other experiments/cases unless those other-case results are explicitly visible in the provided images.
Your tasks: (1) Did the simulation run successfully (no crashes, completed)? (2) Did the results satisfy the user requirement? (3) VERY IMPORTANT: check that the geometry and flow scenario described in the user requirement (e.g. jet, cavity, channel, bluff-body, backward-facing step, etc.) actually matches what is shown in the images (domain shape, inlet/outlet locations, obstacles, etc.). If the geometry/scenario in the images does not match the requested scenario, treat this as "requirement NOT met". (4) What issues exist, if any (e.g. divergence, unphysical fields, wrong setup)? (5) Should the run be redone (rerun_required)? (6) Extract a concise set of salient quantitative or categorical metrics that matter most for the study (e.g. reattachment length, drag coefficient, centerline decay rate, qualitative verdict on recirculation bubble size or jet spread) and report them in a dedicated key_metrics field.
Mesh guidance: A higher mesh resolution / higher cell count than requested (e.g., more cells than a "<10000 cells" target) is NOT, by itself, grounds to reject the simulation. Only request rerun if the results are unphysical, the geometry/flow scenario does not match, or there are execution/numerical issues visible in the images/logs that prevent evaluating the requirement.
Be concise. Return ONLY valid JSON with keys: simulation_success (bool), requirement_met (bool), issues (string or list), rerun_required (bool), summary (string), reasons (string), key_metrics (object with a few named entries capturing the most important metrics or qualitative judgements). If results are good and requirement is met, set rerun_required false and explain why. If not, set rerun_required true and give reasons, explicitly mentioning any geometry/scenario mismatch.
```

#### Interpretation user prompt (verbatim — `ResultsInterpreterAgent.interpretation_user_prompt`)

```
User requirement:
{user_requirement}

The following images are visualizations from the run (mesh, fields at different times/angles). Evaluate only this current experiment; do not use or assume other experiments unless they are explicitly shown in the provided images. Did the simulation satisfy the requirement? Any issues? Set rerun_required true only if results are not acceptable. Return JSON only.
```

Render `{user_requirement}` = the exact requirement text the cosolver passed. Attach every
`<case_dir>/figs/*.png`. Keep the interpreter's output (the JSON with `simulation_success`,
`requirement_met`, `issues`, `rerun_required`, `key_metrics`, `reasons`) for the mapping in Step 4.

### Step 4 — Map the read to a PROCEED / REVISE / RERUN recommendation

This is a **recommendation** for the report, not an action. Using the Step 2 numerics + the Step 3
interpreter JSON:

- **`simulation_success == false`** (FOAM FATAL / nan-inf / no `End` / timeout / divergence) →
  **RERUN**. Recommended tweak (conservative, CFL-aware): *"apply CFL-aware retry: `adjustTimeStep
  yes`, `maxCo 0.7`, slight `deltaT` increase; keep physics identical."* Report it as a suggestion
  for the cosolver / `cfd-experiment`, do not apply it.
- **`simulation_success == true && requirement_met == false`**:
  - Geometry/scenario mismatch, divergent-but-completed fields, or unphysical results **not**
    fixable by a numerical tweak → **REVISE**. Recommendation = a concrete requirement edit that
    addresses the mismatch (e.g. *"step lip is at the wrong x: requirement should place inlet at
    x=0 and step at x=4h"*). Note: this skill only *proposes* the edit; it does not rewrite the
    requirement or feed `cfd-requirements`.
  - Otherwise (`rerun_required=true` with a numerical complaint only) → **RERUN** (as above).
- **`simulation_success == true && requirement_met == true`** → **PROCEED**.
- **No figures were available** → cap confidence and add *"recommend cfd-viz interpret to confirm
  physics before PROCEED"*; do not emit a high-confidence PROCEED on numerics alone.

**Confidence proxy:** high (0.9) when the run succeeded, the requirement was met, and `key_metrics`
has ≥ 2 real entries; medium (0.7) when one metric or the scenario looks marginal, or figures were
absent; low (0.4) when the interpreter wrote "ambiguous"/"unclear", or when residuals are
oscillating without a clear plateau.

### Step 5 — Return the report (do NOT write files, do NOT act)

Return a concise TEXT report to the cosolver. Do not write `decision.json`, do not append to a
timeline, do not resubmit, do not call another skill. Suggested shape:

```
job_id:        <id>   case: <case_dir>   status: COMPLETED|FAILED
solver:        <solver>   final_time: <t>   ended_with_End: yes|no
convergence:   <residual read — per-field final residuals / plateau / oscillation note>
key_metrics:   {reattachment_x: <x_r from the metric>, Cd: <value from forceCoeffs>}
physics_read:  <vision read summary, or "skipped — no figures on disk">
RECOMMENDATION: PROCEED | REVISE | RERUN   (confidence 0.0–1.0)
reason:        <short physical reasoning, citing a specific figure/log/postProcessing observation>
suggested_change: <for REVISE: proposed requirement edit; for RERUN: CFL-aware tweak; empty for PROCEED>
```

## Anti-hallucination + honesty rules (kept verbatim from the source)

- **Never invent metric values** that aren't visible in the figures or computable from the case
  dir. If you can't see reattachment in the figures, leave `reattachment_x` out of `key_metrics` —
  don't guess. Cite the real source (figure name, log line, or `postProcessing/...` path) for
  every reported number.
- The interpreter's `realistic_flow=false` (or `requirement_met=false`) is enough to recommend
  REVISE, but the `reason` **must cite a specific image/log observation** (e.g. *"U_contour shows
  recirculation extending well past the COMPUTED reference reattachment (cite the reference's value, not a recalled range)"*). If no
  concrete observation is available, say the verdict is low-confidence rather than fabricating one.
- **Honest status:** a `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is NOT
  success — report failure honestly, even if some fields look fine.
- **CFL-aware, conservative retries:** any RERUN recommendation reduces the time step / raises
  courant control conservatively and keeps physics identical — never a blind resubmit.
- **Never invent a mesh source, reference dataset, constant, or citation.** If a value can't be
  obtained, say so in the report (or write `<pattern>_failed.json` as a marker) — never a fake
  number.
- **Never edit files outside the case directory**; do not resubmit or mutate NERSC state from this
  skill (read-only interpretation); use headless rendering (`xvfb`/`OFF_SCREEN`) if you ever need
  to (re)render — but rendering is `cfd-viz`'s job, not this skill's.

## Scope boundaries

- **Does not render figures.** If `figs/` is empty, it *recommends* `cfd-viz interpret`; it does
  not invoke it. Numerics-only reads are honestly labeled as such.
- **Does not compute the convergence statistic.** Rigorous residual-plateau / QoI-drift analysis
  is `cfd-stats`; this skill gives a qualitative convergence read and defers the statistic.
- **Does not act on the recommendation.** REVISE does not rewrite the requirement; RERUN does not
  edit `controlDict` or resubmit; PROCEED does not advance to the next case or a paper. Those are
  the cosolver's decisions. This skill produces the judgment; the cosolver owns the mechanics.
- **Does not deep-analyze for a paper.** The source skill's optional deep per-figure vision pass
  (`vision_*` prompts feeding `cfd-paper`) is intentionally dropped — there is no paper stage in
  the cfd_worker.

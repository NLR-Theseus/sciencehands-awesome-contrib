---
name: cfd-viz
description: >
  Use this when the analyst needs figures for a CFD study: DIAGNOSTIC figures for one completed case, or the
  COMPARISON plot of the models against the cited reference for the deliverable. Two rendering modes. (A) DIAGNOSTIC
  mode: PyVista figures (mesh, |U|/p contours, streamlines, y+, residual history) for ONE completed case + a short
  physics read. (B) COMPARISON mode: the cross-case VALIDATION overlay — a matplotlib plot of ANY comparison quantity
  (Cf, Cp, Cd/Cl, mean-velocity or Reynolds-stress or TKE profiles) vs its coordinate, overlaying every model curve
  PLUS the cited reference from cfd-reference-data, in ONE declared normalization, with physical markers (reattachment
  at the MAIN Cf=0 crossing, suction peak, etc.). Comparison mode draws ONLY from real model CSVs + a real reference
  CSV — never a fabricated reference line. Reads data from the cluster via the hpc MCP tools, renders headless,
  returns figures + a short read in the TEXT report (no paper stage).
triggers: ["/cfd-viz", "cfd viz", "visualize case", "diagnostic figures", "plot the case", "render figures", "comparison plot", "overlay vs reference", "cf comparison plot", "cp plot", "profile overlay", "validation plot"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-viz  (adapted for ScienceHands)
version: 1.0.0
---
# cfd-viz — diagnostic figures + the cross-case comparison overlay

**Two modes** — pick by the delegated task:
- **MODE A — DIAGNOSTIC (per-case, PyVista):** mesh, |U|/p contours, streamlines, y+, residuals for ONE
  case, to judge run success / plausibility. Author a self-contained PyVista script, run it off-screen,
  vision-QA each PNG. This is the worker's diagnostic use. (Sections below from "## Overview" onward.)
- **MODE B — COMPARISON OVERLAY (cross-case, matplotlib):** the VALIDATION deliverable — every model's
  quantity curve + the cited reference on ONE figure, correct normalization + physical markers. This is
  the analyst's use, drawn ONLY from real CSVs. See "## MODE B" immediately below.

Neither mode is a "paper stage" — no autonomous publication, no fabricated data. Return figures + a
short physics read in the TEXT report; the cosolver commits/embeds them.

## MODE B — the cross-case comparison overlay (matplotlib, any quantity + reference)

The task "plot Cf at the lower wall for the three models vs the DNS/LES reference" (or Cp, or a
Reynolds-stress profile, or Cd across models) produces ONE figure that overlays **N model curves + the
cited reference**. Requirements — quantity-general, enforced:
1. **Real CSVs only.** Model curves come from `cfd-postprocess` CSVs; the reference comes from a
   `cfd-reference-data` CSV that PASSED `gate.sh qoicheck`. If no reference CSV exists, draw the models
   and **annotate the missing reference on the figure** — NEVER draw an eyeballed/fake reference line.
2. **One declared normalization + coordinate.** All series share the SAME non-dimensional axes (e.g.
   `Cf` vs `x/H`, or `⟨u'v'⟩/Ubar²` vs `y/h`); reconcile the x-origin (crest-at-0 vs inlet-at-0) and
   `Uref` BEFORE overlaying (the cfd-postprocess anti-pattern). State the normalization in a caption/title.
3. **Physical markers per quantity:** Cf → vertical markers at each model's **MAIN reattachment crossing**
   (from cfd-stats 5a) + the reference reattachment; Cp → suction-peak marker; profiles → station label.
4. **Legibility:** reference as a distinct style (black dashed + markers), models as solid colored lines,
   a legend that cites the reference source, readable fonts, headless render, PNG ≥ 20 KB.

```python
import matplotlib
matplotlib.use("Agg")                       # headless
import matplotlib.pyplot as plt
import numpy as np

# --- inputs: list of (label, csv_path) model curves + one reference; all in the SAME normalization ---
models = [("SA", "<cf_sa.csv>"), ("k-epsilon", "<cf_keps.csv>"), ("k-omega", "<cf_komega.csv>")]
reference = ("DNS (Xiao et al. 2020)", "<reference_cf.csv>")   # or None if genuinely unavailable
QTY, XLAB, YLAB = "Cf", "x/H", r"$C_f$"     # set per quantity from the registry

fig, ax = plt.subplots(figsize=(8, 4.5))
for lab, path in models:
    x, y = np.loadtxt(path, delimiter=",", comments="#", unpack=True)
    o = np.argsort(x); ax.plot(x[o], y[o], "-", lw=1.8, label=lab)
if reference is not None:
    rlab, rpath = reference
    xr, yr = np.loadtxt(rpath, delimiter=",", comments="#", unpack=True)
    o = np.argsort(xr); ax.plot(xr[o], yr[o], "k--o", ms=3, lw=1.5, label=rlab)   # reference = distinct
else:
    ax.text(0.02, 0.02, "REFERENCE UNAVAILABLE — see report", transform=ax.transAxes,
            color="red", fontsize=9)        # honest gap, never a fake line
ax.axhline(0, color="0.6", lw=0.8)          # Cf=0 line (separation/reattachment); harmless for others
# reattachment markers (Cf only) — pass x_reatt per model from cfd-stats 5a:
# for lab, xr_ in reattach.items(): ax.axvline(xr_, ls=":", lw=1, alpha=0.5)
ax.set_xlabel(XLAB, fontsize=12); ax.set_ylabel(YLAB, fontsize=12)
ax.set_title(f"{QTY} comparison vs reference (Re={RE})  [normalization: /0.5·Ubar²]", fontsize=11)
ax.legend(fontsize=9, framealpha=0.9); ax.grid(alpha=0.3)
fig.tight_layout(); fig.savefig("<case_dir>/figs/cf_comparison.png", dpi=150)
```

Adapt `QTY/XLAB/YLAB`, the reattachment markers, and the reference style per quantity — the structure
(real model CSVs + one cited reference or an honest gap, shared normalization, physical markers) is the
same for Cf, Cp, force bars, or a Reynolds-stress/mean-U profile overlay. Run it where the CSVs are (a
short `slurm_command` step), then `hpc_download_file` the PNG to `./figs/`.

## Operating rules (cfd_analyst)
See your cfd_analyst operating contract (system prompt). The rules most relevant here:

- **Issue-driven, never autonomous.** Visualize only the case(s) the delegated task names. Do
  not self-pick extra cases, decide the "next figure campaign," or chain into interpret / paper.
  If the task doesn't say which `case_dir` (or job_id) to render, or which physics/QoI it cares
  about, return **NEEDS_INFO** to the cosolver — don't guess.
- **Tools = FoamAgent / NERSC MCP.** The case lives on Perlmutter. Pull time-dir listings, field
  names, and small artifacts via `slurm_command` (remote `ls`/`foamListTimes`, log tails)
  and `hpc_download_file` / `hpc_write_file`. Do NOT assume the case is on the local
  disk. **Verify binaries at runtime** (`command -v python`, `command -v pvpython`/`xvfb-run`)
  before promising a render path — do not hard-code that PyVista or xvfb exists.
- **Parallel-on-Perlmutter is the default for compute.** Rendering itself is a small
  post-processing job; run it where the data is (a short interactive/`slurm_command` step
  on Perlmutter, or a tiny single-node Slurm step) rather than copying a large case to the local
  machine. Never move mesh geometry off-node just to plot it.
- **Single case OR a defined batch.** If the task hands you a defined set of cases (e.g. the N
  members of a sweep / a Slurm array), render each with the *same* fields, colormap, and clim so
  the report figures are comparable — but this is still bounded diagnostics, NOT an adaptive loop.
- **Report, don't publish.** Return the figure paths + a short physics read in the TEXT report.
  Do NOT post figures to GitHub (the cosolver does) and do NOT auto-invoke cfd-interpret,
  cfd-stats, or any downstream skill.
- **Stateless hand-off.** Take the case by `case_dir` and/or the originating **job_id**; always
  echo the job_id back so "collect figures for job `<id>`" can re-enter.

## Overview
PyVista-based figure generation for a single completed case. The agent authors the script, runs
it off-screen on Perlmutter (where the data is), and validates the output with a vision-LLM QA
pass before declaring a figure done. Output is a set of diagnostic PNGs plus a brief physics
read, both surfaced in the report.

Diagnostic figure set (interpret mode):
- Mesh overview (full domain + zoomed near-wall)
- Velocity-magnitude contour at the latest time
- Pressure contour at the latest time
- Streamlines on a midplane
- y+ map on no-slip walls (only if `wallShearStress` + patch data exist)
- Residual history (matplotlib, parsed from `log.<solver>`)

## When to Use This Skill
Use this skill when the delegated task requires **visual diagnostics of one completed case** to
judge whether a run succeeded and is physically plausible — e.g. the cosolver asks for "figures
to confirm the periodic-hill run at Re=5600 converged and the recirculation looks right," or
attaches a `job_id` and asks for a diagnostic figure set for the report.

Do NOT use this skill when:
- The task is under-specified about *which* case / job_id or *which* physics to show → return
  **NEEDS_INFO**.
- The ask is for publication / cross-case comparison panels → out of scope (no paper mode here);
  return that to the cosolver rather than inventing a paper pipeline.
- The run has not finished or failed (`FOAM FATAL ERROR`, missing `End`, `nan`/`inf`) → report
  the failure honestly with log tails; do not render fake "results."

## Inputs
- `case_dir` (required) — the single Perlmutter case directory to visualize.
- `job_id` (optional but preferred) — the originating Slurm job, echoed back for re-entry.
- `user_requirement` (required for the QA pass) — the physics / QoI the task cares about
  (recirculation bubble, reattachment length, jet, wall y+, etc.). If absent → **NEEDS_INFO**.

## Outputs
- `<case_dir>/figs/*.png` on Perlmutter (5–8 PNGs).
- In the returned TEXT report: the figure paths, a one-line QA status per figure, and a short
  physics read (2–5 sentences: does the field look plausible for the stated requirement, any
  red flags). No on-disk manifest / timeline / checkpoint files.

## Procedure

### Step 1 — Locate and inspect the case data (on Perlmutter, via NERSC MCP)
1. Confirm the case finished: tail `log.<solver>` (`slurm_command` → `tail -n 40 <case_dir>/log.*`).
   A `FOAM FATAL ERROR`, a missing final `End`, or `nan`/`inf` residuals is **NOT success** —
   stop and report the failure with the log tail; do not render.
2. Ensure the PyVista entry-point exists: `<case_dir>/case.foam`. If missing, create an **empty**
   file (`touch <case_dir>/case.foam`) — PyVista's `OpenFOAMReader` needs it. Never hand-write
   mesh/geometry.
3. List time directories (`foamListTimes -case <case_dir>` or remote `ls <case_dir>`); pick the
   **latest non-zero** time. Refuse to plot at t=0 unless this is a steady case where t=0 is the
   only available time, in which case **warn** in the report.
4. List internal fields (`U`, `p`, …) and patch fields present at the chosen time. Read the patch
   list from `constant/polyMesh/boundary` **only to identify patches** (e.g. no-slip walls for
   y+) — never to read mesh geometry by hand; PyVista handles geometry via `OpenFOAMReader`.
5. Verify the render toolchain at runtime before promising a figure:
   `command -v python && python -c "import pyvista"` and `command -v xvfb-run || echo no-xvfb`.
   If PyVista/xvfb are unavailable on the target, report that plainly instead of asserting a
   figure was produced.

### Step 2 — Author the PyVista script (agent-driven)
Write a self-contained Python script under `<case_dir>/_viz_scripts/` (stage it with
`hpc_write_file`) and run it where the data is. Embed the figure-quality contract below.

#### System prompt — figure-quality contract (from `prompts/prompts.yaml: ResultsInterpreterAgent.viz_quality_system_prompt`)

```
You are a CFD visualization reviewer. You receive the user requirement and images generated from an OpenFOAM simulation (mesh, field contours, different angles). Decide if these visualizations are sufficient to judge whether the run succeeded and met the user requirement. Treat them as diagnostic figures for the run report (there is no paper stage in cfd_worker).
Camera and zoom must produce legible, feature-focused diagnostic figures. For localized, feature-focused requests (recirculation bubble, reattachment point/length, shear layer, step lip/corner, jets, wall quantities like Cp/Cf/y+), require zoomed-in framing so the feature is large and inspectable when printed. It is acceptable if the full computational domain is not visible in every view, as long as the requested feature is readable. Treat extremely zoomed-out views where features are too small/unreadable as unacceptable.
Layout and typography: reject if a colorbar, scalar bar, or legend overlaps or obscures contours, streamlines, mesh, or plotted data (a common PyVista failure). Reject if titles, axis labels, tick labels, legend text, or colorbar labels are too small to read at a typical figure size. If a vertical colorbar crowds the plot, the generator should prefer a horizontal bar or reposition margins—flag that in your reason when rejecting.
Geometry/aspect: reject primary 2D full-domain plots where the domain looks like a thin line or sliver (one in-plane dimension visually collapsed), so channel/duct geometry cannot be recognized—common when Lx/Ly is large and the render window is wrong.
If images are missing, blurry, empty, framed/zoomed so poorly that features cannot be inspected, do not show relevant variables/times, or fail layout/legibility checks above, set viz_acceptable to false.
Return ONLY valid JSON: {"viz_acceptable": true or false, "reason": "short string"}.
```

#### User prompt — QA per-figure (from `prompts/prompts.yaml: ResultsInterpreterAgent.viz_quality_user_prompt`)

```
User requirement:
{user_requirement}

The following images are from the simulation (mesh and field visualizations). Are they acceptable to judge the run—and legible for diagnosis (no colorbar/legend overlapping data; fonts large enough)? Return JSON only: {"viz_acceptable": bool, "reason": "string"}.
```

#### Interpret-mode script template
Fields/clims are chosen from the Step 1 inspection — never plot a field that isn't present at
the chosen time.

```python
import pyvista as pv
import numpy as np
from pathlib import Path

case = Path("<case_dir>")
figs = case / "figs"
figs.mkdir(exist_ok=True)
# Headless: prefer xvfb; fall back to OFF_SCREEN if start_xvfb() fails.
try:
    pv.start_xvfb()
except Exception:
    pass
pv.OFF_SCREEN = True

reader = pv.OpenFOAMReader(str(case / "case.foam"))
reader.set_active_time_value(reader.time_values[-1])  # latest non-zero
data = reader.read()
internal = data["internalMesh"]

# 1. Mesh overview
p = pv.Plotter(off_screen=True, window_size=(1600, 900))
p.add_mesh(internal, style="wireframe", color="black", line_width=0.5)
p.view_xy()
p.add_text("Mesh", font_size=14)
p.screenshot(str(figs / "01_mesh_overview.png"))

# 2. U magnitude contour
internal["Umag"] = np.linalg.norm(internal["U"], axis=1)
p = pv.Plotter(off_screen=True, window_size=(1600, 900))
p.add_mesh(internal, scalars="Umag", cmap="viridis",
           scalar_bar_args={"title": "|U| [m/s]", "position_x": 0.25,
                            "position_y": 0.05, "width": 0.5, "height": 0.04,
                            "vertical": False, "title_font_size": 16,
                            "label_font_size": 14})
p.view_xy()
p.screenshot(str(figs / "02_U_contour.png"))

# 3. Pressure contour
p = pv.Plotter(off_screen=True, window_size=(1600, 900))
p.add_mesh(internal, scalars="p", cmap="RdBu_r",
           scalar_bar_args={"title": "p [Pa]", "position_x": 0.25,
                            "position_y": 0.05, "width": 0.5, "height": 0.04,
                            "vertical": False})
p.view_xy()
p.screenshot(str(figs / "03_p_contour.png"))

# 4. Streamlines (midplane)
streamlines = internal.streamlines("U", n_points=50, source_radius=0.1,
                                    integration_direction="both", max_steps=2000)
p = pv.Plotter(off_screen=True, window_size=(1600, 900))
p.add_mesh(internal, scalars="Umag", cmap="viridis", opacity=0.4)
p.add_mesh(streamlines.tube(radius=0.005), color="black")
p.view_xy()
p.screenshot(str(figs / "04_streamlines.png"))

# 5. y+ map (only if wallShearStress + no-slip patches are present) — agent fills in.
# 6. Residual history — matplotlib, parsed from log.<solver>
#    (use re to extract lines like "smoothSolver: ... Initial residual = X")
```

**Key styling rules** (the embedded `viz_quality_system_prompt` enforces these):
- Always horizontal colorbar at `position_y ≈ 0.05`, `height ≈ 0.04`, `width ≈ 0.5` — never
  vertical, never default position.
- `title_font_size >= 16`, `label_font_size >= 14`, `font_size >= 14` for plotter text —
  readable at print size.
- `window_size=(1600, 900)` for thin/wide channel-like geometries; `(1600, 1200)` for
  tall/square; never fall back to the 800×600 default.
- For zoomed-feature plots (BFS step, jet exit, etc.), call `p.camera.zoom(1.5–2.5)` after
  setting the view, or `set_focus()` near the feature.

### Step 3 — Run the script (where the data is)
Run the script on Perlmutter via `slurm_command` (short interactive step) or a tiny
single-node Slurm step — never by copying the whole case to the local machine:

```bash
xvfb-run -a python <case_dir>/_viz_scripts/<script>.py   # or: python <script>.py with pv.OFF_SCREEN
```

If the script crashes (PyVista off-screen issues, missing/misnamed field, a field that doesn't
exist at the chosen time), inspect the error, regenerate the script with the fix, and retry up
to **3 times**. Common causes: missing `OFF_SCREEN`/xvfb, wrong field-name capitalization, a
field absent at the chosen time.

### Step 4 — Vision-QA pass (per figure)
For each generated PNG, send it to a vision-LLM with the embedded `viz_quality_*` prompts above,
rendering `{user_requirement}` as the case requirement from the delegated task.

If the response is `{"viz_acceptable": false, "reason": "..."}`, parse the reason and fix:
- "colorbar overlaps" → adjust `scalar_bar_args.position_x/position_y` to clear data, regenerate, re-QA.
- "fonts too small" → bump font sizes by 4 pt and regenerate.
- "domain looks like a sliver" → adjust `window_size` aspect ratio or `camera.parallel_scale`.
- "feature not inspectable / too zoomed-out" → add `camera.zoom(2.0)` or `set_focus()` near the feature.
- "wrong field shown" → fix the field/time selection in the script.

Max **10** inner attempts per figure. After that, keep the latest version and note the warning
in the report. Never report a figure as "accepted" without an actual QA response from the
vision LLM.

### Step 5 — Return the report (do NOT publish, do NOT chain)
Return a TEXT report to the cosolver containing:
- The `job_id` (echoed for re-entry) and `case_dir`.
- The figure paths under `<case_dir>/figs/` and a one-line QA status per figure (accepted / kept-with-warning).
- A short **physics read** (2–5 sentences): does the field look plausible for the stated
  requirement, and any red flags (e.g. flow not reattaching, unphysical pressure, y+ out of the
  wall-model range).

Do NOT post the figures to GitHub and do NOT auto-invoke cfd-interpret / cfd-stats / any paper
stage — the cosolver decides the next step.

## Re-entry: "collect figures for job `<id>`"
If re-invoked with only a `job_id`, resolve its `case_dir` (via `slurm_status` / the run's
working dir), then either return the existing `<case_dir>/figs/*.png` if present and current, or
re-run the render. Regenerate if any source field file is newer than the existing figs, or if
`figs/` has fewer than the expected number of PNGs.

## Anti-hallucination rules
- Never plot a field that doesn't exist in the time directory. If `<time>/wallShearStress` is
  missing for a y+-style figure, detect that and emit a stub that plots only the mesh near the
  wall — do not fabricate a y+ field.
- Never invent reference data. If a comparison-vs-reference plot is requested but no reference
  CSV exists, the reference must FIRST be acquired via `../cfd-reference-data` (it fetches + cites +
  normalizes a trusted DNS/LES/experiment source — e.g. the KKW DNS wall c_f for the periodic hill).
  Only skip the comparison series if that skill ALSO failed to find a trusted machine-readable source
  — cite the real CSV path if it succeeded, note the omission if it did not, and never draw a fake
  DNS/reference line.
- Never report a figure as "accepted" without an actual QA response from the vision LLM.

## Safety + honesty rules (verbatim — non-negotiable)
- **Never invent data.** Cite the real source path / image observation / URL. Never fabricate
  constants, reference data, citations, or a mesh source. If a value can't be obtained, say so in
  the report (or write `<pattern>_failed.json`) — never a fake number.
- **Honest status.** A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals is NOT
  success — report failure honestly.
- **CFL-aware, conservative retries.** On divergence, reduce the time step / adjust relaxation;
  do not retry blindly.
- **Safety.** Never edit files outside the case directory; never hand-write `polyMesh`; use
  headless rendering (`xvfb`/`OFF_SCREEN`) for any visualization.

## Notes
- PyVista off-screen rendering needs `xvfb` on headless nodes. If `pv.start_xvfb()` fails, fall
  back to `pv.OFF_SCREEN = True` (default off-screen path on most builds).
- For very large cases, decimate the internal mesh for rendering only:
  `internal.decimate(0.5)` — never use decimated data to compute QoIs.
- Written PNGs should be ≥ 20 KB; a smaller file usually means an empty/failed render — treat it
  as a crash and retry.

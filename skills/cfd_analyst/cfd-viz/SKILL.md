---
name: cfd-viz
description: >
  Use this when the analyst needs figures for a CFD study: DIAGNOSTIC figures for one completed case, or the
  COMPARISON plot of the models against the cited reference for the deliverable. Two modes. (A) DIAGNOSTIC: PyVista
  figures (mesh, |U|/p contours, streamlines, y+, residual history) for ONE completed case + a short physics read,
  for cfd-interpret. (B) COMPARISON: the cross-case VALIDATION figure (Cf, Cp, mean-velocity or Reynolds-stress or
  TKE profiles, a campaign's history) is ONE postprocess_lib call from the record (plot_comparison, plot_profiles,
  plot_campaign), never a script of yours: every model curve PLUS the cited reference from cfd-reference-data, in ONE
  declared normalization, with physical markers (reattachment at the MAIN Cf=0 crossing, suction peak). Never a
  fabricated reference line. Reads data from the cluster via the hpc MCP tools, renders headless, returns figures +
  a short read to the calling step (no paper stage).
triggers: ["/cfd-viz", "cfd viz", "visualize case", "diagnostic figures", "plot the case", "render figures", "comparison plot", "overlay vs reference", "cf comparison plot", "cp plot", "profile overlay", "validation plot"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-viz  (adapted for ScienceHands)
version: 1.0.0
---
# cfd-viz — diagnostic figures + the cross-case comparison overlay

**Two modes** — pick by the step that calls this skill:
- **MODE A — DIAGNOSTIC (per-case, PyVista):** mesh, |U|/p contours, streamlines, y+, residuals for ONE
  case, to judge run success / plausibility. Author a self-contained PyVista script, run it off-screen,
  vision-QA each PNG. This is the analyst's per-run physics read: `cfd-interpret` Step 3 reads these
  figures. (Sections below from "## Overview" onward.)
- **MODE B — COMPARISON OVERLAY (cross-case):** the VALIDATION deliverable — every model's quantity curve +
  the cited reference on ONE figure. It is a library call, never a script of yours. See "## MODE B" below.

Neither mode is a "paper stage" — no autonomous publication, no fabricated data. Return the figures and a
short physics read to the step that called this skill; the lead commits and embeds them.

## MODE B — the cross-case comparison overlay (one library call)

The task "plot Cf at the lower wall for the three models vs the DNS/LES reference" (or Cp, a profile, or a
campaign's history) produces ONE figure, drawn by `postprocess_lib.py` from the run's records, run in
`<STUDY_ROOT>/tools/` with `slurm_command`:

| Deliverable | Call |
|---|---|
| a wall curve (Cf, Cp) | `python3 tools/postprocess_lib.py plot_comparison <manifest.json> <out.png> <Cf\|Cp>` |
| profiles at stations | `python3 tools/postprocess_lib.py plot_profiles <manifest.json> <out.png>` |
| a campaign (objective and failure rate per generation) | `python3 tools/postprocess_lib.py plot_campaign <results_db.jsonl> <out.png>` |

The call reads ONLY what the record names (no glob, no model list of yours); `plot_comparison` also runs
seriescheck, marks the reattachments and prints each curve's reattachment and peak. Then `hpc_download_file` the PNG to
`./figs/` and review it (`cfd-plot-review`). What the figure must show, which that review checks:
1. **Real CSVs only.** Model curves are the manifest's CSVs; the reference is a `cfd-reference-data` CSV that
   PASSED `gate.sh qoicheck`. No reference CSV: the figure has the models alone and the report names the gap
   (`reference.note`) — NEVER an eyeballed/fake reference line.
2. **One declared normalization + coordinate.** All series share the SAME non-dimensional axes (e.g. `Cf` vs
   `x/H`); a seriescheck FAIL from the call means the curves are not comparable: fix the CSVs, do not plot.
3. **Physical markers per quantity:** Cf → each curve's MAIN reattachment (cfd-stats 5a); Cp → the suction
   peak; profiles → the station label.
4. **Legibility:** the reference in a distinct style, a legend that cites its source, readable fonts, a PNG
   of at least 20 KB.

A figure the library cannot draw as the task needs (a quantity it has no plot for, a missing marker) is a
library gap: report it to the lead with what is missing, never a bespoke matplotlib script.

## Operating rules (cfd_analyst)
See your cfd_analyst operating contract (system prompt). The rules most relevant here:

- No `case_dir` (or job_id) to render, or no physics/QoI named → **NEEDS_INFO**.
- **A defined batch** (the N members of a sweep / a Slurm array): render each with the *same* fields, colormap
  and clim so the figures are comparable; still bounded diagnostics, NOT an adaptive loop.

## Overview
PyVista-based figure generation for a single completed case. The agent authors the script, runs
it off-screen on the active cluster (where the data is), and validates the output with a vision-LLM QA
pass before declaring a figure done. Output is a set of diagnostic PNGs plus a brief physics
read, both surfaced in the report.

Diagnostic figure set (interpret mode):
- Mesh overview (full domain + zoomed near-wall)
- Velocity-magnitude contour at the latest time
- Pressure contour at the latest time
- Streamlines on a midplane
- y+ map on no-slip walls (only if `wallShearStress` + patch data exist)
- Residual history (matplotlib, parsed from `log.<solver>`)

## Inputs
- `case_dir` (required) — the single case directory on the cluster to visualize.
- `job_id` (optional but preferred) — the originating Slurm job, echoed back for re-entry.
- `user_requirement` (required for the QA pass) — the physics / QoI the task cares about
  (recirculation bubble, reattachment length, jet, wall y+, etc.). If absent → **NEEDS_INFO**.

## Outputs
- `<case_dir>/figs/*.png` on the cluster (5–8 PNGs).
- For the calling step (Step 5): the figure paths, a one-line QA status per figure, and a short
  physics read (2–5 sentences: does the field look plausible for the stated requirement, any
  red flags). No on-disk manifest / timeline / checkpoint files.

## Procedure

### Step 1 — Locate and inspect the case data (on the cluster, via the hpc MCP)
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
Run the script on the active cluster as a tiny single-node Slurm job (a render is compute: not on a login
node) — never by copying the whole case to the local machine:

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

### Step 5 — Return to the calling step (do NOT publish)
Go back to the step that called this skill (the analyst's physics read) with:
- The `job_id` (echoed for re-entry) and `case_dir`.
- The figure paths under `<case_dir>/figs/` and a one-line QA status per figure (accepted / kept-with-warning).
- A short **physics read** (2–5 sentences): does the field look plausible for the stated
  requirement, and any red flags (e.g. flow not reattaching, unphysical pressure, y+ out of the
  wall-model range).

Do NOT post the figures to GitHub; the lead commits and embeds them.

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

## Notes
- **Headless rendering** (`xvfb`/`OFF_SCREEN`) for any visualization.
- PyVista off-screen rendering needs `xvfb` on headless nodes. If `pv.start_xvfb()` fails, fall
  back to `pv.OFF_SCREEN = True` (default off-screen path on most builds).
- For very large cases, decimate the internal mesh for rendering only:
  `internal.decimate(0.5)` — never use decimated data to compute QoIs.
- Written PNGs should be ≥ 20 KB; a smaller file usually means an empty/failed render — treat it
  as a crash and retry.

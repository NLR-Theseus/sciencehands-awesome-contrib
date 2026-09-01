---
name: cfd-plot-review
description: >
  VLM (vision) review of a finished comparison plot — actually SEE the PNG and judge whether it makes
  sense, then CROSS-CHECK what you see against the numbers you independently computed. This is the net for
  the failures that pure number-checks miss: a sign-flipped curve, a reference overlay that came from the
  wrong/mislabeled file, a plot drawn from a different copy of the data than the CSV, a curve an order of
  magnitude off, a missing model or missing reference, unreadable axes. The mechanism is concrete and
  built-in: the agent LLM is vision-capable, and the `file_editor` tool's `view` command on a LOCAL image
  file (.png/.jpg/.jpeg/.gif/.webp/.bmp) feeds the actual pixels to the model. A plot you did not `view`
  is a plot you did NOT review — do not claim to have looked at it from the CSV alone. Used by cfd_judge
  (adversarial gate before posting) and by cfd_analyst (self-review its own plot before hand-off).
triggers: ["/cfd-plot-review", "review the plot", "look at the plot", "vlm check", "see the figure", "does the plot make sense", "visual check", "inspect the png", "plot sanity"]
version: 1.0.0
---
# cfd-plot-review — actually LOOK at the deliverable plot (VLM), then reconcile it with the numbers

The recurring class of bug that survives every numeric gate is a plot that is internally clean per-curve
but **wrong when you look at it**: a Cf curve sign-flipped (positive inside the recirculation bubble,
negative at the crest), a "DNS" reference that is missing its windward peak because it was drawn from the
wrong file, a curve plotted from a different/stale copy than the CSV that was gate-checked, one model an
order of magnitude off the others. Numbers alone did not catch these. **A second, independent sense —
seeing the figure and reconciling it against the numbers you computed — does.**

## 0. The mechanism (this is real, not a figure of speech)
The agent model IS vision-capable and this environment has vision ACTIVE. You look at an image by:
1. **Get the PNG onto the LOCAL container filesystem.** The plot lives on HPC scratch. Download it:
   `nersc_download_file <plot_scratch_path> ./figs/<name>.png` (or read the analyst's reported
   `plot_local`). `file_editor view` reads the **local** path — it cannot see an HPC path.
2. **`view` the local image with the `file_editor` tool:** `file_editor(command="view", path="./figs/<name>.png")`.
   For an image file this returns the actual image to you — you will SEE the plot, not a text stub.
   (If instead you only get the line "Image file … Displaying image content" with no image, vision is
   off — say so and fall back to numbers-only, do NOT pretend you saw it.)
3. **Describe what you actually see, then run the rubric below.** Ground every statement in the pixels
   ("the black dashed reference peaks to ≈+0.010 near x/H≈0.5 then dips negative to ≈−0.002") — never a
   remembered/expected shape.

> A plot is a SECOND rendering of the same numbers. Your job is to confirm the two renderings agree. When
> the image and the CSV disagree, one of them is wrong — that is a BLOCKER, not a rounding note.

## 0.5 The physical-sense pass — ANALYZE the image, do not checklist it
Before the mechanical rubric, do what a physicist glancing at the figure does — and you are BOTH vision- and
physics-capable, so USE that, do not defer entirely to the rubric:
1. **Identify, from the pixels, WHAT this is** — the geometry (airfoil? channel? hill? mixing layer? — read it
   off the axes, the curve family, the caption) and the QUANTITY (Cp? Cf? a velocity/stress profile?).
2. **Ask the fundamental question: does each curve behave the way this quantity on this geometry MUST behave?**
   An airfoil Cp is ONE smooth suction peak then a smooth pressure recovery. A boundary-layer / mixing-layer
   velocity profile is a smooth, monotone-ish S. A wall Cf is smooth with a few sign changes. A pressure or
   velocity field does not teleport up and down between two values.
3. **If a curve does something a physical curve of this quantity simply CANNOT do** — zigzags up and down many
   times, sawtooths between two envelopes, buzzes with high-frequency wiggles across a region the physics keeps
   smooth — then it is almost certainly a **processing artifact**, NOT physics: surfaces not separated
   (an airfoil's upper+lower plotted as one series), points not ordered along the surface/arc, or the wrong /
   interleaved column. **Say exactly what you see, state WHY it cannot be physical, and BLOCK it** — even if the
   headline number (the peak value) happens to be right, because the curve it was read from is not trustworthy.

A one-line "plot exists / looks fine" is NOT this pass. The test is: *"knowing this is a `<quantity>` on a
`<geometry>`, does what I'm seeing make physical sense?"* — and if not, name it. (Worked example: an airfoil
Cp drawn without splitting upper/lower surfaces sawtooths — see `../cfd-examples` `plots/cp_surface.py`, the
anti-zigzag recipe, and the `references/` fixtures.)

## 1. The visual rubric (quantity-general — read the task's quantity from cfd-reference-data first)
Run every item. State PASS/FAIL per item with the specific thing you saw.

- **R1 Axes & identity.** Y-axis = the quantity the task asked (Cf, Cp, ⟨u'v'⟩/Ubar², Cd, …); X-axis = its
  coordinate (x/H, x/c, y/h, …); title/caption states ONE normalization. Wrong quantity/axis/wall ⇒ FAIL.
- **R2 Completeness.** Every model the task named is a distinct series (N models → N curves) AND the cited
  reference is overlaid as its own distinct style (e.g. black dashed + markers). A missing model or a
  missing/where-promised reference ⇒ FAIL. A reference drawn as a flat/fake line ⇒ FAIL.
- **R3 Sign & shape (per quantity, from the registry — do NOT hardcode one case).** The curve must have the
  quantity's expected sign structure at the locations where physics fixes it. For **Cf** on a wall with
  separation: attached/accelerating regions POSITIVE, the recirculation bubble NEGATIVE — if the sign is
  inverted (positive in the bubble, negative where the flow is attached), that is the classic sign-flip ⇒
  FAIL. For **Cp**: a suction peak (min) then recovery. For a **signed Reynolds stress**: it legitimately
  crosses zero — do not flag that. Judge the SHAPE against what the quantity must do, not against a
  memorized number.
- **R3b Smoothness / no artifacts (context-aware — do NOT blanket-reject non-monotonicity).** A physical
  curve is smooth WHERE the physics is smooth. Sharp features are allowed ONLY where physics makes them — a
  shock (Cp jump), a geometric corner, a separation onset — and those are LOCALIZED and explainable. What is
  NOT physical is **repeated, high-frequency reversal**: a sawtooth/zigzag oscillating many times across a
  region the physics keeps smooth (an airfoil Cp that jumps up-and-down instead of one clean peak; a profile
  that buzzes). That signature ⇒ surfaces not split by side, points not ordered along the surface/arc, or a
  wrong/interleaved column ⇒ **FAIL**, and name the fix (split upper/lower or order by arc length; re-extract
  with the tested primitive, do not hand-author it). **But do NOT fail** a single physical kink (shock/corner),
  a legitimately oscillatory or multi-lobed quantity, or honest scatter in noisy EXPERIMENTAL reference markers
  — the question is *artifact vs physics*, judged from the geometry+quantity, never "any wiggle is bad."
  (The numeric backstop: `gate.sh qoicheck` flags a curve whose fraction of direction-reversals is
  sawtooth-high; your eyes and that gate are two independent nets on the same failure.)
- **R4 Magnitude band.** All model curves should sit in the SAME order of magnitude and overlap in range.
  One curve ~10× the others (the SA-40× extraction bug) is a screaming visual outlier ⇒ FAIL — even if
  that curve passed its own per-curve qoicheck (qoicheck does not compare across models; your eyes do).
- **R5 Reference belongs to the same family.** The reference should look like a plausible member of the
  same plot — same axes range, same broad shape, comparable magnitude band as the models. A "reference"
  that is a wildly different curve (missing a peak every model has, shifted, at a different magnitude) is
  the wrong/mislabeled-file tell (the #94/#98 wrong-DNS overlay) ⇒ FAIL, and say what looks alien.
- **R6 Physical markers where the crossings actually are.** If reattachment/suction-peak markers are drawn,
  they must sit where the curve ACTUALLY crosses/peaks in the image. A reattachment marker not at a visible
  Cf=0 crossing ⇒ FAIL.
- **R7 Legibility.** Legend present and cites the reference source; axes labeled and readable; no
  series hidden behind another; PNG not empty/blurry.

## 2. The cross-check (the decisive step — image vs. your own numbers)
You have (or independently recompute, via `cfd-stats` Pattern 5) the numbers behind this plot: each curve's
min/max, its zero-crossings, the reattachment per model, the reference's peak. **Read the same quantities
OFF THE IMAGE and confirm they match.** Concretely:
- The reference's peak value & location you SEE ≈ the reference CSV's max & argmax.
- Each model's visible min/max band ≈ that model CSV's min/max.
- Each visible zero-crossing / reattachment marker ≈ the crossing you computed from the CSV.
If the picture says something the numbers do not (a peak the CSV lacks, a sign the CSV doesn't have, a
reattachment at a different x than you computed), the plot was drawn from a DIFFERENT array than the
gate-checked CSV — the deliverable is inconsistent with itself ⇒ **BLOCKER**. This is exactly the #98
failure (plot used a wrong DNS copy; report quoted a reattachment the verified CSV did not contain).

## 3. Output
Return a short structured verdict — what you SAW per rubric item, the cross-check result, and PASS/FAIL:
```
PLOT-REVIEW: <PASS|FAIL>
  seen: "<one-line description grounded in the pixels>"
  R1..R7: <per-item PASS/FAIL + the specific observation>
  cross-check: reference_peak seen ≈ CSV? | per-model band seen ≈ CSV? | crossings seen ≈ computed?
  discrepancies: [<image-vs-number mismatch, if any — each is a blocker>]
```
For the cfd_judge this feeds the `PLOT`/`PLOTVIS` blocker in the `<<<JUDGE>>>` block (with `found` = what you
saw, `claimed` = what the report/CSV said). For the cfd_analyst this is a self-gate: if your own plot fails
R3/R4/R5 or the cross-check, FIX it (re-extract with the uniform primitive, redraw) before hand-off — do
not ship a plot you would block.

## Honesty rules (non-negotiable)
- **Only report what the image showed.** If `view` did not return an actual image (vision off, download
  failed, file missing/empty), say so and mark the visual review NOT DONE — never fabricate a description.
- **Never rationalize away a flag your own tools raised (the #31 lesson).** If `qoicheck` (or any gate) flags a
  curve — a sawtooth, a magnitude outlier, a sign issue — that is a finding to INVESTIGATE and FIX, not to
  explain away as "expected." "The sawtooth is just interleaved upper/lower surfaces" is the DIAGNOSIS (surfaces
  not split → re-plot with them split, e.g. `plot_comparison` / `cfd-examples/plots/cp_surface.py`), never an
  excuse to ship the broken plot. Only downgrade a raised flag to "acceptable" with a concrete, verified reason
  the physics makes it legitimate — and say what that reason is.
- **The image never overrides a validated number silently.** When they disagree, that disagreement is the
  finding; investigate which rendering is wrong, do not average or hand-wave it.
- **Quantity-general, not case-biased.** Judge shape/sign/magnitude against what the QUANTITY must do
  (registry row), not against remembered values for periodic hill — the same rubric must serve Cp on an
  airfoil and Reynolds stress on the NASA hump.

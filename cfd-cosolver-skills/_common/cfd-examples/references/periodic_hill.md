# FIXTURE (re-verify, NEVER an answer key): periodic hill Re=5600 — validated reference + past-run numbers

**Read this first.** Everything below is a **regression fixture** — the concrete numbers our own past validated
runs and derivations produced, kept in ONE place so they stop getting copy-pasted (and silently drifting) across
the general skills. They are here to (a) sanity-check that a *method* still reproduces a known result, and (b)
tell you WHAT to go re-fetch. They are **not** ground truth to grade a new run against. The yardstick for any
run is the reference **you fetch and recompute THIS run, with the same tested library as the models**
(`cfd-postprocess-lib`). Grading against a recalled number is exactly the confirmation-bias failure the whole
system is built to prevent (see the "recompute, never recall" rule in `cfd-reference-data`, `cfd-stats`,
`cfd-adversarial-review`, and the judge prompt).

## Why these numbers live here and not in the skills
The same reattachment "truth" appeared in three general files with **three different values** (`~4.5`, `3.47`,
`4.47`) because references and extractions legitimately differ by *definition* and by *run*. Divergent baked-in
truths are the tell that they belong in one fixture, cited with their definition, not sprinkled as facts.

## Reference reattachment — DEFINITION-DEPENDENT, re-fetch every run
| source | value (x_r/H) | definition | note |
|---|---|---|---|
| **Xiao et al. para-database DNS**, Re=5600 | **≈4.5** | `Cf=0` wall-shear sign change | primary same-Re DNS; ships mean fields → derive Cf via the wall-NORMAL gradient |
| **Breuer et al. LES** (ERCOFTAC UFR 3-30) | **≈5.09** | mean dividing-streamline | classic, but tabulated at **Re=10595** (and other Re) — **label its own Re; never relabel as 5600** |

These two are **different numbers for the same flow** because the *definition* differs (Cf=0 vs streamline) —
often a larger gap than the spread between turbulence models. Match like-with-like: compare a model's Cf=0
reattachment to the Cf=0 reference, not to the streamline one. See `[[periodic-hill-re5600-reattachment-truth]]`.

## Derived-Cf regression fixture (para-database Re=5600 mean field, wall-normal gradient)
`postprocess_lib.py derive_cf mean_files.dat 5600 <Ubar> out.csv` on the para-database structured-Cartesian
mean field (`x y U V <uv> <uu>`, hill masked = 0), validated result:
- full near-wall coverage, **0 exact-zeros**, a **robust `Cf=0` reattachment crossing ≈ 4.5**, passes `gate.sh qoicheck`.
- ⚠️ derived **|Cf|max ≈ 1e-2 is stencil-sensitive / may be UNDER-RESOLVED** — a coarse near-wall gradient
  under-estimates the magnitude (in #100 the derived DNS Cf came out ~4× too weak). **TRUST the crossing/reattachment;
  treat the derived MAGNITUDE as provisional** and test its sensitivity to near-wall point count before any
  magnitude comparison.

## Our past model reattachments (OUR runs — a smoke-test the pipeline reproduces, NOT the reference)
From validated periodic-hill Re=5600 runs, `Cf=0` main crossing via `postprocess_lib.py`:

| model | reattachment x_r/H (our run) | physical reading |
|---|---|---|
| k-ε | ~3.47 | under-predicts the bubble (standard k-ε on separated flow — expected, not a bug) |
| k-ω-SST | ~5.74 | closer than k-ε on this separated flow |
| SA | ~7.72 | over-predicts (SA is strong on attached aero walls, weaker here) |

- These are **our extracted values**, not a benchmark. Whether a model over- or under-predicts is a **finding to
  report**, never a preconception, and never something to match a new run to.
- The #98 lesson: an earlier k-ε reattachment of **6.97 was WRONG** — a hand-authored extraction that **misread the
  sampler columns**, not a bad crossing pick. On a correctly-extracted curve the pick is unambiguous. ⇒ extract Cf
  AND compute reattachment with the SAME tested library (`cfd-postprocess-lib`); hand-author neither.

## For a DIFFERENT case
Keep the wall-normal-gradient PRINCIPLE and the `gate.sh qoicheck` finish; rewrite the parse/locate-wall/tangent
steps for that dataset. Put that case's fixture numbers in its own `cfd-examples/references/<case>.md`, cited with
definition + source, and re-verify by re-fetch. Expected-answer anchors for the architect's plan live (cited) in
`cfd-case-knowledge`; this library holds the concrete *how* + regression fixtures.

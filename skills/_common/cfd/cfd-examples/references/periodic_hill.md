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
`4.47`) because extractions differed by method and by run. Divergent baked-in
truths are the tell that they belong in one fixture, cited with their definition, not sprinkled as facts.

## Reference reattachment — DEFINITION-DEPENDENT, re-fetch every run
| source | value (x_r/H) | definition | note |
|---|---|---|---|
| **KKW DNS** (Krank, Kronbichler & Wall 2018), Re=5600 | **5.04 ± 0.09** (sep 0.17) | `Cf=0`, from the published wall-Cf file | our extraction (#208) from the DNS Cf data |
| **Breuer et al. 2009 LES** (ERCOFTAC UFR 3-30) | **5.09** at Re=5600 (4.69 at Re=10595) | wall shear = 0 | per Re 700…10595: 5.24, 5.19, 5.41, 5.09, 4.69 — **label the Re** |
| Xiao et al. para-database DNS, Re=5600 | not stated in the paper | — | our ≈4.5 came from a wall gradient we derived from its mean field (below); ~10% short of both published values — **not a reference** |

The two published values agree (≈5.0–5.1) and both use Cf = 0. Compare like with like: state the definition
and the Re of every reference value.

## Derived-Cf regression fixture (para-database Re=5600 mean field, wall-normal gradient)
`postprocess_lib.py derive_cf mean_files.dat 5600 <Ubar> out.csv` on the para-database structured-Cartesian
mean field (`x y U V <uv> <uu>`, hill masked = 0), validated result:
- full near-wall coverage, **0 exact-zeros**, a `Cf=0` reattachment crossing ≈ 4.5 (~10% short of the published 5.04/5.09), passes `gate.sh qoicheck`.
- ⚠️ derived **|Cf|max ≈ 1e-2 is stencil-sensitive / may be UNDER-RESOLVED** — a coarse near-wall gradient
  under-estimates the magnitude (in #100 the derived DNS Cf came out ~4× too weak). **Treat both the magnitude and the
  crossing as unverified** (the crossing is ~10% short of the published DNS/LES); for a reference, use the KKW Cf
  file, and test any derived Cf's sensitivity to near-wall point count before comparing.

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

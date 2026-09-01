---
name: cfd-mesh-quality
description: >
  Build a RANS mesh that is NEAR grid-independence on the first try — the near-wall resolution + quality
  targets a MANUALLY-BUILT mesh (blockMesh / FoamAgent / snappyHexMesh from scratch) should hit so a
  solve isn't wasted on an under-resolved grid. Covers the wall-treatment choice (wall-resolved y+≲1 vs
  wall-function y+~30–300, avoid the 5–30 buffer band), a first-cell-height recipe from a skin-friction
  correlation, growth ratio (~1.1–1.2, ≤1.3), boundary-layer cell count, and checkMesh quality bars
  (non-orthogonality, skewness, aspect ratio, no negative volumes). SCOPE: applies ONLY to meshes built
  from scratch — a mesh DOWNLOADED from a validated source (NASA-TMR / para-database / closure-challenge)
  already meets these, so do NOT re-grade or reject it (just the existing checkMesh + geometry gate).
  Guidance to get NEAR independence, NOT a hard blocking gate and NOT the formal multi-level study (that
  is cfd-mesh-independence, delegated). RANS-focused; LES needs stricter spacing (deferred).
triggers: ["/cfd-mesh-quality", "mesh quality", "y+ target", "first cell height", "near-wall resolution", "wall spacing", "growth ratio", "boundary layer cells", "build a good mesh", "rans mesh resolution"]
version: 1.0.0
---

# cfd-mesh-quality — build a RANS mesh that lands NEAR grid-independence

## SCOPE — read first (this is the guardrail against "screwing everything")
This skill applies to a mesh you **BUILD FROM SCRATCH** (a `blockMeshDict` you author, a FoamAgent-
generated mesh, or `snappyHexMesh`). It is **guidance to build it right the first time**, not a hard
gate.

- **A DOWNLOADED, validated mesh is EXEMPT.** NASA-TMR refinement levels, the Xiao para-database hills,
  the MIT closure-challenge cases — these were built + verified by their authors and already satisfy
  these targets. **Do NOT re-grade, re-mesh, reject, OR REPLACE-WITH-A-BUILD a validated downloaded
  mesh** — a trusted acquired mesh is LOCKED; fix any compat issue (cyclic / OF-version / patch) IN PLACE
  per `../cfd-initial-mesh` §6b, NEVER rebuild it to dodge a fixable error (the #103 failure: churned the
  cyclic, then built a flat box). For a downloaded mesh, the existing `../cfd-initial-mesh` checkMesh +
  GEOMETRY GATE is sufficient; run it and move on. (Downloaded-first is still the default; building is the
  last resort, only on a genuine acquisition failure.)
- **Guidance, not a blocking gate.** These are targets that get you NEAR mesh-independence. If you can't
  hit one exactly, get as close as practical and **FLAG it in the report** (e.g. "max y+≈4, slightly
  high for wall-resolved SST — its automatic wall treatment tolerates this") — do NOT fail an otherwise-
  good run over a target miss, and do NOT over-refine past what the budget / `../cfd-efficient-parallel`
  (~10k cells/rank) allows.
- **Getting these right ≠ a proof of independence.** It gets you CLOSE. The rigorous multi-level
  Richardson/GCI study is `../cfd-mesh-independence` — run that only when the cosolver delegates it.
- **RANS only here.** LES/DNS need much stricter near-wall AND streamwise/spanwise spacing (wall-resolved
  y+~1 with Δx+~50–150, Δz+~15–40); that is out of scope — flag an LES task and defer.

---

## STEP 1 — Choose the wall treatment (this sets the y+ target)
The single most important RANS meshing decision. Two valid regimes; **avoid the buffer layer (y+ 5–30)
in between** — it is neither resolved nor log-law-valid and gives the worst wall predictions.

| Regime | Target y+ (first-cell **centroid**) | Use for | Near-wall cells needed |
|---|---|---|---|
| **Wall-resolved** (integrate to the wall) | **y+ ≲ 1** (accept ≤ ~2–3) | SA, k-ω, k-ω **SST**, any separated / adverse-pressure-gradient / heat-transfer case where the wall matters — **the default for the benchmarks this system runs** | ~10–15 cells within y+ < 30 (resolve sublayer→log start), ~15–25 across the whole boundary layer |
| **Wall-function** (high-Re) | **y+ ~ 30–300** (30–100 standard, up to 300 scalable) | standard k-ε; coarse/quick attached-flow runs; when wall-resolved is too expensive | first cell in the log layer; ~10 cells across the BL |

**Rule of thumb:** if the task names SST / k-ω / SA on a separated or curved-wall benchmark (hill, hump,
step, airfoil at incidence), default to **wall-resolved y+≲1**. Only use wall functions if the task says
so or wall-resolved is infeasible — and then NEVER leave the first cell in y+ 5–30.

## STEP 2 — First-cell height Δy₁ from the y+ target (self-sufficient recipe)
Estimate the wall spacing that lands your chosen y+, from the flow's skin friction:

1. **Skin-friction estimate `Cf`** (pick the correlation matching the flow; these are ~±20% estimates,
   fine for meshing):
   - external boundary layer / flat-plate-like: `Cf ≈ 0.058 · Re_x^(-0.2)` (or `0.027 · Re_x^(-1/7)`).
   - internal / channel / duct (Re on bulk U and half-height or hydraulic scale): `Cf ≈ 0.073 · Re_b^(-0.25)` (Dean).
   - if unsure, `Cf ≈ 0.005–0.008` is a reasonable moderate-Re placeholder — refine after the first run.
2. **Friction velocity** `u_τ = U_ref · sqrt(Cf / 2)`.
3. **First-cell CENTROID height** for the target: `Δy_c = y+_target · ν / u_τ` (with `ν = U_ref·L/Re`).
4. **First-cell HEIGHT** (OpenFOAM y+ is at the wall-adjacent cell centroid, ≈ half the cell):
   **`h₁ ≈ 2 · Δy_c = 2 · y+_target · ν / u_τ`.**

Worked shape: wall-resolved (y+=1), U_ref=1, ν=1.8e-4 (Re≈5600), guess Cf≈0.006 → u_τ=1·sqrt(0.003)=0.055
→ Δy_c = 1·1.8e-4/0.055 ≈ 3.3e-3 → **h₁ ≈ 6.6e-3** (in units of the char. length). Use this as the
blockMesh/inflation first-layer size; the run's actual y+ (STEP 6) confirms or corrects it.

## STEP 3 — Growth ratio + boundary-layer cell count
- **Growth (expansion) ratio ~1.1–1.2**, hard cap **≤ 1.3** in the near-wall region — larger ratios lose
  accuracy and hurt mesh quality. Keep it smooth (no abrupt jump between the inflation layers and the
  bulk: the **last near-wall layer's thickness should ≈ the adjacent isotropic cell size**).
- **Enough cells across the boundary layer** to resolve the profile: **≥ ~15** for wall-resolved, **~10**
  for wall-function. Estimate the BL thickness (flat-plate: `δ ≈ 0.37·x·Re_x^(-0.2)`; or the geometry's
  known δ) and check the layered region spans it. Number of layers `N` roughly satisfies
  `h₁·(g^N − 1)/(g − 1) ≈ δ` for growth `g`.

## STEP 4 — Overall mesh quality (checkMesh, any built mesh)
After building, `checkMesh` and require:
- **`Mesh OK`** — no negative-volume cells, no highly-warped/zero-area faces.
- **Max non-orthogonality < 70°** (add `nNonOrthogonalCorrectors` if 60–70; > 70 ⇒ regrade). Mean ≲ 20–30°.
- **Max skewness < 4** (aim < 2). OF-checkMesh flags above 4.
- **Aspect ratio:** high AR in the near-wall layers is EXPECTED and fine (that's the wall-normal
  stretching); only flag extreme AR (≳1000) in the BULK. Do not "fix" a legitimately stretched wall cell.

## STEP 5 — Apply it (how to actually get Δy₁ + growth into the mesh)
- **blockMesh:** use `simpleGrading` to grade toward the wall so the first-cell size ≈ `h₁` and the
  cell-to-cell ratio ≈ your growth. (simpleGrading takes the END/START size RATIO across a block, not the
  per-cell ratio — convert: for `n` cells the expansion ratio `R_block ≈ g^(n−1)`; pick `n` so the first
  cell ≈ `h₁`.) Grade the wall-normal direction only.
- **FoamAgent / snappyHexMesh:** pass the intent explicitly — target first-layer thickness ≈ `h₁`, growth
  ~1.1–1.2, and enough layers to cover the BL. Do not accept FoamAgent's default near-wall spacing blindly
  for a wall-resolved run; state the first-layer size you need.

## STEP 6 — VERIFY (the light near-independence self-check — NOT a full study)
The mesh is only "near-independent" if the **actual** wall resolution matches the plan. After a converged
run:
1. **Read the real y+** from the `yPlus` function object (`postProcessing/yPlus*/<t>/yPlus.dat`, min/mean/
   max). Wall-resolved: **max y+ ≲ 3–5, mean ~1**, and NO large fraction of wall cells in y+ 5–30.
   Wall-function: **30 ≲ y+ ≲ 300** with few cells in the buffer band. If y+ is off, adjust `h₁` (STEP 2)
   and re-mesh — a mesh whose y+ is wrong for its wall treatment is not trustworthy, however "converged".
2. **(cheap sanity, optional)** if budget allows, one coarser or one finer level on the PRIMARY QoI to
   confirm it's roughly stable (< ~5% change). This is a sanity check, not the formal study.
3. For a **defensible** independence claim (a V&V deliverable, a production mesh), hand off to
   `../cfd-mesh-independence` — the multi-level Richardson/GCI study (GCI < 5% validation / < 10% exploratory).
   Do NOT reproduce that here.

## Report (add to the mesh/run report)
- wall treatment chosen + **target y+**; the estimated `h₁` and the correlation/Cf used;
- growth ratio + #cells across the BL; checkMesh max non-orthogonality / skewness / AR + `Mesh OK`;
- the **measured** y+ (min/mean/max) vs target, and whether it's in range (flag, don't fail, if slightly off);
- explicitly: `mesh_provenance = downloaded-validated (exempt)` OR `built-from-scratch (targets applied)`.

## Cross-links
- `../cfd-initial-mesh/SKILL.md` — acquisition (download-first, geometry gate); its **build path (step 5)**
  is where these targets apply; a downloaded mesh is exempt.
- `../cfd-mesh-independence/SKILL.md` — the FORMAL multi-level grid-independence (Richardson/GCI) study; this skill
  gets you near it, that one proves it (delegated).
- `../cfd-efficient-parallel/SKILL.md` — don't over-refine; size decomposition to the cell count.
- `../cfd-case-setup/SKILL.md` — matching wall-function vs low-Re BCs (`nutkWallFunction`/`omegaWallFunction`
  vs resolved) to the y+ regime you built for.

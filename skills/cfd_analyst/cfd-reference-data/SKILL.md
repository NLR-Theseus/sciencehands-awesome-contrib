---
name: cfd-reference-data
description: >
  Reference-first, citation-honest acquisition of a TRUSTED, MACHINE-READABLE DNS/LES/experiment
  reference for ANY validation quantity — Cf, Cp, Cd/Cl/Cm, mean-velocity profiles, Reynolds stresses
  (u'u', u'v', ...), TKE, reattachment length — BEFORE any comparison plot or error metric (a plot
  against a fabricated reference is worse than none). Consult the QUANTITY REGISTRY per quantity: what
  it is, common examples, whether the DNS ships it DIRECTLY (mean-U + Reynolds stresses = robust) or it
  must be DERIVED (Cf = the one hard case: wall-NORMAL gradient, never vertical FD), its normalization,
  and its degeneracy signature. Walk the trusted-source ladder (e.g. KKW or para-database DNS / ERCOFTAC-Breuer /
  NASA-TMR), fetch with curl on a login node, NORMALIZE to the run's exact non-dimensional quantity,
  run gate.sh qoicheck, return a cited CSV. If NO trusted source can be fetched or derived, STOP
  (failed / NEEDS_INFO) — NEVER invent numbers or digitize a plot by eye.
triggers: ["/cfd-reference-data", "reference data", "DNS reference", "LES reference", "compare to reference", "vs DNS", "vs LES", "trusted source", "validation reference", "benchmark data", "Cf reference", "Cp reference", "reynolds stress reference", "velocity profile reference", "tke reference", "force coefficient reference", "reattachment reference", "get the reference"]
source: https://github.com/csml-rpi/AI-CFD-Scientist  (adapted for ScienceHands)
version: 1.0.0
---
# CFD Reference Data (reference-first, citation-honest acquisition)

Own the **"where does the trusted comparison curve come from?"** question for ONE delegated
validation QoI. A task that asks to "plot Cf at the lower wall for the three RANS models vs an LES/DNS
reference found from a trusted source" needs a **real, machine-readable** reference — fetched, cited,
and normalized to the SAME non-dimensional QoI the run produces — before `cfd-viz` draws a single
comparison line or `cfd-stats`/`cfd-experiment` computes a single RMSE. This skill acquires that
reference or **fails honestly**; it never manufactures the curve.

## FIRST — read the `literature.json` dossier (from cfd_literature)
Before acquiring anything, read the dossier the cfd_literature agent produced. Its `references` give the
reference's Re / geometry / **convention** (normalization + reference velocity + sign) and `source_quality`; its
`expected_values` give the cited, quoted TARGET values and — critically — **the metric the study actually
reports**. Use it two ways: (1) normalize the fetched reference to the dossier's stated convention so you compare
**like-with-like** (the wrong-ruler trap); (2) confirm you are answering the **requested PRIMARY metric**, not
silently substituting a secondary one — this is the drift, where a reattachment "win" buried a *worse*
Cf-RMSE that the task actually asked for. The dossier does not replace fetching the real machine-readable
reference (below) — it tells you WHICH reference, in WHICH convention, and WHAT value to expect. If the dossier
is `unavailable`, proceed with the source ladder as before.

## The bug this skill exists to kill (read this)
A task asked for exactly this comparison (periodic-hill Re=5600 Cf: base SA / k-epsilon / k-omega
vs an LES/DNS reference). The run never reached the reference step (it churned and timed out earlier),
but the reference step had **no home**: reference handling existed only as scattered *negative* rules
("never fabricate reference data", "don't draw a fake DNS line" in `../cfd-viz`) with **no positive
workflow** for *where to get it* or *how to normalize it*. The predictable failure mode of a bare
"never fabricate" rule under time pressure is: the agent either eyeballs a number off a paper figure,
hard-codes a plausible-looking array, or silently drops the reference series — all of which turn a
validation plot into a fabrication. This skill replaces "don't fabricate (but no alternative)" with a
**concrete source ladder + login-node fetch + cited normalization**, and a hard **STOP** when none of
them yield a real machine-readable curve.

## Multi-zone / multi-variable reference files — split by ZONE, pick columns by NAME
Many trusted references (NASA TMR, ERCOFTAC, CFL3D/FUN3D exports) are **Tecplot** files: a
`VARIABLES = "col1","col2",…` header followed by one or MORE `ZONE T="<label>"` blocks — **each ZONE is
a different condition** (angle of attack, x-station, Re). **INSPECT the header FIRST** (grep for
`VARIABLES` / `ZONE`), then:
1. **Split by ZONE and take the ONE whose label matches THIS run's condition** (α / x-station / Re) — by
   its LABEL, never by position/order, and **never a whole-file / cross-zone min/max/mean** (that mixes
   conditions into one meaningless number).
2. **Select the comparison columns by VARIABLE NAME, never by position** — two files for the SAME case
   can have different column orders/counts (see the casebook), so a fixed column index silently swaps axes or
   plots the wrong quantity.
3. **Record which ZONE label + which named columns you used** in your report and the manifest
   (`reference.zone`, `reference.columns`) so the judge can verify the selection matched the condition.

Two worked cases live in `cfd-examples/references/multizone_tecplot.md` (re-verify, not an answer key): a
multi-α airfoil Cp file where reading the wrong α-zone inverts the conclusion, and a multi-station
mixing-layer profile whose companion experiment file adds extra stations AND orders its columns
differently. Study them for the SHAPE of the trap, then re-verify against the source you actually fetch.

`gate.sh refcheck <ref> <Re>` FAILs a raw multi-ZONE file (and lists the zones — extract the one you need
first) and WARNs the named columns — but the SELECTION (right zone, right columns, right normalization)
is YOUR judgment; the gate only stops you passing the raw multi-zone blob.

## Operating rules (cfd_analyst)
See your cfd_analyst operating contract (system prompt); the rules most relevant here:
- **Issue-driven, never autonomous.** Acquire ONLY the reference for the QoI + case the delegated task
  names. Do NOT decide to also fetch other QoIs, other Reynolds numbers, or a whole benchmark family.
  If the case, the QoI, the Reynolds number, or the normalization scale (e.g. `Ubar`, `rho`, `L`) is
  missing and cannot be safely read from the run's own case dict, return **NEEDS_INFO** — never guess a
  reference or a scale.
- **Report, don't publish.** Return a TEXT report (QoI, the cited source URL/DOI verbatim, the fetched
  file path on `$SCRATCH`, the normalization formula used, the number of reference points, and the
  provenance/`status`). Never post to GitHub and never auto-invoke `../cfd-viz` / `../cfd-stats`.
- **Tools = NERSC MCP + FoamAgent MCP only.** Download/normalize happen ON Perlmutter via
  `slurm_command` (login-node `curl` — the login node HAS outbound internet) and short staged
  scripts written with `hpc_write_file`; pull a small artifact back for inspection with
  `hpc_download_file` if needed. **`hpc_download_file` / `hpc_upload_file`
  copy between Perlmutter and the local container — they CANNOT fetch from a URL; NEVER use them to
  acquire a reference from the internet.** Use `slurm_command` + `curl`, exactly as
  `../cfd-initial-mesh` acquires a mesh.
- **HPC file transfer = the MCP tools ONLY — NEVER hand-roll `scp`/`ssh`/`rsync`.** Moving a file
  between the HPC and the local container is ALWAYS `hpc_download_file` / `hpc_upload_file`.
  The SSH host/user/key/passphrase live ONLY inside the MCP (from the run's secrets); a hand-rolled
  `scp user@host:…` **guesses the login and fails** (retrieval stall). If a transfer "fails
  with permission denied", you are shelling out — STOP and call the MCP tool, which already holds the
  right credentials (it is the same backend that submitted the job).
- **Verify binaries at runtime** (`command -v curl`, `command -v python3`) before promising them;
  redirect the benign cray-mpich "reloaded with a version change" notice (`2>/dev/null`) so it is not
  misread as a failure.
- **Acquire machine-readable → derive from machine-readable → else FAIL.** This is the load-bearing
  rule (mirrors `../cfd-initial-mesh`'s "acquire real → build real → else FAIL"). A reference you
  cannot fetch as a real file (or derive from a real fetched DNS/LES field with a cited formula) is a
  **FAIL**, not a license to eyeball, digitize-by-hand, or hard-code.

## Overview
Producing a trustworthy validation comparison has two intertwined halves this skill owns:
- **A) ACQUIRE** the reference from a **curated trusted-source ladder** (Section A) — the highest-trust
  machine-readable source for THIS case+QoI, fetched on the login node and cited verbatim.
- **B) NORMALIZE** it to the run's exact non-dimensional QoI (Section B) with a **cited formula**, so
  the reference curve and the RANS curves are the same quantity on the same axes (a Cf reference in
  `tau_w` must be divided by the SAME `0.5*rho*U_ref^2` the RANS Cf uses; an x-axis in `x/h` must match).

The output is a small **cited CSV** on `$SCRATCH` (`x/h, Cf` for the periodic-hill lower wall) plus a
provenance block — ready for `../cfd-viz` to overlay and `../cfd-stats`/`../cfd-stats` to compute
an error metric against. This skill does NOT draw the plot (`../cfd-viz`), compute the RMSE
(`../cfd-stats`), or run the RANS cases (`../cfd-stats`) — it makes the reference *real and
comparable*, then hands it over.

---

# THE QUANTITY REGISTRY — understand WHAT you are comparing before you fetch it

A validation task names a **quantity** (Cf) — but the same case can be compared on many quantities, and
the RIGHT way to obtain a trusted reference **depends on the quantity**. Read the row for the quantity
the task names, understand it, and follow its acquisition mode. This is the single most important idea:
**Cf is the HARD one (it must be DERIVED from a wall-normal gradient); most other quantities the DNS
ships DIRECTLY and are far more robust.** Never treat every quantity like Cf, and never assume a
quantity must be derived when the DNS already tabulates it.

The registry is **extensible** — a task may ask for a quantity not listed (e.g. pressure-strain, a
spectrum, a two-point correlation). Match it to the closest archetype below (a *wall* quantity, a
*profile* quantity, an *integral* quantity, a *field* quantity), apply that archetype's acquisition +
normalization + degeneracy discipline, and cite the real source. When in doubt about a quantity's
definition or normalization, say so (NEEDS_INFO) rather than guess.

| Quantity (symbol) | What it is | Common validation examples | Reference acquisition mode | Normalization (dimensionless form) | Degeneracy signature (what a BAD reference looks like) |
|---|---|---|---|---|---|
| **Skin friction Cf** | wall-tangential viscous shear / dynamic pressure | periodic hill, NASA hump, flat plate, backward-facing step (BFS) | **DERIVE — the HARD case.** DNS ships mean fields, not a Cf column → compute `τ_w = ν·∂U_t/∂n` on the **true local wall normal** (§B2). If a wall `wallShearStress`/`Cf` line file IS shipped, use it directly. | `Cf = 2·τ_w,kin/Ubar²` (kinematic, no ρ) | >5% **exact 0.0** faces (vertical-FD collapse on sloped walls — the bug); never changes sign on a known-separated flow |
| **Pressure coeff Cp** | (p−p∞)/dynamic pressure on a wall/surface | airfoils, NASA hump, hill, cylinders/bluff bodies | **Direct or easy-derive.** DNS/exp usually tabulate wall Cp or wall p directly; if only mean-p field, read wall p and apply the formula (no gradient → robust). | `Cp = (p−pInf)/(0.5·ρ·Uref²)`; sign = sign(p−pInf) | constant column, all-zero, or wrong datum pInf |
| **Force/moment coeffs Cd, Cl, Cm** | integrated surface force(/moment) / dyn.pressure·A(·l) | airfoils, cylinders, vehicles, buildings | **Reference:** direct scalar(s) cited from the exp/DNS paper or NASA-TMR table (a handful of numbers, not a curve). **Run value:** extract from the case's `forceCoeffs.dat` with `postprocess_lib.py forces <dir> <coeff>` / `extract_forces` — OF-10 Foundation columns are `Time Cm Cd Cl Cl(f) Cl(r)` (**Cm is col 1, Cd col 2 — parse by header, never by position**). For an **UNSTEADY** run report the **stationary time-average** (`gate.sh stationary`), NOT the last instantaneous value. | `Cd=Fd/(0.5·ρ·U²·A)`, `Cm` adds `·l`; **2D: A includes the span** | wrong sign (dir-vector), missing span factor, Cm-vs-Cd column swap, reporting a last-instant value for an oscillating run, no cited source |
| **Mean-velocity profile ⟨U⟩** | mean streamwise (and cross) velocity at x-stations | channel, hill, BFS, TBL, jet, mixing layer | **DIRECT — EASY + ROBUST.** DNS ships the mean-U field; sample it at the requested stations. No gradient, no sign trap. | `U/Ubar` or `U/Uinf` or `U+ = U/u_τ`; `y/h` or `y+` | constant/all-zero profile; wrong station x; wrong inner-scale u_τ |
| **Reynolds stresses ⟨u'u'⟩, ⟨u'v'⟩, ⟨v'v'⟩, ⟨w'w'⟩** | resolved turbulent stress components | channel, hill, mixing layer, jet, BFS | **DIRECT — EASY + ROBUST.** DNS ships these as mean fields (that IS what a DNS database is for). Sample at stations. For a RANS comparison, the model side is `−2·νt·S_ij (+ ⅔kδ_ij)` or the modeled `R` field. | `/Ubar²` or `/u_τ²`; `y/h` or `y+` | all-zero (missing field); note **⟨u'v'⟩ is legitimately NEGATIVE** in a boundary layer — a sign change is PHYSICS, not a bug |
| **Turbulent kinetic energy k / TKE** | ½·trace(Reynolds stress) | channel, hill, jet, separated shear layers | **Direct-derive from the stresses:** `k = ½(⟨u'u'⟩+⟨v'v'⟩+⟨w'w'⟩)`. RANS solves `k` directly. | `/Ubar²` or `/u_τ²` | negative k (unphysical); all-zero |
| **Reattachment / separation length x_r/h, x_s/h** | streamwise extent of a recirculation bubble | hill, BFS, hump | **Direct scalar** cited from the MATCHED DNS/exp source (do NOT recall a number — same-case references disagree, e.g. KKW DNS Cf=0 vs Breuer streamline vs a Cf derived from para-database mean fields), OR derived downstream from the Cf/reversed-U crossing (that derivation is **cfd-stats**, not here). | `/h` (or `/H`, state which) | — a single number; ensure the cited value matches the case + Re + the reattachment DEFINITION |
| **Wall y+ (mesh QC)** | first-cell wall units | any wall-bounded case | **Not usually a *validation* reference** — it is mesh adequacy (cfd-postprocess B3). Only acquire an external y+ if the task explicitly compares mesh resolution. | dimensionless by definition | — (y+ ≥ 0 always) |

**Two takeaways that change how you work:**
1. **Prefer the DIRECT quantities.** If the task lets you validate on mean-U or Reynolds stresses (which the DNS ships directly), those references are far more trustworthy than a derived Cf. When the task *does* name Cf, derive it carefully (§B2) and **gate it** — but never let a fragile Cf derivation be the silent single point of failure when the same dataset hands you robust profiles for free.
2. **The degeneracy signature is quantity-specific.** A near-zero region is a BUG for Cf on an attached wall but PHYSICS for ⟨u'v'⟩ or Cp. Apply `gate.sh qoicheck` (catches all-zero/constant/NaN universally) AND the quantity's own signature from the table — do not flag a physically-signed reference as degenerate, and do not pass an all-zero one as valid.

## When to Use This Skill
Use when the delegated task requires a **trusted external reference** to validate a run against:
- "plot Cf at the lower wall vs an LES/DNS reference from a trusted source".
- "compare the reattachment length / Cp / mean-U profile to DNS/experiment".
- "compute the Cf RMSE of each model vs the DNS table" (acquire + normalize the table; `../cfd-stats`
  / `../cfd-stats` compute the RMSE).

Do NOT use it to run the RANS cases (`../cfd-stats`), to draw figures (`../cfd-viz`), to judge
convergence (`../cfd-convergence`), or to acquire the *mesh* (`../cfd-initial-mesh` — a different
artifact, though it shares the login-node-curl mechanics and often the SAME repo). If the task names no
QoI or no case, that is **NEEDS_INFO**.

## Inputs (from the delegated task)
- `case` / `geometry` (required) — e.g. periodic hill, NASA hump, flat plate, backward-facing step.
- `qoi` (required) — the validation quantity: `Cf`, `Cp`, mean-U profile, reattachment length, `Cd`/`Cl`.
- `Re` (required) — the Reynolds number; it PINS which reference dataset is admissible (Re=5600 DNS is
  a *different file* from Re=10595 LES — never substitute one for the other).
- `normalization` (required, may be read from the run) — the scales that define the run's
  non-dimensional QoI: for Cf the reference velocity `U_ref` (for the hill the bulk velocity through the crest
  plane, measured in the run as B1 says — never the `meanVelocityForce` `Ubar`), `rho` (=1 incompressible), and
  the length `h` for `x/h`. If not measurable from the run and unstated, **NEEDS_INFO** — a Cf normalized on the
  wrong velocity is silently wrong.

If `case`, `qoi`, `Re`, or the normalization scale is missing and undeducible → **NEEDS_INFO**.

---

# SECTION A0 — TRUSTED-SOURCE CATALOG + SELECTION DISCIPLINE (first places to look)

## Decide WHAT reference (prompt-driven, fidelity-aware) BEFORE deciding WHERE
1. **The PROMPT governs.** If the task names the reference — a fidelity (DNS / LES / experiment), or a
   specific dataset / paper / source — use exactly THAT. Do not "upgrade", downgrade, or substitute it.
2. **Absent a specification, take the HIGHEST-FIDELITY reference that ACTUALLY EXISTS for this exact
   case + Re + geometry + quantity.** Preference is **DNS → LES → experiment**, but it is
   **availability-gated, not blind**: if no DNS/LES exists at this Re/geometry, a well-cited
   **experiment** IS the correct gold standard (the NASA hump, airfoils, many cases are validated
   primarily against experiment). "Highest fidelity" = "the best that exists for THIS case", not
   "DNS or nothing".
3. **Order of looking:** (a) the CATALOG below (curated first places), then (b) the case's key
   **papers / benchmark-workshop data** (the dataset is often a paper's supplement), then (c) your own
   knowledge — but EVERY source is fetched + cited, never recalled as a number.

## The catalog — curated trusted portals
> **Discover-don't-guess** (same discipline as the OF-idiom lookup in `cfd-case-setup`): a portal/repo
> is the ENTRY POINT, not a filename. `curl` the directory index / GitHub **contents API** to list the
> REAL files, then fetch the exact one. A hallucinated filename/sub-path is a FAIL — list first.

| Portal | URL | Fidelity | Canonical cases |
|---|---|---|---|
| **NASA Turbulence Modeling Resource (TMR)** | `https://tmbwg.github.io/turbmodels/` — **moved from `turbmodels.larc.nasa.gov` (~Feb 2026); the old URL redirects** | RANS V&V + experiment + DNS/LES links | flat plate (ZPG), 2D bump-in-channel, 2D NASA wall-mounted hump, NACA 0012 / 4412, 2D backward-facing step, axisym. bump — grids + Cf/Cp/profiles |
| **ERCOFTAC Classic Collection** | `https://www.ercoftac.org/products_and_services/classic_collection_database/` (U. Manchester) | experiment + DNS/LES | periodic hill (case 81), backward-facing step, many classic separated/wall-bounded flows |
| **ERCOFTAC KBWiki** | `https://www.kbwiki.ercoftac.org/` | exp + DNS/LES + best-practice | periodic hill = **UFR 3-30** (Breuer LES), other UFRs |
| **Johns Hopkins Turbulence DB (JHTDB)** | `https://turbulence.pha.jhu.edu/` (datasets: `/datasets.aspx`) | DNS/LES (web-service: Python/Matlab) | isotropic/HIT, turbulent channel (Re_τ 1000/5200), transitional boundary layer, MHD |
| **UT Austin Oden Institute channel DNS** | `https://turbulence.oden.utexas.edu/` | DNS | plane channel: Lee & Moser 2015 (Re_τ 180/550/1000/2000/5200) + MKM 1999 (Re_τ 590) — mean U, Reynolds stresses, budgets |
| **KTH FLOW (Schlatter & Örlü)** | `https://www.mech.kth.se/~pschlatt/DATA/` + `https://www.flow.kth.se/flow-database/` | DNS/LES | zero-/adverse-pressure-gradient turbulent boundary layers, pipe flow, NACA4412 wing |
| **KKW DNS (Krank, Kronbichler & Wall 2018)** | dataset DOI `10.14459/2018mp1415670` (TUM mediaTUM); paper DOI `10.1007/s10494-018-9941-3` | DNS | periodic hill Re=5600 — bottom-wall c_f and c_p as a file (use directly; re-read its header for the normalization and the x/H origin) |
| **para-database (Xiao et al.)** | `https://github.com/xiaoh/para-database-for-PIML` | DNS | periodic hill Re=5600 — `pehill-5-cases-DNS` (mean U/p + Reynolds stresses + dissipation) + `pehill-5-cases-OpenFOAM` (coarse-mesh OF cases) + `pehill-29-cases-DNS` |
| **closure-challenge-benchmark** | `https://github.com/rmcconke/closure-challenge-benchmark` | DNS/LES (ready wall data) | curved backward-facing step (CBFS), duct, NASA hump; periodic hill → points to para-database |

## By canonical case → where to look FIRST
- **Periodic hill (Re=5600):** KKW DNS (Cf, Cp, reattachment: a published bottom-wall file, used directly) → para-database DNS (mean U + Reynolds stresses and the parameterized hills; a Cf derived from it is a labelled fallback) → ERCOFTAC KBWiki UFR 3-30 / Breuer LES (**Re=10595 — label its own Re**) → closure-challenge (→ para-database).
- **Plane channel:** UT Austin Oden (Lee-Moser Re_τ 180–5200; MKM 590) or JHTDB.
- **Zero-pressure-gradient flat-plate TBL:** NASA TMR (RANS + experiment) + KTH Schlatter-Örlü DNS.
- **Backward-facing step:** NASA TMR / ERCOFTAC / closure-challenge (CBFS).
- **NASA 2D wall-mounted hump:** NASA TMR (grids + Greenblatt experiment) / closure-challenge.
- **2D bump-in-channel; airfoils (NACA 0012/4412):** NASA TMR (+ KTH for the 4412 wing DNS).
- **Isotropic / homogeneous turbulence:** JHTDB.
- **Case NOT in the catalog:** go to the case's key papers / benchmark workshop, then knowledge — but always FETCH + CITE a real machine-readable file (list the source first; never invent a filename).

---

# SECTION A — the curated trusted-source ladder (acquire machine-readable, cite verbatim)

**HARD RULE: the reference must be a real, fetched, machine-readable file whose Re + geometry MATCH the
run.** Walk the ladder top-down; take the highest-trust source that ships (or lets you derive) the QoI
as numbers. Record the **real** URL/DOI now — it goes in the report verbatim and is NEVER invented.

### Periodic hill — Cf / Cp / mean-U vs DNS/LES

1. **KKW DNS — periodic-hill bottom-wall c_f and c_p (Re=5600), the PRIMARY for Cf, Cp and reattachment.**
   **Cite:** *Krank, Kronbichler & Wall (2018), Flow, Turbulence and Combustion 101:521–551, DOI
   10.1007/s10494-018-9941-3*; dataset DOI 10.14459/2018mp1415670 (TUM mediaTUM). It ships the wall c_f/c_p as a
   file, so nothing is derived: fetch it (Procedure step 3), re-read its own header (the normalization and its bulk
   velocity, the x/H origin, its separation and reattachment anchors), write it as the reference curve with
   `postprocess_lib.py wall_table` (the numbers as shipped) and normalize the model curves the same way
   (`cfd-examples/cases/periodic_hill_re5600_sa/reference/KKW_DNS_Re5600_cf.md` records how the validated run did
   it). Compare reattachment Cf = 0 crossing to Cf = 0 crossing. If it cannot be fetched, this rung FAILS → go to
   rung 2.

2. **para-database — periodic-hill DNS (Re=5600): the PRIMARY for mean U, Reynolds stresses and the parameterized
   hills (α ≠ 1); for Cf, the fallback when rung 1 cannot be fetched or does not cover the geometry.**
   `https://github.com/xiaoh/para-database-for-PIML` → `pehill-5-cases-DNS/case_1p0/` (α=1.0 is the
   standard hill). **Cite:** *Xiao, Wu, Laizet, Duan, "Flows over periodic hills of parameterized
   geometries: a dataset for data-driven turbulence modeling from direct simulations," Computers &
   Fluids 200:104431 (2020), DOI 10.1016/j.compfluid.2020.104431.* This is the SAME repo whose
   `pehill-5-cases-OpenFOAM/case_1p0` mesh `../cfd-initial-mesh` already acquires on Perlmutter — so the
   DNS and the RANS mesh are consistent by construction (α=1.0, Re=5600).
   ⚠️ **Provenance caveat (VERIFIED against the repo):** this DNS ships **mean fields** (mean U, mean p,
   Reynolds stresses) as `.vtr`/`.dat`, **NOT a pre-tabulated Cf column.** Two admissible moves:
   - **(i)** If a wall `Cf`/`tau_w` line file is present in the case, use it directly (confirm by
     listing the case dir first — do not assume a filename).
   - **(ii)** Otherwise **DERIVE** Cf from the DNS mean field at the wall (Section B, "derive from a
     mean field") with the cited formula — this is a *derivation from real fetched data*, which is
     allowed; **eyeballing a printed Cf plot is NOT.** ⚠️ **The derive MUST use the wall-NORMAL gradient
     along the curved wall (`τ_w = ν · ∂U_t/∂n` on the true local normal `n̂`), NOT a vertical/global-axis
     `dU/dy` FD — that collapses to ~0 on the sloped hill faces (the DNS bug: 206/512 points exactly
     0.0). Use the SAME declared normalization as the CFD QoI (kinematic; see `cfd-postprocess`'s one-rule),
     and run `gate.sh qoicheck` on the derived reference CSV — a degenerate/all-zero series FAILs.** A Cf
     derived this way came out ≈10% short of the published reattachment, and its magnitude is stencil-sensitive
     (`cfd-examples/references/periodic_hill.md`): run `postprocess_lib.py sensitivity derive_cf …` and label the
     curve derived and unverified in the report. If neither the wall data nor the near-wall mean field can be
     fetched, this rung FAILS → go to rung 3.

3. **ERCOFTAC KBwiki UFR 3-30 — Breuer et al. LES (Re=10595, and the well-known Re=5600 study).**
   `https://www.kbwiki.ercoftac.org/w/index.php/Abstr:2D_Periodic_Hill_Flow` (→ `UFR_3-30_Test_Case`
   / `UFR_3-30_Evaluation` for the data pages). **Cite:** *Breuer, Peller, Rapp, Manhart, "Flow over
   periodic hills — Numerical and experimental study in a wide range of Reynolds numbers," Computers &
   Fluids 38(2):433-457 (2009), DOI 10.1016/j.compfluid.2008.05.002.* Breuer's dataset is the classic
   machine-readable Cf-on-the-lower-wall source. ⚠️ **Re gate:** Breuer's tabulated Cf is at
   **Re=10595** (and other Re), **not Re=5600** — for a Re=5600 run this is a *cross-check / secondary*
   curve that must be **labeled with its own Re**, NOT presented as the Re=5600 reference. Never relabel
   a Re=10595 curve as Re=5600.

4. **MIT closure-challenge benchmark** — `https://github.com/rmcconke/closure-challenge-benchmark`.
   ⚠️ **VERIFIED (do not over-trust the older `../cfd-initial-mesh` note):** its periodic-hill entries
   (PHLL) point back to the **para-database** for the Re=5600 parametric DNS (rung 2), and its own
   *ready* wall-shear file (`data/CBFS/postProcessing/wallShearStress/.../wallShearStress.dat`) is the
   **curved backward-facing step, NOT the periodic hill.** Use this repo for the CBFS/duct/NASA-hump
   cases it actually ships; for the Re=5600 *hill* Cf it is a pointer to rung 2, not an independent source.

5. **Journal supplementary data / author data pages** for the exact case (a paper's supplementary CSV,
   an author's institutional data page). Admissible only if it is a **stable, citable** machine-readable
   file (DOI or a permanent institutional URL) — cite it verbatim. A random blog/forum table is NOT
   trusted.

6. **Else FAIL** (`status: failed / NEEDS_INFO`, write `reference_acquire_failed.json` with the QoI, Re,
   and every URL tried + its error). A reference that cannot be fetched or derived from real data is
   **never** replaced by an invented, digitized-by-eye, or hard-coded curve.

### Other canonical cases (same ladder shape — pick the source that MATCHES Re + geometry)
- **NASA-TMR cases** (flat plate, 2D bump, NASA hump, airfoils): `https://tmbwg.github.io/turbmodels/`
  (**moved from `turbmodels.larc.nasa.gov` ~Feb 2026; old URL redirects**) ships the reference Cf/Cp
  tables alongside the grids — the *same* source `../cfd-initial-mesh` uses. See the A0 catalog.
- **Backward-facing step**: MIT closure-challenge (CBFS) `wallShearStress.dat`, or the cited experiment
  (e.g. Driver & Seegmiller) — match the step height + Re.
- **Plane channel / TBL**: DNS databases (e.g. the Moser/Kim/Mansour or Lee & Moser channel data),
  cited to the paper + Re_tau.

**Record the real source now.** A reference reported without a verbatim citation (URL/DOI + author/year)
is **incomplete** and must not be handed downstream.

---

# SECTION B — normalize the reference to the run's EXACT non-dimensional QoI (cited formula)

A reference is only comparable if it is the **same quantity on the same axes** as the RANS output. Do
the normalization on Perlmutter (short `python3` step via a `hpc_write_file`d script), citing
the formula in the report. Two paths depending on what rung A returned:

### B1 — the source already tabulates the QoI (ideal)
If rung A returned a real `x/h, Cf` (or `x, Cp`, or `y/h, U/Ub`) table, verify its **axis convention +
normalization matches the run**:
- **x-axis:** the periodic-hill lower wall is conventionally `x/h ∈ [0, 9]` (domain `≈ 9h`). Confirm the
  reference x is in `x/h`, not raw meters — rescale by `h` if needed.
- **Cf scale:** confirm the reference Cf uses the SAME reference velocity as the run. The periodic-hill
  convention is the **bulk velocity through the crest plane** (the KKW header's u_b). A `meanVelocityForce`
  `Ubar` is a volume average, NOT that velocity (the validated template drives `Ubar = 0.7210180` for a crest
  u_b ≈ 1.0): measure u_b at the crest (a surface-average function object) and normalize by it — the convention
  `cfd-postprocess-lib` owns. If the reference used a different `U_ref`, rescale: `Cf_run = Cf_ref *
  (U_ref_of_reference / U_ref_of_run)^2`. Mismatched `U_ref` is the silent Cf bug — check it explicitly.

### B2 — derive a wall quantity from a raw DNS/LES MEAN FIELD (general method + one tested example)

**FIRST: derivation is the EXCEPTION, not the rule.** Most canonical cases ship the wall quantity
**directly** — NASA-TMR (flat plate, 2D bump, NASA hump, NACA 0012/4412, backward-facing step) tabulates
`Cf`/`Cp` alongside the grids; closure-challenge ships ready wall-shear files (CBFS, duct, hump);
experiments report `Cf`/`Cp` tables. If a direct table exists (§B1), USE IT — do NOT derive. You derive
ONLY when the trusted source ships raw fields but not the wall quantity (the **para-database's periodic-hill
mean fields**, used for the parameterized hills or when the KKW wall file cannot be fetched, are the notable case).

**The general method (geometry-agnostic — works for ANY wall: BFS floor/step, airfoil surface, hump,
hill, channel):** `Cf = 2·ν·(dU_t/dn)|wall / Ubar²`, i.e. the **wall-NORMAL** velocity gradient projected
on the **local wall tangent** — never a global-axis `dU/dy` (that collapses to ~0 wherever the wall is
inclined: the 26%-zeros bug). Three case-specific pieces you MUST adapt per geometry/dataset,
always by INSPECTING the file first (columns, grid type, where the wall is) — never assume a layout:
1. **Parse** the field (structured/unstructured, Cartesian/body-fitted, .dat/.vtr/plot3d).
2. **Locate the wall** (periodic hill: masked→fluid transition; BFS: the step face + floor; airfoil: the
   body surface; hump: the bump) and its near-wall fluid points.
3. **Local tangent/normal** from the wall geometry, then project `U_t` and fit `dU_t/dn`.

**The tested WORKED EXAMPLE below is for the para-database periodic-hill format** (structured Cartesian
`x y U V <uv> <uu>`, hill masked = 0), validated against the real Re=5600 mean field (full near-wall
coverage, 0 exact-zeros, a robust `Cf=0` reattachment crossing, passes `gate.sh qoicheck`). The concrete
validated fixture numbers (points, reattachment, |Cf|max) live in ONE place —
`cfd-examples/references/periodic_hill.md` — re-verify them at run time; never grade a run against them.
⚠️ The derived **Cf MAGNITUDE is stencil-sensitive and may be UNDER-RESOLVED** — a coarse near-wall
gradient under-estimates it (in one case the derived DNS Cf came out ~4× too weak): TRUST the
crossing/reattachment, but treat the derived MAGNITUDE as provisional and test its sensitivity to the
near-wall point count. For a DIFFERENT case,
keep the wall-normal PRINCIPLE and the `gate.sh qoicheck` finish, but rewrite steps 1–3 for that
dataset. Fetch the field first (`curl` the source's raw file), run on the login node; adapt `Re`/`Ubar`:

```python
#!/usr/bin/env python3   # derive_cf_dns.py  <mean_field.dat> <out.csv> <Re> <Ubar>
import sys, numpy as np
src=sys.argv[1]; out=sys.argv[2]; Re=float(sys.argv[3]); Ubar=float(sys.argv[4]); h=1.0; nu=Ubar*h/Re
d=np.loadtxt(src)
y0=d[0,1]; nx=int(np.argmax(d[:,1]!=y0)) or int(np.sqrt(len(d))); ny=len(d)//nx   # x is the fast index
D=d[:nx*ny].reshape(ny,nx,d.shape[1]); x=D[0,:,0]; y=D[:,0,1]; U=D[:,:,2]; V=D[:,:,3]
fluid=(np.abs(U)>1e-9)|(np.abs(V)>1e-9)             # masked hill + no-slip wall are exactly 0
iw=np.argmax(fluid,axis=0)
ywall=np.array([y[iw[j]-1] if iw[j]>0 else y[0] for j in range(nx)])
dydx=np.gradient(ywall,x); cos=1/np.sqrt(1+dydx**2); sin=dydx*cos      # downstream(+x) tangent (cos,sin)
NP=4; cf=np.full(nx,np.nan)
for j in range(nx):
    i0=iw[j]
    if i0<1 or i0+NP>=ny: continue
    n =(y[i0:i0+NP]-ywall[j])*cos[j]                # wall-NORMAL distance (NOT vertical dy)
    Ut=U[i0:i0+NP,j]*cos[j]+V[i0:i0+NP,j]*sin[j]    # wall-TANGENTIAL velocity
    g =np.sum(n*Ut)/np.sum(n*n)                     # dU_t/dn via fit through origin
    cf[j]=2*nu*g/Ubar**2                            # Cf = 2*nu*(dU_t/dn)/Ubar^2  (kinematic)
m=~np.isnan(cf); xs,cs=x[m],cf[m]; o=np.argsort(xs)
np.savetxt(out,np.c_[xs[o],cs[o]],delimiter=",",comments="# ",
  header="Cf lower wall - DNS Re=%g derived from mean field (para-database)\n"
         "Convention: Cf=2*nu*(dU_t/dn)/Ubar^2, WALL-NORMAL gradient on local tangent, kinematic, Ubar=%g nu=%.4e\n"
         "x_over_h,Cf"%(Re,Ubar,nu))
print("wrote %s: %d pts, |Cf|max=%.3e, %d exact-zeros"%(out,m.sum(),np.max(np.abs(cs)),int((cs==0).sum())))
```
**Why it works (and the naive version doesn't):** it finds the wall per x from the masked→fluid
transition, builds the **local wall tangent** from `dy_wall/dx`, projects velocity onto it (`U_t`), and
takes the gradient along the **wall-normal** distance — so it stays correct on the ~58° hill faces where
a vertical FD collapses. **After running it, `gate.sh qoicheck <out.csv> cf`** — a degenerate result
(the old bug) FAILs and you must fix the derivation, never ship it. Adapt the grid detection / column
order for a different dataset by inspecting the file first (list columns/shape) — do NOT assume this
exact layout for a non-para-database source. This is a derivation from real fetched data (cite the file
+ formula); eyeballing a plotted curve is still forbidden.

### B2b — sample a DIRECT field quantity from the DNS mean field (mean-U, Reynolds stresses, TKE — the ROBUST path)
For everything the DNS **ships directly** (registry rows: mean-velocity profile, Reynolds stresses, TKE)
there is **no wall-normal-gradient fragility** — you just read the field at the requested locations. This
is why these validations are more trustworthy than a derived Cf; **prefer them when the task allows.**
- **Mean-velocity profile ⟨U⟩:** at each requested x-station, sample the DNS mean-U field along a
  wall-normal (or vertical) line → `(y/h, U/Ubar)`. Same `Ubar` the run uses; state `y/h` vs `y+`.
- **Reynolds stresses ⟨u'u'⟩,⟨u'v'⟩,⟨v'v'⟩,⟨w'w'⟩:** read the shipped stress components at the stations →
  `(y/h, <u'v'>/Ubar²)` etc. **Do NOT flip the sign** — `⟨u'v'⟩<0` in a boundary layer is correct physics
  (it is the archetype the qoicheck's exact-zero rule must NOT over-flag). Normalize by the SAME `Ubar²`
  (or `u_τ²`, state which) as the model side.
- **TKE k:** if not shipped, compute `k = ½(⟨u'u'⟩+⟨v'v'⟩+⟨w'w'⟩)` from the shipped stresses; normalize as
  above. A **negative** k is unphysical → the field or the derivation is wrong (report, never clamp).
- **Provenance:** record the source field file + the exact stations + the normalization. This is a *direct
  read of real fetched data* — the most defensible reference kind.

### B2c — Cp and force/moment coefficients (mostly direct scalars/curves — cite, don't derive-by-eye)
- **Cp:** if the DNS/exp tabulates wall Cp, take it directly (verify the `Uref`/`pInf` datum matches the
  run). If only mean-p is shipped, read wall `p` and apply `Cp=(p−pInf)/(0.5ρUref²)` — a formula, no
  gradient, so robust. Sign is the textbook sign(p−pInf); the aero "−Cp up" is a *plot-axis* choice only.
- **Cd/Cl/Cm:** these are usually a **handful of cited scalars** in the reference paper/NASA-TMR table, not
  a curve — record them verbatim with the source. Match the reference's `Aref`/span/`Uref` convention to
  the run's `forceCoeffs` setup (cfd-postprocess B4) or the numbers are silently off.

### B3 — sanity checks before handing over (catch a normalization bug, never fake a fix)
Apply the **quantity's own degeneracy signature from the registry** (top of skill) + `gate.sh qoicheck`.
The bullets below are the **Cf instance**; for a profile check monotone/BL-shape, for ⟨u'v'⟩ expect a
signed peak (do NOT flag the sign), for Cp check the datum, for a force check magnitude+sign.
- **x-range** covers the lower wall `[0, ~9] x/h`; **sign** of Cf goes negative in the recirculation
  region behind the crest and back positive after reattachment (a Cf that never changes sign on a
  separated hill flow is a red flag — report it, do not smooth it away).
- **magnitude** is physically plausible (hill-flow lower-wall `Cf ~ O(1e-2)` to small negative) — but
  never *adjust* a reference number to look right; if it looks wrong, report the discrepancy and the
  source, and let the cosolver judge.
- **point count** is enough to draw a curve (≥ ~20 points along the wall); fewer ⇒ say so.

Never silently reshape, interpolate onto the RANS mesh, or "clean up" the reference beyond the cited
normalization. `../cfd-viz` overlays it as-is; `../cfd-stats` interpolates for the RMSE, citing that it did.

---

## Procedure (end to end)
1. **Resolve inputs** (case, QoI, Re, normalization scales) from the task + the run's case dict
   (`slurm_command("cat $SCRATCH/<case>/constant/physicalProperties")` for `nu`; `U_ref` measured in the run
   where the reference defines it, B1 — never the `meanVelocityForce` `Ubar`; `h` from the geometry). Missing +
   undeducible → **NEEDS_INFO**.
2. **Pick the rung** (Section A) that MATCHES Re + geometry + QoI; record the URL/DOI verbatim.
3. **Fetch on the login node** (`command -v curl` first; login node has internet — mirror
   `../cfd-initial-mesh`'s curl recipe). Rung 1, the KKW wall file: its DOI opens a landing page (HTML), never the
   data, so fetch from the dataset's data share. It serves one zip holding a zip per Re_H (5600 and 10595), each
   with its checksum:
   ```bash
   D=$SCRATCH/reference/periodicHill_KKW; mkdir -p "$D"; cd "$D"
   curl -fsSL -o m1415670.zip https://dataserv.ub.tum.de/index.php/s/m1415670/download
   python3 -m zipfile -e m1415670.zip .    # m1415670/KKW_DNS_Periodic_Hill_Re{5600,10595}.zip + .sha512
   (cd m1415670 && sha512sum -c KKW_DNS_Periodic_Hill_Re5600.sha512) || exit 4
   python3 -m zipfile -e m1415670/KKW_DNS_Periodic_Hill_Re5600.zip .
   F=KKW_DNS_Periodic_Hill_Re5600/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat
   head -55 "$F"    # its header: Re_H, the c_f and c_p definitions, x/H = 0 at the crest, the sep/reatt anchors
   python3 <STUDY_ROOT>/tools/postprocess_lib.py wall_table "$F" Cf 5600 kkw_cf_bottom.csv
   ```
   `wall_table` writes the shipped c_f column, found by name, with the declared header the model curves carry, and
   prints its reattachment (the header's 5.04 ± 0.09). It refuses a table whose header states another Re, and an
   HTML page saved as the file. `Cp` in place of `Cf` takes the c_p column. The manifest's reference `cf_csv` is
   that CSV; the citation is the paper and the dataset DOI. Rung 2, the para-database mean fields:
   ```bash
   BASE=https://raw.githubusercontent.com/xiaoh/para-database-for-PIML/master/pehill-5-cases-DNS/case_1p0
   D=$SCRATCH/reference/periodicHill_Re5600; mkdir -p "$D"; cd "$D"
   command -v curl >/dev/null || { echo "MISSING curl"; exit 3; }
   curl -fsSL -o listing.txt "https://api.github.com/repos/xiaoh/para-database-for-PIML/contents/pehill-5-cases-DNS/case_1p0"
   # fetch the actual mean-field / wall data files this case ships (read listing.txt first — do NOT
   # assume a filename); e.g. the mean-field .vtr/.dat, then derive Cf per Section B2.
   ls -l "$D"   # VERIFY the file(s) landed and are non-empty before proceeding
   ```
   **VERIFY it landed** (`ls -l`, non-empty) before anything else. If the fetch genuinely fails
   (`ls` shows nothing), drop to the next rung; if ALL rungs fail, **STOP** (`reference_acquire_failed.json`).
4. **Normalize** (Section B) with a short `hpc_write_file`d `python3` script → a cited
   `$D/reference_<qoi>.csv` (e.g. `x_over_h,Cf`). Cite the source file + formula in a header comment.
5. **Sanity-check** (B3); flag anything odd honestly (never adjust the numbers).
6. **Report** (below) and hand the CSV path back — do NOT plot, do NOT compute the RMSE, do NOT chain.

## Report (return TEXT to the cosolver — do NOT post to GitHub, do NOT chain)
Return a concise report containing:
- `status`: `acquired` | `derived` (from a real fetched field, with the formula) | `failed` | `NEEDS_INFO`
- **QoI + case + Re** it is a reference for (Re gate satisfied: the reference Re MATCHES the run).
- **SOURCE — cited verbatim, never invented:** URL/DOI + author/year (e.g. *Xiao et al., Comput. Fluids
  200:104431, 2020*; or *Breuer et al., Comput. Fluids 38:433-457, 2009* WITH its Re label).
- **Provenance:** `acquired tabulated` (which file) OR `derived from DNS mean field` (which field file +
  the cited `Cf = tau_w/(0.5*rho*U_ref^2)` formula) OR `FAILED` (+ the `reference_acquire_failed.json`).
- **Normalization used:** the `U_ref` and how it was measured, `rho`, `h` and the axis convention (`x/h`), so the
  overlay is apples-to-apples; note any rescale applied and why.
- **Reference file path** on `$SCRATCH` (`$D/reference_<qoi>.csv`) + its point count.
- If **no trusted machine-readable source could be fetched or derived:** say so explicitly and return
  `status: failed / NEEDS_INFO` with every URL tried. **Never** present an eyeballed, digitized, or
  hard-coded curve as a reference.

Do NOT auto-invoke `../cfd-viz`, `../cfd-stats`, or `../cfd-stats` — the cosolver decides what runs next.

## Anti-hallucination + honesty rules (verbatim — non-negotiable)
- **Acquire machine-readable → derive from machine-readable → else FAIL.** A reference you cannot fetch
  as a real file, or derive from a real fetched DNS/LES field with a cited formula, is a **FAIL**. There
  is **no** admissible "digitize the plot by eye", "read the value off the figure", or "hard-code a
  plausible array" path — those are fabrication, full stop (this is the gap).
- **Never invent data / sources / citations.** The URL/DOI + author/year is fetched and cited verbatim.
  Never fabricate a reference value, a citation, a DOI, or a point that is not in (or derived from) the
  real fetched file. If it can't be obtained, write `reference_acquire_failed.json` — never a fake number.
- **Re + geometry must MATCH.** A Re=10595 LES curve is NOT the Re=5600 reference; the α=1.0 hill DNS is
  not a different-α case. If only a different-Re/geometry source exists, hand it back **clearly labeled
  with its own Re/geometry as a secondary cross-check**, and say the exact-match reference was not found
  — never silently relabel it.
- **Same quantity, same axes.** Normalize with the run's OWN measured `U_ref` (B1; never the forcing `Ubar`),
  `rho` and `h`, and the cited formula `Cf = tau_w/(0.5*rho*U_ref^2)`; an axis or `U_ref` mismatch is a silent
  error — check it, don't hide it.
- **Login-node curl only for fetching; `hpc_download_file`/`upload_file` CANNOT fetch a URL.**
  Verify `command -v curl`/`python3` at runtime; redirect the benign cray-mpich reload notice.
- **Never edit files outside `$SCRATCH/reference/...`**, never hand-write a NERSC path with local
  `file_editor`/`terminal`, never touch the case's `polyMesh` or fields — this skill only writes the
  reference CSV + its fetch/normalize scripts.
- **Honest status.** A failed fetch, an empty file, or a normalization that can't be justified is NOT a
  reference — report it, never claim `acquired` over a missing/fabricated curve.

## Stateless re-entry
If a Slurm/login step was involved, return any `job_id` and support "collect the reference for job
`<id>`": re-attach via `slurm_command` (re-`ls` the `$SCRATCH/reference/...` dir, re-read the
CSV), then produce the report. Continuity is the fetched CSV path + the GitHub issue — never an on-disk
`state.json`/checkpoint.

## Cross-links
- your cfd_analyst operating contract (system prompt) — the canonical operating contract.
- `../cfd-initial-mesh/SKILL.md` — the SAME login-node-curl fetch mechanics (and often the SAME repo:
  the para-database ships both the RANS *mesh* and the DNS *reference*); acquire the mesh there, the
  reference here.
- `../cfd-viz/SKILL.md` — overlays this cited reference CSV as the comparison series (it must NOT draw a
  reference line without a CSV from here; that is this skill's "never fabricate" rule enforced upstream).
- `../cfd-stats/SKILL.md` — compute the Cf RMSE / ratio of each RANS model
  vs this reference (they consume the CSV + cite it; they do not acquire it).
- `../cfd-convergence/SKILL.md` — a converged QoI that disagrees with THIS reference is a
  model/mesh-fidelity finding to flag to the cosolver, not something more iterations fix.

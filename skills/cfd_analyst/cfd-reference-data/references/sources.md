# cfd-reference-data reference: trusted portals and where to look first

Open this before you pick a rung (SKILL.md Section A). A portal is the entry point, not a filename: list the real
files first. Portals move (NASA TMR did, about Feb 2026): re-verify a URL that fails.

## The catalog — curated trusted portals
> **Discover-don't-guess** (the discipline the worker applies to its OpenFOAM look-ups): a portal/repo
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

### Other canonical cases (same ladder shape — pick the source that MATCHES Re + geometry)
- **NASA-TMR cases** (flat plate, 2D bump, NASA hump, airfoils): `https://tmbwg.github.io/turbmodels/`
  (**moved from `turbmodels.larc.nasa.gov` ~Feb 2026; old URL redirects**) ships the reference Cf/Cp
  tables alongside the grids — the *same* source the worker's mesh acquisition uses. See the catalog above.
- **Backward-facing step**: MIT closure-challenge (CBFS) `wallShearStress.dat`, or the cited experiment
  (e.g. Driver & Seegmiller) — match the step height + Re.
- **Plane channel / TBL**: DNS databases (e.g. the Moser/Kim/Mansour or Lee & Moser channel data),
  cited to the paper + Re_tau.

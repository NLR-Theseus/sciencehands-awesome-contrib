# cfd-reference-data reference: the periodic-hill ladder and its fetch recipes

Open this for a periodic-hill reference (Re=5600, or the parameterized hills). The ladder is SKILL.md Section A's
rule applied to this case; the fetch recipes follow it. Run them on a login node that reaches the internet.

### Periodic hill — Cf / Cp / mean-U vs DNS/LES

1. **KKW DNS — periodic-hill bottom-wall c_f and c_p (Re=5600), the PRIMARY for Cf, Cp and reattachment.**
   **Cite:** *Krank, Kronbichler & Wall (2018), Flow, Turbulence and Combustion 101:521–551, DOI
   10.1007/s10494-018-9941-3*; dataset DOI 10.14459/2018mp1415670 (TUM mediaTUM). It ships the wall c_f/c_p as a
   file, so nothing is derived: fetch it (the recipe below), re-read its own header (the normalization and its bulk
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
   `pehill-5-cases-OpenFOAM/case_1p0` mesh `cfd-initial-mesh` already acquires on the cluster — so the
   DNS and the RANS mesh are consistent by construction (α=1.0, Re=5600).
   ⚠️ **Provenance caveat (VERIFIED against the repo):** this DNS ships **mean fields** (mean U, mean p,
   Reynolds stresses) as `.vtr`/`.dat`, **NOT a pre-tabulated Cf column.** Two admissible moves:
   - **(i)** If a wall `Cf`/`tau_w` line file is present in the case, use it directly (confirm by
     listing the case dir first — do not assume a filename).
   - **(ii)** Otherwise **DERIVE** Cf from the DNS mean field at the wall (`derive-wall-quantity.md`
     beside this file) with the cited formula — this is a *derivation from real fetched data*, which is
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
   ⚠️ **VERIFIED (do not over-trust the older `cfd-initial-mesh` note):** its periodic-hill entries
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

## Fetch recipes (Procedure step 3)

   Rung 1, the KKW wall file: its DOI opens a landing page (HTML), never the
   data, so fetch from the dataset's data share. It serves one zip holding a zip per Re_H (5600 and 10595), each
   with its checksum:
   ```bash
   D=<STUDY_ROOT>/reference/periodicHill_KKW; mkdir -p "$D"; cd "$D"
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
   D=<STUDY_ROOT>/reference/periodicHill_Re5600; mkdir -p "$D"; cd "$D"
   command -v curl >/dev/null || { echo "MISSING curl"; exit 3; }
   curl -fsSL -o listing.txt "https://api.github.com/repos/xiaoh/para-database-for-PIML/contents/pehill-5-cases-DNS/case_1p0"
   # fetch the actual mean-field / wall data files this case ships (read listing.txt first — do NOT
   # assume a filename); e.g. the mean-field .vtr/.dat, then derive Cf per derive-wall-quantity.md.
   ls -l "$D"   # VERIFY the file(s) landed and are non-empty before proceeding
   ```
   **VERIFY it landed** (`ls -l`, non-empty) before anything else. If the fetch genuinely fails
   (`ls` shows nothing), drop to the next rung; if ALL rungs fail, **STOP** (`reference_acquire_failed.json`).

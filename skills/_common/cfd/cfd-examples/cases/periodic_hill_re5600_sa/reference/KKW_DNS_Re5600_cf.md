# Reference pointer — KKW DNS, periodic hill Re_H = 5600, bottom-wall c_f (NOT a copy of the data)

The DNS file is deliberately **not** copied into this template. Re-fetch it every run and re-read its own
header (the "recompute, never recall" rule of `cfd-reference-data` / `cfd-case-knowledge`).

| item | value |
|---|---|
| fetch (the DOI opens an HTML landing page) | `https://dataserv.ub.tum.de/index.php/s/m1415670/download` → `m1415670/KKW_DNS_Periodic_Hill_Re5600.zip` (check its `.sha512`) → `KKW_DNS_Periodic_Hill_Re5600/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat`; recipe: `cfd-reference-data/references/periodic-hill.md`, "Fetch recipes" |
| a mirror (one team's run repository; you may not be able to read it, and the data share above is the source) | `rabipathak9/sciencehands-cfd-demo` (branch `main`): `references/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat` |
| derived CSV used by the validated run | same repo, branch `sciencehands/issue-208-build-brand-periodic`: `cases/pehill_issue208_sa_calib/results/dns_cf_reference.csv` (578 rows, `x/H,Cf`, header declares `normalization=0.5*u_b^2; coordinate=x/H; sign=attached_positive`) |
| paper | Krank, Kronbichler & Wall (2018), *Flow, Turbulence and Combustion* 101:521–551, **DOI 10.1007/s10494-018-9941-3** |
| dataset DOI (as recorded in the validated run manifest) | 10.14459/2018mp1415670 (TUM mediaTUM) |
| Reynolds number | Re_H = u_b H / ν = 5600, u_b = bulk velocity at the hill-crest plane |
| normalization | c_f = τ_w / (½ ρ u_b²); c_p = (p − p_ref) / (½ ρ u_b²) |
| coordinate | x/H = 0 at the hill **crest**; one period Lx = 9H; wall = bottom (hill) wall |
| header-declared anchors (zero-crossing of c_f) | x_sep/H = 0.17; x_reatt/H = 5.04 ± 0.09 |

## How the validated run compared against it
- SA c_f was normalized by the **measured** crest-plane bulk velocity (`crestUb` surfaceFieldValue FO at x = 0.01,
  area-average of U at convergence: 0.99998742 fine / 1.000007 coarse), **not** by the forcing `Ubar = 0.7210180`
  (volume average). Both curves are therefore scaled by the same u_b definition the DNS header states.
- RMSE: common grid = the SA x/H stations (200 fine / 140 coarse), DNS linearly interpolated onto it
  (`scripts/compute_rmse.py` in the source case). Stock SA: 2.769225e-3 (fine), 2.736402e-3 (coarse).
- Reattachment/separation are compared **Cf = 0 crossing to Cf = 0 crossing** (same definition as the DNS header).
  Do not compare against the Breuer-LES streamline value (~5.09, tabulated at other Re) — see
  `cfd-examples/references/periodic_hill.md`.

## Known tooling note
The raw `.dat` comments with `%` and has three comma-separated columns (`x/H, c_f, c_p`), which the library's CSV
readers and `gate.sh refcheck` (it reads `#` lines) do not parse. `postprocess_lib.py wall_table <file> Cf 5600
<out.csv>` writes the c_f column with the declared header; `refcheck` on that CSV passes REFRE and REFCITE, and its
printed reattachment is 5.036 (the header's 5.04 ± 0.09).

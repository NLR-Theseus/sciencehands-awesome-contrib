# postprocess_lib.py — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

**What it is for:** extracting and checking quantities of interest: wall Cf / Cp, derived Cf from mean fields, reattachment, profiles, forces, stationarity, series checks and comparison plots.

## Command line: `python3 postprocess_lib.py <command> ...`

| Command | What it does |
|---|---|
| `extract_cf <wall_shear_sample> [Ubar=1.0] [out.csv]` | Cf along a wall from a wallShearStress sample |
| `extract_cp <wall_p_sample> [Ubar=1.0] [p_ref=0.0] [out.csv]` | Cp along a wall |
| `derive_cf <meanfield> <Re> <Ubar> <out.csv>` | Cf derived from a DNS/LES mean field |
| `reattach <cf.csv> [sep=0.5]` | reattachment / zero crossings of a Cf series |
| `sensitivity derive_cf <meanfield> <Re> <Ubar>` | how much the derived Cf depends on the near-wall stencil |
| `qoicheck <series.csv> [quantity=Cf]` | integrity check of one extracted series |
| `seriescheck <quantity> <a.csv> <b.csv> [...]` | conventions agree across series (header, normalisation) |
| `magnitude <a.csv> <b.csv> [...]` | magnitude advisory across curves |
| `plot_comparison <manifest.json> [out.png]` | comparison plot from the manifest |
| `plot_profiles <manifest.json> [out.png]` | profile plot from the manifest |
| `profile <field> <x_station> [col]` | sample a profile at one station |
| `reynolds <rms_field> <x_station> [component]` | Reynolds-stress profile at one station |
| `forces <forceCoeffs_dir> [coeff=Cd] [tol]` | force-coefficient summary |
| `stationary <forceCoeffs_dir|series.csv> [coeff_or_col=Cd] [tol]` | is an unsteady signal stationary |
| `selftest` | known-answer suite (no OpenFOAM, no cluster) |

## Common recipes

- **Cf on a wall:** `python3 postprocess_lib.py extract_cf <sample> <Ubar> cf.csv`, then `qoicheck cf.csv Cf`.
- **Compare curves fairly:** `seriescheck Cf model.csv reference.csv` before any RMSE.

## Functions by task (Python: `import postprocess_lib`)

### Wall quantities
- `extract_cf(wall_xy_path, Ubar=1.0)` — Signed Cf(x) from an OpenFOAM wall surface sample of `wallShearStress`.
- `extract_cp(wall_xy_path, Ubar=1.0, p_ref=0.0)` — Cp(x) at a wall from an OpenFOAM wall sample containing `p` (cols located BY HEADER).
- `derive_cf_from_meanfield(meanfield_path, Re, Ubar=1.0, h=1.0, n_pts=4)` — Derive Cf(x) at the lower wall from a STRUCTURED DNS/LES mean field (cols: x y U V ...).
- `derive_cp_from_meanfield(meanfield_path, Ubar=1.0, p_col=None, p_ref=0.0)` — Cp(x) at the lower wall from a structured mean field that HAS a pressure column. Cp=(p-p_ref)/(0.5*Ubar^2), IDENTITY sign (no reconciliation, unlike Cf). Samples the WALL pressure (first fluid cell pe
- `read_convention(csv_path)` — Parse the declared-convention header (the `# quantity=...; ...` line) into a dict. {} if absent.
- `recipe_sensitivity(compute, base_kwargs, sweep_param, sweep_values, reducers)` — Re-run an extraction under a SWEPT recipe knob and report how much each scalar QoI drifts.

### Derived quantities
- `all_crossings(x, cf)` — All zero-crossings as (x, direction) so a reattachment pick is auditable.
- `main_reattachment(x, cf, sep_hint=0.5)` — x_r = downstream end of the PRIMARY recirculation bubble (the one holding the most-negative Cf).
- `sample_profile(field_path, x_station, col=2, h=1.0, u_col=2)` — Wall-normal PROFILE of a directly-shipped quantity at an x-station, from a structured DNS/LES field (cols: x y <fields...>). Mean-U, Reynolds stresses (u'u', u'v', ...), TKE SHIP DIRECTLY, so SAMPLE t
- `extract_reynolds(rms_path, x_station, component='uu', col=None, h=1.0)` — Reynolds-stress PROFILE at an x-station from a DNS/LES rms field. DIRECT-SAMPLE path (DNS ships the stresses) — NEVER derive/gradient a stress, NEVER `mag()` a signed shear stress (u'v' is legitimatel
- `extract_forces(force_dir, coeff='Cd')` — Time-series (t, value) of a force COEFFICIENT (Cd/Cl/Cm/Cl(f)/Cl(r)) from an OpenFOAM-10 forceCoeffs FO.
- `forces_summary(t, v, tol=0.02)` — Reduce a force-coefficient series to a single reported value + honest mode. Steady => the converged last-window plateau; unsteady (oscillating) => the stationary time-average + amplitude (via assess_s
- `assess_stationarity(t, q, tol=0.02, required_precision=0.05, min_samples=50, min_window=40, period_hint=None)` — Decide whether an UNSTEADY QoI time-series (t,q) is STATISTICALLY STATIONARY, and time-average it with an honest, autocorrelation-corrected error bar. Deterministic (numpy only). The key discriminator

### Checks
- `qoicheck(x, cf, quantity='Cf')` — Return (ok, reasons[]). Quantity-GENERAL curve sanity: degeneracy + finiteness + smoothness for ANY quantity, with a per-quantity plausibility band and a SIGN structure only where the quantity's physi
- `seriescheck(csv_paths, quantity=None)` — Return (ok, reasons[]). A set of curves forms a valid OVERLAY series iff they share quantity/normalization/coordinate/origin/sign and Re (source MAY differ: RANS vs LES vs derived). Also flags a cross
- `magnitude_advisory(csv_paths, sibling_ratio=8.0, ref_ratio=3.0)` — Task-aware, RELATIVE magnitude sanity — NEVER an absolute threshold (independent runs can have ANY magnitude; only RATIOS between curves carry meaning, so generalization is preserved). Classifies each

### Output and plots
- `write_series_csv(out_path, x, y, quantity, normalization, coordinate, origin='declare', sign='identity', source='unknown', Re=None)` — Write a curve with a machine-readable declared-convention header, so seriescheck can compare it.
- `plot_comparison(manifest_path, out_path=None, quantity='Cf')` — Render THE comparison figure from the run MANIFEST — the single source of truth for WHICH curves belong. Reads ONLY the manifest's model `cf_csv` paths (exactly the task's models) + the reference `cf_
- `plot_profiles(manifest_path, out_path=None)` — Render a MULTI-STATION PROFILE comparison (velocity / Reynolds-stress / any wall-normal profile at several x-stations) from the run MANIFEST — the profile twin of plot_comparison, and the fix for the-

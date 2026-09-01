# FIXTURE (re-verify, NEVER an answer key): multi-zone / multi-variable Tecplot references

**Read this first.** Many trusted references (NASA TMR, ERCOFTAC, CFL3D/FUN3D exports) ship as **Tecplot**
files: a `VARIABLES = "col1","col2",…` header, then one or MORE `ZONE T="<label>"` blocks — **each ZONE is a
different condition** (angle of attack, x-station, Re). The general rule (case-free, in `cfd-reference-data`
and enforced by `gate.sh refcheck`) is: **inspect the header first; split by ZONE; take the ONE zone whose
label matches THIS run's condition; select columns by VARIABLE NAME (never position); never a cross-zone
global min/max/mean.** The two worked cases below are **regression fixtures** — they show WHAT the trap looks
like and let you check a method still reproduces a known read. They are **not** ground truth to grade a new
run against: re-fetch the source and re-verify the zone/columns/normalization every run.

## Case 1 — a multi-α airfoil Cp file (one file, several angles of attack)
Pattern: `VARIABLES = "x","cp"` then `ZONE T="alpha=0"`, `ZONE T="alpha=10"`, `ZONE T="alpha=15"` stacked in
one file. The suction-peak magnitude GROWS strongly with α, so a whole-file `min(cp)` returns the highest-α
zone's peak regardless of the run's α.
- The failure (observed): an **α=10** run read the whole file → `Cp_min ≈ −10.9` (that is the **α=15** zone);
  the true α=10 suction peak is `≈ −5.6`. The models were correct (`≈ −5.6`) but were reported as
  "under-predicting the peak by ~50%" — an **inverted conclusion** produced entirely by reading the wrong zone.
- The fix: `awk`/split on the `ZONE T="alpha=10"` marker → a single-zone file, THEN normalize/compare. The
  stagnation Cp is `+1` at ANY α, so a `+1` stagnation with a `2×`-too-deep peak is the tell you took the
  wrong-α zone, not a model error. (Numbers are this dataset's; re-verify against the source header.)

## Case 2 — a multi-station mixing-layer profile + a companion file in a DIFFERENT column order
Pattern: a CFL3D file `VARIABLES = "(U-U1)/dU","y/dw"` with `ZONE T="x = 200 mm"` / `650` / `950` (3 zones,
2 columns, velocity FIRST); and a companion **experiment** file
`VARIABLES = "X(mm)","Y(mm)","U(m/s)","Y/dw","(U-U1)/dU"` with **5** zones (`x = 1 / 50 / 200 / 650 / 950 mm`,
5 columns, normalized velocity LAST). Two traps at once:
- **Wrong zone:** the requested stations are 200/650/950, but the experiment file's FIRST zone is `x = 1 mm`
  (right at the splitter plate) — grabbing "the first zone" or a global read lands on the wrong station.
- **Wrong columns:** the two files order their columns differently, so a fixed column index swaps the U↔y axes
  or plots raw `U(m/s)` against a normalized `y`. Select `(U-U1)/dU` and `y/dw` **by NAME** in EACH file.
- Normalization: `y` is scaled by the **experimental** vorticity thickness δω per station (a per-station
  constant given in the file header), not a self-computed δω. Match each requested station to its ZONE by
  label in BOTH files.

## For a DIFFERENT multi-zone reference
Keep the PRINCIPLE (header-inspect → split by ZONE → match the run's condition by label → columns by NAME →
never cross-zone global). Rewrite the specific labels/columns for that file by inspecting its header first.
Record `reference.zone` + `reference.columns` in the manifest so the judge can confirm the selection matched
the condition. `gate.sh refcheck <ref> <Re>` FAILs a raw multi-ZONE file and lists its zones — extract the
one you need, then re-run it on the single-zone file.

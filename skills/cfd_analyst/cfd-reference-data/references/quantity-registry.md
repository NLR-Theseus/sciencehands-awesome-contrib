# cfd-reference-data reference: the full quantity registry

The compact registry in SKILL.md names each quantity's acquisition mode, normalization and degeneracy signature;
this is the full table with its examples column, and the two takeaways.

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
| **Wall y+ (mesh QC)** | first-cell wall units | any wall-bounded case | **Not usually a *validation* reference** — it is mesh adequacy (the worker's, `gate.sh yplus`). Only acquire an external y+ if the task explicitly compares mesh resolution. | dimensionless by definition | — (y+ ≥ 0 always) |

**Two takeaways that change how you work:**
1. **Prefer the DIRECT quantities.** If the task lets you validate on mean-U or Reynolds stresses (which the DNS ships directly), those references are far more trustworthy than a derived Cf. When the task *does* name Cf, derive it carefully (§B2) and **gate it** — but never let a fragile Cf derivation be the silent single point of failure when the same dataset hands you robust profiles for free.
2. **The degeneracy signature is quantity-specific.** A near-zero region is a BUG for Cf on an attached wall but PHYSICS for ⟨u'v'⟩ or Cp. Apply `gate.sh qoicheck` (catches all-zero/constant/NaN universally) AND the quantity's own signature from the table — do not flag a physically-signed reference as degenerate, and do not pass an all-zero one as valid.

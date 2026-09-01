---
name: cfd-stats
description: >
  Numerical convergence / QoI statistics AND per-quantity physical comparison metrics for a CFD
  validation study: residual-plateau + QoI-drift convergence checks (kept thresholds), a generic
  ratio/agreement score, and — Pattern 5 — the QUANTITY-SPECIFIC physical metric for whatever is
  being compared: skin-friction separation/reattachment via the MAIN Cf=0 crossing (not the windward
  secondary dip), Cp pressure-recovery/stagnation/min-Cp, mean-velocity + Reynolds-stress + TKE
  profile RMSE / normalized-L2 + peak magnitude & location, and force-coefficient percent-error. Data
  comes from the NERSC-read solver log / postProcessing tables + the reference CSV from
  cfd-reference-data. The analyst/cosolver uses this to answer "is it converged?", "report the
  residuals / drift", or "score quantity X (Cf/Cp/forces/Reynolds stress/profile) vs reference Y".
triggers: ["/cfd-stats", "residual plateau", "qoi drift", "converged?", "check convergence", "ratio metric", "reattachment length", "separation point", "pressure recovery", "profile rmse", "peak reynolds stress", "force error", "compare vs reference"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-stats  (adapted for ScienceHands)
version: 1.0.0
---
# cfd-stats — convergence & QoI statistics for one run

A reference book of small, well-tested numerical recipes. Each recipe is a self-contained
snippet the worker composes into a single Python script and runs **locally on the parsed text**
it has already pulled off NERSC. There is no framework code and no autonomy here: this skill is
consulted only when the delegated task asks for a convergence verdict or a QoI number.

## Operating rules (cfd_analyst)
See your cfd_analyst operating contract (system prompt). The rules most relevant here:
- **Issue-driven, never autonomous.** Run these recipes only when the delegated task asks for a
  convergence verdict or a QoI. Do NOT self-decide to score more quantities, sweep meshes, or
  invoke a downstream skill. If the task doesn't say which QoI / reference / threshold to use and
  it can't be read from the case, return **NEEDS_INFO** to the cosolver.
- **Data comes from the NERSC-read log/postProcessing of the ONE run.** You do not read local
  case files. Pull the text with the NERSC MCP —
  `nersc_slurm_command("tail -n +1 $SCRATCH/<case>/log.<solver>")` for the solver log,
  `nersc_slurm_command("cat $SCRATCH/<case>/postProcessing/<fo>/<time>/<file>")` for a
  function-object table — then feed that text to the snippet. (Execution / case generation are
  other skills' jobs; this one is pure post-hoc numerics.)
- **Report, don't publish.** Emit the small JSON result **into your text report** to the cosolver
  (numbers, units, `n_samples`, converged/not). You do NOT post to GitHub and NEVER auto-chain to
  viz / interpret / paper.
- **Single run or a defined array — same recipes.** For a Slurm array, run the same snippet per
  array task's log/postProcessing and tabulate; you do not launch new runs from a result here.
- **Honesty first.** A `FOAM FATAL ERROR`, a missing `End`, or `nan`/`inf` residuals is NOT a
  converged run — say so. Below-threshold `n_samples` ⇒ the result is invalid; write
  `<pattern>_failed.json` (or state the failure in the report), never a fake number.

## Overview
The convergence check for a delegated run is two passive numerical tests on data the run already
produced: **residual plateau** (steady / quasi-steady periodic) and **QoI drift** (was `endTime`
long enough). Both keep their original math and thresholds. Around them are a few equally passive
scoring recipes — a two-sided **ratio metric** and a **two-extractor agreement** smell test — for
when the task asks "how close is the measured QoI to the reference?". Every recipe returns a small
JSON dict with explicit units and an `n_samples` count so the cosolver can trust or reject it.

## When to Use This Skill
Use it when the **delegated task requires** a numerical verdict on the run you just executed:
- the task asks whether the run **converged / reached steady state** → Pattern 1 (residual plateau).
- the task asks whether **`endTime` was sufficient / the QoI is still drifting** → Pattern 2 (QoI drift).
- the task asks to **score a measured QoI against a task-supplied reference** (correlation, DNS
  table, prior value) → Pattern 3 (two-sided ratio) and, if two independent read-paths exist,
  Pattern 4 (agreement smell test).
- the task asks for the **physical comparison metric of a specific quantity** (reattachment length,
  pressure recovery, profile RMSE, peak Reynolds stress, force error) → **Pattern 5** — pick the
  quantity's sub-recipe (5a Cf-crossing / 5b Cp / 5c profile-norm / 5d force). This is the metric the
  cross-case validation deliverable reports.
- an array/sweep task asks for the **same statistic across all tasks** → run the relevant pattern
  per array task and tabulate.

Do NOT use it to decide *what to run next* or to grade cases the worker was not handed — depth and
next-experiment choice are the cosolver's call.

## Inputs (per pattern)
Each pattern declares its own inputs. Most take one of:
- The **text of `log.<solver>`** (obtained via `nersc_slurm_command` `tail`/`cat` on
  `$SCRATCH/<case>/log.<solver>`) for residual / time-series extraction.
- The **text of a `postProcessing/<functionObject>/<time>/<file>` table** (`nersc_slurm_command`
  `cat`) for a QoI history.
- A **task-supplied reference value** (`K_ref`, a DNS/correlation number) — cited from the real
  source in the task; never invented.

Write the log/table text the worker fetched into a scratch file, point the snippet at that file,
and run it with Bash. Emit the resulting JSON in your report.

## Procedure
1. Confirm the task actually asks for a convergence verdict or a QoI; if the QoI/reference/threshold
   is unspecified and unreadable, return **NEEDS_INFO** instead of guessing.
2. Fetch the needed text off NERSC with `nersc_slurm_command` (solver log tail/`cat`, or the
   `postProcessing` table `cat`) and save it to a scratch file.
3. Pick the matching pattern(s) below, drop the snippet into one Python script pointed at the
   scratch file, and run it with Bash. `numpy`/`scipy` are the only allowed imports.
4. Read the JSON out; if `n_samples` is below the pattern's threshold or the snippet raised
   `SystemExit`/`NaN`, treat the result as **invalid** (write `<pattern>_failed.json` / say so).
5. Fold the numbers (with units and `n_samples`) into your text report to the cosolver. Stop —
   do not decide a next run or call another skill.

---

## Pattern 1 — Residual plateau check (steady / quasi-steady)

**Use when:** the task asks whether the run reached steady-state (or quasi-steady periodicity for
a transient case).

**Source:** the solver log — lines like
`DILUPBiCGStab:  Solving for Ux, Initial residual = 0.0123, Final residual = 1.2e-9`.
Get it with `nersc_slurm_command("tail -n +1 $SCRATCH/<case>/log.<solver>")` and save to
`LOG_TXT` below.

**Snippet:**
```python
import re, json
from pathlib import Path

log = Path("<LOG_TXT>").read_text(errors="replace")   # NERSC-fetched log.<solver> text
fields = ["Ux", "Uy", "p", "k", "epsilon", "omega"]
hist = {f: [] for f in fields}
for line in log.splitlines():
    m = re.search(r"Solving for (\w+),.*Final residual = ([-+0-9.eE]+)", line)
    if m and m.group(1) in hist:
        hist[m.group(1)].append(float(m.group(2)))

# Plateau test: last 10% of samples have (max-min)/max < 5%
plateau = {}
for f, vals in hist.items():
    if len(vals) < 50:
        plateau[f] = {"converged": False, "reason": "too few samples", "n_samples": len(vals)}
        continue
    tail = vals[-max(50, len(vals)//10):]
    plateau[f] = {
        "converged": (max(tail) - min(tail)) / (max(tail) + 1e-30) < 0.05,
        "final": vals[-1],
        "tail_max": max(tail),
        "tail_min": min(tail),
        "n_samples": len(vals),
    }
print(json.dumps(plateau, indent=2))
```

**Threshold:** last-10% relative spread `< 5%` per field (the mesh-gate convention). Fewer than 50
samples ⇒ not enough to judge; report `converged: false, reason: too few samples`, not a fake pass.

---

## Pattern 2 — QoI drift check (transient cases)

**Use when:** the task asks whether `endTime` was sufficient — the last 10% of a QoI history
shouldn't drift more than tolerance.

**Source:** a QoI history — e.g. a `postProcessing/<fo>/<time>/<file>` table fetched with
`nersc_slurm_command("cat ...")`, or a two-column `t,q` extracted from the log.

**Snippet:**
```python
import numpy as np, json

t, q = np.loadtxt("<qoi_csv_or_table>", unpack=True)   # NERSC-fetched postProcessing text
N = len(t)
if N < 10:
    print(json.dumps({"converged": False, "reason": "too few samples", "n_samples": int(N)}))
    raise SystemExit
last_10 = q[int(0.9*N):]
drift = (last_10[-1] - last_10[0]) / (np.mean(np.abs(last_10)) + 1e-30)
print(json.dumps({"drift_last_10pct": float(drift),
                  "converged": abs(drift) < 0.05,
                  "n_samples": int(N)}))
```

**Threshold:** the AUTHORITATIVE convergence verdict is **`gate.sh converged`** — QoI-plateau last-5
drift **< 2%**. This Pattern-2 arithmetic is only a rough pre-check; NEVER grade convergence at a looser
5% — a 5% pass admits a 2–3% drift that `gate.sh converged` FAILs (the #100 k-ε case: real drift 2.24%).
Measure max−min over ≥5 samples (endpoints alone miss non-monotonic drift).

---

## Pattern 3 — Two-sided ratio metric (score a QoI vs a reference)

**Use when:** the task asks "how close is the measured QoI to the task-supplied reference?"
(e.g. a measured constant vs a correlation or DNS value).

**Form:**
```python
ratio   = q_pred / q_ref     # > 1 over-prediction; < 1 under-prediction
abs_err = abs(ratio - 1)     # 0 is perfect; standard ranking loss
```

**Reporting:** report **both** `mean_ratio` (so the reviewer sees the direction of bias) and
`mean_abs_ratio_error` (the loss to minimize). `q_ref` is the **real** task-supplied number, cited
from its source (correlation / DNS table / prior run) — never invented. A sub-1.10 `mean_ratio`
paired with a sub-0.20 `mean_abs_ratio_error` is typical of a well-tuned result.

---

## Pattern 4 — Two-extractor agreement (smell test)

**Use when:** the task's QoI can be read two independent ways and you want to catch a silent-zero
blind spot before trusting it.

**Recipe:**
1. Extractor-A reads via path A (e.g. `log.<solver>` text parsing).
2. Extractor-B reads via path B (e.g. a function-object `postProcessing` table).
3. If `|A - B| / max(|A|, |B|, ε) > tolerance` (default `0.5`), neither is trusted — the two must
   agree to within 50% relative error.

**Why the high tolerance:** A and B rarely agree better than ~10% in practice (different time
integration / averaging windows); a `0.5` gate catches gross blind-spots (one returns 0, the other
0.13) without flagging legitimate methodological differences.

```python
import json
A, B = <value_A>, <value_B>
denom = max(abs(A), abs(B), 1e-30)
rel = abs(A - B) / denom
print(json.dumps({"A": A, "B": B, "relative_disagreement": rel, "agreement_ok": rel < 0.5}))
```

---

## Pattern 5 — per-quantity PHYSICAL comparison metric (the quantity registry, on the metric side)

**Use when:** the task asks to compare a measured **wall/profile/integral quantity** against the
reference — and the *right* metric depends on WHICH quantity. Patterns 1–4 are quantity-agnostic
numerics; Pattern 5 is the physics. Match the quantity to its sub-recipe (mirror of the
`cfd-reference-data` quantity registry). Inputs: the model CSV(s) from `cfd-postprocess` + the
reference CSV from `cfd-reference-data`, both in the SAME declared normalization + coordinate.

### 5a — Cf → separation / reattachment: CALL the tested library (do NOT re-author the crossing logic)
Reattachment is the **separation-anchored** primary-bubble crossing: the FIRST neg→pos Cf crossing
downstream of the lee-side separation (crest ≈ `sep_hint`) — the physically-correct definition, robust
even when a later bubble happens to be wider, and NOT the windward-foot secondary crossing. There is ONE
canonical implementation — `cfd-postprocess-lib` — and every model AND the reference must use it, so the
numbers are uniform and comparable:
```bash
LIB=$(find /workspace/skills -name postprocess_lib.py | head -1)
python "$LIB" reattach <model_cf_csv> 0.5        # -> reatt=<x_r>  crossings=[(x,dir)...]
```
or in-process:
```python
import sys, numpy as np; sys.path.insert(0, "<dir containing postprocess_lib.py>")
import postprocess_lib as L
x, cf = np.loadtxt("<model_cf_csv>", delimiter=",", comments="#", unpack=True)
print("reatt =", L.main_reattachment(x, cf, sep_hint=0.5), " crossings =", L.all_crossings(x, cf))
```
Report `reatt` (x_r/h) AND `all_crossings` so a reviewer sees the pick is unambiguous. **The lesson from
#98:** the earlier wrong reattachments (6.97 for k-ε vs the correct 3.47) came from a hand-authored
EXTRACTION that misread the sampler columns — not from the crossing pick (on a correctly-extracted curve
widest-bubble and separation-anchored agree). So extract Cf AND compute reattachment with the SAME tested
library; do not hand-write either. (Our past per-model reattachments for this case are the regression
fixture in `cfd-examples/references/periodic_hill.md` — re-verify against the reference you fetch THIS
run; never grade a run against a recalled tuple.)
The yardstick is the reference YOU fetched THIS run and recomputed with the SAME tested library as the
models — NOT a recalled number. Same-case references legitimately disagree (often by more than the spread
between models; e.g. a wall-shear `Cf=0` reattachment vs a mean-dividing-streamline one are different
numbers), so there is no single ground-truth value to compare against. Whether a model over- OR
under-predicts the bubble is a FINDING to report, not a preconception (standard k-ε often UNDER-predicts
this bubble; SA over-predicts).

### 5b — Cp → pressure recovery, stagnation, min-Cp (identity sign; no crossing subtlety)
```python
Cp_min   = float(np.min(cp)); x_Cpmin = float(x[np.argmin(cp)])   # suction peak + location
Cp_stag  = float(np.max(cp))                                       # ~+1 at a true stagnation point
recovery = float(cp[-1] - Cp_min)                                  # pressure recovery downstream
```
Compare each to the reference; report min-Cp, its location, and the recovery. RMSE vs the reference
curve uses 5c.

### 5c — profile quantities (mean-U, Reynolds stresses, TKE) → RMSE / normalized-L2 + peak
The robust, direct quantities. Interpolate model + reference onto a common coordinate, then:
```python
from numpy import interp, trapz, sqrt
yc = np.union1d(y_model, y_ref)                       # common y/h (or y+)
qm = interp(yc, y_model, q_model); qr = interp(yc, y_ref, q_ref)
rmse   = float(sqrt(np.mean((qm - qr)**2)))
L2_rel = float(sqrt(trapz((qm-qr)**2, yc) / (trapz(qr**2, yc) + 1e-30)))  # normalized L2
peak_m = float(np.max(np.abs(qm))); y_peak_m = float(yc[np.argmax(np.abs(qm))])
peak_r = float(np.max(np.abs(qr))); y_peak_r = float(yc[np.argmax(np.abs(qr))])
```
Report `rmse`, `L2_rel`, and peak magnitude + location for both. **Never `mag()` a signed stress like
⟨u'v'⟩** — its sign carries the physics (do the RMSE on the signed values). For multi-station profiles,
tabulate per station.

### 5d — force / moment coefficients → percent error + sign
Scalars, not curves: `err_pct = 100*(Cd_pred - Cd_ref)/|Cd_ref|`; report Cd, Cl (and Cm) with sign.
A sign flip means a direction-vector/`CofR` mismatch upstream (cfd-postprocess B4), not a physics result.

**Extensible:** for a quantity not listed (a spectrum, a two-point correlation, pressure-strain), pick
the closest archetype — a *crossing/extent* metric (5a), an *extremum/recovery* metric (5b), a
*profile-norm* metric (5c), or a *scalar %-error* (5d) — and state which you used and why.

---

## Anti-patterns (do NOT use these)

General failure modes, kept verbatim from the source skill — each came from a real silent-zero
result. The fix is always the same: don't read fields that are constant by design or written sparsely.

- **Reading `0/<field>` and assuming it's the latest** — `0/` is the initial condition; read the
  largest non-zero time directory.
- **Cell-center finite-differencing for wall quantities** (e.g. `wallShearStress`) — accuracy is
  poor; use the corresponding `postProcessing` function-object output instead.
- **Reading any cumulative bookkeeping field as a per-step measurement** — the general principle:
  if a field's value at the final time equals its value at all preceding times, it's a cumulative
  count, not a state variable. Verify with a constant-field smell test (Pattern 4).

## Anti-hallucination (verbatim safety/honesty)
- Every pattern outputs numbers with **explicit units** and an `n_samples` count. If `n_samples` is
  below the pattern's threshold (typically 5, or 50 for the residual plateau), the result is
  **invalid** — do not rank or report it as a number.
- If a snippet raises `SystemExit` or returns `NaN`/`inf`, write a `<pattern>_failed.json` with the
  error message (or state the failure plainly in the report), **never a fake number**.
- A `FOAM FATAL ERROR`, a missing `End` line, or `nan`/`inf` residuals in the fetched log is **not**
  a converged run — report failure honestly regardless of what a plateau/drift number would say.
- Reference values (`q_ref`, DNS/correlation numbers) must be **cited from their real source** in
  the task. Never invent a reference, a constant, or a citation to make a ratio look good.
- For Pattern 4, `agreement_ok=false` ⇒ reject the QoI regardless of either extractor's internal
  confidence.

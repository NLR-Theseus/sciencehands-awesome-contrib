---
name: cfd-stats
description: >
  Use this when the analyst or the judge must answer "is it converged?" or score a quantity (Cf/Cp/forces/Reynolds
  stress/profile) against a reference in a CFD validation study: convergence / QoI statistics AND per-quantity
  physical comparison metrics: residual-plateau + QoI-drift convergence checks (kept thresholds), a generic
  ratio/agreement score, and — Pattern 5 — the QUANTITY-SPECIFIC physical metric for whatever is being compared:
  skin-friction separation/reattachment via the MAIN Cf=0 crossing (not the windward secondary dip), Cp
  pressure-recovery/stagnation/min-Cp, mean-velocity + Reynolds-stress + TKE profile RMSE / normalized-L2 + peak
  magnitude & location, and force-coefficient percent-error. Data comes from the solver log / postProcessing tables
  read from the cluster + the reference CSV from cfd-reference-data.
triggers: ["/cfd-stats", "residual plateau", "qoi drift", "converged?", "check convergence", "ratio metric", "separation point", "pressure recovery", "profile rmse", "peak reynolds stress", "force error", "compare vs reference"]
source: https://github.com/csml-rpi/AI-CFD-Scientist/tree/main/cfd-skills/cfd-stats  (adapted for ScienceHands)
version: 1.0.0
---
# cfd-stats — convergence & QoI statistics for one run

A reference book of small, well-tested numerical recipes. Each recipe is a self-contained
snippet you compose into a single Python script and run **locally on the parsed text**
you have already pulled off the cluster. There is no framework code and no autonomy here: this skill is
consulted only when the delegated task asks for a convergence verdict or a QoI number.

## Operating rules (cfd_analyst)
See your role's system prompt. The rules most relevant here:
- **Data is the ONE run's log/postProcessing text**, pulled with `slurm_command`, never local case files; this
  skill is pure post-hoc numerics.
- **A defined array:** run the same snippet per array task and tabulate; never launch new runs from a result here.

## Overview
Convergence is decided by two gates, `gate.sh residualfloor` and `gate.sh converged`, whose records sit in the
case (`verdict_residualfloor.json`, `verdict_converged.json`). The two passive tests here describe the data the run
already produced around them: the **residual tail** (Pattern 1) and the **QoI drift** (Pattern 2). Around them are a
few equally passive scoring recipes — a two-sided **ratio metric** and a **two-extractor agreement** smell test — for
when the task asks "how close is the measured QoI to the reference?". Every recipe returns a small
JSON dict with explicit units and an `n_samples` count so the cosolver can trust or reject it.
Patterns 1, 2 and 4 describe or smell-test the data. A comparison number the report states (Pattern 3, 5b–5d)
comes from the library or, where it has no primitive, from a script in `<STUDY_ROOT>/tools/` with a known-answer
test. Only the task's own quantity goes in the manifest's `objective` (`definition`, `recipe`: the novel-quantity
protocol, the analyst's NOVEL_QUANTITY, the judge's `cfd-adversarial-review` Step 3); any other number is reported
with the script's path and command, so the judge can recompute it.

## Inputs (per pattern)
Each pattern declares its own inputs. Most take one of:
- The **text of `log.<solver>`** (obtained via `slurm_command` `tail`/`cat` on
  `$SCRATCH/<case>/log.<solver>`) for residual / time-series extraction.
- The **text of a `postProcessing/<functionObject>/<time>/<file>` table** (`slurm_command`
  `cat`) for a QoI history.
- A **task-supplied reference value** (`K_ref`, a DNS/correlation number) — cited from the real
  source in the task; never invented.

Write the log/table text the worker fetched into a scratch file, point the snippet at that file,
and run it with Bash. Emit the resulting JSON in your report.

## Procedure
1. Confirm the task actually asks for a convergence verdict or a QoI; if the QoI/reference/threshold
   is unspecified and unreadable, return **NEEDS_INFO** instead of guessing.
2. Fetch the needed text off the cluster with `slurm_command` (solver log tail/`cat`, or the
   `postProcessing` table `cat`) and save it to a scratch file.
3. Pick the matching pattern(s) below, drop the snippet into one Python script pointed at the
   scratch file, and run it with Bash. `numpy`/`scipy` are the only allowed imports. A number the report states
   (Pattern 3, 5b–5d) runs instead as that script in `<STUDY_ROOT>/tools/` (Overview).
4. Read the JSON out; if `n_samples` is below the pattern's threshold or the snippet raised
   `SystemExit`/`NaN`, treat the result as **invalid** (write `<pattern>_failed.json` / say so).
5. Carry the numbers (with units and `n_samples`) back to the step that called this skill (the analyst's
   comparison, the judge's recompute) and go on there; deciding a next run is the lead's.

---

## Pattern 1 — Residual tail (steady / quasi-steady)

**Use when:** the task asks how each field's residual ended (flat, still falling, stuck). Whether the run reached
steady state is not this pattern's call: `gate.sh residualfloor` and `gate.sh converged` decide; read their
records in the case (`verdict_residualfloor.json`, `verdict_converged.json`).

**Source:** the solver log — lines like
`DILUPBiCGStab:  Solving for Ux, Initial residual = 0.0123, Final residual = 1.2e-9`.
Get it with `slurm_command("tail -n +1 $SCRATCH/<case>/log.<solver>")` and save to
`LOG_TXT` below.

**Snippet:**
```python
import re, json
from pathlib import Path

log = Path("<LOG_TXT>").read_text(errors="replace")   # cluster-fetched log.<solver> text
fields = ["Ux", "Uy", "Uz", "p", "p_rgh", "k", "epsilon", "omega", "nuTilda"]
hist = {f: [] for f in fields}
for line in log.splitlines():
    m = re.search(r"Solving for (\w+), Initial residual = ([-+0-9.eE]+)", line)   # the residual the gate reads
    if m and m.group(1) in hist:
        hist[m.group(1)].append(float(m.group(2)))

# Tail flatness: the last 10% of samples (at least 50) spread less than 5% of their max. A description of the
# tail, never a convergence verdict.
tails = {}
for f, vals in hist.items():
    if not vals:
        continue                                          # a field this solver does not solve
    if len(vals) < 50:
        tails[f] = {"tail_flat": None, "reason": "too few samples", "n_samples": len(vals)}
        continue
    tail = vals[-max(50, len(vals)//10):]
    spread = (max(tail) - min(tail)) / (max(tail) + 1e-30)
    tails[f] = {"tail_flat": spread < 0.05, "tail_rel_spread": spread, "final": vals[-1],
                "tail_max": max(tail), "tail_min": min(tail), "n_samples": len(vals)}
print(json.dumps({"residual_tails": tails,
                  "convergence": "not judged here: gate.sh residualfloor and gate.sh converged decide"}, indent=2))
```

**Reading it:** `tail_flat` is a last-10% relative spread `< 5%` per field (the mesh-gate convention). It describes
the tail and never decides convergence: a converged residual that is still falling has `tail_flat: false` (on a
pitzDaily run whose `residualfloor` passed, every field had). Fewer than 50 samples ⇒ `tail_flat: null, reason: too
few samples`, never a fake flat.

---

## Pattern 2 — QoI drift check (transient cases)

**Use when:** the task asks whether `endTime` was sufficient — the last 10% of a QoI history
shouldn't drift more than tolerance.

**Source:** a QoI history — e.g. a `postProcessing/<fo>/<time>/<file>` table fetched with
`slurm_command("cat ...")`, or a two-column `t,q` extracted from the log.

**Snippet:**
```python
import numpy as np, json

t, q = np.loadtxt("<qoi_csv_or_table>", unpack=True)   # cluster-fetched postProcessing text
tol = float("<the record's tolerance in percent>") / 100   # verdict_converged.json args[1], else the plan's qoi_tol
N = len(t)
if N < 10:
    print(json.dumps({"within_tol": None, "reason": "too few samples", "n_samples": int(N)}))
    raise SystemExit
last_10 = q[int(0.9*N):]
drift = (last_10[-1] - last_10[0]) / (np.mean(np.abs(last_10)) + 1e-30)
print(json.dumps({"drift_last_10pct": float(drift), "tol": tol,
                  "within_tol": bool(abs(drift) < tol),      # a pre-check; gate.sh converged decides
                  "n_samples": int(N)}))
```

**Threshold:** the AUTHORITATIVE convergence verdict is **`gate.sh converged`** on the named QoI table
(`gate.sh converged <case> <tol%> <window> <qoi_table> [<col>]`). Grade at the tolerance and window the record
names: the plan's `qoi_tol` and `window_M`, which the case's `verdict_converged.json` keeps in its `args` (the case,
the tolerance in percent, the window, the table). Never grade looser than that: against a 2 % record, a 5 % pass
admits a 2–3 % drift that `gate.sh converged` FAILs (the k-ε case: real drift 2.24 %). With no record, use the
plan's tolerance, and say which. This Pattern-2 arithmetic is only a rough pre-check. Measure max−min over ≥5
samples (endpoints alone miss non-monotonic drift).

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
`cfd-reference-data` quantity registry). Inputs: the model CSV(s) the manifest records (the worker's
`cf_csv`) + the reference CSV from `cfd-reference-data`, both in the SAME declared normalization + coordinate.

### 5a — Cf → separation / reattachment: CALL the tested library (do NOT re-author the crossing logic)
Reattachment is the downstream end of the **primary bubble, the one holding the deepest Cf**: the
library's `main_reattachment` finds the global Cf minimum and walks downstream to the first neg→pos
crossing. That is robust to a tiny early positive blip on the lee slope (which fools a "first crossing")
and to a windward-foot secondary crossing (which fools a "widest bubble"). It accepts `sep_hint` (the `0.5`
below) and ignores it; `all_crossings` lists every crossing so the pick is auditable. There is ONE
canonical implementation — `cfd-postprocess-lib` — and every model AND the reference must use it, so the
numbers are uniform and comparable:
```bash
LIB=<the cfd-postprocess-lib skill directory>/postprocess_lib.py   # the available-skills listing gives its path
python "$LIB" reattach <model_cf_csv> 0.5        # -> reatt=<x_r>  crossings=[(x,dir)...]
```
or in-process:
```python
import sys, numpy as np; sys.path.insert(0, "<dir containing postprocess_lib.py>")
import postprocess_lib as L
x, cf = np.loadtxt("<model_cf_csv>", delimiter=",", comments="#", unpack=True)
print("reatt =", L.main_reattachment(x, cf, sep_hint=0.5), " crossings =", L.all_crossings(x, cf))
```
Report `reatt` (x_r/h) AND `all_crossings` so a reviewer sees the pick is unambiguous. **The lesson:** the earlier wrong reattachments (6.97 for k-ε vs the correct 3.47) came from a hand-authored
EXTRACTION that misread the sampler columns — not from the crossing pick (on a correctly-extracted curve
the widest bubble and the deepest one agree). So extract Cf AND compute reattachment with the SAME tested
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
No library primitive: a `tools/` script under the protocol (Overview), from these definitions, run on the
models and the reference alike:
- min-Cp = min(Cp), and its x (the suction peak);
- stagnation Cp = max(Cp) (≈ +1 at a true stagnation point);
- recovery = Cp at the last station − min-Cp (the pressure recovery downstream).

Report min-Cp, its location and the recovery for each. RMSE vs the reference curve uses 5c.

### 5c — profile quantities (mean-U, Reynolds stresses, TKE) → RMSE / normalized-L2 + peak
The robust, direct quantities. No library primitive: a `tools/` script under the protocol (Overview), from
these definitions. Interpolate model and reference linearly onto the union of their coordinates (y/h or y+)
inside the range both cover, never extrapolated; then
- RMSE = sqrt(mean((q_model − q_ref)²));
- L2_rel = sqrt(∫(q_model − q_ref)² dy / ∫q_ref² dy) (trapezoid rule), the normalized L2;
- the peak |q| and its location, for each curve.

Report `rmse`, `L2_rel`, and peak magnitude + location for both. **Never `mag` a signed stress like
⟨u'v'⟩** — its sign carries the physics (do the RMSE on the signed values). For multi-station profiles,
tabulate per station.

### 5d — force / moment coefficients → percent error + sign
Scalars, not curves: the run's coefficients from `postprocess_lib.py forces`, then
err_pct = 100·(Cd_pred − Cd_ref)/|Cd_ref| in the protocol's script; report Cd, Cl (and Cm) with sign.
A sign flip means a direction-vector/`CofR` mismatch in the worker's `forceCoeffs` set-up (the worker's to
fix), not a physics result.

**Extensible:** for a quantity not listed (a spectrum, a two-point correlation, pressure-strain), pick
the closest archetype — a *crossing/extent* metric (5a), an *extremum/recovery* metric (5b), a
*profile-norm* metric (5c), or a *scalar %-error* (5d) — and state which you used and why; it is a
novel quantity like 5b–5d (Overview).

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
  the task.
- For Pattern 4, `agreement_ok=false` ⇒ reject the QoI regardless of either extractor's internal
  confidence.

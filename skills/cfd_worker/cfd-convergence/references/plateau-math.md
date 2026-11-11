# cfd-convergence reference: the moving-window plateau test (Step 6)

Run this on the named QoI series (SKILL.md Step 6), and pass the same table and column to `gate.sh converged <case>
<tol%> <window> <qoi_table> [<col>]`. The gate counts columns from 1 (or takes a header name); `<QOI_COL>` below is
numpy's index from 0, so the gate's column 2 is `data[:, 1]`. Without the table the gate judges a series it picks
itself, which may not be the QoI. It has no net-drift, span or period test, so it never replaces this one.

```python
import numpy as np, json
# qoi.dat: whitespace-delimited; first col = time, target col = the named QoI (state which col)
data = np.loadtxt("<QOI_TABLE>")          # cluster-fetched postProcessing table
t = data[:, 0]; q = data[:, <QOI_COL>]    # e.g. Cd column; NEVER guess the column silently
N = len(q)
if N < 5:
    print(json.dumps({"qoi_plateau": False, "reason": "too few QoI samples", "n_samples": int(N)}))
    raise SystemExit
W = "<window_M>"                          # the task's window_M, or "" for the default
# the default: the fewest trailing samples that span 10 % of the run on evenly spaced writes, ceil(0.1·(N−1)) + 1,
# and at least 5. N//10 spans less than 10 % from N = 42 on, so the span guard below refused every such window.
M = max(5, min(int(W), N)) if W.strip() else max(5, -(-(N - 1) // 10) + 1)
win = q[-M:]; tw = t[-M:]
# Temporal-span guard: >=5 samples is necessary but NOT sufficient. If those samples are crammed into
# a sliver of run-time (sparse writing) or land on one phase of a limit cycle, a real oscillation reads
# as "flat". Require the window to cover a meaningful stretch of the run before trusting the plateau.
# (The 1e-9 allows for rounding: a window of exactly 10 % read as less on float time steps such as 0.001.)
run_span = float(t[-1] - t[0]); win_span = float(tw[-1] - tw[0])
if run_span > 0 and win_span < 0.10 * run_span * (1 - 1e-9):
    print(json.dumps({"qoi_plateau": False, "reason": "window spans too little run-time (sparse sampling)",
                      "win_span": win_span, "run_span": run_span}))
    raise SystemExit
scale = np.mean(np.abs(win)) + 1e-30
rel_change = (np.max(win) - np.min(win)) / scale        # window spread (oscillation-aware)
drift      = (win[-1] - win[0]) / scale                 # net directional drift across the window
tol = float("<qoi_tol>")                                # default 0.01 steady, 0.05 exploratory
print(json.dumps({
    "qoi": "<qoi_name>", "window_M": int(M), "n_samples": int(N),
    "qoi_last": float(win[-1]), "window_rel_spread": float(rel_change),
    "window_drift": float(drift),
    "qoi_plateau": bool(rel_change < tol and abs(drift) < tol),
}, indent=2))
```

Notes: report **both** the window spread (catches oscillation the net-drift alone misses) and the
net drift (catches slow monotone creep); the QoI has plateaued iff **both** are `< tol`. For
reattachment length, `postprocess_lib.py reattach-series <case> <patch>` reduces each sampled
wall-shear line to its x_r (the end of the primary bubble) and writes the two-column `time x_r`
table; plateau-test that table here and in the gate. `n_samples < 5` in-window ⇒ **invalid**, not a
plateau (write `qoi_plateau_failed.json` or state it) — never a fake plateau. **≥5 samples is necessary
but NOT sufficient:** the window must also span ≥ ~10% of the run (the temporal guard above), and for an
**oscillatory / vortex-shedding** flow the QoI FO must write often enough to resolve the oscillation
period (≥ ~10 samples/period) — a sparse write that lands on one phase makes a live limit cycle read as
a plateau. If the QoI is a solver-**averaged** quantity (e.g. a `forceCoeffs` running mean), confirm the
*instantaneous* signal is settled too, not just its filtered envelope.

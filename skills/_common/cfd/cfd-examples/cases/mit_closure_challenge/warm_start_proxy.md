# Warm-start proxy (September 2026, Yang replication on the periodic hill alpha_10_6000_3036)

Restarting from the converged stock-SST fields and running 2500 SIMPLE sweeps reproduced the fully converged result
(20000 sweeps) for four candidates: C0 baseline 0.064141 vs 0.064141; C1 0.061995 vs 0.061992; C2 0.054034 vs 0.054024;
C3 0.045058 vs 0.045049 (Spearman rank correlation 1.0, max |Δ| 1.0e-5). Eight-fold compute saving per evaluation.

Caveat: validated for ONE model direction (a scalar multiple of the Boussinesq coefficient C[0][0]) on ONE hill. Before
trusting the proxy for a new model, repeat the test on two cases (one hill, one duct) with four candidates spanning the
model's channels; record it in `phases/proxy_validation_result.json`. The convergence criterion for a corrected model is
a residual plateau, scored as the mean of the last five snapshots (Yang's practice).

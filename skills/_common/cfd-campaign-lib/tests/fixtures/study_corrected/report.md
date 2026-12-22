## SA coefficient calibration — periodic hill Re_b=5600

5 of 7 coefficients are jointly identifiable (Cb1, Cb2, Cv1, Cs, Cw2); sigmaNut and Cw3 were held at nominal.
The results_db incumbent at the target (fine) fidelity is confirm_gen01_03 with Cf-RMSE 2.2810e-3 against
the stock 2.769e-3 (17.6% lower; the STOP-A target 0.9 x 2.736e-3 = 2.4624e-3 was met at coarse by gen01_03
at 2.0950e-3 and confirmed at fine). The screen best screen_morris_06 (2.1303e-3 coarse) sat on the Cb1, Cb2
and Cs upper bounds; the recorded bounds_decision kept the contract bounds and the optimizer moved interior.

### Campaign result — rendered from the run manifest (single source of truth)

| Quantity | Value | From |
|---|---|---|
| Best objective | 0.002281 | campaign_result.best: confirm_gen01_03 at fidelity fine |
| Best parameters | Cb1=0.1602, Cb2=0.812, Cs=0.49, Cv1=8.4, Cw2=0.262, Cw3=1.72, sigmaNut=0.74 | campaign_result.best.parameters |
| Baseline at fine (the best's fidelity) | 0.002769 | phases/baseline_result.json objective_fine |
| Improvement on that baseline | 17.62% | (baseline - best) / baseline |

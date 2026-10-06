# Two-channel SST correction — implementation notes (guidance to be verified by the worker; untested as written)

Channel A (anisotropy, momentum only): with tau_s = 1/max(||gradU||_F, eps), T2 = tau_s^2 (S·W − W·S), T3 = tau_s^2 (S·S −
tr(S·S)/3 I), N = dev(n n^T) with n = ∇d/|∇d|: bDelta = g2(x) T2 + g3(x) T3 + gw(x) N, clip ||bDelta||_F ≤ 0.5; momentum
source −∇·(2 k bDelta). This is `yang_fvOptions_template.foam` with g0, g1 removed, Tian's time scale instead of the
Frobenius normalisation, and the clip at 0.5: start from that file. Start values g2 = −0.15, g3 = +0.12, gw = 0 (intercepts).

Channel B (scale): f_d = 1 − tanh[(8 r_d)^3], r_d = (ν+ν_t)/(κ² d² ||gradU||_F), κ = 0.41; tau_w = 1/max(F2|S|/a1, ω, ω_min);
G1 = 2 k |S|² tau_w; R = f_d · cR(x) · G1, capped at 2 P_k. Add +R to the k equation and +(γ/ν_t) R to the ω equation
(flag `omegaCoupling`, default on; test off a-priori). In OpenFOAM-10 these are coded **fvModels** on fields `k` and
`omega` in `constant/fvModels` (`type coded; field k; codeAddSup { eqn += R_field; }`): kOmegaSST adds
`fvModels.source(alpha, rho, k_)` and the omega analogue in its equations. F2 is not exposed by the model; recompute it
from k, ω, d, ν as in kOmegaSSTBase (arg2 = max(2√k/(β*ωd), 500ν/(d²ω)), F2 = tanh(arg2²)), or approximate with F2 = 1 in
boundary layers. γ and the SST constants: read from the model's coeff dictionary or hard-code the blended values with a note.

Features x1..x8 as in `featureCalc.C` (x7 with the corrected sign) plus x8 = (Pk/ε)/(1 + Pk/ε) with Pk = 2 ν_t |S|², ε = β* k ω.
Coefficients: ONE dictionary file read at run time (e.g. `constant/correctionCoeffs`, `#include`d or read with
`IOdictionary` in `codeRead`), so the campaign changes numbers without recompiling. Modes: off | combined.

Anchors before any search: (1) all coefficients zero reproduces stock SST to round-off on one hill, one duct and the hump
(warm start 2500 sweeps from the converged fields); (2) the start values converge on all 12 search cases with
max|src| and ||bDelta|| logged every N iterations; (3) the warm-start proxy re-validated for this model (compare 2500
sweeps with full convergence on two cases, Spearman over four candidates).

Pitfalls seen in September: a bounded ||b|| does not bound ∇·(2kb) near walls (log mean and max |src|, penalise outliers);
`physicalProperties` is the OF-10 name for `transportProperties`; coded sources recompile when the code text changes
(keep coefficients in the dictionary, not in the code); `system/fvOptions` is read as both fvModels and fvConstraints in
OF-10 for compatibility — prefer `constant/fvModels` + `system/fvConstraints`.

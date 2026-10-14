# Real-data gate fixtures

Solver logs (and, for the channel and the duct, the converged U and p) from five cases run from scratch and verified against
shipped reference solutions: relative L2 of U at most 9e-6, test-set score reproducing the published 0.1036. They are
the regression set for `gate.sh runcheck` and `gate.sh residualfloor`: a row that FAILs one of these cases is wrong
about a correct run. Logs are trimmed to the first 15 and last 60 iterations, which keeps every quantity the gates
read (early residual maxima, the final window, the closing lines). The last row is different: one checkMesh log, the
regression set for `gate.sh meshcheck`.

| case | why it is here |
|---|---|
| channel_Retau550 | Uy and p are identically ~0 (1-D periodic channel): their residual normalisation is meaningless |
| flatPlate | open boundaries, converged by residualControl |
| AR_1_Ret_180 | periodic duct, stock SST: no secondary flow, uniform p; its controlDict has no `application` entry. Without its fields the decay check fails it exactly as it failed the channel |
| NASA_2DWMH | through-flow: the cumulative continuity error carries the start-up transient (-0.0087 to -0.111) |
| alpha_05_7071_2024 | periodic hill run to endTime: no 'solution converged' line by design |
| BFS_m4_checkMesh | `gate.sh meshcheck` only: a good OF-10 mesh ("Mesh OK.") whose five open patches each print `ok (non-closed singly connected)`; MESHTOPO must PASS it. Host, PID and case path replaced |

Run `bash skills/_gate/cfd/tests/run_gate_logs.sh`; it also builds synthetic logs that each row must FAIL.

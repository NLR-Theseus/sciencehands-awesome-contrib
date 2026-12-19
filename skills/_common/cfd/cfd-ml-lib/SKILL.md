---
name: cfd-ml-lib
description: >
  Use this when a CFD+ML task (the ML identity or cfd_worker) reads OpenFOAM fields, builds invariant features or a
  train/test dataset, trains, scores or deploys a correction: the ONE tested library — CALL it, never re-author the
  parsing, the invariants, the split or the metric. Ships `ml_lib.py`: read_openfoam_field (ASCII vol*Field
  internalField, uniform/nonuniform, binary refused), features_from_gradients (Pope/Ling invariants of S and R from a
  function-object `grad(U)`, strain/rotation magnitudes, Re_t, wall-distance ratios — invariant by construction),
  build_dataset (eta/beta rows from TRAIN cases only; REFUSES a split where a test id is in train),
  train/evaluate/paired_bootstrap_ci (linear/ridge in numpy, random_forest/mlp via lazy scikit-learn),
  deploy_table/deploy_coefficients (a solver-readable per-cell OpenFOAM field or JSON weights), and
  write_model_contract/aposteriori_record (the §6 contract and the §4/§7 held-out study-record rows; refuses a
  training case).
triggers: ["/cfd-ml-lib", "ml_lib", "field inversion dataset", "eta beta", "held-out cases", "model contract", "a-posteriori test", "deploy correction field"]
version: 1.0.0
---
# cfd-ml-lib — DATA -> MODEL -> USE -> CLAIM, as code with a refusal in it

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

## The rule
When a shape-5 study needs per-cell features from OpenFOAM fields, a train/test dataset, a fitted correction,
a solver-readable deployment, or the held-out a-posteriori record, **run `ml_lib.py` (or import it) — do not
write your own field parser, invariant formulas, split logic, RMSE or JSONL row.** Every one of those, authored
fresh per run, has diverged before (component inputs that break frame invariance, a held-out case that quietly
entered training, an in-sample RMSE reported as the result). This file is the single tested copy; the held-out
rule is a `raise`, not a reminder.

## Where it is
`ml_lib.py` sits next to this SKILL.md and is staged into `STUDY_ROOT/tools/` at plan time
(`plan.environment.tools`, STUDY_RECORD_SPEC §1). Needs numpy; scikit-learn only for `random_forest`/`mlp`
(imported lazily — `linear`/`ridge` run anywhere).
```bash
python3 tools/ml_lib.py selftest      # expect: PASS selftest: ml_lib N known-answer cases
```

## The four phases and who calls what
| Phase | Who | Calls | Writes |
|---|---|---|---|
| **DATA** | cfd_worker, from the contract's case list + split | `dataset <spec.json> <out_prefix>` (→ `build_dataset`, `load_case_features`, `features_from_gradients`) | `ml/dataset.npz` + `ml/dataset.meta.json` (role, split, refusal rule, rows per case, normalisation) |
| **MODEL** | the ML identity DECIDES (`model_form`, features, hyperparameters, split) in `contracts/model.contract.json`; cfd_worker RUNS it | `train <dataset.npz> <model_form> <out_model> [hyper]`, `evaluate <model> <dataset.npz> [model_b]` | model JSON (linear/ridge) or `.pkl`+`.json` (sklearn); metrics JSON |
| **USE** | cfd_worker | `deploy <model> <heldout_case.npz> <case>/<t>/beta` or `coefficients <model> <out.json>` | a `volScalarField` the solver reads at startup (no recompile) |
| **CLAIM** | cfd_worker records; cfd_analyst/cfd_judge **re-derive** | `aposteriori <study_root> <case_id> <qoi> <baseline> <corrected> <reference> [dataset.meta.json]` | `results_db.jsonl` row (phase `aposteriori`, fidelity from the contract) + `phases/aposteriori_result.json` |

The ML identity never runs the solver and the worker never chooses the model form; both read the contract.
The judge re-derives the held-out number from `phases/aposteriori_result.json`, the results_db row and the
case files (Cf/x_r via `postprocess_lib`), never from a chat message.

## The held-out rule, as enforced code
`split = {"train": [...], "test": [...]}` comes from `contract.train_test_split`. Then:
- `build_dataset` **raises** `MLLibError("REFUSED: held-out case id(s) [...] appear in the TRAIN list")` on any
  overlap, returns **train rows only** by default, and returns held-out rows **only** when `role="test"` is
  passed explicitly (CLI: a third positional `test`). `train` refuses a dataset whose meta says `role != train`.
- A case without a target field is deploy-only: its rows carry `y = NaN` and `train()` refuses them.
- `aposteriori_record` **raises** if the claimed case id is in the training split recorded in
  `ml/dataset.meta.json` or in the contract, if it is not in the contract's test list, if the QoI differs from
  `contract.aposteriori.qoi`, or if the dataset metadata is not on disk (no metadata = no claim).
- `validate_model_contract` / `contract-check` fails the same overlap at contract time (`ml_lib.py contract-check`; the CFD gate's `contractcheck` routes a model contract to it).

## Exact calls
```bash
# DATA — spec.json: {"cases":[{"case_id","case_dir","time",["target"]}], "split":{"train":[..],"test":[..]},
#                    ["feature_names":[..]], ["target":"beta"], ["nu":1.78e-4]}
python3 ml_lib.py dataset spec.json STUDY_ROOT/ml/dataset            # train rows -> dataset.npz + dataset.meta.json
python3 ml_lib.py dataset spec_one_heldout.json STUDY_ROOT/ml/heldout_H test   # held-out rows, ONE case, asked explicitly
# MODEL
python3 ml_lib.py train STUDY_ROOT/ml/dataset.npz ridge STUDY_ROOT/ml/model '{"alpha": 1e-3}'
python3 ml_lib.py evaluate STUDY_ROOT/ml/model.json STUDY_ROOT/ml/dataset.npz                      # in-sample: NOT the claim
python3 ml_lib.py evaluate STUDY_ROOT/ml/model.json STUDY_ROOT/ml/heldout_H.npz STUDY_ROOT/ml/model_b.json  # + paired bootstrap CI
# USE
python3 ml_lib.py deploy STUDY_ROOT/ml/model.json STUDY_ROOT/ml/heldout_H.npz <case_H>/0/beta beta [clip_lo clip_hi]
python3 ml_lib.py coefficients STUDY_ROOT/ml/model.json STUDY_ROOT/ml/beta_coefficients.json      # linear/ridge only
# CLAIM
python3 ml_lib.py contract-check STUDY_ROOT/contracts/model.contract.json
python3 ml_lib.py aposteriori STUDY_ROOT heldout_H x_r 7.21 5.48 5.04 STUDY_ROOT/ml/dataset.meta.json '{"job_id":"21024001","wall_s":140}'
```
Every command prints JSON; refusals go to stderr as `{"error": ...}` with exit 1.

## Inputs the case must have (DATA)
`<case>/<time>/grad(U)` written by the `grad` function object — `ml_lib` never differentiates U itself:
```
functions { gradU { type grad; libs ("libfieldFunctionObjects.so"); field U; writeControl writeTime; } }
# or after the fact:  postProcess -func "grad(U)" -time <t>
```
Optional and read when present: `k`, `epsilon` (needed for the Pope normalisation tau = k/epsilon and `Re_t`),
`yWall` (`postProcess -func wallDistance`), `C` (`postProcess -func writeCellCentres`, via `read_cell_centres`),
`nu` from `constant/transportProperties`. Fields must be ASCII (`writeFormat ascii;`); binary is refused with
the `foamFormatConvert` hint. The target (`beta` by default) is a per-cell scalar the case already holds —
this library learns it, it does not invert for it.

## Features (the formulas live in the docstring; names are the contract's `features`)
`lambda1..lambda5` = tr(hatS²), tr(hatR²), tr(hatS³), tr(hatR²hatS), tr(hatR²hatS²) with hatS = tau·S,
hatR = tau·R; `strain_magnitude` = sqrt(2 S:S); `rotation_magnitude` = sqrt(2 R:R); `rotation_to_strain`;
`q_ratio` ∈ [-1,1]; `Re_t` = k²/(nu·eps); `Re_d` = sqrt(k)·d/nu; `d_over_lt` = d·eps/k^1.5. All invariant
under rotation and under the grad(U) transpose convention (selftest proves both). No vector or tensor
components are ever emitted — that is the frame-invariance requirement of the ML agent's `ml-domain-cfd`, enforced here.

## Deployment (USE) — one solver change, then every model is a file
`deploy_table` writes `<case>/<startTime>/beta` as an ASCII `volScalarField` with a `nonuniform List<scalar>`
internalField in that case's cell order. The solver reads it once at startup
(`volScalarField beta(IOobject("beta", runTime.timeName(), mesh, MUST_READ, AUTO_WRITE), mesh);`) and
multiplies/adds it in the closure term. **Writing that read into the solver's equations is a
`cfd-code-modify` job done ONCE** (cfd_worker; the coupling recipe from the ML agent's `ml-results-package` §5 says which
term, which sign, add-or-replace). After that no recompilation: a new model is a new field file.
`deploy_coefficients` (linear/ridge) is the alternative when the solver computes the invariants at run time.
`clip=(lo, hi)` enforces boundedness and reports `n_clipped` — a correction admissible only because it was
clipped to dormancy has validated nothing (the ML agent's `ml-domain-cfd`).

## Honesty
- A basis-parameterised, derivative-free field inversion (optimise a few basis coefficients of beta against a
  QoI) **replicates a PROCEDURE, not published numbers**: published FIML results used adjoint inversions on
  their own meshes with their own regularisation. Report the procedure, the held-out QoI with its reference
  and tolerance, and the baseline beside it — never a match to a remembered figure.
- The in-sample `train` metrics are printed with the label "NOT the claim". The claim is the §4 `aposteriori`
  row on a held-out case, re-derived by the judge.
- `paired_bootstrap_ci` compares two models on the SAME rows; a CI that includes zero is "no demonstrated
  difference", not "equal". `random_forest`/`mlp` runs are seed-dependent — record `seed` in `training`.
- Never edit `ml_lib.py` to make a specific case pass. If it is wrong for a new field layout, fix it
  generally, add a known-answer check to `_selftest`, and say so.

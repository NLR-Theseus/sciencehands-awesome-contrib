# ml_lib.py — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

**What it is for:** CFD+ML: features from fields, datasets, training, evaluation, the model contract, deployment and a-posteriori records.

## Command line: `python3 ml_lib.py <command> ...`

| Command | What it does |
|---|---|
| `selftest` | known-answer suite |
| `deps` | install optional packages once and print versions |
| `dataset <spec.json> <out_prefix> [role]` | build a dataset from case fields |
| `train <dataset.npz> <model_form> <out_model> [hyper]` | train a model |
| `evaluate <model> <dataset.npz> [model_b]` | evaluate one model, or compare two |
| `deploy <model> <dataset.npz> <out_field> [field_name] [clip_lo clip_hi]` | write the model's field for the solver |
| `coefficients <model> <out.json>` | export model coefficients |
| `contract-check <model.contract.json>` | validate a model contract (THE contract check for ML) |
| `aposteriori <study_root> <case_id> <qoi> <baseline> <corrected> <reference> [dataset.meta.json] [extra_json]` | record an a-posteriori (in-solver) evaluation |

## Common recipes

- **Contract:** `write_model_contract(...)`, then `python3 ml_lib.py contract-check contracts/model.contract.json`.
- **Data -> model -> score:** `dataset` -> `train` -> `evaluate` on the command line, or `build_dataset`, `train`,
  `evaluate` in Python; `check_split` guards the split.
- numpy is imported at load; on a machine without it run `python3 ml_lib.py deps` first.

## Functions by task (Python: `import ml_lib`)

### Dependencies
- `ensure_deps(install=True)` — Make the optional dependencies importable, installing them once if `install` is true.

### Fields and data
- `read_openfoam_field(path, n_cells=None)` — Read the internalField of an ASCII OpenFOAM vol{Scalar,Vector,SymmTensor,Tensor}Field.
- `read_cell_centres(case_dir, time)` — Return (n_cells, 3) cell centres from `<case>/<time>/C`.
- `read_nu(case_dir)` — Kinematic viscosity from constant/transportProperties (`nu [dims] 1e-5;` or `nu 1e-5;`) or constant/physicalProperties (OF-11+). Raises if neither holds a parsable `nu`; pass nu explicitly then.
- `load_case_features(case_dir, time, target='beta', nu=None, grad_name='grad(U)', k_name='k', eps_name='epsilon', wall_distance_names=('yWall', 'wallDistan..., require_target=True)` — eta and beta for ONE case/time from fields on disk. Returns (features_dict, y_or_None, meta).
- `features_from_gradients(gradU, k=None, eps=None, nu=None, wall_distance=None, time_scale=None, return_meta=False)` — Per-cell frame-invariant features from grad(U) (and optional k, epsilon, nu, wall distance).
- `build_dataset(cases, split, role='train', feature_names=None, target='beta', nu=None)` — Assemble X (n_rows x n_features), y, case_id per row from per-case eta/beta.
- `save_dataset(ds, out_prefix)` — Write <out_prefix>.npz (X, y, case_id, feature_names) and <out_prefix>.meta.json. Returns both paths.
- `load_dataset(npz_path)` — (no docstring)
- `check_split(split)` — Validate {"train": [...], "test": [...]} from the contract: lists of strings, train non-empty, disjoint. Raises MLLibError naming the offending ids. Returns (train_ids, test_ids) as lists.

### Model
- `train(X, y, model_form, feature_names=None, **hyper)` — Fit `model_form` in {linear, ridge, random_forest, mlp} on (X, y). Refuses NaN targets (a deploy-only case leaked into training) and unknown forms. hyper: alpha (ridge, default 1e-3), seed, and any sc
- `evaluate(model, X, y)` — RMSE, MAE, R2, bias (mean(pred - true)) and n of `model` on rows (X, y). Report WHICH rows (train or held-out) alongside — the number alone says nothing (ml-evaluate).
- `paired_bootstrap_ci(y_true, y_pred_a, y_pred_b, n_boot=1000, seed=0, metric='rmse', alpha=0.05)` — Paired bootstrap CI for metric(A) - metric(B) on the SAME rows (resample row indices once per replicate and score both predictors on that resample). Negative delta = A better (for rmse/mae). Returns {
- `save_model(model, path)` — linear/ridge -> JSON (the deployable itself). sklearn -> `<path>.pkl` pickle + `<path>.json` sidecar.
- `load_model(path)` — (no docstring)

### Model contract
- `write_model_contract(path, producer, for_handoff=None, **fields)` — Write contracts/model.contract.json (§6 envelope + the eight required fields) after validating it. Required keyword fields: features, targets, train_test_split, model_form, training, deployment, apost
- `validate_model_contract(path)` — (ok, reasons) for a model.contract.json on disk; a missing/unparsable file is a reason, not an exception.
- `validate_model_contract_dict(c)` — Return (ok, reasons) for a model.contract dict. Checks STRUCTURE (the gate's job), not whether the choices are wise (the ML identity's and the judge's job).

### Deployment and a-posteriori
- `deploy_coefficients(model, path)` — Write the linear/ridge model as JSON (feature names, coefficients, intercept, formula) so a solver that computes the invariants at run time can evaluate beta without a table. Raises for non-linear for
- `deploy_table(model, X, path, field_name='beta', dimensions='[0 0 0 0 0 0 0]', boundary=None, clip=None, location=None)` — Predict on the cells of ONE case (X in that case's cell order, e.g. a role='test' dataset for that case or load_case_features(require_target=False)) and write an ASCII OpenFOAM volScalarField with a `
- `write_openfoam_field(path, values, name, dimensions='[0 0 0 0 0 0 0]', location=None, boundary=None)` — Write an ASCII OpenFOAM vol*Field with a nonuniform List<type> internalField.
- `aposteriori_record(study_root, held_out_case_id, qoi_name, baseline, corrected, reference, dataset_meta=None, contract_path=None, job_id=None, case_dir=None, wall_s=None, producer='cfd_worker', status='converged', notes=None)` — Record ONE held-out, solver-in-the-loop result: append a §4 row to results_db.jsonl (phase "aposteriori", fidelity from contracts/model.contract.json) and write/merge phases/aposteriori_result.json (§

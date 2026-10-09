# tuning_lib.py — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

**What it is for:** the parameter-tuning specialist's machinery: the design contract, Morris+LHS screening, identifiability, CMA-ES ask/tell, stop rules and the near-bound report.

## Command line: `python3 tuning_lib.py <command> ...`

| Command | What it does |
|---|---|
| `selftest` | known-answer suite |
| `deps` | install SALib / scipy / cma once (pip) and print versions |
| `contract-check <contract.json> [--baseline <handoffs/h-NNN.request.json>]` | validate a design contract (THE contract check; exit 2 on a problem) |
| `screen --contract <contract.json> [--out <design.json>]` | Morris + LHS design (+ anchor) from the contract |
| `identify --contract <contract.json> --db <results_db.jsonl> [--out <verdict.json>] [--phases <a,b>]` | identifiability verdict from the screen rows |
| `ask --contract <contract.json> --state <state.pkl> [--db <results_db.jsonl>] [--verdict <verdict.json>] [--array-width <n>]` | propose one CMA-ES generation (initialised from the DB incumbent when there is no state) |
| `tell --db <results_db.jsonl> --state <state.pkl> [--contract <contract.json>] [--baseline <b.json>] [--array-width <n>]` | feed the pending generation back from the DB, then evaluate the stop rules |
| `stop --contract <contract.json> --db <results_db.jsonl> [--state <state.pkl>] [--baseline <b.json>] [--out <o.json>]` | evaluate the stop rules against the DB |
| `bounds --contract <contract.json> --db <results_db.jsonl> [--out <o.json>]` | near-bound report over feasible rows |

## Common recipes

- **Write and check the design contract:** build the fields, call `write_contract(path, ...)` (it validates
  first), then `python3 tuning_lib.py contract-check contracts/design.contract.json --baseline handoffs/h-001.request.json`.
  This is the contract check; your own gate.sh has no contract mode. Field meanings: `STUDY_RECORD_SPEC.md` §6
  (in the cfd-study-record skill directory).
- **Screen:** `python3 tuning_lib.py screen --contract <c> --out phaseA_screen/design.json`, run the points, then
  `python3 tuning_lib.py identify --contract <c> --db results_db.jsonl --out identifiability_verdict.json`.
- **Optimize:** `ask` -> run the batch -> `tell` (which also checks the stop rules) -> repeat; `bounds` reports
  coefficients sitting on a bound.
- **Reading rows here:** `db_rows(db_path)` reads the DB in this library (in campaign_lib the reader is `read_db`).

## Functions by task (Python: `import tuning_lib`)

### Dependencies
- `ensure_deps(install=True)` — Import numpy, SALib, scipy, cma. On ImportError run `python -m pip install --quiet SALib scipy cma` ONCE and re-import; otherwise raise a TuningError naming the missing package(s).
- `dep_versions()` — (no docstring)

### Design contract
- `write_contract(path, *, producer, for_handoff, parameters, frozen, objective, screen, optimizer, stop_rules, anchor, bounds_protocol, confirmation, failure_policy, library_calls=None, identity_class='parameter_tuning_agent', produced_at=None, baseline=None, **extra)` — Write a schema-1 contracts/design.contract.json (STUDY_RECORD_SPEC §6), validated first.
- `validate_contract(contract, baseline=None)` — Raise TuningError unless `contract` (dict or path) is a complete §6 design.contract.json. With `baseline` (the handoff's inputs.baseline) every target_met threshold is checked against its basis.

### Screening and identifiability
- `screen_design(parameters, n_morris_traj, n_lhs, seed, levels=4)` — Morris trajectories (SALib) + Latin hypercube (scipy.stats.qmc) + the nominal anchor point.
- `identifiability(rows, parameters, active_frac=0.1, min_points_per_param=5, levels=4, noise_floor=None, flat_frac=0.01)` — Morris elementary effects (individual) + local-quadratic Hessian eigenstructure (joint).

### CMA-ES (ask / tell)
- `cmaes_init(contract, x0_params, bounds, popsize, seed, *, sigma0=0.25, fixed=None, fidelity=None)` — Create an ask/tell state.
- `cmaes_ask(state)` — Propose one generation: list of {eval_id, phase, generation, fidelity, params}, clipped to bounds. Idempotent while a generation is pending (a resumed worker gets the SAME candidates again).
- `cmaes_tell(state, rows)` — Feed the pending generation's results_db rows back. Every pending eval_id must have a row. Infeasible rows get PENALTY_FACTOR x worst feasible objective of this generation (see module doc).
- `cmaes_restart(state, array_width=None)` — Stall restart (opt-search-loop §8): a FRESH strategy centred on the incumbent with sigma0 x1.5 and popsize x1.5 (rounded up to array_width), new seed = seed + restarts_used + 1. Never resumes the stal
- `batch_size(n_params, array_width=None)` — popsize = max(4 + floor(3 ln n), 8), rounded UP to a multiple of array_width when given.
- `save_state(state, path)` — Pickle the state atomically and write the JSON sidecar next to it.
- `load_state(path)` — Unpickle a state; the sidecar's generation must agree. Resume reproduces the same ask sequence.
- `state_summary(state)` — The JSON sidecar: everything a human or a gate needs without unpickling.

### Results and stopping
- `db_rows(path)` — All rows of a results_db.jsonl via campaign_lib.read_db (fallback: plain JSONL read).
- `db_append(path, row)` — Append one row via campaign_lib.db_append (or campaign_lib.record); fallback: JSONL append.
- `incumbent(rows, fidelity=None)` — The feasible row with the minimum objective at `fidelity` (None = any). campaign_lib.incumbent when present. THERE IS NO OTHER DEFINITION OF 'BEST' (STUDY_RECORD_SPEC §4).
- `stop_check(contract, rows, state=None, baseline=None)` — Evaluate the contract's stop_rules against the results_db. Delegates to campaign_lib.stop_check when present.
- `bound_report(rows, parameters, near_bound_frac, fidelity=None, top_k=None)` — Feasible rows (best first) whose parameters sit within near_bound_frac x (ub-lb) of a bound, as [{eval_id, objective, near: ["Cb1@ub", ...]}]. Delegates to campaign_lib.bound_report when present.

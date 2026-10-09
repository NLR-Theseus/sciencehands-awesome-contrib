# campaign_lib.py — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

**What it is for:** the study record and campaign machinery: skill reads, results DB, state and phase files, lockbox, running a generation as a job array, the judge's deterministic runner, environment resolution.

## Command line: `python3 campaign_lib.py <command> ...`

| Command | What it does |
|---|---|
| `selftest` | known-answer suite (no cluster, no OpenFOAM) |
| `record_skill_read <study_dir> <SKILL.md> [<SKILL.md> ...] --role <your_role> [--note <text>]` | record that you OPENED these skills (one call per phase, several paths at once) |
| `skills_read <study_dir>` | print skills_read.json |
| `read_db <results_db.jsonl>` | print every results-DB row as one JSON line |
| `judge-checks <study_root> [--manifest run_manifest.json] [--report report.md]` | deterministic judge runner -> verdicts/judge_checks.json (exit 1 if its floor is FAIL) |
| `resolve_env <study_root> <run_manifest.json>` | provision / resolve plan.environment; exit 1 if anything is unavailable |
| `lockbox-record <study_root> --purpose <text> --by <role> --phase <phase> --cases <a,b>` | record a held-out contact BEFORE it happens |
| `lockbox-status <study_root>` | print lockbox.json |

## Common recipes

- **Record the skills you opened** (once per phase):
  `python3 campaign_lib.py record_skill_read <study_dir> <path/SKILL.md> <path/SKILL.md> --role cfd_worker`
- **Read the results DB / find the best row:** `read_db(db_path)` returns the rows; `incumbent(db_rows, fidelity)`
  returns the best feasible row at that fidelity. (`db_rows` is a parameter name here, not a function.)
- **Append a result row:** `db_append(db_path, row)` (validated by `validate_db_row(row)`).
- **State and phase records:** `write_state(study_root, state)`, `read_state(study_root)`,
  `write_phase_result(study_root, phase, payload)`, `require_phase(study_root, phase)`.
- **Run one generation on the cluster as code:** `run_generation(...)` stages, submits one job array, waits and
  harvests into the DB; the pieces are `stage_generation`, `write_array_script`, `submit_array`, `wait_array`,
  `harvest_generation`.
- **Held-out data:** `lockbox_init(...)` once, then `lockbox_record(...)` before every contact.
- **Before the judge:** `python3 campaign_lib.py judge-checks <study_root> --report report.md`.

## Functions by task (Python: `import campaign_lib`)

### Skill reads
- `record_skill_read(study_root, skill_path, *, role, note=None)` — Append one READ to skills_read.json: {name, role, path, sha256, when}. Idempotent per (name, role, sha256).
- `record_skill_reads(study_root, skill_paths, *, role, note=None)` — Record several reads in one call (one call and one upload per phase, not per skill). Same rules as record_skill_read; every path must exist, and nothing is written unless all of them do.
- `read_skills_read(study_root)` — (no docstring)
- `skills_read_problems(required, doc)` — Declared-but-never-opened skills. `required` is plan.skills_required: `name` (any reader satisfies it) or `role:name` (only that reader does). Returns the unmet entries, as written.

### Results database (results_db.jsonl)
- `read_db(db_path)` — (no docstring)
- `db_append(db_path, row)` — Append ONE validated §4 row to results_db.jsonl. Append-only: the file is never rewritten.
- `validate_db_row(row)` — Return `row` if it is a §4 row; raise CampaignError naming the first defect.
- `incumbent(db_rows, fidelity)` — THE definition of best: the feasible row with the minimum objective at `fidelity`.
- `db_range(db_rows, fidelity)` — {min, min_eval_id, max, n} over feasible rows at `fidelity` — the phase-result summary (§7).
- `x0_from_db(db_rows, fidelity)` — The optimizer's starting point: incumbent(db, fidelity).params. Raises if there is none.
- `eval_basis(basis, baseline)` — Evaluate a stop-rule `basis` ('0.9 * baseline.objective_coarse') against a baseline dict.
- `migrate_legacy_db(trace_jsonl, screen_results_csv, out_db, *, screen_fidelity, screen_case_root='phaseA_screen', optimize_case_root='phaseB_cmaes', ts=None)` — Convert the-style artifacts into a §4 results_db so an existing study can be gated.

### State and phase records
- `read_state(study_root)` — STATE.json as a dict, validated; None when absent (which means the state is INTAKE, §2.2).
- `write_state(study_root, state)` — Validate and write STATE.json (atomic replace). The turn ends here.
- `write_phase_result(study_root, phase, payload)` — Write phases/<phase>_result.json (schema, phase, produced_at added; producer required).
- `phase_result_path(study_root, phase)` — (no docstring)
- `require_phase(study_root, phase)` — Refuse to proceed unless phases/<phase>_result.json exists; return its contents.
- `record(db_path, row)` — Append one JSON row. Append-only so a crashed campaign keeps every result.

### Running a generation on the cluster
- `run_generation(study_root, generation, candidates, *, fidelity, stage_fn, run_cmd, job_name, score_fn=None, post_cmd=None, submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, deadline_s=None, array_kwargs=None, phase='optimize', eval_prefix=None, require_sensitivity=None)` — Run ONE generation end to end, resumably.
- `stage_generation(base_case, parameter_sets, root, generation, *, sbatch_header, run_cmd, coeff_dict=None, substitutions=None, case_prefix='case', stage_ignore=None)` — Copy the template once per parameter set and emit ONE sbatch array script.
- `warm_start_case(base_case, converged_time, dst, sweeps, *, apply_fn=None, proxy_validation=None)` — Copy a validated case and its converged solution, then run `sweeps` more iterations from it.
- `set_controldict(path, **entries)` — Set/insert simple scalar controlDict entries (startFrom, startTime, endTime, writeInterval, purgeWrite).
- `write_run_script(path, case_dir, *, site, job_name, ntasks, time_limit, solver='simpleFoam', decompose=True, nodes=1, post_cmd=None, extra_directives=())` — ONE case, ONE script, assembled from the site facts. Returns the script path.
- `write_array_script(path, case_dirs, run_cmd, *, job_name, account=None, partition=None, time_limit='02:00:00', cpus_per_task=1, env_lines=(), post_cmd=None, cleanup=True, keep=('log.simpleFoam', 's..., score_file='score.json')` — Write ONE Slurm job-array script running `run_cmd` in each case dir (array index = position), then `post_cmd` (e.g. the scorer writing score.json), then an optional cleanup that deletes time and proce
- `sbatch_directives(site, *, job_name, ntasks, time_limit, nodes=1, array=None, cpus_per_task=None, output=None, extra=())` — #SBATCH lines from a site-facts mapping (as returned by the site/user-info tool).
- `site_env_lines(site)` — The site's environment block, VERBATIM from the site facts. [] when the site needs none.
- `launcher_cmd(site, *, ntasks, solver, parallel=True)` — The site's MPI launcher, filled in. `site['launcher']` is a template using {n} and {solver}.
- `submit_array(script, submit_fn=None)` — sbatch --parsable <script> -> job id (string). `submit_fn(script)` injects a fake for tests.
- `wait_array(job_id, n_tasks, *, poll_fn=None, interval_s=60, deadline_s=None, sleep_fn=None)` — Block until every array task is terminal (or `deadline_s` passes). Returns {"done": bool, "states": {...}}.
- `array_states(job_id, poll_fn=None)` — {task_index: STATE} for an array job via sacct; `poll_fn(job_id)` injects a fake.
- `completed_task_ids(db_path, generation)` — Task ids already recorded for a generation -- so a resume re-runs only gaps.
- `harvest_scores(case_dirs, *, score_file='score.json', key='objective')` — Per-case {objective, feasible, status} from <case>/score.json.
- `harvest_generation(manifest, extract_fn)` — Call extract_fn(case_dir) per case and record what came back.
- `score_status(path, key='objective')` — THE classification of a score file, shared by harvest_scores and the job script's cleanup guard.
- `checkpoint_write(study_root, doc)` — (no docstring)
- `checkpoint_read(study_root)` — (no docstring)
- `stop_check(contract, db_rows, state=None, baseline=None)` — Evaluate every contract stop rule against the results_db after a generation completed.
- `expand_design(spec)` — Turn a parameter spec into an ordered list of parameter dicts.

### Multi-case suites
- `load_suite(path)` — Read a suite manifest. Accepts either a bare list or {"cases": [...]}.
- `validate_suite(suite, quantities, *, roles=('train', 'test'), require_paths=True)` — Refuse a suite that is not demonstrably ready. Returns the filtered cases.
- `stage_suite_generation(suite, parameter_sets, root, generation, *, sbatch_header, run_cmd, coeff_dict=None, substitutions=None, stage_ignore=None, roles=('train',))` — Stage parameter_sets x suite: one directory per (parameter set, case).
- `harvest_suite_generation(manifest, extract_fn)` — Call extract_fn(case_dir) per TASK; rows carry param_index and case_id.
- `aggregate_suite(rows, objective, suite, *, roles=('train',))` — One objective value PER PARAMETER SET, aggregated over the suite cases.
- `aggregate(rows, objective)` — Assemble ONE scalar from the harvested rows, per a DECLARED objective spec.

### Bounds, anchor and sensitivity
- `bound_report(rows, parameters, near_frac, fidelity=None, top_k=None)` — Feasible rows (best first) whose params sit within `near_frac` of a bound: [{eval_id, objective, near: ['Cb1@ub', ...]}].
- `validate_anchor(quantities, anchor, *, tol_frac)` — THE evaluator gate: on KNOWN parameters, does the evaluator return the KNOWN answer?
- `check_sensitivity(rows, parameters, *, fidelity=None, min_rel_spread=1e-09)` — RAISE when a parameter varied and the objective did not move. Returns the report when every parameter that varied moved the objective (parameters that never varied are reported, not refused -- a one-a
- `sensitivity_report(rows, parameters, *, fidelity=None)` — Per parameter: it VARIED across usable rows -- did the objective move at all?

### Held-out data (lockbox)
- `lockbox_init(study_root, max_contacts, test_cases=(), allowed_phases=('baseline_check', 'f...)` — Create lockbox.json once: the study's test-contact budget, the test case names, the phases allowed to touch them.
- `lockbox_record(study_root, purpose, cases, by, phase)` — Append ONE test-set contact. Refuses (raises) when the budget would be exceeded or the phase is not allowed: the lead must stop, not record and continue. Returns the updated document.
- `lockbox_read(study_root)` — (no docstring)
- `lockbox_violations(doc, db_rows)` — DB rows that touched a test case outside the allowed phases: [{eval_id, phase, case_dir, test_case}].

### Judge and verdicts
- `judge_checks(study_root, manifest='run_manifest.json', report=None, write=True)` — Recompute every judge check that is arithmetic on existing files; return (and write) the checks doc.
- `verdict_evidence_problems(verdict, checks)` — The evidence-bound rules a judge verdict must satisfy against its judge_checks.json doc (§3).
- `verdict_valid(path, manifest_path, role, *, require_checks=(), checks_path=None)` — Does verdicts/<role>_verdict.json COUNT? -> {"valid", "problems", "verdict"}.

### Environment
- `resolve_environment(study_root, contract, *, probe_fn=None)` — Probe against `plan.environment` and write `environment_resolved.json`. Returns the record.

### Other public functions
- `sha256_file(path)` — (no docstring)

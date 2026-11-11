---
name: cfd-tuning-lib
description: >
  Use this when the parameter_tuning specialist or a cfd_worker designs a screen, judges identifiability, runs or
  resumes CMA-ES, or applies stop rules and bound checks: the ONE tested library for that search machinery — CALL it,
  never re-author it. `tuning_lib.py` ships: screen_design (SALib Morris trajectories + scipy Latin hypercube + the
  nominal anchor), identifiability (Morris mu*/sigma verdict per parameter and a local-quadratic Hessian for joint
  aliasing, with an UNDERDETERMINATION GUARD that reports "underdetermined" instead of fitting more coefficients than
  points), CMA-ES ask/tell with pickled state whose resume reproduces the ask sequence, batch_size (popsize rounded up
  to the array width), stop_check (target_met with fidelity+basis, budget, stall with restarts, feasibility_collapse),
  bound_report, and the schema-1 design.contract.json writer/validator. JSON-in/JSON-out CLI; no LLM inside any loop;
  deterministic for a seed; selftest with planted known answers.
triggers: ["/cfd-tuning-lib", "tuning_lib", "ask tell", "popsize"]
version: 1.0.0
---
# cfd-tuning-lib — the specialist configures it, the worker calls it, nobody re-writes it

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

In an earlier run the tuning specialist wrote six scripts by hand (screen design, screen analysis, CMA-ES
propose, CMA-ES update, two smoke tests). They worked once. This library is those scripts with planted-answer
tests, so that every campaign runs the SAME loop and two campaigns stay comparable. `campaign_lib` owns the
cases and the results DB; `tuning_lib` owns the search decisions that turn DB rows into the next generation.

## Who calls what
| Role | Calls | Writes |
|---|---|---|
| **parameter_tuning specialist** (`SACoefficientCalibrationAgent` etc.) | `write_contract`, `validate_contract`; may run `screen` and `identify` itself | `contracts/design.contract.json` (STUDY_RECORD_SPEC §6), optionally `identifiability_verdict.json` |
| **cfd_architect** | `validate_contract` while planning the campaign (plancheck `CAMPCONTRACT`) | manifest `plan.campaign` |
| **cfd_worker** (one driver stretch per delegation) | `screen` once; then `drive-script` + submit (the driver job loops `ask` → one array via `campaign_lib.run_generation` → `tell`, which runs `stop_check`) | results_db rows, `phases/optimize_genNN_result.json`, the CMA-ES state + sidecar |
| **cfd_analyst / cfd_judge** | `stop` (re-derive the stop rule from the DB), `bounds`, read the verdict's `jointly_modelled_count` | verdict caveats (`IDENTCLAIM`, `CAMPBOUNDS`, `stop_rederived`) |

**The trace is the results DB.** An `opt_manifest`'s `trace_path` names `results_db.jsonl` when this library ran the
search (opt-search-loop §1 maps its fields to `opt_trace.jsonl`'s).

**The incumbent rule.** "Best" is ALWAYS `campaign_lib.incumbent` over the WHOLE results_db at the stated
fidelity — screen rows and the anchor included. The optimizer's internal best (`incumbent_obj` in the state
sidecar) is bookkeeping for stall detection. `x0` for CMA-ES is the DB incumbent after the screen, never the
nominal, unless `--x0 nominal` is passed on purpose. `stop_check` and `bound_report` read the DB, not the state.

## The exact calls (bash, from the study root; `tools/tuning_lib.py` is the staged copy)
```bash
T=tools/tuning_lib.py; C=contracts/design.contract.json; DB=results_db.jsonl; S=optimizer/cmaes_state.pkl   # drive's path too

python3 $T contract-check $C --baseline handoffs/h-001.request.json      # thresholds vs basis, within 1 %; >= 2 Morris trajectories
python3 $T screen   --contract $C --out phaseA_screen/design.json       # anchor_nominal + screen_morris_NN + screen_lhs_NN
#   -> stage the cases with campaign_lib (mode "explicit"), run, db_append one row per eval_id (failed: objective null)
python3 $T identify --contract $C --db $DB --out identifiability_verdict.json
python3 $T ask      --contract $C --db $DB --state $S --verdict identifiability_verdict.json --array-width 4 --out gen.json
#   -> stage gen.json["candidates"], submit ONE array, db_append every candidate's row (failed ones too)
python3 $T tell     --contract $C --db $DB --state $S --baseline handoffs/h-001.request.json --array-width 4
#   -> prints feasibility_rate, penalty, gen_best, db_incumbent and stop: {action: continue|restart|stop, rule_id}
python3 $T stop     --contract $C --db $DB --state $S --baseline handoffs/h-001.request.json   # judge: re-derive
python3 $T bounds   --contract $C --db $DB                                                      # near-bound rows
# the normal path for the generations: ONE driver job per stretch (ask/run/tell/stop/phase files as code)
python3 $T drive-script . --site run_manifest.json --time 02:00:00 --out optimizer/drive.sh \
        --contract $C --evaluator tools/evaluator.py --verdict identifiability_verdict.json --baseline handoffs/h-001.request.json
#   -> submit optimizer/drive.sh; read optimizer/drive_report.json (status, generations, stop, health, next);
#      `halted` = a FAIL row in `health` (campaign_lib.campaign_health) to fix before the next stretch
#   a suite with validation/guardrail cases (contract `validation`, `top_k`): drive checks the nominal and the best
#   points at the target fidelity on the roles it names
# after a stop: the order is USAGE.md "After a stop"; optimizer/drive_report.json `next` prints it for this study
#   when identify-local asks for more points around the optimum: identify-local . --contract $C --design-out
#   optimizer/local_design.json, then run-points . --contract $C --evaluator tools/evaluator.py --design
#   optimizer/local_design.json --phase local (never --phase screen), then identify-local again
#   a search run by hand (ask/tell) with its state elsewhere: campaign-result . --contract $C --state <that state>
#   no Slurm on this host (a sandbox, never a login node): add --local and the batch commands run their tasks here
#   stages / imported results (spec §6): campaign_lib.py import-piece <study> <name> --kind stage|study|published|provided
#   --source <path|doi|url> --by <you> --params '<json>' [--values '<json>'] [--files a,b]; re-evaluate the
#   parameters once here, after the stage's design review: write <name>_check.json = [{"eval_id": "<name>_check",
#   "params": {...}}], then python3 $T run-points . --contract $C --evaluator tools/evaluator.py --design
#   <name>_check.json --phase <name>_check --fidelity <this study's fidelity matching the import's, usually the target>; then
#   campaign_lib.py verify-import . <name> --by <you> --eval-id <name>_check
```
`ask` is idempotent while a generation is pending: a worker that crashed after submitting gets the SAME
candidates back on resume. `tell` refuses a generation with a missing candidate row; record failures as
`feasible: false, objective: null`. When `tell` returns `action: restart` it has already re-centred a fresh
CMA-ES on the incumbent (sigma0 x1.5, popsize x1.5 rounded to the array width); when it returns `stop`, the
state is marked and a further `ask` raises. Every result is JSON on stdout; a `TuningError` exits 2.

Python, when the worker is already in Python:
```python
import sys; sys.path.insert(0, "tools"); import tuning_lib as tl, campaign_lib as cl
state = tl.cmaes_init(contract, x0_params=tl.incumbent(rows, "coarse")["params"],
                      bounds={n: contract["parameters"][n]["bounds"] for n in free},
                      popsize=tl.batch_size(len(free), array_width=4), seed=contract["screen"]["seed"])
cands = tl.cmaes_ask(state); tl.save_state(state, "optimizer/cmaes_state.pkl")      # ... run, cl.db_append rows ...
state = tl.load_state("optimizer/cmaes_state.pkl"); tl.cmaes_tell(state, cl.read_db(db))
verdict = tl.stop_check(contract, cl.read_db(db), state=state, baseline=baseline)
```

## Dependencies
`numpy`, `SALib`, `scipy`, `cma` — imported lazily, so `--help` and the selftest scaffolding work without them.
`ensure_deps` runs `python -m pip install --quiet SALib scipy cma` ONCE on ImportError and re-imports; if a
package is still missing it raises a `TuningError` naming it. Versions are recorded in the state sidecar and
in `identifiability_verdict.json` (`library_version`). Pin them in the manifest's `plan.environment.packages`
(`[{"package": "SALib", "version": "<pin>"}, ...]`, the import name) and record what ran with `campaign_lib.py
resolve_env` (skill `environment`): a `run_manifest.json`'s, which the CFD gate checks (row ENVRESOLVED), or an
`opt_manifest.json`'s, which `optcheck` does not check.

## The underdetermination guard (why `identify` may refuse to give numbers)
A quadratic-plus-pairwise-interaction model in m active variables has 1 + 2m + m(m-1)/2 coefficients, and a
least-squares fit with fewer feasible points than that returns a clean-looking minimum-norm interpolation
whose eigenvalues mean nothing. `identifiability` therefore restricts the model to the Morris-active set
(mu* above `active_frac` of the largest mu*) and refuses to fit unless feasible points >= coefficients +
`min_points_per_param`, reporting `status: "underdetermined"`, `jointly_modelled_count: 0` and a
recommendation (how many LHS points to add over the active set) instead of a condition number. Prose may
claim at most `jointly_modelled_count` jointly-identified parameters (reportcheck `IDENTCLAIM`).

## Other rules the library enforces
* **Infeasible rows** get objective = 1.10 x the worst FEASIBLE objective of the same generation — bounded,
  not a sentinel. A generation with no feasible row is not fed to the optimizer; `feasibility_collapse` fires.
* **Stop precedence**: `target_met` (incumbent at the rule's `fidelity` <= `threshold`; the threshold must be
  within 1 % of `basis` when a baseline is given), then `feasibility_collapse`, `budget`, `stall` (incumbent
  improved less than `min_rel_improvement` over the last `window` generations since the last restart →
  `restart` while `restarts_used < max_restarts`, otherwise `stop`).
* **Morris with a failed point**: the WHOLE trajectory is dropped from the Morris indices (SALib would spread
  NaN into every mu*); the point stays out, it is never imputed. Fewer than 2 clean trajectories → Morris is
  reported unavailable and the joint model uses every parameter (and will usually hit the guard).
* **Bounds are never violated**: CMA-ES runs in normalized [0, 1] with pycma's box transform; candidates
  are clipped on the way out. `bound_report` flags rows within `near_bound_frac` of a bound, best first.
* **`identify-local` checks its own fit**: when the local quadratic misses its points (residual RMS) or the centre
  by more than 3 x delta (10 x when delta is the spread of only two evaluations of the centre), delta being the
  tolerance its ranges are defined by, it gives no ranges: `status: "not_determined"` with the reason
  (`fit_residual_rms`, `fit_centre_misfit` in `optimizer/local_identifiability.json`), which `campaign-result`
  carries. Within 10 x delta the misfit is more likely noise: evaluate the centre again (3 or more in all) or give
  `--delta` with its source. Beyond it the objective is not quadratic there: evaluate more points closer to the
  centre and run it again with a smaller `--radius-frac`. Or report the uncertainty as not determined.
* **Delegation**: `incumbent`, `db_append`, `stop_check`, `bound_report` delegate to `campaign_lib` when the
  installed copy has them; otherwise the built-in implementation with the same semantics runs.

## Verify
```
python3 tuning_lib.py selftest        # expect: PASS selftest: tuning_lib 297 known-answer cases
python3 -m pytest tests/              # the same suite plus lazy-import and CLI checks
```
Planted answers: two flat parameters come back NOT IDENTIFIABLE; a pair aliased as a sum is isolated by the
Hessian as (Cv1 − sigmaNut)/√2; a 25-point screen for a 21-coefficient model returns "underdetermined" with
no numbers; a 2-free-parameter planted quadratic reaches ≥ 99.9 % of the available improvement in 15
generations (popsize 12, 10 % synthetic failures) and STOP-A fires at the declared threshold, not before; a
flat objective restarts twice then stops on STOP-C; an all-infeasible generation fires STOP-D; a saved state
reproduces the next ask after reload. (A 1e-3 *parameter* distance is not reachable by CMA-ES in 15
generations — measured 4e-3 worst case in 2-D — so the planted criterion is the objective gap.)

## Related
`cfd-campaign-lib` (staging, arrays, harvest, results_db — the rows this library consumes) ·
the tuning agent's `opt-problem-triage` (the identifiability ladder this implements rungs 2–3 of),
`opt-method-select` (why CMA-ES, the popsize rule, restart policy) and `opt-search-loop` (stop rules, failure-rate
alarms) ·
`STUDY_RECORD_SPEC.md` (in the cfd-study-record skill directory) §4 results_db, §6 contract, §7 phase results, §8 gates

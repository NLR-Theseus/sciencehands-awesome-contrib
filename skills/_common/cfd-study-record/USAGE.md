# The study record and the gates — usage card

Generated from the code by `scripts/gen_usage_cards.py`; do not edit by hand (a test fails if this card and the code disagree).
**Read this card instead of the source.** Everything below is the exact interface.

The spec, `STUDY_RECORD_SPEC.md`, is in this directory; the section is given for each file.

## Record files: who writes each, and with which call

| File | Written by | How | Spec |
|---|---|---|---|
| `STATE.json` | lead | `campaign_lib.write_state` / `read_state` | §2 |
| `skills_read.json` | every reader | `campaign_lib.py record_skill_read ... --role <you>` | §3.2 |
| `results_db.jsonl` | worker (through the generation driver) | `campaign_lib.db_append`, `read_db`, `validate_db_row` | §4 |
| `handoffs/h-NNN.request.json / .response.json` | lead / specialist | no library writer yet: write per §5 and take every timestamp from `date -u +%Y-%m-%dT%H:%M:%SZ`, never type one | §5 |
| `contracts/design.contract.json` | parameter_tuning_agent | `tuning_lib.write_contract`; check `tuning_lib.py contract-check` | §6 |
| `contracts/model.contract.json` | machine_learning_agent | `ml_lib.write_model_contract`; check `ml_lib.py contract-check` | §6 |
| `phases/<phase>_result.json` | the producing sub-agent | `campaign_lib.write_phase_result`; consumer: `require_phase` | §7 |
| `lockbox.json` | lead | `campaign_lib.lockbox_init` once, `lockbox-record` before each contact | §3.1 |
| `verdicts/judge_checks.json` | judge (runner) | `campaign_lib.py judge-checks <study_root>` | §3.1 |
| `verdicts/*_verdict.json` | analyst / judge / plan verifier | written per the §3 schema; checked by `verdict_evidence_problems` | §3 |
| `provenance/overlay.json` | architect | a copy of the installed skills/OVERLAY_MANIFEST.json | §3.1 |

## Gates

Every pack has its own `gate.sh` (a copy of one of the files below). Run `bash gate.sh <mode> ...`. The last line is the verdict: `GATE PASS`, `GATE N/A`, `GATE INCONCLUSIVE` (exit 3, nothing verified) or `GATE FAIL` (exit 1). Only `GATE PASS` is a pass.

### `gate-cfd.sh` — CFD (lead, architect, worker, analyst, judge, plan verifier)

| Mode | Arguments | Rows it can emit |
|---|---|---|
| `case` | <case_dir> <model> | CASE, MODEL, LIBS, THERMOMODEL, TRANSPORTMODEL, VISCMODEL, RESIDCTRL, PATCHBC, QOIPATCH, CYCLIC, WALLPATCH, SAMPLEFMT, CPKEYS, FOAMHEADER, CHURN |
| `plancheck` | <manifest.json> (incl. MODE-E campaign rows + study-record TOOLS/CAMPCONTRACT/CAMPSTOPFID/HANDOFFSEQ from tools/ contracts/ handoffs/ phases/ next to the manifest) | PLAN, PLANJSON, PLANMODE, PLANENV, PLANEXEC, PLANOFVER, ENVDECL, OVERLAYPROV, PLANSKILLS, PLANASK, PLANPHYS, PLANEXPECT, PLANACCEPT, CAMPBLOCK, CAMPPARAM, CAMPOBJ, CAMPFAIL, CAMPSPLIT, CAMPIDENT, CAMPBUDGET, CAMPSUITE, CAMPANCHOR, TOOLS, CAMPCONTRACT, CAMPSTOPFID, HANDOFFSEQ |
| `campaigncheck` | <manifest.json> (+ CAMPDBMIN/CAMPBOUNDS/CAMPPHASES from results_db.jsonl + phases/ next to the manifest) | CAMPAIGN, CAMPJSON, CAMPRESULT, CAMPANCHORRUN, CAMPANCHORTOL, CAMPGENS, CAMPDB, CAMPTEST, CAMPDBMIN, CAMPBOUNDS, CAMPPHASES, CAMPLOCKBOX |
| `litcheck` | <literature.json> | LIT, LITJSON, LITAVAIL, LITFORM, LITTIER, LITCITE, LITVERIFIED, LITREF, LITEMPTY |
| `contractcheck` | <contract.json> [baseline_request.json] (method contract checked here; a design contract is routed to tuning_lib.py contract-check, a model contract to ml_lib.py contract-check) | CONTRACT, CONTRACTKIND, CONTRACTJSON, CONTRACTFORM, CONTRACTAPPLIC, CONTRACTSOURCE, CONTRACTFORMDEF, CONTRACTCONSTR, CONTRACTVOCAB |
| `meshcheck` | <case_dir> [min_cells] [expected,patches] [max_aspect] | MESH, MESHCELLS, MESHILLEGAL, MESHTOPO, MESHNONORTH, MESHSKEW, MESHASPECT, MESHDET, MESHCONCAVE, MESHVOLEXP, MESHNONORTHFIX, MESHPATCH |
| `freshcheck` | <case_dir> [min_iters] [walltime_s] | FRESH, FRESHITERS, FRESHFINITE, FRESHWALLTIME |
| `ofcheck` | <case_dir> | OF, OFMODULE, OFVERSION |
| `runcheck` | <case_dir> [expected_ranks] | RUN, RUNLOG, RUNPROCS, RUNFLOOR, RUNFINAL, RUNPREP, RUNCONS, RUNTIME |
| `complete` | <n> <dir>... | COMPLETE |
| `qoicheck` | <csv> [quantity] | QOIROWS, QOIDEGEN, QOISMOOTH, QOISIGN |
| `converged` | <case_dir> [tol%] [window] | CONVERGED |
| `residualfloor` | <case_dir> [floor] [window] | RESID, RESIDFLOOR, RESIDPLATEAU |
| `stationary` | <case_dir> [coeff=Cd] [flat_tol=0.02] | STATIONARY |
| `conservation` | <case_dir> [imbalance_tol%=1.0] | CONSERV, CONTINUITY, MASSBALANCE |
| `operatingpoint` | <case_dir> [Ubar] | OPPOINT |
| `refcheck` | <ref_csv> <run_Re> [fresher_than_file] | REFZONES, REFVARS, REFRE, REFPRIMARY, REFFRESH, REFCITE |
| `magnitude` | <model_csv>... [reference_csv] | MAGNITUDE |
| `meshindep` | <tol%> <coarse> <medium> [fine] | MESHINDEP |
| `judge` | <manifest.json> <committed_model_csv>... | JUDGE, SCOPE |
| `deliverable` | <manifest.json> [posted_text] (+ VERDICTS/JUDGECHECKS from verdicts/) | DELIVER, MANIFEST, SKILLREAD, ENVRESOLVED, ENVSELFCODED, CAMPBEST, CAMPHIST, CAMPGATE, PLOT, MODELS, REFERENCE, REF_RE, QOI, RUNPROV, REPORTCHK |
| `reconcile` | <manifest.json> | RECONCILE, NORM, EFFECT, ANCHOR |
| `reportcheck` | <deliverable_text> <manifest.json> (+ IDENTCLAIM vs identifiability_verdict.json) | REPORTCHK, TIMECHK, TIMECONFAB, IDENTCLAIM |
| `repaircheck` | <case_dir> [manifest.json] | REPAIR, REPAIRREC, REPAIRFALLBACK, REPAIRCONSULT, REPAIRESCALATE, REPAIROUTCOME |
| `yplus` | <case_dir> <wall_treatment> | YPLUS |
| `meshdepth` | <manifest.json> | MESHDEPTH |
| `render` | <manifest.json> | (see output) |

### `gate-ml.sh` — machine_learning_agent

`bash gate.sh mlcheck <manifest.json>` and `bash gate.sh selftest`. It FAILs when:

- manifest field '…' must be an object, got …
- effort tier / mode not declared (problem_card.tier or .mode)
- budget exceeded: … … > cap …
- no data card recorded (ml-data-discipline) — split, leakage checks and controls are unauditable
- data.split.… not recorded (how was the data partitioned?)
- data.leakage_checks not recorded — each mode needs pass/fail/not_applicable+reason
- control '…' not recorded — run it, or record it as …} (presence is required; whether its value is acceptable is your judgement)
- data.split.test_ids_path does not exist on disk: … (the locked partition is unverifiable)
- protocol '…' but data.split.folds_path not recorded — the realized folds are the lockbox on this route and every candidate must be scored on the same ones
- data.split.folds_path does not exist on disk: … (the folds are unverifiable, so equal-footing across candidates is unverifiable)
- handoff.to_optimizer has no decision_variables list (ml-results-package 5b) — a prose hand-off is not a hand-off
- handoff decision_variables[…] is not a named entry
- handoff decision_variable '…' has no bounds — the optimizer's bounds check reads this field
- handoff decision_variable '…' is … but its bounds are not a numeric [lo,hi]
- handoff decision_variable '…' bounds … are not lo<hi
- handoff decision_variable '…' has no bounds source (ref_id|assumed) — an assumed bound must not be laundered across the hand-off
- handoff.to_optimizer.split must name BOTH selection_split and deliverable_split — carrying the split is what stops the optimizer tuning on your deliverable partition
- handoff split names the same partition for selection and deliverable ('…') — that hands the far side a licence to select on the test set
- handoff.to_optimizer.evaluation_interface.measured_cost_s not recorded — the optimizer sizes its whole budget from that number, and an estimate becomes an unfinishable ca
- handoff measured_cost_s must be a positive number of seconds, got … — a budget cannot be sized from prose
- no candidates recorded
- candidate …: metric with no existing run_log (provenance) -> possible fabrication
- no chosen_model
- chosen model has no deliverable metric (the score the deliverable is judged on)
- deliverable metric is a bare value with no provenance — use the documented object
- chosen model deliverable_metric has no value
- deliverable_metric has no existing run_log (provenance) -> possible fabrication
- deliverable_metric.split not named — which partition is this number from?
- deliverable claimed on a training partition ('…') — that is not a generalisation estimate
- deliverable split '…' is the SAME partition the search selected on — select, freeze, then score a different partition
- deliverable_metric.produced_by '…' does not exist — the computing code is not committed
- manifest lists artifact '…' which does not exist -> phantom reference
- hyperparameters were tuned on '…', the SAME partition the deliverable is claimed on -> selection leakage (ml-tune-hyperparameters section 5)
- training.stopped_by '…' is an epoch count, not a convergence criterion
- comparison recorded with no 'protocol' — the protocol must be fixed BEFORE any candidate runs
- comparison does not declare 'equal_budget' — unequal tuning budgets are what void a comparison
- comparison needs at least two candidate results
- spec block present but 'ledger' is empty — record each specified item verbatim
- spec.ledger rows must be objects
- spec row '…' has no verbatim requirement — record the TASK'S words, not a paraphrase
- spec row '…' is marked met with no artifact naming where it was realized
- spec row '…' is '…' but has no entry in spec.deviations -> an undeclared substitution
- spec row '…' has no status (met | not_met | deviated)
- spec.open_rows is not empty: … — an unclosed requirement is NOT_DONE, not done
- declared constraint '…' not recorded in chosen model validity
- no robustness block (ml-robustness) — record it, or record … (presence is required; whether the spread is acceptable is your judgement)
- a-posteriori 'done' but references no existing worker_run_manifest
- a-posteriori 'done' but has no QoI-vs-reference
- a-posteriori required but no coupling_recipe -> the downstream worker cannot run it
- SKILLREAD: skills_required must be a list of `role:name` or `name` entries
- SKILLREAD: … skill(s) declared but no skills_read.json next to the manifest — record each read with campaign_lib.py record_skill_read; an untriggered skill is LISTED, nev
- SKILLREAD: skills_read.json is not valid JSON
- SKILLREAD: declared but never opened:
- OVERLAYPROV: provenance/overlay.json lacks variation_id or file hashes
- OVERLAYPROV: provenance/overlay.json not valid JSON: …

It WARNs (does not fail) when:

- unavailable:true with no 'gap'/'reason' field — say WHAT is missing and what would unblock it
- no current_state — a fresh instance cannot resume without re-deriving context
- candidate …: model form has no literature seed_ref (un-cited)
- deliverable_metric value not found textually in its run_log — confirm the log is the one that produced it
- deliverable_metric.split not named (a-posteriori done) — name the partition anyway if this number is an offline score
- deliverable_metric has a spread but no 'spread_sources' (seed | split | both) —
- data.split.selection_split not declared — cannot verify the deliverable split differs from the selection split
- deliverable_metric.split '…' differs from the declared data.split.deliverable_split '…' — say which partition the number is actually from
- deliverable_metric has no baseline beside it — a score without its trivial baseline is uninterpretable
- deliverable_metric has no 'produced_by' (the committed script that computed it) —
- tuning recorded with no 'split' — say which partition the trials were selected on
- tuning recorded with neither a trial_table nor a trial count — the sweep has no provenance
- tuning score (…) is far better than the deliverable score (…) —
- training block present with no 'status' (converged | undertrained | did_not_converge)
- training.status '…' is not one of converged/undertrained/did_not_converge
- comparison declares equal_budget:false — the ranking is a budget artifact and must be reported as one, not as a model ranking
- comparison does not name its budget currency (trials | compute | wallclock)
- comparison has no trivial baseline row — a ranking with no floor is uninterpretable
- a-posteriori pending — deliverable NOT final until it is run + validated downstream
- validation depth not declared (domain.validation.aposteriori) — the grounding should READ IT FROM THE TASK; defaulting to an offline-only deliverable
- SKILLREAD: no skills_required declared — list the step skills you follow as `<your role>:<skill>` so the gate can check each was opened
- OVERLAYPROV: no provenance/overlay.json — copy the installed OVERLAY_MANIFEST.json there, or the record cannot show which prompt and skill versions ran

### `gate-opt.sh` — parameter_tuning_agent

`bash gate.sh optcheck <manifest.json>` and `bash gate.sh selftest`. It FAILs when:

- manifest field '…' must be an object, got …
- optimization method not declared (name + library + settings + rationale)
- budget exceeded: … … > cap …
- problem_card.gradients='…' but no gradient_check recorded (opt-method-select 3b) — run the finite-difference/Taylor sweep, or record …}
- objective.quantities entries must be named blocks, not bare values
- an objective.quantities entry has no name
- objective quantity '…' has no declared normalization (opt-objective-design 3) — summed raw, the largest-magnitude quantity is the only one being fitted
- objective quantity '…' normalization must be a block with …} (opt-objective-design 10), not a bare value
- objective quantity '…' normalization has no source — a scale chosen silently is an undeclared weighting
- multi-quantity objective with no failure_policy (opt-objective-design 7) — what a failed unit contributes to the aggregate must be stated, or the aggregate is partly mean
- trace_path missing or not on disk -> objective values have no provenance
- trace at … contains no parsable rows
- trace at … unreadable: …
- no best objective recorded
- best objective references an eval_log that does not exist: …
- best.eval_id '…' is not a row in the trace -> the reported optimum has no provenance
- best.objective … does not match trace row … (…) -> reported value is not the evaluated value
- best.eval_id not recorded -> the reported optimum cannot be located in the trace
- best.objective … lies outside the range of feasible evaluated values in the trace -> not an evaluated result
- no convergence criterion recorded
- convergence criterion '…' is an iteration/budget count, not real convergence (\"ran N evals\" != converged)
- convergence claimed MET but no measured value recorded (what was the improvement/step/window?)
- spec block present but 'ledger' is empty — record each specified item verbatim
- spec.ledger rows must be objects
- spec row '…' has no verbatim requirement — record the TASK'S words, not a paraphrase
- spec row '…' is marked met with no artifact naming where it was realized
- spec row '…' is '…' but has no entry in spec.deviations -> an undeclared substitution
- spec row '…' has no status (met | not_met | deviated)
- spec.open_rows is not empty: … — an unclosed requirement is NOT_DONE, not done
- no chosen parameter set
- constraint 'bounds' not recorded for the chosen set
- declared constraint '…' not recorded for the chosen set
- chosen param '…'=… is OUTSIDE its own declared bounds … (was a transform left un-inverted?)
- no robustness block (opt-robustness) — record it, or record … (presence is required; whether the spread is acceptable is your judgement)
- multi_objective.reading must be one of constrained | scalarized | front
- scalarized objectives with no declared weights -> the preference is invented and invisible
- multi_objective.reading is 'front' but no front is recorded
- problem_card declares … objectives but no multi_objective block is recorded
- a-posteriori 'done' but references no existing worker_run_manifest
- a-posteriori 'done' but has no QoI-vs-reference
- a-posteriori required but no coupling_recipe -> the downstream worker cannot run it
- SKILLREAD: skills_required must be a list of `role:name` or `name` entries
- SKILLREAD: … skill(s) declared but no skills_read.json next to the manifest — record each read with campaign_lib.py record_skill_read; an untriggered skill is LISTED, nev
- SKILLREAD: skills_read.json is not valid JSON
- SKILLREAD: declared but never opened:
- OVERLAYPROV: provenance/overlay.json lacks variation_id or file hashes
- OVERLAYPROV: provenance/overlay.json not valid JSON: …

It WARNs (does not fail) when:

- unavailable:true with no 'gap'/'reason' field — say WHAT is missing and what would unblock it
- no current_state — a fresh instance cannot resume without re-deriving context
- no stop_reason recorded — which rule actually ended the search?
- no 'initial' entry — an optimum reported without the objective at the starting point is uninterpretable
- optimizer did not converge (budget-limited) — honest, but the optimum is provisional
- chosen.params is not a name->value mapping — bounds self-consistency cannot be checked
- robustness repeat spread present but no 'spread_sources' (noise | condition_split | both) — declare what the spread includes
- no per-condition values recorded — an aggregate can hide a failure at a single condition
- per-condition values recorded but no worst_condition named
- offline-scored deliverable with no held_out result — tuning conditions alone cannot show generality
- a-posteriori pending — deliverable NOT final until it is run + validated downstream
- validation depth not declared (domain.validation.aposteriori) — the grounding should READ IT FROM THE TASK; defaulting to an offline-only deliverable
- SKILLREAD: no skills_required declared — list the step skills you follow as `<your role>:<skill>` so the gate can check each was opened
- OVERLAYPROV: no provenance/overlay.json — copy the installed OVERLAY_MANIFEST.json there, or the record cannot show which prompt and skill versions ran

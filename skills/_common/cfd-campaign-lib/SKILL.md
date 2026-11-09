---
name: cfd-campaign-lib
description: >
  Use this when a CFD study runs MANY cases as a CAMPAIGN, or any agent reads or writes the study record that gates it
  (results_db, phase files, STATE.json, verdicts) or the lead's task board (board.py): the ONE tested library
  (STUDY_RECORD_SPEC.md in the cfd-study-record skill directory). campaign_lib.py: expand_design, stage_generation (a
  VALIDATED base case per parameter set, runtime-read coeff dict, ONE sbatch array from a caller-supplied site
  header), harvest_generation (a failed case stays failed), aggregate (DECLARED objective: sourced normalization,
  explicit failure_policy), validate_anchor (the evaluator gate), suite variants, and the results_db: db_append,
  incumbent (THE definition of best: the feasible DB minimum at a fidelity), stop_check, bound_report, phase files,
  STATE.json, verdicts, migrate_legacy_db. Generations run as code (tuning_lib drive), never a turn per case.
triggers: ["/cfd-campaign-lib", "campaign_lib", "stop_check", "bound_report", "phase_result"]
version: 1.1.0
---
# cfd-campaign-lib — call the tested campaign loop; do NOT re-author it per task

> **Usage card: `USAGE.md` in this directory** lists every command, every function with its exact signature, and what each writes. Read it instead of the `.py` source; it is generated from the code, so it is never out of date.

## The rule (this is the whole point)
When a task needs **more than a handful of cases of the SAME validated setup**, you do not run them the way you
run one hard case. One from-scratch case cost **159 LLM turns** in one run. A thousand evaluations at that rate
is tens of thousands of dollars of reasoning to do arithmetic a loop does for free.

So: **the agent's turns are spent ONCE on design and validation; the generations then run as code, one
driver job per stretch (`tuning_lib.py drive`) — never a turn per case, and not a turn per generation.** `campaign_lib.py` is the deterministic part. Import it or run it; do not write your own staging,
array-script, harvest or objective code. Two campaigns that re-derived their own loops are not comparable.

## When this skill applies — and when it does NOT
| Situation | Route |
|---|---|
| ONE hard/novel case, built from scratch | NOT this skill — the normal architect → worker → analyst → judge path |
| A validated base case + N parameter sets (sweep, calibration, coefficient search) | **this skill** |
| N is 3 and you will read every log by hand | either is fine; this skill still gives you a results DB |
| The base case is NOT yet validated | **stop** — validate one case first. A campaign over a broken case is N wrong answers. |

## The non-negotiables (each one is a past failure)
1. **The anchor check comes first.** Run the evaluator at parameters whose answer you already know and call
   `validate_anchor`. Until `anchor_pass` is true you have a fast way to generate wrong numbers, not an evaluator.
   Record the anchor result in the manifest. *A campaign whose ruler was never checked is not a result.*
2. **Coefficients are read at RUNTIME.** Use `coeff_dict=` so the case `#include`s an OpenFOAM dict. If the
   coefficients are compiled into source you pay a `wmake` per evaluation, which dominates every other cost at
   campaign scale and will quietly make the campaign infeasible.
3. **The sbatch header comes from the ACTIVE site, never from this library.** Resolve account/partition/constraint
   with `hpc_user_info` and pass them in. A Perlmutter-flavoured header on Anvil fails, and vice versa.
4. **Every quantity needs a SOURCED normalization.** `aggregate` refuses otherwise. Summing residuals in
   different units silently optimises whichever has the biggest numbers — with a clean trace the whole way.
5. **`failure_policy` is declared, never defaulted.** What a diverged case contributes to the objective is a
   design decision (the tuning agent's `opt-objective-design`). At N=1 you would notice a failure; at N=1000 a sentinel the
   search can exploit will steer it INTO the failure region, because a sentinel looks like a good score.
6. **An unsubstituted parameter is an ERROR.** If a `@@name@@` token is never found, the case ran with the
   template's value — a wrong result that looks correct. The library raises; do not catch and continue.
7. **`tol_frac` on `validate_anchor` is required, with no default.** How close counts as reproducing a known
   answer is a judgement about that quantity; a library must not pick a scientific threshold for you. Declare it
   and record it alongside the anchor result.
8. **Staging drops previous results.** Numeric time directories other than `0`, `postProcessing`, `log.*`,
   `processor*` and `dynamicCode` are NOT copied into the N cases — a 500 MB case × 1000 is 500 GB, and a stale
   time directory can be harvested as if it were this evaluation's output. Add more patterns with `stage_ignore=`.
9. **The array script is relocatable.** It `cd`s to its own directory and refers to cases by bare name, so you can
   stage the generation locally and upload the whole directory unchanged, to the absolute scratch path from
   `hpc_user_info` (the upload tool never expands `$SCRATCH`). Do not hand-edit paths
   into it.

## Where it lives, and how to import it
`_copy_common_skills` installs this into every CFD pack, so from an agent's working directory:
```python
import sys, glob
sys.path.insert(0, glob.glob('**/cfd-campaign-lib', recursive=True)[0])   # or the path you were given
import campaign_lib as cl
```
Do not copy the file into the case — a copied library drifts, and two campaigns run with different copies
are not comparable.

## What this library does NOT generate
`expand_design` does **grid** and **explicit** only. A Morris trajectory design, an LHS, a Sobol sequence or a
CMA-ES population are produced on the **optimizer side** and passed in as `mode: "explicit"`. That is
deliberate: the search method is a scientific decision (the tuning agent's `opt-method-select`), not a library default. A full
factorial grid over more than ~4 parameters is useless — 3^40 is not a design.

## Array size is a site limit, not a library limit
`n_params x m_cases` can exceed the cluster's `MaxArraySize` (often 1001). Check it on the ACTIVE site
(`scontrol show config | grep MaxArraySize`) and split a generation across several arrays if needed — sbatch
rejects an oversized array with an error that does not mention the limit.

## The call sequence (one generation)
```python
import campaign_lib as cl

sets = cl.expand_design({"mode": "grid", "parameters": {"a1": [0.28, 0.31, 0.34]}})
man  = cl.stage_generation(
    base_case, sets, root, generation=0,
    sbatch_header=hdr,                 # from hpc_user_info — account/partition/...
    run_cmd="./Allrun",
    coeff_dict="constant/campaignCoeffs",      # runtime-read; preferred
    substitutions=["system/fvSolution"],       # @@name@@ tokens; for dict entries
    stage_ignore=["reference"])                # optional: extra things not to copy
```

Before the first generation, prove the ruler:
```python
anchor = cl.validate_anchor(extract_fn(known_case), {"xr": 7.665}, tol_frac=0.02)
assert anchor["anchor_pass"], anchor["rows"]
```
Then **you** (the agent, one turn) submit and check once:
* `hpc_upload_file` / `hpc_write_file` if the tree is not already on the site
* `slurm_submit` on `man["array_script"]`
* one `slurm_status` after the submit — it reports the PARENT allocation, so confirm per-task completion from the
  artifacts on disk, not from the job state alone. Wait only as your prompt allows; otherwise record the job id
  and end the turn: a later turn collects it

Then back to the library:
```python
rows = cl.harvest_generation(man, extract_fn)   # extract_fn uses cfd-postprocess-lib
res  = cl.aggregate(rows, objective_spec)
for r in res["per_case"]:
    cl.record(db, {"generation": 0, **r})
```

## Multi-case campaigns — a SUITE (the MIT-closure shape)
A single-case campaign sweeps parameters over ONE validated setup. A closure calibration scores **every parameter
set on a SUITE of validated flows, each with its OWN reference** — so one "evaluation" is M simulations, not one,
and the array is `n_params × m_cases`.

The **suite manifest** is the handoff artifact: **phase 1** (build + validate each flow, one ordinary case task
each) *produces* it; **phase 2** (the campaign) *consumes* it. It exists so "is the suite ready?" is **checkable
rather than believed** — every entry names the gate verdict that validated it.

```python
suite = cl.load_suite("suite_manifest.json")          # [{id, base_case, role, reference, validated_by}, ...]
cl.validate_suite(suite, ["cf_rmse"])                 # refuses: no validated_by, missing per-case reference,
                                                      # duplicate id, bad role, missing dir, no train case
man  = cl.stage_suite_generation(suite, psets, root, generation=g,
                                 sbatch_header=hdr, run_cmd="./Allrun",
                                 coeff_dict="constant/campaignCoeffs",
                                 roles=("train",))    # TEST cases are NOT staged for the search
rows = cl.harvest_suite_generation(man, extract_fn)
res  = cl.aggregate_suite(rows, objective, suite, roles=("train",))
res["best"]["parameters"]                             # the winning parameter set
```

Three things to understand:
* **Each flow's error is normalized by ITS OWN reference.** `normalization: "reference"` means *that case's*
  reference. One shared reference across different flows is not a comparison — the selftest proves the two give
  materially different answers.
* **`roles=("train",)` keeps the test cases out of the search.** Evaluate them **once**, separately, after θ\* is
  frozen. A parameter set chosen with any sight of the test cases is not a result.
* **`failure_rate` now counts per CASE.** With a suite, one flow failing across every parameter set is invisible in
  a per-parameter-set objective if your policy is `skip` — watch `n_failed_cases` and `n_cases_used`, not just the
  objective.

**The anchor check matters M times more here.** A broken ruler on ONE of ten flows silently poisons the whole
objective and never shows up in the aggregate. Anchor every case in the suite, not just the first.

## Resume discipline
`expand_design` is order-stable, so task ids are reproducible. `completed_task_ids(db, gen)` gives the ids
already recorded `ok`, so a resumed generation re-runs only the gaps. **Own your job:** a campaign that
re-runs completed cases on every resume costs N× what it should and its results DB grows duplicates.

## Watch the failure rate, not just the objective
`aggregate` returns `failure_rate`. A rising failure rate across generations usually means the search has walked
into a region where the solver cannot converge — the objective may still look like it is improving if your
sentinel is generous. Treat a climbing failure rate as a reason to stop and re-examine the bounds, not as noise.
Two alarms: a failure rate above zero at the start is a broken evaluator, not a baseline: STOP and fix it; a rate
rising during the search is the search walking into an infeasible region: re-examine the bounds, and report it.

## The study record — the artifacts ARE the protocol (STUDY_RECORD_SPEC.md in the cfd-study-record skill directory)
a screen row that beat the optimizer never entered the campaign's results, a stop threshold computed
from the FINE baseline was labelled COARSE, and the judge's verdict lived only in a chat reply. Every one of those
is now a typed file this library writes or refuses, and a `gate.sh` row reads the same file.

**§4 `results_db.jsonl` — `incumbent` is the DB minimum and there is NO other definition of best.**
```python
cl.db_append(db, {"eval_id": "screen_m06", "phase": "screen", "generation": None, "fidelity": "coarse",
                  "params": {...}, "objective": 0.0021303, "feasible": True, "status": "converged",
                  "job_id": "4242_6", "wall_s": 64, "case_dir": "phaseA_screen/m06", "ts": "...Z"})
rows = cl.read_db(db)
best = cl.incumbent(rows, "coarse")          # feasible row with the minimum objective AT THAT FIDELITY (None if none)
x0   = cl.x0_from_db(rows, "coarse")         # the optimizer starts HERE — screen rows included, always
cl.db_range(rows, "coarse")                  # {min, min_eval_id, max, n} for the phase result file
```
`db_append` validates the §4 row (every key present and typed), is append-only, refuses a duplicate `eval_id`,
refuses a `status: "failed"` row that carries an objective (a failed case is `objective: null, feasible: false` —
never a made-up value) and refuses `feasible: true` with no objective. The optimizer's internal best is NOT the
campaign's best: `campaign_result.best` must equal `incumbent(db, target_fidelity)` (with a contract `validation` block: the point
the role cases chose, `validation_selection`) or `gate.sh campaigncheck CAMPDBMIN` fails.

**§6 stop rules and bounds**
```python
res = cl.stop_check(contract, rows, state=sidecar, baseline=handoff_request)   # or baseline={"objective_coarse": ...}
res["stop"], res["action"]            # action: "continue" | "restart" | "stop"
res["rule_id"], res["reason"], res["provisional"], res["flags"], res["checked"], res["incumbent"]
rep = cl.bound_report(rows, contract["parameters"], contract["bounds_protocol"]["near_bound_frac"],
                      fidelity="coarse", top_k=3)        # [{eval_id, objective, near: ["Cb1@ub", ...]}], best first
```
`target_met` needs `fidelity` (the lib raises without it) and is compared only against rows of that fidelity; its
`threshold` is RECOMPUTED from `basis` (`"0.9 * baseline.objective_coarse"`) against the baseline, and a stated
threshold more than 1 % off is flagged and the recomputed value used (0.00249 = 0.9 × fine, labelled coarse).
A hit at a non-target fidelity is `provisional` — confirm at `optimizer.target_fidelity` before claiming. `budget`,
`stall` (window / min_rel_improvement / max_restarts → `action: "restart"` until restarts run out) and
`feasibility_collapse` follow the contract fields. `state` is the optimizer sidecar (`generation`, `history`,
`restarts_used`, `incumbent_obj`); an `incumbent_obj` worse than the DB incumbent is flagged.

**§7 phases, §2 STATE.json, §3 verdicts**
```python
cl.require_phase(root, "screen")            # raises naming phases/screen_result.json if the previous phase never ran
cl.write_phase_result(root, "optimize_gen02", {"producer": "cfd_worker", "db_range": ..., "bound_report": ...})
st = cl.read_state(root)                    # None => INTAKE;  cl.write_state(root, st) validates the state name
v  = cl.verdict_valid(root/"verdicts/judge_verdict.json", root/"run_manifest.json", "judge",
                      require_checks=cl.JUDGE_CAMPAIGN_CHECKS)     # {"valid", "problems", "verdict"}
```
A verdict counts only if `producer_kind` is not `cosolver` (for analyst/judge), `verdict ∈ {PASS,FAIL,REVISE}`,
a `FAIL` carries blockers with a `fix_owner`, and `subject.manifest_sha256 == cl.sha256_file(manifest)` — a stale
verdict is not a verdict.

**Bringing an existing study under the gates**
```python
cl.migrate_legacy_db("phaseB_cmaes/cmaes_trace.jsonl", "phaseA_screen/results.csv", "results_db.jsonl",
                     screen_fidelity="coarse")     # -> {n_screen, n_optimize, incumbent: {fidelity: {...}}}
```
converts artifacts of that kind (trace rows `eval_id/iter/fidelity/params/objective`; screen CSV
`case_id,source,<params>,RMSE,converged,job_id,wall_time_s`) into §4 rows — unconverged screen cases become honest
failed rows — so `campaigncheck CAMPDBMIN/CAMPBOUNDS/CAMPPHASES` can run on it. `screen_fidelity` is required: the
CSV carries none and the library never defaults one.

`tests/run_gate_fixtures.sh` drives `gate.sh` over a fixture study that reproduces that defect and its corrected twin
(`tests/make_fixtures.py` regenerates them).

## Verify
```
python3 campaign_lib.py selftest             # expect: PASS ... all 180 known-answer cases
bash tests/run_gate_fixtures.sh              # expect: FIXTURE TEST PASS (defective twin fails CAMPSTOPFID/CAMPDBMIN/CAMPBOUNDS)
```
Every guard above has a negative case in that suite, including one that proves the three aggregation modes
genuinely differ, a DB where a screen row beats the optimizer incumbent, a stop threshold that mislabels its
fidelity, a stale verdict and a cosolver-written judge verdict — a check that cannot fail is not a check.

## Related
the tuning agent's `opt-objective-design` (the six decisions that turn reference data into a scalar),
`opt-search-loop` (pre-flight probes, failure-rate alarms, resume) and `opt-problem-triage` (the identifiability
ladder — screen BEFORE you spend) · `cfd-postprocess-lib` (the extractor `extract_fn` should call) · the ML and
tuning agents' `hpc-run`, whose wall-limit rule is: size the limit to the MEASURED cost (units × measured per-unit
cost + margin) · `cfd-tuning-lib`
(screen design, identifiability, CMA-ES ask/tell — delegates incumbent/stop_check/bound_report to this library) ·
`STUDY_RECORD_SPEC.md` (in the cfd-study-record skill directory) (the file contract these functions implement; `gate.sh` rows TOOLS CAMPCONTRACT
CAMPSTOPFID HANDOFFSEQ CAMPDBMIN CAMPBOUNDS CAMPPHASES VERDICTS JUDGECHECKS IDENTCLAIM read the same files)

## Judge runner (spec §3.1)
`campaign_lib.judge_checks(study_root, manifest="run_manifest.json", report=None)` / CLI
`python3 campaign_lib.py judge-checks <study_root> [--report report.md]` → `verdicts/judge_checks.json`, exit 1 when the
floor is FAIL. `verdict_evidence_problems(verdict, checks)` and `verdict_valid(..., checks_path=...)` apply the
evidence-bound rules (stale inputs, PASS over FAIL, FAIL without evidence, malformed claims, silent flips).

## Lockbox (spec §3.1)
`lockbox_init(study_root, max_contacts, test_cases, allowed_phases)` once; `lockbox_record(study_root, purpose, cases,
by, phase)` before every test-set contact (raises beyond budget or outside an allowed phase: stop, do not continue;
`tuning_lib.py final-eval` records its own);
`lockbox_violations(doc, rows)`; CLI `lockbox-init`, `lockbox-record`, `lockbox-status`. Gate row `CAMPLOCKBOX`.

## Generation driver (spec §4b) — the loop is code
`warm_start_case(base, converged_time, dst, sweeps)`, `write_array_script(...)` (run + scorer + cleanup for the file
quota), `submit_array`, `wait_array`, `harvest_scores`, and `run_generation(study_root, generation, candidates,
fidelity=..., stage_fn=..., run_cmd=..., job_name=..., post_cmd|score_fn=...)` which appends §4 rows and checkpoints in
`optimizer/loop_checkpoint.json`; calling it again after an interruption resumes on the same job. Pair with tuning_lib
ask/tell and `stop_check`. Warm-start validity is per model: re-validate the sweep count against full convergence
before trusting it for a new correction (September validated 2500 sweeps for one model direction only).

## The task board and the commit check (`board.py`, domain-free)

`board.py` in this directory keeps `tasks.md` (a lead's task board; any owner's record of what people said) and
checks a push before it happens; it runs in your sandbox, never on the cluster. Run `python3 board.py --help`; its
header lists every command. The ones agents use:
- `open <tasks.md> <id> --member <id> --box <min> [--turn-start <UTC>] [--continues <old id>]` — the brief's TASK and
  time-box lines from the clock (a box over 60 minutes is refused), the row marked running, and every standing
  instruction from a person, to quote in the brief. `close <tasks.md> <id> <status>` records the result.
- `instruction <tasks.md> --from <who> --link <comment> --text-file - [--supersedes '<clause>']`, the text verbatim on
  standard input from a quoted here-document (`<<'EOF'`: quotes and `$` stay as written); `ask` and `answer` for a
  question waiting on a person (the reply becomes an instruction carrying its question; `--from` when someone else
  replies); `show <tasks.md>` for the instructions, open questions and tasks not done.
- `commit-check <repo>` before a push: FAILs on a file over 5 MB or more than 100 000 added lines (bulk outputs:
  meshes, fields, checkpoints, full logs); commit the recipe, a summary, a log's tail and the bulk file's `sha256sum`.

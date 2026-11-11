---
name: cfd-evaluator-build
description: >
  Turn a VALIDATED base case into an EVALUATOR — a deterministic `parameters -> objective` callable — and prove it
  before spending a campaign on it. Covers the four build steps (make the varied quantities runtime-read so one
  compiled solver serves every evaluation; write `extract_fn` on top of cfd-postprocess-lib, never fresh numerics;
  declare the objective per the plan's campaign block; wire it to cfd-campaign-lib) and the ONE non-negotiable gate:
  the ANCHOR CHECK — at parameters whose answer is already known, does the evaluator return that answer? Until it
  does, you have a fast way to generate wrong numbers. Then runs the campaign as ONE driver job per stretch
  (tuning_lib drive), never a turn per case or per generation. Use when the architect's plan is MODE E
  (CAMPAIGN) — a parametric sweep, a calibration, or a closure-coefficient search over a base case that is already
  validated. Do NOT use it to build a case from scratch.
triggers: ["/cfd-evaluator-build", "build evaluator", "coefficient search", "iterative search", "anchor check", "generation loop", "many evaluations"]
version: 1.0.0
---
# cfd-evaluator-build — build the evaluator, PROVE it, then let the loop do the work

## What you are being asked for
Not a result. **A validated evaluator: by default your task ends when its anchor check passes** (work-breakdown's
D1). The screen (D2), each optimizer stretch (D3) and the after-stop sequence (D4) are later tasks unless your brief
includes them (a SCREEN brief may ask for the evaluator and then the screen); never run past what the brief asks.
The sections below that run them are those tasks' procedure.

```
evaluator(parameters: dict) -> {objective: float, per_case: [...], status, provenance}
```

Deterministic. Same parameters in, same number out. **No LLM inside it** — that is the whole point: one
from-scratch case cost 159 LLM turns, so a 1000-evaluation campaign that reasons per case cannot be afforded.
Your turns go into building and proving this once; then the generations run as code, **one driver job per
stretch**.

## Precondition — refuse if it is not met
**The base case must already be validated**, with a known answer for at least one quantity you will measure. If the
plan hands you an unvalidated base case, **STOP and say so**: a campaign over a broken case is N wrong answers
delivered confidently, which is worse than no answer. Validate one case through the normal path first.

## Not every sweep is a campaign
An **enumerated** list of values fixed before you start (3 values of one coefficient) is a bounded sweep —
`cfd-experiment` handles that with one array and is the right route. This skill is for an **iterative**
search where the next points depend on the last results. If the point list is fixed up front, you do not
need an evaluator or generations.

## Step 1 — make the varied quantities RUNTIME-read
This is the step that decides whether the campaign is affordable at all.

* **Closure coefficients / model constants** → have the solver read them from an OpenFOAM dict that the case
  `#include`s, then pass `coeff_dict="constant/campaignCoeffs"` to `stage_generation`. One compiled solver serves
  every evaluation.
* **Ordinary dictionary entries** (relaxation, a BC value, a transport property) → put a `@@name@@` token in the
  template and list the file in `substitutions=[...]`.

**If the varied quantity is currently compiled into source, fix that before running anything.** A `wmake` per
evaluation dominates every other cost and will quietly make the campaign infeasible — minutes of compiling per
case, days across a campaign. Changing the model to read a dict is a `cfd-code-modify` job, done once.

## Step 2 — write `extract_fn` on top of the tested library
```python
import postprocess_lib as pl

def extract_fn(case_dir):
    x, cf = pl.extract_cf(f"{case_dir}/postProcessing/.../wallShearStress...", Ubar=Ubar)
    # in x/H, the anchor's coordinate (H: the length the reference normalizes x by); the primary bubble's end
    return {"xr": pl.main_reattachment(x / H, cf)}
```
**Do not author extraction numerics here.** Every recurring correctness bug in this system came from an LLM writing
Cf/gradient/crossing code fresh. `extract_fn` returns `None` (or raises) for a case that produced nothing usable —
the library records that as `failed` and the declared `failure_policy` decides what it contributes. **Never return
a made-up value for a failed case.**

## Step 3 — THE ANCHOR CHECK (non-negotiable, before any generation)
**The record is `python3 tuning_lib.py anchor-check <STUDY_ROOT> --contract <c> --evaluator tools/evaluator.py`:** it
runs the nominal point once through the evaluator (eval_id `anchor_nominal`, so the screen skips it), compares the
objective with the contract's `anchor.expected` within `anchor.tol_frac`, and writes `phases/anchor_result.json`;
a FAILED anchor makes run-points and drive refuse. The Python check below is the quick look before it, on a case you
already have:
```python
import campaign_lib as cl
anchor = cl.validate_anchor(extract_fn(known_case_dir),
                            {"xr": 7.665},            # from the plan's grounded anchor
                            tol_frac=0.02)            # DECLARE it; there is no default
assert anchor["anchor_pass"], anchor["rows"]
```
Run the evaluator at parameters whose answer you already know and confirm it reproduces that answer. **Record the
anchor block (quantity, expected, got, rel_error, tol_frac) in the run manifest.**

If it fails, the fault is in your evaluator, not the physics — wrong sample file, wrong column, wrong
normalization, stale results harvested from the template. Fix it and re-check. **Do not proceed
on a failed anchor and do not widen `tol_frac` to make it pass** — that is how a broken ruler gets blessed.

## Step 4 — package the evaluator; the driver runs the generations
Write the evaluator ONCE as `tools/evaluator.py`; `tuning_lib.py drive` imports it and loops on the cluster:
```python
# tools/evaluator.py -- the only study-specific part of the campaign loop
RUN_CMD = "./Allrun"                                  # run inside each case dir by its array task
POST_CMD = "python3 score.py > /dev/null"             # writes score.json {"objective": float|null, "feasible": bool}
def stage(study_root, eval_id, params, fidelity, roles=("train",)):   # one evaluation's case dir, on the mesh named by `fidelity`
    ...                                               # e.g. campaign_lib.warm_start_case + the runtime coeff dict
    Path(case_dir, "roles.json").write_text(json.dumps(list(roles)))   # final-eval stages roles=("test",) and checks this
    return case_dir
def array_kwargs(fidelity):                           # optional: account, partition, time_limit, ntasks (mpirun -np N),
    return {...}                                      #   nodes, cpus_per_task, env_lines
```
The screen: `tuning_lib.py screen` writes the design, `tuning_lib.py run-points --design <it> --phase screen` runs it
as one array (each call returns within `--deadline-min 4`; when the array outlasts your task, hand off its job
id and a later task calls it again — nothing is resubmitted). The generations: `tuning_lib.py drive-script` →
submit → read `optimizer/drive_report.json` (`USAGE.md` in the cfd-tuning-lib directory). Wait for either only when
it ends inside your time box; otherwise hand off its job id (worker prompt, hard rule 2 and rule 5). At
the end `tuning_lib.py campaign-result` writes the manifest's `campaign_result`. When `identify-local` asks for more
points around the optimum, `identify-local --design-out optimizer/local_design.json` writes them and `run-points
--design optimizer/local_design.json --phase local` runs them: their own phase, never the screen's. The driver does
what the steps below describe, for every generation.

### What one generation is (the driver does this; by hand only to debug)
```python
sets = cl.expand_design(plan["campaign"]["design"])          # or the optimizer's proposal
man  = cl.stage_generation(base_case, sets, root, generation=g,
                           sbatch_header=hdr,                # from hpc_hpc_user_info
                           run_cmd="./Allrun",
                           coeff_dict="constant/campaignCoeffs")
```
Then, in **one** turn: upload the generation directory if it is not already on the site, `hpc_slurm_submit` on
`man["array_script"]`, one `hpc_slurm_status` check, then wait only if the array ends inside your time box,
else hand off its job id (worker prompt, hard rule 2). The script is relocatable, so the whole directory can be
staged locally and uploaded unchanged.

**`hpc_slurm_status` reports the PARENT allocation, not per-task state.** So confirm completion from the artifacts on
disk — every case must have produced its output — not from the job state alone. A COMPLETED array whose tasks
silently failed looks identical to a successful one from `squeue`.

Then back to the library: `harvest_generation` → `aggregate` → `record`. Resume with
`completed_task_ids(db, g)` so a re-entry re-runs only the gaps; only `ok` rows are skipped, so genuine failures
are retried deliberately.

## Step 4b — if the plan carries a SUITE, use the suite API
**With the driver:** make ONE evaluation directory per parameter set that holds the N sub-cases:
`evaluator.stage()` stages each flow's case (on that flow's production mesh when `fidelity` is `production`, on its
finer mesh when it is `finer`: the suite's fidelity names; a suite on trusted meshes has only `production`) under
it, `RUN_CMD` runs them (a loop, or one task per flow inside the job), and `POST_CMD` scores them with
`aggregate_suite` into the ONE `score.json` the driver reads. The contract's `anchor` is the aggregate at the
nominal parameters; anchor every flow separately here with `validate_anchor` before any generation. **Held-out
flows:** `stage(study_root, eval_id, params, fidelity, roles=("train",))` — the search always stages the training
flows; `tuning_lib.py final-eval` calls it ONCE with `roles=("test",)`, `tuning_lib.py role-check` with
`roles=("validation",)` or `roles=("guardrail",)` for those cases (contract `validation`), and the score then
aggregates those flows (`aggregate_suite(..., roles=roles)`; write them as `roles.json` in the evaluation directory
— `final-eval` refuses a stager that does not, since it would score the training flows — and let `POST_CMD` read
it). **MPI per evaluation:** `array_kwargs(fidelity)` returns `{"ntasks": N, "cpus_per_task": <the active row's
cpus_per_task>}` for a case run with the active site's launcher (`-n`/`-np` N). A campaign over MANY validated flows (the MIT-closure shape) uses the suite functions, not the
single-case ones. With the driver, the suite lives inside each evaluation as above (one array task per parameter
set; give the task the cores to run its flows side by side, or they run one after another): `load_suite` and
`validate_suite` before staging, `aggregate_suite(..., roles=("train",))` in `POST_CMD`. Without the driver:
`load_suite` → `validate_suite` → `stage_suite_generation(..., roles=("train",))` → `harvest_suite_generation` →
`aggregate_suite(..., roles=("train",))`; that array is `n_params × m_cases` tasks, so keep it within the site's
`MaxArraySize` (`scontrol show config`) or split it.

* **`validate_suite` first, and let it refuse.** A case with no `validated_by` is a case nobody validated.
* **Anchor EVERY case in the suite**, not just one. A broken ruler on one of ten flows poisons the whole objective
  and is invisible in the aggregate.
* **Keep the test cases out of the search** (`roles=("train",)`), then evaluate them **once** after θ\* is frozen.
* Report `n_failed_cases` and `n_cases_used` per parameter set — with `skip`, one flow failing everywhere is
  otherwise invisible.

If the plan asks for a suite campaign but the suite is not validated, **STOP**: that is phase 1 work (build and
validate each flow as an ordinary case task), not something to improvise inside a campaign.

## Step 5 — watch the failure rate as hard as the objective
`aggregate` returns `failure_rate`. **A rising failure rate with an improving objective is the campaign's most
dangerous signature:** the search has walked into a region where the solver cannot converge, and a generous
sentinel makes that region look attractive. Stop and re-examine the bounds; do not keep going because the number
is going down. Two alarms: a failure at the start (the anchor, or any flow of a suite at the nominal point: Steps 3
and 4b) is a broken evaluator, not a baseline: STOP and fix it. Failures in the screen and the search are
information about the box: 20 % or more of the screen failed or infeasible (`campaign_health` HEALTHFAILURES WARN),
or a rate rising during the search, is the search walking into a region the evaluator cannot handle: re-examine the
bounds, and report it. A case that fails on every candidate is a setup defect, never the search
exploring.

## Step 6 — gate your OWN result before reporting
```
bash $G campaigncheck <manifest>
```
Have `tuning_lib.py campaign-result` write the manifest's `campaign_result` block (never type it): it carries
`best`, `generations` (each with `objective` AND `failure_rate`), `results_db`, and `anchor_result` copied from
`anchor-check`'s `phases/anchor_result.json` (the EXECUTED check with its rows and `tol_frac`) — then run the gate and fix every FAIL before you report. The gate exists because *"I checked the anchor"* in
prose is not a record: an anchor declared in the plan but never run FAILs `CAMPANCHORRUN`, and a test set
evaluated more than once FAILs `CAMPTEST`.

## What to report back
* the **anchor block** — without it the numbers are unverified by construction
* per generation: `n_used`, `n_failed`, `failure_rate`, best objective, the parameters that produced it
* the results DB path and the manifest path for every generation
* the total **measured** cost per evaluation, so the next campaign can be budgeted rather than guessed
* honestly, any generation whose failure rate rose, and what you concluded

## Related
`cfd-campaign-lib` (the loop you call — never re-author it) · `cfd-postprocess-lib` (the extraction primitives) ·
`cfd-code-modify` (making coefficients runtime-read). Not in your pack: the tuning agent's `opt-objective-design`
(the objective's six decisions) and `opt-search-loop` (pre-flight probes, failure alarms, resume), whose decisions
reach you in the plan's campaign block; and the ML and tuning agents' `hpc-run`, whose wall-limit rule is: size the
limit to the MEASURED cost (units × measured per-unit cost + margin).

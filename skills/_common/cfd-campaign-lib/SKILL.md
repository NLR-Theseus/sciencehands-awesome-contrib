---
name: cfd-campaign-lib
description: >
  The ONE tested library for running MANY cases as a CAMPAIGN (parametric sweep, calibration, closure-coefficient
  search) — CALL it, never re-author the loop. Ships `campaign_lib.py`: expand_design (grid/explicit, stable task
  order so a resume re-derives the same indices), stage_generation (copies a VALIDATED base case per parameter set,
  writes coefficients as a RUNTIME-read OpenFOAM dict so one compiled solver serves every evaluation, emits ONE
  sbatch array script from a CALLER-supplied site header), harvest_generation (records a failed case as failed
  rather than inventing a value), aggregate (assembles the scalar from a DECLARED objective — sourced normalization
  per quantity, weights, mean/rms/max, explicit failure_policy; nothing is defaulted), validate_anchor (the
  evaluator gate: on KNOWN parameters does it return the KNOWN answer?), and an append-only results DB with
  resume support. Exists because a single from-scratch case measured 159 LLM turns: at that rate a 1000-evaluation
  campaign is unaffordable, so the agent must spend its turns ONCE on design+validation and then one turn PER
  GENERATION, not per case. Common to cfd_worker, cfd_architect, cfd_analyst, and cfd_judge.
triggers: ["/cfd-campaign-lib", "campaign", "parametric sweep", "parameter sweep", "many cases", "job array", "sbatch array", "calibration campaign", "coefficient search", "generation", "evaluator", "optimize coefficients", "batch of cases"]
version: 1.0.0
---
# cfd-campaign-lib — call the tested campaign loop; do NOT re-author it per task

## The rule (this is the whole point)
When a task needs **more than a handful of cases of the SAME validated setup**, you do not run them the way you
run one hard case. One from-scratch case cost **159 LLM turns** on issue #195. A thousand evaluations at that rate
is tens of thousands of dollars of reasoning to do arithmetic a loop does for free.

So: **the agent's turns are spent ONCE on design and validation, and then ONE turn PER GENERATION — never per
case.** `campaign_lib.py` is the deterministic part. Import it or run it; do not write your own staging,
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
   with `hpc_hpc_user_info` and pass them in. A Perlmutter-flavoured header on Anvil fails, and vice versa.
4. **Every quantity needs a SOURCED normalization.** `aggregate` refuses otherwise. Summing residuals in
   different units silently optimises whichever has the biggest numbers — with a clean trace the whole way.
5. **`failure_policy` is declared, never defaulted.** What a diverged case contributes to the objective is a
   design decision (see `opt-objective-design`). At N=1 you would notice a failure; at N=1000 a sentinel the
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
   stage the generation locally and upload the whole directory to `$SCRATCH` unchanged. Do not hand-edit paths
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
deliberate: the search method is a scientific decision (`opt-method-select`), not a library default. A full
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
    sbatch_header=hdr,                 # from hpc_hpc_user_info — account/partition/...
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
Then **you** (the agent, one turn) submit and poll:
* `hpc_hpc_upload_file` / `hpc_hpc_write_file` if the tree is not already on the site
* `slurm_submit` on `man["array_script"]`
* `slurm_status` to wait — note it reports the PARENT allocation, so confirm per-task completion from the
  artifacts on disk, not from the job state alone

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
See `opt-search-loop` for the two failure-rate alarms.

## Verify
```
python3 campaign_lib.py selftest     # expect: PASS ... all 93 known-answer cases
```
Every guard above has a negative case in that suite, including one that proves the three aggregation modes
genuinely differ — a check that cannot fail is not a check.

## Related
`opt-objective-design` (the six decisions that turn reference data into a scalar) · `opt-search-loop` (pre-flight
probes, failure-rate alarms, resume) · `opt-problem-triage` (the identifiability ladder — screen BEFORE you spend)
· `cfd-postprocess-lib` (the extractor `extract_fn` should call) · `hpc-run` (wall limit from MEASURED cost)

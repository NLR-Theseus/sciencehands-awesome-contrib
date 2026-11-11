# Study record specification — artifacts are the protocol

**Schema version 1 · 2026-10-03.** This document is the single contract between every identity and sub-agent in the
CFD team. Prompts tell agents to read and write these files; `gate.sh` checks them; `campaign_lib`, `tuning_lib`
and `ml_lib` produce and consume them. If a prompt and this document disagree, this document wins.

Why it exists: on issue #208 every wrong turn came from an agent not knowing something that already existed on
disk — a judge verdict that lived only in a chat reply, a screen whose best point never entered the campaign's
results, a toolkit nobody had staged. Knowledge that lives in a conversation is lost at the next condensation or
timeout. Knowledge that lives in a typed file is not.

Three rules follow from that:

1. **Every handoff is a file.** A consult, a verdict, a plan, a phase result: each is a JSON file with a fixed
   name, a `producer`, and a timestamp. Chat relays carry pointers to files, never the content.
2. **Every turn starts from STATE.json.** An agent derives what to do next from the study record, not from what
   it remembers. A turn ends by writing STATE.json back.
3. **Gates check files, not prose.** If a gate cannot find the file, the thing did not happen.

---

## 1. Layout

```
STUDY_ROOT/                        one per issue; repo path cases/<study_id>/, mirrored at $SCRATCH/<study_id>/
├── STATE.json                     where the study is; read first, written last, every turn
├── issue.md                       the issue text VERBATIM, saved by the lead at INTAKE (what the judge judges against)
├── run_manifest.json              the manifest (unchanged role: single source of truth for results)
├── skills_read.json               every skill each role opened (campaign_lib.py record_skill_read; §3.2)
├── environment_resolved.json      the interpreter and packages the run got (campaign_lib.py resolve_env)
├── results_db.jsonl               EVERY evaluation of EVERY phase, append-only (§4)
├── approvals.json                 go-aheads for the task's approval points (record-approval; not in the manifest)
├── lockbox.json                   the held-out cases and every contact with them (lockbox-init, lockbox-record)
├── tasks.md                       the lead's task board, in the repo copy only (the lead writes it with board.py in its
│                                  checkout and commits it; skill work-breakdown): people's instructions, open
│                                  questions, one row per worker task
├── manifest_parts/<task>.json     the keys a task merged into run_manifest.json (`campaign_lib.py manifest-merge`)
├── progress.log                   one line per finished piece of a long step (UTC time, who, task id, piece,
│                                  result, file or job id); append-only, by the workers and the library commands:
│                                  the live trace of work nobody can watch
├── notes/<task id>.md             a sub-agent's notes for one task, kept current as it goes (findings, decisions,
│                                  what remains): what a continuation starts from when the task's turn is cut off
├── tools/                         staged at plan time: gate.sh postprocess_lib.py campaign_lib.py tuning_lib.py
│                                  ml_lib.py case_lib.py reference/<files>; paths recorded in plan.environment.tools
├── analysis/<step>.md             a task step with no state of its own (e.g. a short analysis)
├── literature/review.md           the literature_agent's report, saved at PLAN when there is one (§2.1)
├── verdicts/                      one file per review role (§3)
│   ├── plan_verdict.json          cfd_architect's self-gate result (plancheck all-PASS)
│   ├── analyst_verdict.json       cfd_analyst
│   ├── design_review.json         cfd_judge, design review before a campaign spends (§3.1)
│   ├── judge_checks.json          the judge's deterministic runner (§3.1)
│   ├── judge_verdict.json         cfd_judge, final review
│   └── referee_report.md          cfd_judge's one-page report, posted with the result
├── handoffs/                      inter-identity requests and responses (§5)
│   ├── h-001.request.json
│   └── h-001.response.json
├── contracts/                     what a specialist delivers (§6)
│   ├── design.contract.json       parameter_tuning_agent
│   └── model.contract.json        machine_learning_agent
├── phases/                        one result file per executed phase (§7)
│   ├── baseline_result.json
│   ├── screen_result.json
│   ├── optimize_gen00_result.json
│   └── confirm_result.json
└── <case dirs, plots, reports>    as today
```

The **scratch copy is authoritative during execution**; the **repo copy is the checkpoint**, committed at every
state transition. `tools/` is never committed (it is a copy of installed skills); everything else is, except bulk
outputs (meshes, fields, full solver logs), whose path and `sha256sum` the record gives instead (`board.py
commit-check` refuses them before a push).

Agents locate the record with `STUDY_ROOT` recorded in `plan.environment.study_root` and in AGENTS.md. **No agent
ever searches the filesystem for a tool or a file that this layout names.**

---

## 2. STATE.json

Transitions are written with `campaign_lib.py advance-state <study> <STATE> --by <you>`, which stamps `entered_at`
from the clock and appends the history entry; the same state and generation again (a turn that only writes
`--next`) keeps `entered_at` and adds an entry (`at` instead of `entered_at`) only with a `--note` or a person's
`--cost-usd`; a new `--generation` is a transition. The example times below are illustrative, never type one. It writes
`schema`, `study_id`, `state`, `generation`, `entered_at`, `entered_by`, `next`, `history` and an empty `open`;
`issue`, `shape`, `artifacts` and the lists in `open` are optional notes for the lead's next turn, which no gate or
library reads. `shape` is the task's shape: 1 build N cases from flow descriptions, validate each, then a campaign
over the suite; 2 cases given, validated, then a campaign only; 3 one complex case from scratch, no campaign; 4 one
case, verified, then a campaign over its coefficients (a sweep or a search); 5 CFD and ML cooperating, the
deliverable a model.

```json
{
  "schema": 1,
  "study_id": "pehill_issue208_sa_calib",
  "issue": 208,
  "shape": "4",
  "state": "OPTIMIZE",
  "generation": 2,
  "entered_at": "2026-10-03T01:56:00Z",
  "entered_by": "CFDScientistAgent",
  "open": {
    "handoffs": ["h-002"],
    "verdicts_pending": [],
    "must_ask": []
  },
  "artifacts": {
    "manifest": "run_manifest.json",
    "results_db": "results_db.jsonl",
    "tools": "tools/",
    "last_commit": "846d5a55"
  },
  "next": "harvest gen02 array job 21023999, append to results_db, run campaign_lib.tell, write phases/optimize_gen02_result.json, then STATE=OPTIMIZE gen 3 or CONFIRM per stop rules",
  "history": [
    {"state": "INTAKE",   "entered_at": "2026-10-02T20:47:00Z", "by": "CFDScientistAgent"},
    {"state": "PLAN",     "entered_at": "2026-10-02T21:05:00Z", "by": "CFDScientistAgent"}
  ]
}
```

### 2.1 States

| State | Owner of the transition | Enters when | Writes |
|---|---|---|---|
| `INTAKE` | lead | issue received | STATE, AGENTS.md, `issue.md` (the issue text verbatim), branch + draft PR |
| `PLAN` | lead → cfd_architect | intake done; the literature review read (`literature/review.md`, the `literature_agent`'s report the coadvisor linked; none after one ask: say so) | manifest `plan`/`acceptance`, `tools/`, `verdicts/plan_verdict.json`, `literature/review.md` when there is one; a `plan_partial` return (budget or return-by reached): the lead delegates the rest, STATE stays PLAN |
| `PLAN_VERIFIED` | lead | `verdicts/plan_verdict.json` PASS | STATE |
| `BUILD` | lead → cfd_worker tasks (skill `work-breakdown`): case lanes in parallel, a group of cases each | shape needs a case built (3, 4, 1 per case) | case dir, `phases/build_<case>_result.json` |
| `VALIDATE` | lead → cfd_worker tasks: case lanes; a pre-flight over every case as one array | a case exists (built or provided; shapes 1, 2, 3, 4) | `gate.sh case/converged/...` PASS, `phases/validate_<case>_result.json`, manifest `models` |
| `MESH_SETTLED` | lead → cfd_worker tasks: the levels as one array, then judge them and choose the production mesh (one task when it fits the time box; a collect task finishes it when the levels were handed off) | the base case is validated (or a trusted mesh acquired) | the manifest `mesh` block (`levels`, `production`, `tolerance_pct`, `dim`; for a suite, `mesh.cases.<case id>` with one such block per case) and `gate.sh meshdepth` all-PASS: ONE production mesh per case, or a trusted mesh with its spot-check or waiver (`cfd-mesh-independence`). The delegation waits for its levels' array when worker hard rule 2 allows (else a collect delegation finishes the study) and, when production is not the mesh VALIDATE used, re-points `models.<m>.case_dir` to the production case and re-runs `gate.sh case`/`qoicheck` there |
| `BASELINE_DONE` | lead → cfd_worker baseline task (skill `work-breakdown`, B2); the lead checks the file, then advances STATE | every required case validated on the production mesh; the mesh is settled; baseline QoI and solve time measured | `phases/baseline_result.json` (keys `objective_<fidelity name>`, `solve_s_<fidelity name>`, `cores_per_case`) — written by the baseline task with `campaign_lib.py phase-result <STUDY_ROOT> baseline --json '{"producer": "cfd_worker", ...}'` (it stamps the time); a design consult's `inputs.baseline` copies its values (§5) |
| `SWEEP` | lead → cfd_worker task(s) (skill `cfd-experiment`: the plan's FIXED point list as one Slurm array) | baseline done; the point list fixed in the plan (a list that depends on results is a campaign, MODE E) | `phases/sweep_result.json` (`campaign_lib.py phase-result . sweep --json ...`: `producer` plus each point's values, case dir, job id, QoI, gate status, e.g. `{"values": {"Cb1": 0.12}, "case_dir": ..., "job_id": ..., "qoi": {"x_reattach": 5.1}, "gate": "PASS"}`; with no models of its own, `gate.sh deliverable` judges the sweep from these points; `gate.sh render` prints their table, one row per point, which a report pastes as printed and `reportcheck` checks against the record) |
| `CONSULT_REQUESTED` | lead | shape has a campaign or a model (1, 2, 4, 5) | `handoffs/h-NNN.request.json` |
| `CONTRACT_RECEIVED` | lead | `handoffs/h-NNN.response.json` points at a contract that passes `gate.sh contractcheck <contract> <request>` (with the request, so the basis and mesh are checked; the CFD gate routes a design contract to `tuning_lib.py contract-check` and a model contract to `ml_lib.py contract-check`; a specialist runs those directly); or an `implement` request carries a design contract (a tuner-led campaign handed to the simulation owner whole, §5) and the lead's own baseline is measured (BASELINE_DONE): the lead copies the contract unchanged to `contracts/design.contract.json` and runs `campaign_lib.py promote-contract`; a contract written before that baseline (its `produced_at` earlier than `phases/baseline_result.json`'s) is answered `NEEDS_INFO` with the baseline block (`inputs.baseline`, `inputs.mesh`) | STATE; on the request-carried path also `contracts/design.contract.json` and `plan.campaign` |
| `CAMPAIGN_PLANNED` | lead → cfd_architect | contract received | manifest `plan.campaign` (mode E), plancheck all-PASS incl. CAMPCONTRACT |
| `DESIGN_REVIEWED` | lead → cfd_judge (design review) | campaign planned | `verdicts/design_review.json` PASS on the current contract; REVISE → each finding to its `fix_owner`, then re-review |
| `SCREEN` | lead → campaign-lane cfd_worker tasks: first the evaluator (`tools/evaluator.py` and its anchor check, `cfd-evaluator-build`), then the screen | the design reviewed | the anchor row, results_db rows (phase=screen, `tuning_lib.py run-points`), `phases/screen_result.json`, identifiability verdict |
| `OPTIMIZE` | lead → a campaign-lane cfd_worker task, **one driver stretch per task** (`tuning_lib.py drive`: generations until a stop rule, the stretch limit or the job's deadline) | screen done, stop rules not met | results_db rows (phase=optimize, generation=k), `phases/optimize_genNN_result.json` per generation, `optimizer/drive_report.json` |
| `CONFIRM` | lead → cfd_worker task(s) (`tuning_lib.py confirm`) | a stop rule fired | results_db rows at the target fidelity when the search ran at a cheaper one (`phases/confirm_result.json`; an incumbent already confirmed there is reused, not re-run), AND the final check once on the mesh finer than production whenever `mesh.levels` has one (`phases/final_check_result.json`, gate row MESHFINAL); the rows of the small design around the optimum when `identify-local` asks for one (`phases/local_result.json`, §7); manifest `campaign_result` |
| `FINAL_EVAL` | lead → cfd_worker task(s) (`tuning_lib.py final-eval`) | the parameters frozen (`campaign_result`), held-out cases declared in `lockbox.json` | the lockbox contact (recorded FIRST, by the command), results_db rows phase `final` on the held-out cases, `phases/final_result.json` |
| `MODEL_TRAIN` | lead → cfd_worker task(s) running the ML module (shape 5) | model.contract received, dataset ready | `phases/model_train_result.json` |
| `APOSTERIORI` | lead → cfd_worker task(s) (shape 5) | model trained | held-out solver-in-the-loop test rows, `phases/aposteriori_result.json` |
| `ANALYZE` | lead → cfd_analyst | results complete (a campaign: `campaign_result` written by `tuning_lib.py campaign-result`) | `verdicts/analyst_verdict.json`, plot, reference checks; then the lead writes `report.md` (the analyst's `analysis/analyst_report.md` + `gate.sh render` tables), which the judge reviews |
| `JUDGE` | lead → cfd_judge (final review) | analyst verdict exists | `verdicts/judge_verdict.json` (PASS, PASS_WITH_LIMITATIONS or FAIL), `verdicts/referee_report.md` |
| `POST` | lead | judge PASS or PASS_WITH_LIMITATIONS, `gate.sh deliverable` + `reportcheck` PASS | final report (with a Limitations section naming each limitation id), the referee report, issue comment, PR ready |
| `REVISE` | lead → fix_owner | judge FAIL, a design review's REVISE, or a human review comment | the fix, then back to the state that produced the artifact |
| `NEEDS_INFO` | lead | any `must_ask` non-empty, or the next step is one an approval point in `plan.team` guards | the question (or what is to be approved) posted, tagging its owner; wait; a go-ahead is recorded with `campaign_lib.py record-approval` (approvals.json) |
| `DONE` | lead | posted and no open items | STATE |

### 2.2 The turn rule (lead identity)

```
1. cat STUDY_ROOT/STATE.json              (absent: the state is INTAKE)
   and `board.py show <repo copy>/tasks.md`: people's instructions, open questions, tasks not done
2. verify the current state's preconditions FROM FILES (verdicts/, phases/, handoffs/, results_db; an approval
   point in plan.team that guards the next state: approvals.json)
3. do exactly ONE step (one wave of worker tasks — skill `work-breakdown` — one consult, or one post)
4. check the step's outputs from the files (each task's done-check) and write the files the step produces
5. update tasks.md (`board.py close`), AGENTS.md and STATE.json (`campaign_lib.py advance-state`, which stamps
   the time: its state only when the step closes a phase; `next` every turn; no `--cost-usd`: you cannot see your
   cost); commit the repo copy
6. chain or end: answer a person's message first; if the next step needs no outside input and fits in what is left
   of the turn, go back to 1 for it (the state and the board are read again); otherwise end the turn
```

Chaining and the turn's time ceiling, how worker work is cut into tasks and waves, and waiting for a handed-off job
are the lead's own rules: its identity prompt §2 and skill `work-breakdown`. The record's rules: each
transition writes its files and advances STATE before the next one starts, so a cut turn loses at most the transition
in progress; the manifest is written only through `campaign_lib.py`'s locked writers (`manifest-merge`, and
`promote-contract`, which copies the design contract into `plan.campaign`) and `results_db.jsonl` by one task at a
time; only the lead writes STATE.json, AGENTS.md and tasks.md and commits; every instruction a person gives (a
go-ahead and an answer included) is recorded with `board.py instruction` the moment the lead reads it; a sub-agent
appends one line per finished piece to `progress.log` (tagged with its task id; the library commands tag theirs `-`)
and keeps `notes/<task id>.md` current; a batch handed off past a task's box is recorded as `next: collect job <id>`.

The lead never asks "did I already run the judge?" of its memory. It asks `verdicts/judge_verdict.json` and
compares `subject.manifest_sha256` to the current manifest.

---

## 3. Verdict files

```json
{
  "schema": 1,
  "role": "judge",
  "producer": "cfd_judge",
  "producer_kind": "subagent",
  "produced_at": "2026-10-03T06:32:00Z",
  "subject": {
    "manifest_sha256": "3b1f...e9",
    "results_db_sha256": "9a0c...11",
    "commit": "0b552fd"
  },
  "verdict": "FAIL",
  "blockers": [
    {"check": "CAMPDBMIN", "claimed": "incumbent 2.4179e-3 is the best point evaluated",
     "found": "results_db min 2.1303e-3 (morris_06)", "fix_owner": "cfd_worker",
     "fix": "re-select the incumbent from results_db"}
  ],
  "caveats": ["calibration leaves reattachment at 7.72H vs DNS 5.04H; the gain is curve-shape, not topology"],
  "recomputed": {"cf_rmse_stock": 0.0027692246, "cf_rmse_calibrated": 0.0024314083},
  "checks_run": ["recompute_rmse_raw", "re_extract_cf", "checkMesh", "yplus", "refcheck", "plot_viewed", "db_min", "stop_rederived"]
}
```

Rules:
- `role` ∈ {`plan`, `analyst`, `judge`}; file name is `<role>_verdict.json`.
- `producer` is the sub-agent type that wrote it; `producer_kind` ∈ {`subagent`, `cosolver`, `human`}. **A verdict
  with `producer_kind: cosolver` for roles `analyst` or `judge` fails the deliverable gate.** The tag is a
  convention the engine does not enforce; it exists to stop amnesia and accidental self-certification.
- `verdict` ∈ {`PASS`, `PASS_WITH_LIMITATIONS`, `FAIL`, `REVISE`}. `FAIL` requires non-empty `blockers`, each with
  a `fix_owner` (the judge also writes what was `claimed` and the `fix`). `PASS_WITH_LIMITATIONS` requires
  `limitations[]`, each `{id, limitation, evidence, effect_on_claim}` with a unique id of the form `L1`, `L2`, ...;
  the posted report names every id after a Limitations heading (a markdown or bold heading containing the word, an
  HTML heading, or a `Limitations:` label; gate row `VERDICTS`).
- The judge's final verdict carries `stage: "final"` and `axes: {integrity, scientific_validity}` (§3.1); the
  verdict is FAIL if either axis is FAIL, else the science value.
- `subject.manifest_sha256` must equal the sha256 of the current `run_manifest.json` for the verdict to count.
  A stale verdict is not a verdict; the lead re-runs the role.
- The judge's `checks_run` must include `db_min` and `stop_rederived` for a campaign deliverable.

### 3.1 The judge is two layers: a deterministic runner, then an evidence-bound referee

**Layer 1, code.** Before judging, the judge runs `python <tools>/campaign_lib.py judge-checks <STUDY_ROOT>
[--report <report>]`, which recomputes everything that is arithmetic on existing files and writes
`verdicts/judge_checks.json`:

```json
{
  "schema": 1, "producer": "campaign_lib.judge_checks", "produced_at": "2026-10-06T10:00:00Z",
  "inputs_sha256": "7c1d...a0",
  "inputs": {"manifest": "3b1f...", "results_db": "9a0c...", "contract": "...", "identifiability": "...", "report": "...", "phases": {"screen_result.json": "..."}},
  "checks": [
    {"name": "db_min", "status": "FAIL", "found": {"eval_id": "screen_morris_06", "objective": 0.0021303, "fidelity": "coarse"},
     "claimed": {"eval_id": "gen01_02", "objective": 0.0024179}, "detail": "campaign_result.best is NOT the results_db minimum ..."},
    {"name": "stop_rederived", "status": "PASS", "found": {"stop": true, "rule_id": "STOP-A"}, "claimed": "STOP-A", "detail": "..."}
  ],
  "summary": {"PASS": 6, "FAIL": 1, "WARN": 0, "SKIP": 2},
  "verdict_floor": "FAIL"
}
```

Checks: `manifest`, `db_min`, `screen_rows`, `stop_rederived`, `bounds_report`, `bound_active`, `phases_present`,
`ident_claims`, `lockbox`, `design_review`, `issue_record`, `provenance` (job ids vs `sacct`, SKIP where unavailable),
`metric_recompute`, `prev_verdict`. No simulation is re-run: a confirmation run is a contract phase, never a judge
action. The runner costs seconds and no tokens; the judge reads one small JSON instead of the raw logs.

**Two axes.** Every row carries `axis`: **integrity** (the record — `manifest`, `contract`, `screen_rows`,
`phases_present`, `bounds_report` (a decision recorded), `provenance`, `design_review`, `issue_record`) or
**science** (the result — `db_min`, `stop_rederived`, `bound_active`, `ident_claims`, `lockbox`, `metric_recompute`).
The doc reports `axes: {integrity, science_floor}`, `limitations_detected` (the science WARNs, e.g. an incumbent on a
bound) and `science_inputs_sha256`: a hash over the results DB, the contract, the identifiability verdict, the report
and the manifest's CLAIMS (`task_verbatim`, `objective`, `acceptance`, `deliverable`, `mesh`,
`campaign_result.best/stop_reason/anchor_result`) — not over phase files, provenance or record fields. A records-only
fix changes `inputs_sha256` but not `science_inputs_sha256`; the judge then re-checks integrity only and carries the
science axis, limitations and claims forward (`carried_from`). `prev_verdict.same_science_inputs` says when that holds.

**The design review** (`verdicts/design_review.json`, state DESIGN_REVIEWED): the judge checks plan + contract +
mesh plan against `issue.md` before the campaign spends (checklist D1-D8 in skill `cfd-adversarial-review`):
`{"schema": 1, "role": "judge", "stage": "design", "producer": "cfd_judge", "producer_kind": "subagent",
"produced_at", "subject": {"manifest_sha256", "contract_sha256", "issue_sha256"}, "verdict": "PASS|REVISE",
"findings": [{"item", "issue", "evidence", "fix_owner", "fix"}], "questions": [], "checked": ["D1", ...]}`. It
counts only as a PASS on the CURRENT contract (runner `design_review`, gate row `DESIGNREVIEW`).

**Layer 2, the LLM as referee.** Its inputs are the checks file, the contract and verdict files, and the
report. It writes a **claim table** and **questions** into the verdict:

```json
  "subject": {"manifest_sha256": "3b1f...", "results_db_sha256": "9a0c...", "inputs_sha256": "7c1d...a0",
              "science_inputs_sha256": "51ab...", "commit": "0b552fd"},
  "claims": [
    {"claim": "calibrated Cf-RMSE 2.4314e-3 (fine)", "evidence": "results_db.jsonl confirm_gen01_03 objective 2.4314e-3", "status": "verified"},
    {"claim": "reattachment moved to 5.1H", "evidence": "no reattachment field in results_db or phases/", "status": "unverifiable"}
  ],
  "questions": ["Why was gen01 stopped at coarse fidelity before the fine confirmation of gen01_02?"],
  "previous": {"verdict": "PASS", "produced_at": "2026-10-03T06:32:00Z", "inputs_sha256": "7c1d...a0",
               "science_inputs_sha256": "51ab...", "scientific_validity": "PASS"},
  "change_reason": null,
  "axes": {"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"},
  "verdict": "PASS_WITH_LIMITATIONS",
  "limitations": [{"id": "L1", "limitation": "Cb1 and Cs end on their upper bounds", "evidence": "judge_checks bound_active",
                   "effect_on_claim": "state the result as the best inside the box; the optimum may lie outside it"}],
  "carried_from": null,
  "referee_report": "verdicts/referee_report.md"
```

**Evidence-bound rules (gate row `JUDGECHECKS`, library `verdict_evidence_problems`):**
- `subject.inputs_sha256` equals the checks file's `inputs_sha256`; otherwise the checks are stale for this verdict.
- A `PASS` or `PASS_WITH_LIMITATIONS` over a `FAIL`ed deterministic check is refused.
- `axes.integrity` equals the runner's; `scientific_validity` is not PASS over a FAILed science row and not FAIL
  without evidence; the verdict follows the axes; a changed `scientific_validity` on unchanged
  `science_inputs_sha256` needs a `change_reason`.
- A `FAIL` needs evidence: a `FAIL`ed check, or a claim with status `contradicted` citing the file and value.
  Anything else the judge objects to goes into `questions[]` for the lead's next turn; it is not a failure.
- `claims[]` entries carry `claim`, `evidence` and a status in {`verified`, `contradicted`, `unverifiable`}.
  `unverifiable` is not `contradicted`: a sentence the files cannot confirm is a question, not a defect.
- **Idempotence:** the judge records the previous verdict in `previous`; a changed outcome on unchanged
  `inputs_sha256` needs a `change_reason`. Same files, same verdict.
- **Fixed framing and budget:** the lead hands the judge only `STUDY_ROOT`, the mode, the report name and the
  people's later instructions, verbatim with their links; the task text comes from `issue.md` (the manifest's
  `task_verbatim` is a restatement), amended by those instructions where they differ. One pass per invocation; the lead re-invokes the judge only when
  `inputs_sha256` changed (`campaign_lib.judge_checks` reports `prev_verdict.same_inputs`).

**Evidence classes (the only grounds for a judge FAIL):** (a) a FAILed check in `judge_checks.json`; (b) a FAILed
`gate.sh` row, except, in the analyst's and the cfd_judge's `deliverable` runs, VERDICTS, JUDGECHECKS, DESIGNREVIEW
and TEAMAPPROVAL: they check the verdicts being written and the lead's approvals at POST, so they are the lead's rows
and not evidence. A WARN row is read and answered (a caveat or a question), never grounds for a FAIL. POSTED must
pass: its FAIL means the report was not found, so nothing in it was checked, and the review stops with that as its
question; (c) a claim marked `contradicted` with its cited file and value (the judge's own recompute against the
reported metric, a plot against its CSV); (d) a task-adherence contradiction citing the task sentence and the
artefact; (e) a reference-comparability mismatch with cited provenance. A material limitation that does not
contradict the claim as stated (an active bound, a missed target, a worse held-out quantity, a single run called the
optimum, a mesh effect above min(tolerance, claim / 10)) makes the verdict PASS_WITH_LIMITATIONS and is disclosed by id.
Everything else is a question or a caveat.

**`objective.recipe` (manifest) and the runner's `metric_recompute` check.** The analyst records how the task's
quantity is computed: `"objective": {"name": "...", "definition": "<formula, normalisation, evaluation locations,
sign>", "value": <reported>, "recipe": {"command": "python3 tools/score.py --json", "key": "objective", "rel_tol": 1e-6,
"timeout_s": 600}}`. The runner executes `command` in STUDY_ROOT, reads the last JSON line carrying `key`, and compares
it with `objective.value` (or `campaign_result.best.objective` on a campaign). No recipe: `metric_recompute` is SKIP
and the judge recomputes with its own script.

**The novel-quantity protocol (analyst and judge).** The post-processing library will always lag the tasks. For a
quantity it lacks: (1) write the definition into `objective.definition`; (2) implement it as a script in `tools/`, never
inline in prose; (3) pass a known-answer test (a published value, a case where a primitive exists, or a planted
synthetic field) before use; (4) the judge re-implements it independently from the same definition; two
implementations agreeing is the evidence; (5) a script that served a verified deliverable is nominated in the run
card as a candidate library primitive, and a human promotes it.

**`lockbox.json`** (next to the manifest; test-set discipline): `{"schema": 1, "max_contacts": 2, "test_cases": ["..."],
"allowed_phases": ["baseline_check", "final"], "contacts": [{"when": "2026-10-05T21:15:00Z", "purpose": "stock-SST
baseline pipeline check", "by": "operator", "phase": "baseline_check", "cases": ["..."]}]}`. Created once with
`campaign_lib.lockbox_init`; every test-set contact is appended with `lockbox_record` BEFORE the run
(`tuning_lib.py final-eval` records its own), which refuses a contact beyond the budget or outside an allowed phase
(the lead stops; it does not record and continue). The runner's `lockbox` check and gate row `CAMPLOCKBOX` FAIL
when contacts exceed `max_contacts` or when any results-DB row touched a test case (by `case_dir` or `eval_id`) in
a phase that is not allowed. The limit is the study's, not a fixed number. Names match as whole tokens (`Re180` is
not `Re1800`, and the study's own folder never matches). Rows the user accepts are recorded with `campaign_lib.py
lockbox-acknowledge <study_root> <eval_ids> --link <their comment> --by <who>` (`acknowledged` in the file):
mid-run they stop halting the driver (HEALTHLOCKBOX WARN); at the end they still FAIL `lockbox` and `CAMPLOCKBOX`,
so the report discloses them.

**The generation driver (§4b, `campaign_lib.run_generation`).** One generation is one Slurm job array: stage the
candidates (`warm_start_case` copies the validated case and its converged solution and sets `startFrom latestTime`,
`endTime = converged + sweeps`), `write_array_script` (run command, scorer writing `score.json`, cleanup of time and
processor directories against the file-count quota), `submit_array`, `wait_array`, `harvest_scores`, one §4 row per
candidate (a missing or invalid score is an honest failed row), checkpoint in `optimizer/loop_checkpoint.json` after
submit and after harvest. A call after an interruption waits on the SAME job instead of re-staging; a harvested
generation returns at once. The caller is `tuning_lib.drive` (CLI `tuning_lib.py drive`, run as one batch job per
stretch, written by `drive-script`): a due periodic confirmation, then ask, `run_generation`, tell, the stop rules
and `phases/optimize_genNN_result.json`, repeated until a stop rule fires, the stretch limit or the deadline; it
writes `optimizer/drive_report.json` (status `stopped` | `stretch_done` | `deadline` | `pending` | `halted`,
`health` and `next`). After each generation and confirmation it runs `campaign_lib.campaign_health` (the HEALTH
rows, §8), and a FAIL row ends the stretch as `halted` before another evaluation. The study's evaluator module
(`tools/evaluator.py`: `stage(study_root, eval_id, params, fidelity)`, `RUN_CMD`, `POST_CMD` or `score(case_dir)`)
is the only study-specific part. `tuning_lib.py confirm` runs the incumbent once at another fidelity (`confirm`,
`final_check`).

**`verdicts/run_card.json`.** The judge's cross-run learning capture (what worked, the failure-to-fix trail, confirmed
anchors with definitions, guidance received, caveats, a curation stub, nominated scripts). It is a separate file: the
judge never edits `run_manifest.json`, whose hash its verdict carries.

**Mirror rule.** The cluster STUDY_ROOT is the source of truth and gates run there. The lead copies `verdicts/`
verbatim into the repo (`cp`, never re-serialised); a re-formatted copy changes the hashes the verdicts cite.

Legacy tolerance: a verdict without `judge_checks.json` WARNs (pre-runner study); present but inconsistent FAILs.

### 3.2 `skills_read.json` — what was OPENED, by whom

A skill reaches an agent only if a trigger word appears in its brief or the agent opens the file; nothing else puts it
in context. So the study declares and records reads:

```json
{"schema": 1, "read": [{"name": "cfd-case-setup", "role": "cfd_worker", "path": "<listed SKILL.md path>",
                        "sha256": "…", "when": "2026-10-08T10:00:00Z", "note": "step 2"}]}
```

- **Declared** by the architect in `plan.skills_required`: `name` (any reader meets it) or `role:name` (only that
  reader does). Declaring in the plan keeps it independent of which lead prompt is running.
- **Recorded** with `campaign_lib.py record_skill_read <study dir in the repo checkout> <SKILL.md path> [...] --role
  <reader>`, once per phase with every skill opened in it, run in the sandbox where the listed paths exist; then
  `skills_read.json` is uploaded to the cluster STUDY_ROOT once, where gates read it next to the manifest. The reader
  id is the canonical one (`campaign_lib.KNOWN_READER_ROLES`). Idempotent per (name, role, sha256); a changed skill is
  a new read.
- **Carried** from a consulted identity in its handoff response (§5): it records its reads in its own checkout's copy
  of the study, `handoff-response` copies them into the response, and `handoff-consumed` adds them to the requester's
  file (`via: h-NNN`). The responder's `skills_read.json` itself is never copied: two copies overwrite each other.
- **Gated** by `SKILLREAD` (unmet entries WARN: the records are self-reported, so only a skill actually opened is
  recorded) and `PLANSKILLS` (WARN when nothing is declared).
- It records that a reader opened a file at a content hash. That is compliance, not comprehension.

---

## 4. results_db.jsonl

One JSON object per line, append-only, never rewritten. Every evaluation of every phase at every fidelity.

```json
{"eval_id": "screen_morris_06", "phase": "screen", "generation": null, "fidelity": "coarse",
 "params": {"Cb1": 0.1731, "Cb2": 0.8915, "Cv1": 9.58, "sigmaNut": 0.769, "Cw2": 0.241, "Cw3": 1.598, "Cs": 0.554},
 "objective": 0.0021303, "feasible": true, "status": "converged",
 "job_id": "21023831_6", "wall_s": 64, "case_dir": "phaseA_screen/morris_06", "ts": "2026-10-03T01:52:10Z"}
```

Rules, enforced by `campaign_lib`:
- `incumbent(db, fidelity)` is the feasible row with the minimum `objective` at that fidelity. **There is no other
  definition of "best"** (with a contract `validation` block, the reported best is the point its role cases
  choose: `campaign_result.selection`, §6 "Case roles", gate row CAMPDBMIN). The optimizer's `x0` is `incumbent(db, screen_fidelity).params`.
- A failed case is recorded with `objective: null`, `feasible: false`, `status: "failed"`; never a made-up value.
- `fidelity` names come from the contract (`coarse`, `fine`, ...); the target fidelity for the final claim is
  `contract.optimizer.target_fidelity`.
- The anchor row is `phase: "anchor"`.
- A row scored on the suite's validation or guardrail cases is `phase: "validation"` with fidelity
  `<target>@validation` or `<target>@guardrail` (`campaign_lib.role_fidelity`): its own objective, so it never
  competes as the best, a confirmation or a stop-rule value (`tuning_lib.py role-check`; §6 `validation`).

---

## 5. Handoffs

`handoffs/h-NNN.request.json`, written by the requesting identity:

```json
{
  "schema": 1, "id": "h-001", "status": "requested",
  "from": "CFDScientistAgent", "from_issue": 208,
  "to_identity_class": "parameter_tuning_agent", "tracking_issue": null,
  "question": "Design the identifiability screen, bounds, optimizer schedule and stop rules for calibrating 7 SA coefficients against Cf-RMSE on the periodic hill.",
  "inputs": {
    "manifest": "cases/pehill_issue208_sa_calib/run_manifest.json",
    "baseline": {"objective_fine": 0.002769, "objective_coarse": 0.002736, "solve_s_fine": 142, "solve_s_coarse": 72, "cores_per_case": 4},
    "mesh": {"production": "coarse", "finer": "fine", "change_pct": {"Cf_RMSE": 1.19, "x_reattach": 0.11}, "tolerance_pct": 2.0},
    "parameters": ["Cb1", "Cb2", "Cv1", "sigmaNut", "Cw2", "Cw3", "Cs"],
    "frozen": {"kappa": 0.41, "Cw1": "derived"},
    "target": {"relative_improvement": 0.10, "fidelity": "coarse"},
    "constraints": ["parallelize across cases as one array per generation", "search on the production mesh; final check once on the finer mesh"]
  },
  "deliverable": "contracts/design.contract.json",
  "requested_at": "2026-10-03T00:30:00Z"
}
```

Transport rule: **a helper identity needs its own tracking issue.** The requester asks the coadvisor, with `message_coadvisor` (`cosolver_message_coadvisor` where tools carry the server prefix; an agent's own comments wake no session), to open one and send the requester the link, giving its own issue's link and human owner (the `Assigned to:` line of its task, else the person who asked it; the coadvisor delegates work an agent asked for only once a person confirms they will own it, in the pinned "Team Roster and Discussion" thread or a sub-issue with a human assignee, so the helper's issue opens after that confirmation and the helper waits for nothing more), and posts the same ask on its issue tagging the owner, so the owner can confirm; the request records `from_issue`; the coadvisor relays the *path* of the request file, not its content. The responder writes `h-NNN.response.json` (`status: answered`, `contract` path, `pr`) and the requester sets `status: consumed` after `gate.sh contractcheck` passes. A consulted specialist's HPC tools are read-only — it writes nothing on the cluster — so its contract and response arrive in its pull request (`pr`, linked on its tracking issue): the requester fetches both files from that PR's branch and uploads them unchanged into STUDY_ROOT (`contracts/`, `handoffs/`) before gating; CONSULT_REQUESTED ends when they are there. The response carries the responder's skill reads (§3.2): an answered design or advice consult without one is written with a warning, and `handoff-consumed` adds them to the requester's `skills_read.json`, which the requester uploads again. Write all three with `campaign_lib.py handoff-request`,
`handoff-response` and `handoff-consumed`: they stamp the times from the clock (never type one; the example times
above are illustrative) and refuse a design consult before `phases/baseline_result.json` exists. Before waiting on a handoff, the requester looks for the helper's first comment on its tracking issue (or the coadvisor's reply); if neither appears by its next turn, it asks the coadvisor once more, then says so on its issue, tagging the owner. When its pull request is up, the helper tells the coadvisor (`message_coadvisor`) that the request from `from_issue` is answered or needs information, with the pull request's link, so the coadvisor can tell the requester (`message_cosolver`). `handoff-request` and `handoff-response` print the commands that commit and push the file they wrote. A request that is not on the requester's pushed branch does not stop the helper: it works from the tracking issue's text and writes its response with `--request-source <that link>` (recorded as `request_source`); the requester consumes it against its own request file as usual.

**Kinds** (`handoff-request --kind`). `design` (the default) is everything above: a contract the requester will run
a campaign or train from. `advice` is answered with a contract or a complete written answer (`handoff-response
--note <link to the answer>`). `implement` asks the helper to run a self-contained piece with its own tools, in its
own area (solver-free when the helper is a specialist); it is answered with `--manifest` (the helper's own
manifest, whose shipped gate must PASS; for the CFD lead, its judge's verdict) and `--outputs`. A request between
the two specialists (e.g. `machine_learning_agent` owning a combined task asking `parameter_tuning_agent`) is
`advice` or `implement` and carries no CFD baseline; the library refuses only a DESIGN consult to the tuner before
the baseline. Any identity on the team can be asked, the CFD lead included: a specialist owning a task that needs
new simulation results asks `cfd_scientist_agent` with `--kind implement`; the lead runs them as a study of its
own, through its own sub-agents and gates, and answers with its `run_manifest.json` (judge verdict PASS or
PASS_WITH_LIMITATIONS) and the outputs; its `advice` answer carries its skill reads like any other. A piece the CFD
lead will deploy in the solver or confirm on production needs the specialist's contract first (`ml_lib` refuses an
a-posteriori record, and `tuning_lib.confirm` a confirmation, without one): the lead requests the design consult,
then the piece with `--kind implement` against that contract. On the answer it checks the helper's gate verdict
(`ml_verdict.json` / `opt_verdict.json`, all PASS), verifies the outputs, copies the ones later phases read
unchanged into its study (e.g. the trained model and `ml/dataset.meta.json`, which the a-posteriori check reads),
marks the request consumed, and records the piece as the phase it replaces with `campaign_lib.py phase-result`
(`producer`, `by`, `manifest`, `outputs`). A piece the lead only analyses needs no contract. (`HANDOFFSEQ` checks
design consults only; this path is prompt-level.) A specialist that asked the other consumes the answer the same
way: it takes only the response and the files it names from the helper's pull request — never the helper's
`skills_read.json`, never a merge of its branch — and runs `handoff-consumed`. A `NEEDS_INFO` response is never
consumed: the requester sends the missing facts in a new request (next id), because a request is a record and the
helper checks its contract against it. A response's `status` is `answered`, `NEEDS_INFO` (with the `missing`
fields), `declined`, `blocked` or `unavailable` (with `--manifest`, the manifest that declares the gap, and `--note`,
the gap in one line). Only an `answered` response is ever consumed.

Measured facts in `inputs` are mandatory for a design consult: baseline objective per fidelity, solve time, core
count, confirmed parameter keys, and for a CFD study the mesh study's result (`inputs.mesh`: the production mesh,
the finer mesh, the change per tracked quantity keyed by the names in `mesh_plan.tracked_quantities`, the
tolerance). For a suite (`mesh.cases`), `inputs.mesh` is `{"production": "production", "cases": {<case id>:
{"production": <mesh>}}}` with every case; a case with its own refinement study adds `"finer"` and `"change_pct"`,
and then the block has `"finer": "finer"` and `"tolerance_pct"` (a suite on trusted meshes whose spot-check is waived has no finer mesh; a spot-checked case has one, like a case
with its own study). `campaign_lib.py handoff-request` refuses a design consult without that block when the manifest's mesh is
settled (gate row HANDOFFSEQ checks the same). `tuning_lib.py contract-check --baseline <request>` refuses an
`objective.quantity` the mesh study did not track (single mesh), a target fidelity other than the production mesh,
a search on the finer mesh, and any other search fidelity without `optimizer.fidelity_reason`. Baseline keys are `objective_<fidelity name>`
and `solve_s_<fidelity name>`, the fidelity names being the mesh level names. A consult requested before BASELINE_DONE is a gate
failure (`HANDOFFSEQ`). A model consult (to `machine_learning_agent`) also carries the dataset inventory
(`inputs.dataset`: the cases, the fields each carries, their fidelity) and the candidate held-out case ids
(`inputs.held_out`), from which the contract's `train_test_split` names the held-out cases (§6).

---

## 6. Contracts

`contracts/design.contract.json` (parameter_tuning_agent). Every field is machine-checked by `plancheck
CAMPCONTRACT` against `plan.campaign`.

```json
{
  "schema": 1, "producer": "SACoefficientCalibrationAgent", "identity_class": "parameter_tuning_agent",
  "for_handoff": "h-001", "produced_at": "2026-10-03T00:40:00Z",
  "parameters": {
    "Cb1": {"nominal": 0.1355, "bounds": [0.095, 0.175], "source": "Schaefer et al. AIAA 2017-1710; Spalart & Allmaras 1992", "grounding": "cited"},
    "Cs":  {"nominal": 0.3,    "bounds": [0.10, 0.60],   "source": "analogy to Cw2/Cw3; OF-10 SpalartAllmaras.C role confirmed", "grounding": "assumed"}
  },
  "frozen": {"kappa": 0.41, "Cw1": "derived: Cb1/kappa^2 + (1+Cb2)/sigmaNut"},
  "objective": {"quantity": "Cf_RMSE", "aggregate": "rms", "normalization": "tau_w/(0.5*rho*u_b^2)", "reference": "references/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat"},
  "screen": {"method": "morris+lhs", "n_morris": 24, "n_lhs": 6, "fidelity": "coarse", "seed": 20261002,
             "identifiability": {"individual": "morris_mu_star", "joint": "hessian_active_set", "min_points_per_param": 5}},
  "optimizer": {"method": "cmaes", "popsize_rule": "max(4+3ln(n), 8) rounded to array width", "maxiter": 15,
                "x0": "db_best", "screen_fidelity": "coarse", "target_fidelity": "coarse", "batch": "one sbatch array per generation"},
  "stop_rules": [
    {"id": "STOP-A", "type": "target_met", "fidelity": "coarse", "basis": "0.9 * baseline.objective_coarse", "threshold": 0.0024628},
    {"id": "STOP-B", "type": "budget", "max_generations": 15},
    {"id": "STOP-C", "type": "stall", "window": 4, "min_rel_improvement": 0.01, "max_restarts": 2},
    {"id": "STOP-D", "type": "feasibility_collapse", "min_feasible_fraction": 0.5}
  ],
  "anchor": {"quantity": "Cf_RMSE", "fidelity": "coarse", "expected": 0.002736, "tol_frac": 0.02},
  "bounds_protocol": {"near_bound_frac": 0.08, "action": "report; widen and re-search only with a recorded bounds_decision"},
  "confirmation": {"fidelity": "fine", "candidates": "db_best", "purpose": "the final check, once, on the mesh finer than production"},
  "failure_policy": "report best-found as budget-limited; 3-hypothesis diagnosis; escalate only on repeated feasibility collapse",
  "library_calls": ["tuning_lib.screen_design", "tuning_lib.identifiability", "tuning_lib.cmaes_ask", "tuning_lib.cmaes_tell", "tuning_lib.stop_check", "tuning_lib.bound_report"]
}
```

Fidelity rule (`cfd-mesh-independence`): the campaign searches and claims on the production mesh. When the mesh
study passed, the contract is single-fidelity: `screen.fidelity`, `optimizer.screen_fidelity`,
`optimizer.target_fidelity` and `anchor.fidelity` all name the production mesh, and `confirmation.fidelity` names the finer mesh, where the final result is run once (`phase: "final_check"`); with no finer mesh (a trusted mesh or suite whose spot-check was waived) it names the production mesh and there is no final check. Any other search fidelity needs `optimizer.fidelity_reason` (a coarser mesh: its measured difference from production; a short run: why it ranks like production), never the finer mesh (`contract-check`, `plancheck MESHFID`). The example above is single-fidelity on
`coarse`, the production mesh of a study whose two meshes agreed within 1.2%.

An optional top-level `rejected_alternatives` (`[{"method": ..., "why": ...}]`; in a model contract `{"form": ...,
"why": ...}`) records a method the designer preferred but the library cannot run; the libraries keep it and no gate
reads it.

Rules: every `stop_rules[].threshold` of type `target_met` carries `fidelity` and `basis`; the gate recomputes
`basis` from `baseline` in the handoff request and fails a mismatch above 1 %. `grounding` ∈ {`cited`, `assumed`};
an `assumed` bound on the final incumbent is a judge caveat.

**The screen's size.** `n_morris` counts Morris cases: trajectories × (k + 1) for k parameters, so 24 cases of the 7
parameters in §7's example are 3 trajectories. `n_morris_traj` gives the trajectories instead. `contract-check` refuses
a Morris screen with fewer than 2 trajectories: the identifiability verdict needs 2 clean ones, and a failed point
drops its whole trajectory. It warns when the screen (the anchor, the Morris cases and `n_lhs`) has fewer points than
a full quadratic in all k parameters needs (1 + 2k + k(k−1)/2 coefficients + `min_points_per_param`); the joint fit
runs on the Morris-active set only, which is often smaller. A re-screen (`screen --id-prefix s2`) draws its points
from a seed derived from `seed` and the prefix, so it never repeats the first screen's points.

`contracts/model.contract.json` (machine_learning_agent), same envelope, with `features`, `targets`,
`train_test_split` (held-out cases by id; the lib refuses to let a held-out case enter any training row),
`model_form`, `training`, `deployment` (how the model enters the solver; runtime-read or compiled), `aposteriori`
(which held-out QoI, which tolerance), `library_calls` into `ml_lib`.

**Case roles and the optional `validation` block.** A suite's cases carry a role: `train` (the objective),
`validation` (chooses among the checked points and may stop the search: stop rule `validation_stall`), `guardrail`
(must not get worse than the nominal parameters, beyond `guardrail_tol_frac`), `test` (scored once, lockbox). The
contract's `validation: {"roles": [...], "select": true, "guardrail_tol_frac": 0.0, "top_k": 3}` makes
`tuning_lib.drive` score, on the roles it names and only those, the nominal parameters once as the reference and
the best `top_k` points at the target fidelity, whatever their phase: after a single-fidelity search the search's
own best rows, after a multi-fidelity one the confirmed points (`role-check`). The nominal reference is the row
with the contract's nominal parameters, whatever its eval_id, and a point with any row on a role's cases counts as
checked (a re-run included); a failed check is re-run once under a new eval_id, then reported as failed.
`validation_stall` counts role-check batches, not rows. `campaign-result` then reports the lowest validation score,
or with guardrail cases alone the lowest training score, among the points that keep the guardrail cases
(`campaign_result.selection`); the judge and CAMPDBMIN recompute that choice from the contract, never from the
claim. It refuses when every point regresses on a guardrail unless the owner's acceptance link is given
(`--accept-guardrail`); the final check runs that reported point. The split is the task's: its own roles win (spec
ledger).

**Several contracts in one study: stages.** A task that runs in stages (calibrate one set of parameters, then
another; fit a model, then calibrate around it) gives each stage its own sub-study, `stages/<k>_<name>/`, with its
own contract, results DB, phases and manifest: the driver, the health check and the gates run on it as on any
study, so no stage's rows compete with another's. The next stage brings the previous one's result in with
`campaign_lib.py import-piece <next stage> <name> --kind stage --source <the previous stage's run_manifest.json>
--by <you> --params <its best> --files <that manifest>`, re-evaluates it once there and records that with `verify-import`; its
contract then starts from, or fixes, those parameters. The parent study lists the stages in order (`plan.stages`)
and reports what the task names, usually the last stage's result. An approval point between stages is the task's to
name.

**Imported pieces.** A result produced elsewhere (another study, a published model or parameter set, a file the
task provides) enters a study the same way: `import-piece` records the source, its files' sha256 and the imported
values as `phases/<name>_result.json` (producer `import`), and `verify-import` records the check that it holds
here: a row that re-evaluated its parameters (the results DB, or an optimizer study's `opt_trace.jsonl` or
`trace.jsonl`; its parameters include the imported ones) matching every value it carries, or every value it carries
reproduced with the run log. An unverified import warns (IMPORTCHECK).

**Uncertainty.** `campaign-result` states it in `campaign_result.uncertainty`: the parameters' ranges near the
optimum (`tuning_lib.py identify-local`, step 3 of the identifiability ladder: are the screened parameters still
told apart there?) or the reason they are not quantified (`--uncertainty-gap`); the repeat spread of the best; the
reference's own floor (an objective normalized by the reference's uncertainty, `normalization: "uncertainty"`, or
the contract objective's `reference_floor`); the mesh effect at the final check. The order of these commands after a
stop is the tuning library's USAGE.md "After a stop" (per study: `next` in `optimizer/drive_report.json`). identify-local's other outcomes (too few
points near the optimum, a fitted minimum outside the points or beyond a bound, no usable delta) are carried as the
reason; ranges computed around another point than the reported best, or from rows that have changed since, are not
stated. A result with neither ranges nor a reason fails CAMPUNC.

---

## 7. Phase result files

`phases/<phase>[_<gen|case>]_result.json`, written by the executor at the end of each phase. The next phase
refuses to start without the previous phase's file (`campaign_lib.require_phase`).

Phase names, one meaning each: `screen` (the space-filling design, `run-points`); `local` (the small design around
the optimum that `identify-local` asks for: `identify-local --design-out`, then `run-points --phase local`; its rows are
training rows, like the search's); `optimize_genNN` (generation NN,
`drive`); `confirm_periodic` (a scheduled check of a new incumbent at the target fidelity, `drive`); `confirm` (the
incumbent at the target fidelity after a stop decided at a cheaper one, `confirm`); `final_check` (the result ONCE
on the mesh finer than production, `confirm`); `final` (the held-out cases, once, after θ* is frozen — a lockbox
phase); `aposteriori` (a model's held-out test); `validation` (the role checks, `role-check`, fidelity
`<target>@<role>`); `anchor` (the campaign's nominal point, `anchor-check`). The judge's "final review" (`stage: "final"`) is a
verdict, not a phase. `campaign_lib.py record-phase` writes it from the phase's results-DB rows (counts,
`db_range`, best and, given the design contract, the `bounds_decision`); add the fields only the executor knows
through `--extra`. A phase with no results-DB rows of its own (`build_<case>`, `validate_<case>`, `baseline`,
`sweep`, `model_train`) is written with `campaign_lib.py phase-result`.

```json
{
  "schema": 1, "phase": "screen", "producer": "cfd_worker", "produced_at": "2026-10-03T01:53:00Z",
  "job_ids": ["21023831"], "n_cases": 31, "n_converged": 31, "n_failed": 0,
  "fidelity": "coarse",
  "db_range": {"min": 0.0021303, "min_eval_id": "screen_morris_06", "max": 0.0036120},
  "anchor": {"expected": 0.002736, "got": 0.002736393, "rel_error": 0.00014, "pass": true},
  "bound_report": [{"eval_id": "screen_morris_06", "objective": 0.0021303, "near": ["Cb1@ub", "Cb2@ub", "Cs@ub"]}],
  "bounds_decision": null,
  "next_inputs": {"x0": "screen_morris_06", "fixed": [], "free": ["Cb1", "Cb2", "Cv1", "sigmaNut", "Cw2", "Cw3", "Cs"]},
  "cost": {"core_s": 2232, "lead_turns": 1}
}
```

---

## 8. Gate rows this spec adds

| Gate | Row | FAIL when |
|---|---|---|
| plancheck | `TOOLS` | `plan.environment.tools` missing, or any listed file absent from `tools/` |
| plancheck | `CAMPCONTRACT` | `plan.campaign` differs from `contracts/design.contract.json` on parameters, bounds, stop rules, anchor, fidelities |
| plancheck | `MESHFID` | `mesh.production` is recorded and the target fidelity is not the production mesh, a search fidelity that is a mesh level agrees with the production mesh within `mesh.tolerance_pct` (two meshes that agree are one fidelity), or a search fidelity that is not a mesh level has no `optimizer.fidelity_reason` |
| plancheck | `CAMPSTOPFID` | a `target_met` stop rule lacks `fidelity`, or its `threshold` differs from its `basis` by more than 1 % |
| plancheck | `HANDOFFSEQ` | a design handoff was requested before `phases/baseline_result.json` existed |
| campaigncheck | `CAMPDBMIN` | `campaign_result.best` is not the `results_db` minimum at `target_fidelity` (or, when the contract names role cases, the point they choose: the lowest validation score, or with guardrail cases alone the lowest training score, among the checked points that keep the guardrail cases; decided from the contract file, else `plan.campaign`, never from `campaign_result.selection`), or the screen rows are absent from the DB |
| campaigncheck | `CAMPBOUNDS` | the incumbent, or any DB row better than it, sits within `near_bound_frac` of a bound and `bounds_decision` is null |
| campaigncheck | `CAMPPHASES` | a phase result file is missing for any executed phase, or a phase's rows are absent from the DB |
| campaigncheck | `MESHFINAL` | a mesh finer than `mesh.production` is recorded but no `results_db` row runs `campaign_result.best` on it (WARN when the change there is at or above min(tolerance, claimed improvement / 10)) |
| campaigncheck | `CAMPCONTRACTREAD` | `contracts/design.contract.json` exists but does not read as a JSON object (the role choice then falls back to `plan.campaign`, as the judge's does); checked only once a §4 results DB is found (`results_db.jsonl` next to the manifest, or the one `campaign_result.results_db` names) |
| campaigncheck | `CAMPUNC` | `campaign_result.uncertainty.parameters` neither quantified (ranges near the optimum, `identify-local`) nor explained (a reason: WARN), or stated around another point than `best` (`around_params`); WARN when the block is absent (a result written before it) |
| campaigncheck | `CAMPREFFLOOR` | never; WARN when the best objective is below the reference's own floor (`uncertainty.reference_floor`): the improvement is not resolved |
| campaigncheck | `CAMPLOCKBOX` | `lockbox.json` contacts exceed `max_contacts`, or a DB row touched a test case outside `allowed_phases` (WARN when the file is absent) |
| campaigncheck --running | `HEALTHRECORDS` | a results-DB row is unreadable or wrong in a scientific key (WARN: a phase file missing or without rows, or a declared screen absent from the DB while the search runs) |
| campaigncheck --running | `HEALTHANCHOR` | the contract's anchor FAILED, or screen or search rows exist with no anchor at all (WARN: an anchor row with no recorded verdict) |
| campaigncheck --running | `HEALTHLOCKBOX` | as `CAMPLOCKBOX`, while the campaign runs (WARN for rows the user accepted: `lockbox-acknowledge`) |
| campaigncheck --running | `HEALTHFAILURES` | never; WARN when half or more of the latest generation failed or was infeasible, or that rate reached 20 % and more than twice the earlier rate (or the screen's reached 20 %) |
| campaigncheck --running | `HEALTHBOUNDS` | never; WARN when the incumbent sits within `near_bound_frac` of a bound with no decision beyond the library's automatic record |
| campaigncheck --running | `HEALTHFIDELITY` | never; WARN when, among the points confirmed at the target fidelity, the search fidelity's best is beaten there by another (by more than 0.1 %) |
| campaigncheck --running | `HEALTHGUARDRAIL` | never; WARN when the latest point checked on the guardrail cases is worse there than the nominal parameters (beyond `validation.guardrail_tol_frac`), or when guardrail rows exist but none has the contract's nominal parameters (no reference) |
| campaigncheck --running | `HEALTHRESPONSE` | three or more different parameter sets at one fidelity return exactly the same objective (the case does not read the parameters; its rows there are not results); WARN for exactly two; feasible rows only, held-out phases left out |
| deliverable | `VERDICTS` | `analyst_verdict.json` or `judge_verdict.json` missing, `producer_kind` is `cosolver`, or `subject.manifest_sha256` is stale; a `PASS_WITH_LIMITATIONS` without `limitations[]`, or (with the posted text) a limitation id not disclosed in it |
| deliverable | `IMPORTCHECK` | never; WARN for an imported piece (`import-piece`, producer `import`) with no check in this study (`verify-import`); the ML and optimizer gates warn the same way |
| deliverable | `EVALANCHOR` | the result is judged by an official or hidden scorer (`plan.evaluation_protocol.scorer`) and no `evaluation_anchor` with `status: reproduced`, its `run_log` a file (a path relative to the manifest, or absolute), `expected` and `got` numbers, and `got` within its tolerance (`tol`, or `tol_frac` as `anchor-check` writes it, `tol` winning when both are given, every tolerance >= 0, relative to `expected`, absolute when `expected` is 0, with an optional `abs_tol` floor; `abs_tol` alone is an absolute tolerance; an anchor with neither, or with a tolerance that is not a number, fails) is recorded (WARN: `unanchored` or `mismatch` with a reason and the owner's acceptance link; skill `benchmark-evaluation`); the ML and optimizer gates carry the same row, and LOCKBOX (contacts beyond `lockbox.json`'s budget) |
| deliverable | `TEAMAPPROVAL` | in the run with the posted text, an approval point the task named (`plan.team.approvals[].id`) has no go-ahead in `approvals.json` (`record-approval`: the owner's comment link, or why the step never ran); INFO in earlier runs; no row when the task named none |
| deliverable | `DESIGNREVIEW` | (campaign) `verdicts/design_review.json` is REVISE, not `stage: design`, written by the lead, or reviewed another contract than `contracts/design.contract.json`; WARN when absent |
| deliverable | `JUDGECHECKS` | judge `checks_run` lacks `db_min` or `stop_rederived` on a campaign deliverable; or, with `judge_checks.json` present: stale `inputs_sha256`, `PASS` over a `FAIL`ed check, `FAIL` without a failed check or contradicted claim, malformed `claims[]`, a flipped verdict on unchanged inputs without `change_reason`, or a verdict that does not follow its `axes` (§3.1); WARN when the runner file is absent |
| reportcheck | `TABLE:<title>` | a results table `gate.sh render` prints for a deliverable QoI or a defined sweep is not in the write-up under its heading, or a pasted rendered table (an Execution Summary too) differs from what render prints now: a row missing or added, other columns, a number not equal at render's precision; or a rendered table render no longer prints. No number outside these tables is read (the judge compares the prose with them) |
| reportcheck | `IDENTCLAIM` | prose claims more jointly-identifiable parameters than `identifiability_verdict.json` jointly modelled (its `jointly_modelled_count`, else the length of `joint_identifiability.active_vars_modelled`; one less when `flattest_direction_if_near_zero` names a flat direction, whatever its member count) |
| reportcheck | `REPORTCAMP` | (campaign) the write-up lacks the Campaign result block `gate.sh render` prints from the record, or a number in it (the best objective and parameters, the baseline at the best's fidelity, the improvement on it, the held-out result) differs from the record at its printed precision |

The HEALTH rows are `campaign_lib.campaign_health` (CLI `campaign-health`): the driver records them in
`optimizer/drive_report.json` after each generation and ends its stretch on a FAIL, because more evaluations would
only spend the budget. They are read, not posted: the study's owner (the lead, or a specialist owning the study)
reads them before the next stretch and when asked.

Existing rows are unchanged. A gate that cannot find `STATE.json` says so and continues; STATE is for agents,
gates read the artifacts directly.

**Legacy tolerance (implemented semantics):** a row WARNs when the artifact family it checks is absent
entirely (no `tools/`, no `verdicts/` directory, no §4 results DB) so studies that predate this spec stay
postable and can be migrated with `campaign_lib.migrate_legacy_db`; it FAILs when the artifact is present but
wrong, stale, or produced by the wrong role. New studies always have the artifacts, so for them WARN never
applies and the table above is the effective behaviour.

---

## 9. What this changes for each shape

| Shape | Path through the states |
|---|---|
| 3 | INTAKE → PLAN → PLAN_VERIFIED → BUILD → VALIDATE → MESH_SETTLED → BASELINE_DONE → ANALYZE → JUDGE → POST |
| 4, fixed points | … → MESH_SETTLED → BASELINE_DONE → SWEEP → ANALYZE → JUDGE → POST (no consult: nothing is searched) |
| 4 | … → MESH_SETTLED → BASELINE_DONE → CONSULT_REQUESTED → CONTRACT_RECEIVED → CAMPAIGN_PLANNED → DESIGN_REVIEWED → SCREEN → OPTIMIZE* → CONFIRM → ANALYZE → JUDGE → POST |
| 2 | INTAKE → PLAN → PLAN_VERIFIED → VALIDATE (per provided case; refuse unvalidated) → MESH_SETTLED (supplied meshes: quality, y+, spot-check or waiver) → BASELINE_DONE → consult/campaign as 4 over the suite |
| 1 | INTAKE → PLAN → PLAN_VERIFIED → (BUILD → VALIDATE)×N with a per-case budget cap and parallel workers → MESH_SETTLED (per case) → BASELINE_DONE → as 2 |
| 1, 2 held-out | … → CONFIRM → FINAL_EVAL → ANALYZE: after θ* is frozen (`campaign-result`), `tuning_lib.py final-eval` records the lockbox contact and evaluates the held-out flows ONCE as phase `final` |
| 5 | … → BASELINE_DONE → CONSULT_REQUESTED (model) → CONTRACT_RECEIVED → MODEL_TRAIN → APOSTERIORI → ANALYZE → JUDGE → POST; held-out cases never enter training rows |

The lead's turn rule is §2.2; its chaining, time ceiling, task cutting and waiting are in its identity prompt §2
and skill `work-breakdown`; the record's files are defined here.

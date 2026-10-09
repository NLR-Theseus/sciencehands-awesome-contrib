---
name: cfd-study-record
description: >
  The study record is the protocol between every CFD identity and sub-agent (STUDY_RECORD_SPEC.md in the cfd-study-record skill directory, schema 1). One STUDY_ROOT per issue holds STATE.json, run_manifest.json, results_db.jsonl, tools/, verdicts/, handoffs/, contracts/ and phases/. Every handoff is a typed JSON file with a fixed name, a producer and a timestamp; every turn starts by reading STATE.json and ends by writing it back; gates check files, not prose. Carries the layout, the lead's turn rule, every file schema with its exact name, the artifacts-are-the-protocol rules, the gate rows that enforce them, and how to locate STUDY_ROOT and the staged tools WITHOUT searching the filesystem. Always on for every cfd pack. Exists because in one run every wrong turn came from an agent not knowing something that already existed on disk.
version: 1.0.0
---

# Study record — artifacts are the protocol

> **Usage card: `USAGE.md` in this directory** lists every record file with the library call that writes it, and every gate mode with its arguments and the rows it emits (CFD), or the conditions it fails on (ML, tuning). Read it instead of the gate or library source.

Source of truth: `STUDY_RECORD_SPEC.md` (in the cfd-study-record skill directory) (schema 1). If a prompt and this skill disagree, the spec wins;
if this skill and the spec disagree, the spec wins. Three rules:

1. **Every handoff is a file.** A consult, a verdict, a plan, a phase result: each is a JSON file with a fixed
   name, a `producer`, and a timestamp. Chat relays carry POINTERS to files, never the content.
2. **Every turn starts from STATE.json.** An agent derives what to do next from the study record, not from what
   it remembers. A turn ends by writing STATE.json back.
3. **Gates check files, not prose.** If a gate cannot find the file, the thing did not happen.

## 1. Layout

```
STUDY_ROOT/                        one per issue; repo path cases/<study_id>/, mirrored at $SCRATCH/<study_id>/
├── STATE.json                     where the study is; read first, written last, every turn
├── issue.md                       the issue text VERBATIM, saved by the lead at INTAKE (what the judge judges against)
├── run_manifest.json              the manifest (single source of truth for results)
├── results_db.jsonl               EVERY evaluation of EVERY phase, append-only
├── tools/                         staged at plan time: gate.sh postprocess_lib.py campaign_lib.py tuning_lib.py
│                                  ml_lib.py reference/<files>; paths recorded in plan.environment.tools
├── verdicts/                      one file per review role
│   ├── plan_verdict.json          cfd_architect's self-gate result (plancheck all-PASS)
│   ├── plan_verify_verdict.json   plan_verifier (when on the team)
│   ├── analyst_verdict.json       cfd_analyst
│   ├── design_review.json         cfd_judge, before a campaign spends
│   └── judge_verdict.json         cfd_judge (+ judge_checks.json, referee_report.md)
├── handoffs/                      inter-identity requests and responses
│   ├── h-001.request.json
│   └── h-001.response.json
├── contracts/                     what a specialist delivers
│   ├── design.contract.json       parameter_tuning_agent
│   └── model.contract.json        machine_learning_agent
├── phases/                        one result file per executed phase
│   ├── baseline_result.json
│   ├── screen_result.json
│   ├── optimize_gen00_result.json
│   └── confirm_result.json
└── <case dirs, plots, reports>    as today
```

The **scratch copy is authoritative during execution**; the **repo copy is the checkpoint**, committed at every
state transition. `tools/` is never committed (it is a copy of installed skills); everything else is.

## 2. How to locate STUDY_ROOT and the tools — never search

`STUDY_ROOT` is recorded in `plan.environment.study_root` in `run_manifest.json` and in the issue's AGENTS.md.
Every tool path is in `plan.environment.tools` (`gate_sh`, `postprocess_lib`, `campaign_lib`, `tuning_lib`,
`ml_lib`, `reference/<name>`), staged into `STUDY_ROOT/tools/` by cfd_architect at PLAN time. **No agent ever
runs `find /`, `find $HOME`, `locate` or a `which` hunt for a tool or a file this layout names** — in one case each
such call cost a 15-minute timeout. A tool that is not staged is a plancheck `TOOLS` failure: report it to the
lead for cfd_architect to fix. If no manifest exists yet (INTAKE), STUDY_ROOT is `cases/<study_id>/` in the repo
and `<scratch>/<study_id>/` on the site, where `<scratch>` comes from the HPC `user_info` tool, never a guess.

Tool names differ by reader: a sub-agent with ONE MCP server (cfd_architect, cfd_analyst, cfd_judge) sees the
bare names `slurm_command`, `slurm_submit`, `slurm_status`, `hpc_write_file`, `hpc_upload_file`,
`hpc_download_file`, `hpc_user_info`; the cfd_worker (two servers) and the cosolver lead see them prefixed
(`hpc_slurm_command`, `hpc_hpc_write_file`, ...). Either spelling in a shared skill means the one you have.

## 3. The turn rule (lead identity, spec §2.2)

```
1. cat STUDY_ROOT/STATE.json             (if absent: state is INTAKE)
2. verify preconditions of the current state FROM FILES (verdicts/, phases/, handoffs/, results_db)
3. perform exactly ONE transition's work (one delegation, one consult request, one post, ...)
4. write phase/verdict/handoff files the transition produces
5. update STATE.json (state, open, next, history with this turn's cost) and AGENTS.md; commit the repo copy
6. chain or end: if the next transition needs no outside input and fits in what is left of the turn, go back
   to 2 for it; otherwise end the turn
```

Outside input is a human (NEEDS_INFO, a review), another session (CONSULT_REQUESTED until the response file exists),
or DONE (spec §2.2). The lead never asks "did I already run the judge?" of its memory. It asks
`verdicts/judge_verdict.json` and compares `subject.manifest_sha256` to the current manifest. One phase per
delegation; an optimizer stretch (one driver job, `tuning_lib.py drive`) is one phase. States: INTAKE, PLAN,
PLAN_VERIFIED, BUILD, VALIDATE, MESH_SETTLED, BASELINE_DONE, CONSULT_REQUESTED, CONTRACT_RECEIVED, CAMPAIGN_PLANNED,
DESIGN_REVIEWED, SCREEN, OPTIMIZE, CONFIRM, MODEL_TRAIN, APOSTERIORI,
ANALYZE, JUDGE, POST, REVISE, NEEDS_INFO, DONE (owner, preconditions and outputs per state: spec §2.1; paths per
shape: spec §9). Sub-agents do not transition STATE; they write the files the lead's transition needs.

## 4. File schemas, in brief (exact names)

**`STATE.json`** — `schema: 1, study_id, issue, shape, state, generation, entered_at, entered_by, open
{handoffs, verdicts_pending, must_ask}, artifacts {manifest, results_db, tools, last_commit}, next, history
[{state, entered_at, by, cost_usd}]`. Created by cfd_architect if absent; transitions written by the lead with
`campaign_lib.py advance-state <study> <STATE> --by <you>`, which stamps `entered_at` from the clock. Never type a timestamp.

**`verdicts/<role>_verdict.json`**, `role` ∈ {`plan`, `plan_verify`, `analyst`, `judge`} —
`schema: 1, role, producer (the sub-agent type), producer_kind ∈ {subagent, cosolver, human}, produced_at,
subject {manifest_sha256, results_db_sha256, commit}, verdict ∈ {PASS, PASS_WITH_LIMITATIONS, FAIL, REVISE},
blockers [{check, found, fix_owner}], caveats [], recomputed {}, checks_run []`. `FAIL` requires non-empty `blockers`,
each with a `fix_owner`; `PASS_WITH_LIMITATIONS` requires `limitations [{id, limitation, evidence, effect_on_claim}]`
with unique ids, each named in the posted report under a Limitations heading.
The judge's final verdict also carries `axes {integrity, scientific_validity}` (integrity copied from the runner) and
its design review is `verdicts/design_review.json` (spec §3.1). `subject.manifest_sha256` (from `sha256sum run_manifest.json`, never typed) must equal the current
manifest or the verdict is STALE and the role is re-run. **A `producer_kind: cosolver` verdict for `analyst` or
`judge` fails the deliverable gate** — the lead never writes those files. A campaign judge's `checks_run` must
include `db_min` and `stop_rederived`.

**`results_db.jsonl`** — one object per line, append-only, never rewritten, via `campaign_lib.db_append`:
`eval_id, phase (anchor|screen|optimize|confirm|aposteriori|...), generation, fidelity, params {}, objective,
feasible, status, job_id, wall_s, case_dir, ts`. `campaign_lib.incumbent(db, fidelity)` = the feasible row with
the minimum `objective` at that fidelity, over the WHOLE DB including the screen — **there is no other definition
of "best"**. A failed case is `objective: null, feasible: false, status: "failed"`. Fidelity names come from the
contract; the final claim is at `contract.optimizer.target_fidelity`.

**`handoffs/h-NNN.request.json`** (requester) — `schema: 1, id, status (requested|answered|consumed|NEEDS_INFO),
from, from_issue, to_identity_class, tracking_issue, question, inputs {manifest, baseline {objective_<fidelity>,
solve_s_<fidelity>, cores_per_case}, mesh {production, finer, change_pct {<tracked quantity>: %}, tolerance_pct},
parameters [], frozen {}, target {}, constraints []},
deliverable, requested_at`. Measured `inputs` are MANDATORY for a design consult; a request before
`phases/baseline_result.json` exists is gate failure `HANDOFFSEQ`. **`handoffs/h-NNN.response.json`**
(responder) — `status: answered, contract <path>, pr`, or `status: NEEDS_INFO, missing [fields]`. Write them with
`campaign_lib.py handoff-request` / `handoff-response` (and `handoff-consumed` once the contract passes): the times
come from the clock, and a design consult is refused before `phases/baseline_result.json` exists.

**`contracts/design.contract.json`** (parameter_tuning_agent, written by `tuning_lib.write_contract`) —
`schema: 1, producer, identity_class, for_handoff, produced_at, parameters {name: {nominal, bounds, source,
grounding ∈ {cited, assumed}}}, frozen, objective {quantity, aggregate, normalization, reference}, screen
{method, n_*, fidelity, seed, identifiability}, optimizer {method, popsize_rule, maxiter, x0: "db_best",
screen_fidelity, target_fidelity, batch}, stop_rules [{id, type, fidelity, basis, threshold | max_generations |
window ... }], anchor {quantity, fidelity, expected, tol_frac}, bounds_protocol {near_bound_frac, action},
confirmation, failure_policy, library_calls []`. Every `target_met` stop rule carries `fidelity` and `basis`;
the gate recomputes `basis` from the request's baseline (1 % tolerance). **`contracts/model.contract.json`**
(machine_learning_agent, `ml_lib.write_model_contract`) — same envelope plus `features, targets,
train_test_split` (held-out cases BY ID; the lib refuses a held-out case in any training row), `model_form,
training, deployment, aposteriori, library_calls` into `ml_lib`.

**`phases/<phase>[_<gen|case>]_result.json`** (the executor, at the end of each phase; `campaign_lib.py record-phase
<study> <phase> --producer <you> [--generation N] [--contract <design contract>] [--extra <json>]` writes it from the
DB rows, `bounds_decision` included) — `schema: 1, phase,
producer, produced_at, job_ids [], n_cases, n_converged, n_failed, fidelity, db_range {min, min_eval_id, max},
anchor {expected, got, rel_error, pass}, bound_report [{eval_id, objective, near []}], bounds_decision,
next_inputs {x0, fixed, free}, cost {core_s, lead_turns}`. Names: `build_<case>`, `validate_<case>`, `baseline`,
`screen`, `optimize_genNN`, `confirm_periodic`, `confirm`, `final_check`, `model_train`, `aposteriori`. `campaign_lib.require_phase` refuses to start
a phase whose predecessor's file is missing. The screen also writes `identifiability_verdict.json`, which the
judge checks prose identifiability claims against.

## 5. Artifacts-are-the-protocol rules

- A verdict, a best point, a stop reason or a consult that exists only in a chat message does not exist.
  Write the file, then point at it.
- Read before you act: STATE.json, then the verdict / phase / handoff files the current state depends on.
  A sub-agent reads the previous verdict file before claiming to be the "first" pass.
- One phase per delegation (an optimizer stretch, one driver job, is one phase); the result file is written
  BEFORE the sub-agent returns.
- Every evaluation of every phase is a DB row; private CSVs and per-generation manifests are not the record.
- Consult transport: a helper identity needs ITS OWN tracking issue (the engine routes one cosolver per issue).
  The requester asks the coadvisor to open it and set `tracking_issue`; the coadvisor relays the request file's
  PATH, never its content; the requester checks the roster for a session on that issue within one turn and
  asks the coadvisor to fix routing if none exists. The requester consumes only a contract that passes
  `gate.sh contractcheck`, then sets the request `status: consumed`.
- CAMPAIGN_PLANNED is promoted FROM the contract (plancheck `CAMPCONTRACT` diffs plan against contract).
- Measured numbers come from a tool or a file (`sha256sum`, `campaign_lib.read_db`, `gate.sh render`), never
  from memory or a re-typed chat value.

## 6. Gate rows that enforce this record

| Gate | Row | FAIL when |
|---|---|---|
| plancheck | `TOOLS` | `plan.environment.tools` missing, or any listed file absent from `tools/` |
| plancheck | `CAMPCONTRACT` | `plan.campaign` differs from `contracts/design.contract.json` on parameters, bounds, stop rules, anchor, fidelities |
| plancheck | `MESHFID` | the target fidelity is not `mesh.production`, or a search fidelity that is a mesh level agrees with it within `mesh.tolerance_pct` |
| plancheck | `CAMPSTOPFID` | a `target_met` stop rule lacks `fidelity`, or its `threshold` differs from its `basis` by more than 1 % |
| plancheck | `HANDOFFSEQ` | a design handoff was requested before `phases/baseline_result.json` existed |
| campaigncheck | `CAMPDBMIN` | `campaign_result.best` is not the `results_db` minimum at `target_fidelity`, or the screen rows are absent from the DB |
| campaigncheck | `CAMPBOUNDS` | the incumbent, or any DB row better than it, sits within `near_bound_frac` of a bound and `bounds_decision` is null |
| campaigncheck | `CAMPPHASES` | a phase result file is missing for any executed phase, or a phase's rows are absent from the DB |
| campaigncheck | `MESHFINAL` | a mesh finer than `mesh.production` exists and no DB row runs `campaign_result.best` on it (WARN when the mesh effect there is at or above min(tolerance, claim / 10)) |
| meshdepth | `MESHRATIO` `MESHTOL` `MESHQTY` `MESHPROD` `MESHSPOT` | the mesh study in `mesh.levels` (ratio >= 1.3, tolerance <= 2 %, the tracked and optimized quantities on every level, production = the coarser mesh of a passing pair, a trusted mesh's spot-check or waiver) — `cfd-mesh-independence` |
| deliverable | `VERDICTS` | `analyst_verdict.json` or `judge_verdict.json` missing, `producer_kind` is `cosolver`, `subject.manifest_sha256` is stale; a PASS_WITH_LIMITATIONS without its limitations or, given the posted text, with a limitation id not under its Limitations heading |
| deliverable | `JUDGECHECKS` | judge `checks_run` lacks `db_min` or `stop_rederived` on a campaign deliverable; with `judge_checks.json`: stale inputs, a PASS over a FAILed check, a FAIL without evidence, a verdict without or not following its `axes` |
| deliverable | `DESIGNREVIEW` | (campaign) `verdicts/design_review.json` is REVISE, not a sub-agent's, or tied to another contract; WARN when absent |
| reportcheck | `IDENTCLAIM` | prose claims more jointly-identifiable parameters than `identifiability_verdict.json` modelled |

A gate that cannot find `STATE.json` says so and continues; STATE is for agents, gates read the artifacts directly.

## The judge is two layers, at two points (spec §3.1)
1. **Code first:** `python3 <tools>/campaign_lib.py judge-checks <STUDY_ROOT> --report <report>` writes
   `verdicts/judge_checks.json`: every row tagged `integrity` (the record) or `science` (the result), `axes`,
   `limitations_detected`, `inputs_sha256`, `science_inputs_sha256`, `verdict_floor`. Seconds, no tokens, no solver.
2. **Then the referee:** the judge writes `claims[]` (claim → file: value → verified | contradicted | unverifiable),
   `questions[]`, `axes {integrity (copied), scientific_validity}`, `limitations[]`, copies the two hashes into
   `subject`, records the `previous` verdict, and writes `verdicts/referee_report.md`.
**Two points:** a DESIGN review (`verdicts/design_review.json`, state DESIGN_REVIEWED) before a campaign spends, and
the FINAL review. **Evidence rule:** FAIL only on a FAILed check, a `contradicted` claim with its cited value, or a
task / reference contradiction; a material limitation that does not contradict the claim makes PASS_WITH_LIMITATIONS;
everything else is a question. PASS over a FAILed check is refused. Same inputs, same verdict (a flip needs
`change_reason`); a records-only fix keeps `science_inputs_sha256`, so the science axis carries over. The lead hands
the judge STUDY_ROOT, the mode and the report name; the judge reads `issue.md`. Gate rows `JUDGECHECKS`, `VERDICTS`
and `DESIGNREVIEW` enforce this.

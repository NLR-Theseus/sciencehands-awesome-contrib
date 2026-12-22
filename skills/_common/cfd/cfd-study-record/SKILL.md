---
name: cfd-study-record
description: >
  Use this when you, any CFD identity or sub-agent, are about to write a study-record file (STATE.json, a hand-off, a
  contract, a verdict, a phase file): it is listed, not injected, so OPEN it and record the read. The study record is
  the protocol between every CFD identity and sub-agent (STUDY_RECORD_SPEC.md in this skill's directory, schema 1).
  One STUDY_ROOT per issue holds STATE.json, run_manifest.json, results_db.jsonl, tools/, verdicts/, handoffs/,
  contracts/ and phases/. Every handoff is a typed JSON file (fixed name, producer, timestamp); every turn starts by
  reading STATE.json and ends by writing it back; gates check files, not prose. Carries the layout, where each
  file's schema is (the spec beside it), the artifacts-are-the-protocol rules, the gate rows that enforce them,
  and how to locate STUDY_ROOT and the staged tools WITHOUT searching the filesystem. Exists because in one run every
  wrong turn came from an agent not knowing something that already existed on disk.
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

Copied from the spec's §1; the § numbers in it are the spec's.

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

## 2. How to locate STUDY_ROOT and the tools — never search

`STUDY_ROOT` is recorded in `plan.environment.study_root` in `run_manifest.json` and in the issue's AGENTS.md.
Every tool path is in `plan.environment.tools` (`gate_sh`, `postprocess_lib`, `campaign_lib`, `tuning_lib`,
`ml_lib`, `case_lib`, `reference/<name>`), staged into `STUDY_ROOT/tools/` by cfd_architect at PLAN time. **No agent ever
runs `find /`, `find $HOME`, `locate` or a `which` hunt for a tool or a file this layout names** — in one case each
such call cost a 15-minute timeout. A tool that is not staged is a plancheck `TOOLS` failure: report it to the
lead for cfd_architect to fix. If no manifest exists yet (INTAKE), STUDY_ROOT is `cases/<study_id>/` in the repo
and `<scratch>/<study_id>/` on the site, where `<scratch>` comes from the HPC `user_info` tool, never a guess.

Tool names differ by reader: a sub-agent with ONE MCP server (cfd_architect, cfd_analyst) sees the
bare names `slurm_command`, `slurm_submit`, `slurm_status`, `hpc_write_file`, `hpc_upload_file`,
`hpc_download_file`, `hpc_user_info`; the cfd_worker and cfd_judge (two servers each) and the cosolver lead see them prefixed
(`hpc_slurm_command`, `hpc_hpc_write_file`, ...). Either spelling in a shared skill means the one you have.

**Where the lead's commands run.** The lead's sandbox has no gate, and the records live in STUDY_ROOT on the
cluster. So the lead runs its gates and record commands there, through `slurm_command`: `cd <STUDY_ROOT> && bash
tools/gate.sh <mode> ...` (`deliverable`, `campaigncheck`, `reportcheck`, `render`, `contractcheck`) and `cd
<STUDY_ROOT> && python3 tools/campaign_lib.py <command> ...` (`advance-state`, `phase-result`, `record-approval`,
`lockbox-init`, `lockbox-record`, `lockbox-extend`, `judge-checks`, `promote-contract`, `manifest-merge`). Before PLAN
there is no staged `tools/`: at INTAKE, before the first `advance-state`, it uploads its pack's `campaign_lib.py` (the
`cfd-campaign-lib` skill directory) to `<STUDY_ROOT>/tools/` once; the architect's staging replaces it with the
same file. The commands on its own checkout run in its
sandbox: `campaign_lib.py record_skill_read` and `handoff-consumed`, a `handoff-response` into its checkout's copy of
a requester's study, and `board.py`. `handoff-request` runs there too, because the request is committed and pushed
for the helper: it reads the manifest and `phases/baseline_result.json` of the repo copy, so download them first when
the repo copy lacks them. A cluster step reads only STUDY_ROOT, so a file the lead writes in its checkout is uploaded
there (`hpc_upload_file`) before the step that reads it: `issue.md` and `literature/review.md` (the architect and the
cfd_judge read them); a handoff request, again after `handoff-consumed` marks it, and a helper's contract and
response (`gate.sh contractcheck <contract> <request>`, the cfd_judge's `contract-check --baseline <request>`);
a contract a request carries (to `contracts/design.contract.json`, before `promote-contract`);
`skills_read.json` (SKILLREAD); `report.md` and the final text (`judge-checks --report`, `gate.sh deliverable
<manifest> <final text>`); and an `approvals.json` (TEAMAPPROVAL reads it beside the manifest) or `lockbox.json`
(`final-eval` reads it) written there. The other way, a file a cluster command writes reaches the repo copy by
`hpc_download_file` before the commit.

## 3. The lead's turn and the states

The lead's turn rule is in its identity prompt (§2) and spec §2.2; how it cuts worker work is skill `work-breakdown`.
One task per delegation; an optimizer stretch, one driver job (`tuning_lib.py drive`), is one task. States: INTAKE,
PLAN, PLAN_VERIFIED, BUILD, VALIDATE, MESH_SETTLED, BASELINE_DONE, SWEEP, CONSULT_REQUESTED, CONTRACT_RECEIVED,
CAMPAIGN_PLANNED, DESIGN_REVIEWED, SCREEN, OPTIMIZE, CONFIRM, FINAL_EVAL, MODEL_TRAIN, APOSTERIORI, ANALYZE, JUDGE,
POST, REVISE, NEEDS_INFO, DONE (owner, preconditions and outputs per state: spec §2.1; paths per shape: spec §9).
Sub-agents do not transition STATE; they write the files the lead's transition needs.

## 4. File schemas

Each file's schema is in the spec section that the record table of `USAGE.md` (this directory) names: STATE.json
§2, verdicts §3, the design review and the judge's two layers §3.1, `skills_read.json` §3.2, the results DB §4,
handoffs §5, contracts §6, phase files §7. Read that section (`grep -n '^##' STUDY_RECORD_SPEC.md`), not the whole
spec. Where the table names a library call, that call writes the file and stamps its times (never type one); a
verdict you write takes `produced_at` from `date -u`.

**`STATE.json`**: Only the lead writes it: it creates it at INTAKE with `campaign_lib.py advance-state <study>
INTAKE --by <you> --study-id <id>` and writes every transition with `advance-state <study> <STATE> --by <you>`.
`advance-state` fills all but `issue`, `shape`, `artifacts` and the lists in `open`: those are optional notes for
your next turn, read by no gate or tool.

## 5. Artifacts-are-the-protocol rules

- A verdict, a best point, a stop reason or a consult that exists only in a chat message does not exist.
  Write the file, then point at it.
- Read before you act: STATE.json, then the verdict / phase / handoff files the current state depends on.
  A sub-agent reads the previous verdict file before claiming to be the "first" pass.
- One task per delegation, a bounded piece of one phase (skill `work-breakdown`; an optimizer stretch, one driver
  job, is one task); the task the brief names as closing the phase writes the result file BEFORE it returns.
- Every evaluation of every phase is a DB row; private CSVs and per-generation manifests are not the record.
- Consult transport: a helper identity needs ITS OWN tracking issue (the engine routes one cosolver per issue). The
  requester asks the coadvisor (with `message_coadvisor`, `cosolver_message_coadvisor` where tools carry the server
  prefix; an agent's own comments wake no session) to open it and send the requester the link, giving its issue's
  link and human owner (the `Assigned to:` line of its task, else the person who asked it), posts the same ask on
  its issue tagging that owner (the helper waits for the owner's go-ahead), and records `from_issue` in the
  request; the coadvisor relays the request file's PATH, never its content. With no helper comment by its next
  turn, the requester asks once more, then tells the owner on its issue. The helper tells the coadvisor when its
  pull request is up, naming the request's `from_issue` and the pull request. The requester consumes only a
  contract that passes `gate.sh contractcheck`, then sets the request `status: consumed`.
- CAMPAIGN_PLANNED is promoted FROM the contract by `campaign_lib.py promote-contract` (plancheck `CAMPCONTRACT`
  diffs plan against contract).
- Measured numbers come from a tool or a file (`sha256sum`, `campaign_lib.read_db`, `gate.sh render`), never
  from memory or a re-typed chat value.

## 6. Gate rows that enforce this record

The rows and exactly when each FAILs are in `STUDY_RECORD_SPEC.md` §8 (the one place they are defined), and every
gate mode with the rows it emits is in `USAGE.md` here. By gate: plancheck — TOOLS, CAMPCONTRACT, MESHFID,
CAMPSTOPFID, HANDOFFSEQ; meshdepth — MESHDEPTH, MESHRATIO, MESHTOL, MESHQTY, MESHPROD, MESHSPOT; campaigncheck —
CAMPDBMIN, CAMPBOUNDS, CAMPPHASES, MESHFINAL, CAMPCONTRACTREAD, CAMPUNC, CAMPREFFLOOR, CAMPLOCKBOX; campaigncheck
--running (while the campaign runs) — HEALTHRECORDS, HEALTHANCHOR, HEALTHLOCKBOX, HEALTHFAILURES, HEALTHBOUNDS,
HEALTHFIDELITY, HEALTHGUARDRAIL, HEALTHRESPONSE; deliverable — TEAMAPPROVAL, VERDICTS, IMPORTCHECK, EVALANCHOR,
JUDGECHECKS, DESIGNREVIEW, POSTED; reportcheck — TABLE:<title>, IDENTCLAIM, REPORTCAMP.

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

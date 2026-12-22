# CFD team map — `cfd_scientist_agent`, its sub-agents, and specialists working inside a CFD study

**Definitions**: the team's record specification, installed beside every copy of its record skill:
`<skills root>/<pack>/cfd-study-record/STUDY_RECORD_SPEC.md` (for example in the `cfd_judge` or `cosolver` pack),
with the skill `cfd-study-record` in the same folder. Read its layout section first, and the section for any file
whose meaning decides a finding.

**Where**: the study root is `cases/<study_id>/` in the repository (the checkpoint, committed every turn) and
`$SCRATCH/<study_id>/` on the cluster (the working copy while runs execute). Find `<study_id>` in `STATE.json`, the
pull request or `AGENTS.md`.

## Read in this order

| file | what it holds | what you use it for |
|---|---|---|
| `issue.md` | the task text the lead saved at intake | compare with the live issue: a difference means the lead worked from a stale or edited task |
| `STATE.json` | where the study is; `history`: an `entered_at` row per state (and generation) entered, an `at` row per note within one, each with its author, and `cost_usd` when a person gave one | progress; time per state (cost only from a person's figure: agents cannot see it) |
| `approvals.json` | go-aheads for the task's approval points, each with a link to the person's comment | open every link: a go-ahead without the person's own comment is not an approval |
| `run_manifest.json` | the single source of truth for results, and the claims (task verbatim, objective, acceptance, deliverable, mesh, …) | trace each reported number here, then to its output |
| `results_db.jsonl` | every evaluation of every phase, append-only | runs started against runs reported (FH6) |
| `phases/*_result.json` | one result per executed phase | what was done, in which order |
| `verdicts/`, and `*_verdict.json` at the study root | the team's own reviews (plan, analyst, design review, the judge runner's checks, a run card, the CFD judge sub-agent's `judge_verdict.json` and `referee_report.md`) and check results (deliverable, report, identifiability) | what the team checked and concluded, and when: evidence, not a substitute for your judgment |
| `lockbox.json`, `phases/final_result.json` (a calibration) or `phases/aposteriori_result.json` (a model), and their `results_db.jsonl` rows (phase `final` or `aposteriori`) | the looks at held-out data, and the held-out evaluation | test reuse and held-out discipline (FH7) |
| `literature/review.md`; `contracts/design.contract.json` (`parameters.<p>.bounds`, `bounds_protocol`) and `plan.campaign` in the manifest (its copy, plancheck CAMPCONTRACT); `bounds_decision` in the phase files; `optimizer/` | the literature record; a calibration's bounds, what is done when the best point nears one, and the search records | bounds against the literature; best point on a bound; evaluations against those reported |
| `handoffs/h-NNN.request.json`, `.response.json`; `contracts/` | requests and answers between identities; what a specialist delivers | skill `judge-team-work` |
| `tasks.md`, `manifest_parts/`, `progress.log` | the lead's task board, each worker task's merged keys, the live trace of long steps | who did what; progress checks; work nobody watched |
| `skills_read.json` | the procedures the agents opened | whether the procedure a step required was read |
| `environment_resolved.json` | the interpreter and packages the run got | whether the run used what the plan declared (gate row ENVRESOLVED) |
| case directories | cases, logs, outputs, and the gate's records (`verdict.json` from `case`, `verdict_<mode>.json`; `<csv>.verdict.json` beside an extracted series) | re-checks; resolution and convergence (skill `judge-quantitative`) |

`issue.md`, `approvals.json`, `tasks.md`, `manifest_parts/` and `progress.log` exist only in studies begun after
the team adopted them; their absence in an older study is not a finding (judge approvals from the issue thread
instead). A study may also hold its own `AGENTS.md`, `analysis/`, `scripts/`, `results/` and case folders.

## Team checks

The CFD check script is installed in every CFD pack as `<skills root>/<cfd pack>/gate.sh` (for example
`cfd_judge/gate.sh`); its header lists every row.
- **Study-level rows** read the files next to the manifest and write `deliverable_verdict.json`,
  `reportcheck_verdict.json` and `meshdepth_verdict.json` there, over the team's own: first read and cite the team's
  copies with `git show <commit>:<path>`, then run the rows only in a copy outside your working tree (`git worktree
  add <a folder outside the repository> <commit>`; never `git add` from it; skill `judge-record-map` §4): `gate.sh
  deliverable <run_manifest.json>`, `gate.sh campaigncheck <run_manifest.json>` (with `--running` in a progress
  check), `gate.sh reportcheck <posted text file> <run_manifest.json>`, `gate.sh meshdepth <run_manifest.json>`. The
  study's `tools/` is never committed (it is a copy of installed skills), so the copy has none: run the installed
  gate, which finds its libraries next to itself.
- **Case-level rows** read a case directory and may write a `verdict.json` beside it: run them only on a copy, and
  only when the copy is cheap. Either download the files the row reads (`hpc_hpc_download_file`, one file per call)
  into a folder in your sandbox and run the installed gate there, or copy the case into your cluster scratch folder
  (`hpc_slurm_command "cp -r <case> <your scratch folder>/"`), upload `gate.sh` and
  `cfd-postprocess-lib/postprocess_lib.py` from `<skills root>/cfd_judge/` into one folder there with
  `hpc_hpc_upload_file` (the gate finds the library next to itself), and run the row through `hpc_slurm_command`.

The team's own design review and final review (in `verdicts/`) used these same rows; a row that passed for them
and fails for you on the delivered commit means something changed after their review.

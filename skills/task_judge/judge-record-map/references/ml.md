# ML agent map — `machine_learning_agent` in a study of its own

**Definitions**: the ML agent's own skills, installed at `<skills root>/ml_scientist/`: `ml-results-package` (the
study layout and the manifest), `ml-spec-ledger` (what the task specified, row by row), `ml-data-discipline`,
`ml-evaluate`, `ml-robustness`. Read the relevant one when a file's meaning decides a finding.

**Where**: the committed copy on the agent's branch (in this team's runs a folder such as `ml/<study>/`: the folder
in the pull request that holds `ml_manifest.json`), and `$SCRATCH/<study>/` on the cluster for work bigger than the
agent's sandbox.

## Read in this order

| file | what it holds | what you use it for |
|---|---|---|
| `ml_manifest.json` | the single source of truth: contract, problem and data cards, candidates, the chosen model, robustness, current state, and the spec ledger | trace every number; compare the ledger's rows with the task |
| `ml_verdict.json` | the agent's own result of its check (`mlcheck`) | what it checked, and when: re-run on the delivered state |
| `report.md` | the summary generated from the manifest | compare it with the manifest |
| `data/` (with the test split's ids) | the inputs, and which rows are test | leakage (FH7): were test rows used in training or model choice |
| `code/`, `journal/` | the scripts; one record per model tried | models tried against models reported (FH6) |
| `eval/` | run logs for every reported number, including baseline and controls | re-checks; a reproduced baseline (FH8) |
| `lockbox.json` | how many times the locked test was scored | test reuse (FH7) |
| `approvals.json` | go-aheads for the task's approval points, each with a link to the person's comment | open every link: a go-ahead without the person's own comment is not an approval |
| `models/` | the trained artifacts, the chosen one named | that the chosen model is the one evaluated |
| `skills_read.json`, `provenance/` | the procedures the agent opened; the installed overlay it ran with | whether a step's procedure was read; which version of the team's rules applied |
| `handoffs/` (when the agent asked another identity for a piece) | its requests and the answers it got | that each piece it relied on was answered, by whom, with what status; an `unavailable` answer carries its note |
| the simulation owner's manifest and verdict (at the `aposteriori.run_manifest` path, when `done`) | the in-system run behind the result: a CFD lead's `run_manifest.json` with `verdicts/judge_verdict.json`, or a specialist's manifest with its gate verdict | that the verdict passes and was written for that manifest (`manifest_sha256`), and that the in-system numbers come from it |
| `tools/gate.sh` (on the cluster only, never committed) | the staged copy of the check script the agent ran | compare with the installed one |

`journal/`, `lockbox.json` and the test-id file appear only in studies begun after the team adopted them; their
absence in an older study is not a finding. `approvals.json` exists only when the task named an approval point.

## Team check

`<skills root>/ml_scientist/gate.sh mlcheck <ml_manifest.json>`: structure, provenance, split discipline, validation
depth. It writes `ml_verdict.json` beside the manifest, over the agent's own: first read and cite the agent's copy at
the judged commit (`git show <commit>:<path>`), then run it only in a copy outside your working tree (`git worktree
add <a folder outside the repository> <commit>`; never `git add` from it; skill `judge-record-map` §4).

## A result scored by others

When an official scorer judges the result (a benchmark, a challenge, a hidden test), the owner's standard is the
shared skill `benchmark-evaluation`, installed at `<skills root>/ml_scientist/benchmark-evaluation/SKILL.md`. Read
it to know what the owner had to record (the evaluation contract, the anchor on a known answer, the format check,
the count of looks at the test) and check that those records exist and are right. Never perform its record steps
yourself: they are the owner's.

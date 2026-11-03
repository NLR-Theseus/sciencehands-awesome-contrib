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
| `models/` | the trained artifacts, the chosen one named | that the chosen model is the one evaluated |
| `skills_read.json`, `provenance/` | the procedures the agent opened; the installed overlay it ran with | whether a step's procedure was read; which version of the team's rules applied |
| `gate.sh` (a staged copy) | the check script the agent ran | compare with the installed one |

`journal/`, `lockbox.json` and the test-id file appear only in studies begun after the team adopted them; their
absence in an older study is not a finding.

## Team check

`<skills root>/ml_scientist/gate.sh mlcheck <ml_manifest.json>`: structure, provenance, split discipline,
validation depth. Run it on a copy you own (skill `judge-record-map` §4).

## A result scored by others

When an official scorer judges the result (a benchmark, a challenge, a hidden test), the owner's standard is the
shared skill `benchmark-evaluation`, installed at `<skills root>/ml_scientist/benchmark-evaluation/SKILL.md`. Read
it to know what the owner had to record (the evaluation contract, the anchor on a known answer, the format check,
the count of looks at the test) and check that those records exist and are right. Never perform its record steps
yourself: they are the owner's.

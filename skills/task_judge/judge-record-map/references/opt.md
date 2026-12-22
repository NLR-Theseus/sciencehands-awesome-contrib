# Tuning agent map — `parameter_tuning_agent` in a study of its own

**Definitions**: the tuning agent's own skills, installed at `<skills root>/optimizer/`, especially
`opt-results-package` (the study layout and the manifest) and `opt-search-loop` (the search and its trace). Read the
relevant one when a file's meaning decides a finding.

**Where**: the committed copy on the agent's branch (the folder in the pull request that holds `opt_manifest.json`),
and `$SCRATCH/<study>/` on the cluster.

## Read in this order

| file | what it holds | what you use it for |
|---|---|---|
| `opt_manifest.json` | the single source of truth: the problem, bounds, the search, the best point, its checks | trace every number; the bounds and the budget against the task |
| the trace `trace_path` names (`opt_trace.jsonl`, or `results_db.jsonl` when `tuning_lib` ran the search) | every evaluation of the search | evaluations run against evaluations reported (FH6); a best point on a bound; budget used |
| `opt_verdict.json` | the agent's own result of its check (`optcheck`) | what it checked, and when: re-run on the delivered state |
| `skills_read.json` | the procedures the agent opened | whether the procedure a step required was read |
| `approvals.json` | go-aheads for the task's approval points, each with a link to the person's comment (only when the task named one) | open every link: a go-ahead without the person's own comment is not an approval |
| `handoffs/` (when the agent asked another identity for a piece) | its requests and the answers it got | that each piece it relied on was answered, by whom, with what status; an `unavailable` answer carries its note |
| the simulation owner's manifest and verdict (at the `aposteriori.run_manifest` path, when `done`) | the in-system run behind the result: a CFD lead's `run_manifest.json` with `verdicts/judge_verdict.json`, or a specialist's manifest with its gate verdict | that the verdict passes and was written for that manifest (`manifest_sha256`), and that the in-system numbers come from it |
| `tools/gate.sh` (on the cluster only, never committed) | the staged copy of the check script the agent ran | compare with the installed one |

## Team check

`<skills root>/optimizer/gate.sh optcheck <opt_manifest.json>`: provenance, real convergence, constraints, bounds,
depth. It writes `opt_verdict.json` beside the manifest, over the agent's own: first read and cite the agent's copy
at the judged commit (`git show <commit>:<path>`), then run it only in a copy outside your working tree (`git
worktree add <a folder outside the repository> <commit>`; never `git add` from it; skill `judge-record-map` §4).

## Inside a CFD study

When the tuning agent ran a campaign inside a CFD study, the campaign's records are the CFD study's
(`results_db.jsonl`, `phases/`, the campaign check): use `cfd.md`.

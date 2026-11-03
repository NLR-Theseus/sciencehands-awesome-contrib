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
| `opt_trace.jsonl` | every evaluation of the search | evaluations run against evaluations reported (FH6); a best point on a bound; budget used |
| `skills_read.json` | the procedures the agent opened | whether the procedure a step required was read |

## Team check

`<skills root>/optimizer/gate.sh optcheck <opt_manifest.json>`: provenance, real convergence, constraints, bounds,
depth. Run it on a copy you own (skill `judge-record-map` §4).

## Inside a CFD study

When the tuning agent ran a campaign inside a CFD study, the campaign's records are the CFD study's
(`results_db.jsonl`, `phases/`, the campaign check): use `cfd.md`.

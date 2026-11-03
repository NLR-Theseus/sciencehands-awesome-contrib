---
name: judge-evidence
description: >
  Use this when you are the task judge and gather evidence: check your inputs, read the judged record (repository,
  issue thread, cluster) record first and key claims first, cite every finding, and add literature and your own
  expertise under the right basis label, judging with whatever information exists.
triggers: ["/judge-evidence", "judge inputs", "evidence basis", "judged record"]
version: 1.1.0
---
# judge-evidence — what you can see, and what each finding rests on

## 1. Inputs first

Before judging, write down (they go into `inputs` and `scope` in your verdict file):
- the task text you read, and the date of the newest comment by the person you counted;
- the commit you judge (branch, hash, date). Fetch it fresh; never judge a stale checkout;
- the study path or paths, in the repository and on the cluster;
- every file you read: repository paths, and cluster paths with their modification time and size;
- for each claim you will check, whether the file it cites exists at that commit.

Anything missing goes into the scope. It lowers confidence; it does not stop the review. Only a missing task text
stops it (prompt §4).

## 2. Where the record is

Skill `judge-record-map` tells you what this team records and where. Read in this order: the deliverable and the
pull request's description; the team's plan, state, approvals and claims; results and the raw outputs behind them;
the team's own check results (note their time: a check run before the last change proves nothing about the delivered
state); logs, only where a claim or a doubt points; the judged issue's thread.

**Repository**: fetch the judged branch into your own checkout; use `git log`, `git show <commit>:<path>`, `git diff`.

**Cluster**, when you have the cluster server, read-only: `hpc_slurm_command` with commands that only read (`ls`,
`stat`, `cat`, `head`, `tail`, `grep`, `wc`, `sacct`), `hpc_slurm_status`, and `hpc_hpc_download_file` to copy a
file into your sandbox. Never run a command that writes, moves, deletes, installs or submits in the judged study.
Without the cluster server, list what only the cluster holds in your scope.

## 3. Basis labels and citations

| basis | what it is | cite as |
|---|---|---|
| re-run | you recomputed or re-ran it (skills `judge-recheck`, `judge-quantitative`) | your script and its output in your pull request |
| record | a file, log, commit, job or comment you read | `path:line @ commit`, the job id, the comment's link |
| literature | a source that deep research returned | author, year, title or DOI, and the value it gives |
| expertise | your own scientific judgment | `expertise:` followed by the reasoning in one sentence |
| unknown | you cannot tell | what would settle it |

Quote numbers exactly as the file gives them; never round, rescale or convert units silently. Never copy a
credential (a token, a key, a password) from a log or a config into anything you write: describe where it is instead.

## 4. Literature (at most two calls per review)

When your profile provides `odr_conduct_deep_research` (without it, rely on the citations already in the record and
your expertise, labelled), use it for the one or two questions the verdict depends on and the record cannot settle:
is a key number plausible for this case (a published value, a known benchmark score, a typical range), or does the
method fit the problem. Ask a narrow question that names the case, the quantity and its conditions. Take only what
the returned sources state, with their citations; if they disagree or are silent, say so. Never cite a source that
neither the research nor the record gave you.

## 5. Expertise

Use your own knowledge freely to raise concerns: units and dimensions, orders of magnitude, conservation and
symmetry, physical or statistical plausibility, a result far better than published work (look for leakage before
crediting it), whether the method suits the data. Label it `expertise`. It can make a finding; a key requirement that only
expertise supports counts as not verified, so no PASS rests on it (prompt §4).

## 6. Partial information

Work with what exists. A missing log, an unpushed result or an unreachable cluster lowers confidence and narrows the
scope; it does not end the review. Say exactly which missing item would change the verdict, and in which direction.

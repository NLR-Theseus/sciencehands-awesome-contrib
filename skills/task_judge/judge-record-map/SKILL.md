---
name: judge-record-map
description: >
  Use this when you are the task judge, before reading a team's work: where the engine and each team keep their
  records (issue, branch, AGENTS.md, study record, manifests, hand-offs, approvals, logs), which team checks exist,
  and how to re-run them safely on a copy. Points to each team's own rules; one map per team in references/.
triggers: ["/judge-record-map", "judge record map", "team records", "where the records are"]
version: 1.0.0
---
# judge-record-map — where the work is recorded

## 1. What every ScienceHands task has (the engine)

- **The task's issue** in the run repository: its body is the task text; its thread holds the person's
  instructions and approvals and the agents' questions and posted results.
- **An issue-scoped branch and a pull request**, opened by the agent working the issue. The delivered state is the
  pull request's head commit.
- **The agent's per-issue folder** on that branch, under `.sciencehands/` (for a team member
  `.sciencehands/<identity>/issue_<n>/`): `AGENTS.md` (its working notes), `plan.md` (its plan for the issue) and
  `config.yaml`. The notes are a guide to where things are, not evidence; the plan is what a plan check judges when
  the team keeps no plan of its own.
- **A role memory**, `.sciencehands/<identity>/memory.md`, only for a persistent team member: its notes across
  issues, not evidence about this task.

Read these for every team. One pull request can carry several identities' folders (a helper's beside the owner's).
The run repository also holds the coadvisor's roster pull requests (branches `team/roster-update-…`): they are not
the judged work.

## 2. What a team may add

Teams record more than the engine requires. Choose the map by what the judged pull request holds, then confirm it
with the owner's class:

| the pull request holds | map |
|---|---|
| `run_manifest.json` in a `cases/<study>/` folder (the CFD lead's study; specialists working inside it write there too) | `references/cfd.md` |
| `ml_manifest.json` | `references/ml.md` |
| `opt_manifest.json` | `references/opt.md` |
| none of these | `references/generic.md` |

The owner's identity name is the name of its per-issue folder (`.sciencehands/<identity>/`; also `repo.identity` in
that folder's `config.yaml`). Its class (`cfd_scientist_agent`, `machine_learning_agent`, `parameter_tuning_agent`,
…) is in `team.json` at the run repository's root: a persistent identity's name does not tell its class (a
calibration specialist may be a `parameter_tuning_agent`). When one pull request holds several kinds of study, use
each map for its part.

A map gives **locations** and **which checks to run**. The definitions belong to the team: each map points to the
team's own record skill or specification. Read the definition there when a file's meaning matters; never take it
from memory or from this map.

## 3. Where installed files are

Your own skills sit under the installed skills root, two levels above this file
(`<skills root>/task_judge/judge-record-map/SKILL.md`). Other teams' skills, record specifications and check scripts
sit beside yours, as `<skills root>/<pack>/…`, and the installed identity configs under the package's
`agents/config/cosolver/`. Read them in place; never copy them into your own folders.

## 4. Re-running a team's checks safely

- A team check (`gate.sh <row> …`) shows cheaply whether the **delivered** state still passes what the team itself
  requires. It is not the strongest re-check: the agent ran the same check and worked to pass it. Recomputing a
  number from the raw outputs is stronger (skill `judge-recheck`).
- **Read the team's own results first.** Some check rows write a result file beside their input, replacing the
  team's own there: the CFD gate's `deliverable_verdict.json`, `reportcheck_verdict.json` and
  `meshdepth_verdict.json` beside the manifest, `ml_verdict.json` and `opt_verdict.json` beside the specialists'
  manifests, a `verdict.json` in a case directory. Before you run a row, read and cite each such file as the team
  left it, at the judged commit: `git show <commit>:<path>`.
- **Run checks only on a copy you own, outside your working tree.** Your checkout is your review branch, and the
  engine forbids `git checkout` or `git switch` after `task_intake`. Make the copy with `git worktree add <a folder
  outside the repository> <judged commit>` (`git fetch origin <judged branch>` first when the commit is not in your
  clone), or copy the files into your sandbox or your cluster scratch folder. Run rows only there, and never `git
  add`, commit or push from that copy. Run in the judged study, a row writes to the judged work.
- Run the script from its installed pack (`<skills root>/<pack>/gate.sh`). If the judged study staged its own copy
  (a CFD study's `tools/`, on the cluster only), compare the two and say which one you ran.
- Read the script's usage header first (`head -40 <skills root>/<pack>/gate.sh`): it lists the rows and arguments.
- A row that needs the cluster (job ids checked against the scheduler) runs only when you have the cluster server;
  otherwise list it in your scope.

## 5. When no map fits

Use `references/generic.md` and judge with what exists. Report each missing basic record (the task link, a plan
with its approval points, each claim with the path of its evidence, the runs with their logs, the budget used, the
limitations) as a finding with basis `record`.

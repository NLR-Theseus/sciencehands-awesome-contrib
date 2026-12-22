# Generic map — any team, any identity

Use this when the judged task's owner keeps no study record of its own, or when no other map fits.

1. **The task's issue**: its body (the task text) and its thread (the person's instructions and approvals, the
   agents' questions and posted results).
2. **The pull request**: its description (what the agent says it delivered), its changed files, its head commit.
3. **The agent's per-issue folder** under `.sciencehands/` (`AGENTS.md`, its notes; `plan.md`, its plan): a guide to
   where things are, not evidence.
4. **The deliverable** the task names (report, results, model, figures), wherever the pull request puts it.
5. **The data and outputs the deliverable cites**: follow each citation to its file. A number with no file behind it
   is a finding.
6. **The code that produced the outputs**: the scripts on the branch, and their history (`git log --stat`), which
   shows what changed when.
7. **Logs**: run logs committed or linked; on a cluster, when you have the cluster server, the job history
   (`sacct`) for the dates of the work.
8. **Approvals**: the person's own comments on the judged issue. An approval is a comment by the person, never an
   agent's statement that it was approved.
9. **Budget**: whatever the task names (compute, cost, time) against what the records show. If nothing records the
   use, say so.

The minimum record a judge needs from any team: the task link; a plan with its approval points; each claim with the
path of its evidence; the runs with their logs; the budget used; the limitations. A missing item is a finding with
basis `record`, never a reason to stop.

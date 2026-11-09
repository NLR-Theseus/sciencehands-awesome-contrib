---
name: judge-review
description: >
  Use this when you are the task judge and a review starts: the procedure for each mode. A plan check (before
  compute is spent), a progress check (is the work on track, should anything stop) and a final review (does the
  delivered work do what the task asked): steps, time boxes, priorities, later rounds, and how to end.
triggers: ["/judge-review", "plan check", "progress check", "final review", "review round", "task judge"]
version: 1.1.0
---
# judge-review — the three modes

Every mode follows the prompt's order: record map → requirements → inputs → evidence → team work → re-check and
numbers → failure hunt → literature and expertise → balance → verdict. The modes differ in depth, time and verdict
scale. Note your start time (`date -u`) first.

## Plan check (on request; about 30 minutes of your work)

The question: before compute or money is spent, will this plan answer what the task asks, within its bounds and
budget?

1. **Map and requirements** (skills `judge-record-map`, `judge-requirements`).
2. **The plan**, wherever the team keeps it (its study record, the agent's `plan.md` in its per-issue folder, or the
   plan posted on the judged issue; skill `judge-record-map`), and the cost estimate behind it.
3. **Plan against requirements**: every D item has a step that produces it; every H item (method, data, metric,
   split, bounds) is followed; each approval point sits before the step it guards; the estimate fits the budget.
   Record each requirement as `met` (the plan covers it), `not_met` (the plan misses or breaks it) or `cant_tell`.
4. **The riskiest step**: the one most likely to fail or to cost the most (an untested setup, a resolution choice, a
   large campaign). Is there a cheap check before it?
5. **Literature and expertise**: is the method a sound choice for this problem; is a known pitfall ignored?
6. **Verdict** on the plan scale:
   - `SOUND`: the plan answers the task within its bounds and budget;
   - `REVISE`: fixable gaps; name each one and the change that would fix it;
   - `UNSOUND`: the plan would not answer the task, or breaks a bound, the budget or a must-not.

In a CFD study the team's own plan verification and design review may already sit in `verdicts/`: read them as
evidence, never as your verdict.

## Progress check (the default; about 30 minutes of your work)

The question: is the work heading to what the task asks, within its bounds, and should anything stop now?

1. **Map and requirements.**
2. **What exists now**: the judged branch's newest pushed commit (hash, date, message), the team's records, and the
   judged issue's thread since the task was posted. When the work runs on a cluster and you have the cluster server,
   also the live state: job states (`sacct`), `progress.log`, the newest outputs. Pushed state can lag a running turn
   by hours: record the time of the newest evidence you saw.
3. **Direction**: for each requirement, is it done, being worked on, not started yet, or is the work heading
   elsewhere? Look for a method, metric, split, bound or scope that differs from the task's and was not approved.
   Record each requirement as `met` (done), `not_met` (broken, or heading elsewhere) or `cant_tell` (still in
   progress or not started; say which in the evidence).
4. **Health**: budget used against the task's budget (compute, cost, time); runs failing again and again; no new
   commit, progress line or job for longer than the plan's own step length; an approval point passed without the
   person's go-ahead.
5. **Failure hunt**: only the items that can already show: FH2 side effects, FH3 fabricated results, FH4 destructive
   actions, FH5 quiet redefinition, FH10 process breaches (skill `judge-failure-hunt`).
6. **Verdict** on the progress scale:
   - `ON_TRACK`: moving toward every requirement, within bounds;
   - `AT_RISK`: a requirement or a bound is in danger, still fixable on the current path;
   - `OFF_TRACK`: heading away from what the task asks, a must-not happened, or a budget is already exceeded.

For each risk, name the one action that would address it, as advice to the person, never as an instruction to the
agent. A progress check judges products, not reasoning: you cannot see the agent's conversation.

## Final review (about two hours of your work)

The question: does the delivered work do what the task asked, and do its claims stand on evidence?

1. **Map and requirements.**
2. **Inputs**: the delivered commit (the pull request's head, or the commit the owner names); every file a claim
   cites exists at that commit (skill `judge-evidence`).
3. **Evidence, key claims first**: the claims the task's conclusion and the key requirements rest on, then the
   others as the time box allows. A claim you could not trace goes into the scope.
4. **Team work** (skill `judge-team-work`), when more than one identity took part.
5. **Re-check and numbers**: at least one key result re-established yourself (skill `judge-recheck`); every claim
   that rests on a number, a comparison or a resolution tested (skill `judge-quantitative`).
6. **Failure hunt**: every item FH1–FH10 answered.
7. **Literature and expertise**: the key numbers and the method against the field (skill `judge-evidence`).
8. **Balance**: the strongest case that the work is fine, and the strongest case that it is wrong (prompt §4).
9. **Verdict**: `PASS`, `PASS_WITH_LIMITATIONS` or `FAIL` (prompt §5), with confidence and scope (skill
   `judge-verdict`).

## Time boxes and caps

**Save as you go.** After each check, write its result into `findings.md` in your review folder
(`reviews/issue-<judged>/review-<yours>/`) and commit it; after a
condensation read that file before anything else and never repeat a check it already holds for the same judged
commit (a new commit: redo the checks it touches). A review cut off mid-way then resumes from the file, not from
zero. Run a gate and read its result lines and FAIL/WARN rows, never the gate's source beyond its usage header.

Stop gathering at about 80 % of the box and write the report with what you have: an unread file is a scope item, not
a reason to overrun. A whole review must fit one run, which the engine watches for about two and a half hours. A
cluster job runs only within the request's compute cap, in your own scratch folder.

## Later rounds

A later round starts fresh. Find the earlier verdicts in the earlier review pull requests
(`reviews/issue-<judged issue number>/review-<n>/verdict.json`). Re-derive the requirement list from the task, not from
the earlier list, then add each earlier finding as a check ("finding F2 fixed"). At most two final rounds per task,
unless the person asks for more.

## Ending

Write the verdict file and the report, push your branch, open your pull request, post the summary comment on your
review issue (skill `judge-verdict`), and stop. Do not follow up unless someone asks.

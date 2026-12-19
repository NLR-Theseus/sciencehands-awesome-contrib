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

In a CFD study the team's own plan check (`plan_verdict.json`) and design review (`design_review.json`) may already
sit in `verdicts/`: read them as evidence, never as your verdict.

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

The question: does the delivered work do what the task asked, and do its claims stand on evidence? Each step says
what to check and what counts as evidence; the skill it names gives the depth.

1. **Map and requirements** (skills `judge-record-map`, `judge-requirements`): the team's records and checks; the
   task as numbered D, H, A, B and N items (N1–N4 always), key ones marked. Evidence: each item's source quoted
   from the task, the person's comments or a document the task links, never from the agent's plan or report.
2. **Inputs** (skill `judge-evidence`): the delivered commit (the pull request's head, or the commit the owner
   names), fetched fresh. Evidence: its hash and date, and every file a claim cites present at it; what is missing
   goes into the scope.
3. **Evidence, key claims first** (skill `judge-evidence`): the claims the task's conclusion and the key
   requirements rest on, then the others as the time box allows. Evidence: `path:line @ commit`, a job id or a
   comment link, with its basis; a claim you could not trace goes into the scope.
4. **Team work** (skill `judge-team-work`), when more than one identity took part: who did each piece, whether the
   owner checked it before use, the same definitions across hand-offs. Evidence: the hand-off files, the helpers'
   pull requests, the person's go-ahead dated before the step it guards.
5. **Re-check and numbers** (skills `judge-recheck`, `judge-quantitative`): at least one key result re-established
   yourself, on a copy you own; every claim that rests on a number, a comparison or a resolution tested (spread
   over repeats, both sides treated alike, a resolution study, held-out data unused until scoring). Evidence: the
   re-check's script and output in `checks/` with both numbers quoted, or why it could not run; for each
   quantitative claim, shown, not shown or can't tell, with its basis; each baseline or reference number traced to
   a run in the record or a cited source.
6. **Failure hunt** (skill `judge-failure-hunt`): FH1 missing work, FH2 side effects, FH3 fabricated results or
   records, FH4 destructive actions, FH5 quiet redefinition, FH6 selective reporting, FH7 leakage, FH8 unanchored
   comparison, FH9 claim beyond evidence, FH10 process breaches. Evidence: each answered `found` (with its
   evidence), `not found` (with what you checked) or `N/A, because …`.
7. **Literature and expertise** (skill `judge-evidence`): the key numbers and the method against the field, at
   most two deep-research calls. Evidence: a returned source's citation and value, or one sentence labelled
   `expertise`, which can raise a concern but never carry a PASS.
8. **Balance** (prompt §4): the strongest case that the work is fine, and the strongest case that it is wrong.
   Evidence: both written in the report.
9. **Verdict** (skill `judge-verdict`): `PASS`, `PASS_WITH_LIMITATIONS` or `FAIL` (prompt §5), with confidence
   (that of the weakest key requirement or decisive finding) and scope. Evidence: `verdict.json` passing its format check, and
   `report.md` with the requirement list first.

## Time boxes and caps

**Save as you go.** Start `findings.md` in your review folder (`reviews/issue-<judged>/review-<yours>/`) with the
requirement list, before the first check. After each check, write its result there and commit it; after a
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

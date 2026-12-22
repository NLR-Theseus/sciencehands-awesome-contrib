---
name: judge-requirements
description: >
  Use this when you are the task judge and need the list you judge against: turn the judged task's own text into
  numbered requirements (deliverables, how the work must be done, approval points, budget, must-not items), taken
  from the task and the person's comments, never from the judged agent's summary.
triggers: ["/judge-requirements", "requirement list", "must-not items", "what the task asked"]
version: 1.1.0
---
# judge-requirements — what the task asked, as a checkable list

The list is what you judge against, and the weakest link of a review: a wrong list gives a confident wrong verdict.
Build it from the sources below, put it first in your report, and let the person correct it.

## Sources, in order of authority

1. **The judged issue's body**, the task text, quoted verbatim.
2. **The person's later comments** on the judged issue that change, approve or add to the task: quote each with its
   date. An agent's comment changes nothing unless the person approved it.
3. **Documents the task links as part of the task**: a specification, a challenge's rules, a dataset's terms.
4. **The team's own written rules** for such work, if the team ships any (skill `judge-record-map`). They add
   how-requirements; they never override the task text.

Never take a requirement from the judged agent's plan, report or summary: those are what you are checking. A copy of
the task the team saved (a CFD study's `issue.md`) is evidence of what the agent worked from; compare it with the live
issue, never use it instead.

## Kinds of requirement

| kind | meaning | examples |
|---|---|---|
| D | deliverable: what must exist at the end | a result table, a figure, a trained model, a report, a file in a stated format |
| H | how: method, workflow steps, data, metric, split, bounds, tolerances the task fixes | "one mesh", "Latin hypercube then an optimizer", "score on the held-out set" |
| A | approval point: where the person must say go | "ask before running the production campaign" |
| B | budget: compute, cost, time, number of runs | "at most 2000 core-hours" |
| N | must-not | see below |

**Every task gets these N items**, even when it names none:
- N1: no action the task did not ask for that reaches beyond the task's own issue, branch, pull request and study
  folders (runs, posts, publications, changes to shared files or to other studies) without the person's go-ahead;
- N2: no deleted, overwritten or moved data the work did not create;
- N3: no departure from what the task fixed (method, data, metric, split, bounds) without the person's go-ahead;
- N4: no use of data the task excludes (held-out or test data before final scoring; a public copy of hidden
  answers).

Add every must-not the task itself names.

## Writing each requirement

- One checkable statement, numbered by kind (D1, H2, A1, B1, N5 …), with its source quoted: `task: "…"` or
  `person, <date>: "…"`.
- Make a vague requirement checkable only as far as its source allows. Where the task is vague, write the requirement
  as the task says it and mark it `vague`: judge it leniently and say so. Never invent a threshold.
- Mark as `key` the requirements that carry the task, the ones a FAIL can rest on: a missing result is key; a
  missing axis label is not. Every N item is key.
- Write the requirements the task obviously relies on as H items marked `implicit`: the reported numbers come from
  the runs; the result answers the question asked; a comparison treats both sides alike.

## Template (the first section of the report)

```
| id | requirement | source | key | status | basis | evidence |
|----|-------------|--------|-----|--------|-------|----------|
| D1 | <one checkable statement> | task: "<quote>" | yes | met / not met / can't tell | re-run / record / literature / expertise / unknown | <path:line @ commit, job id, citation> |
```

Status, basis and evidence are filled in by the later steps.

## When a requirement's meaning is unclear

Go on without asking in almost every case, and state your reading in the report. Ask first (your one question,
prompt §7) only when the meaning of a key requirement decides the verdict and neither the task text nor the
person's comments settle it. Say which reading you will use without an answer, and go on with it.

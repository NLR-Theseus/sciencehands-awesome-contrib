---
name: judge-team-work
description: >
  Use this when you are the task judge and more than one identity took part in the judged task: who owned, advised
  or implemented which piece, whether each handed-back piece was checked, whether definitions match across
  hand-offs, whether approvals were real, and where in the chain a failure started.
triggers: ["/judge-team-work", "handoff chain", "who owned what", "multi-identity task"]
version: 1.0.0
---
# judge-team-work — work split across identities

In ScienceHands a task has one owner. Other identities advise on it or implement pieces of it through hand-offs
(request and response files, relayed by the coadvisor on their own tracking issues), and an owner may run sub-agents
inside its own turns, whose steps are logged nowhere. Failures often start at a boundary: a piece handed back
unchecked, a definition that changed between two agents, an approval nobody gave.

## 1. Who did what

Build a short table from the task text, the hand-off files and the helpers' issues and pull requests:

| piece | done by | kind (own work, advice, implement) | request | response | checked by the owner? |
|---|---|---|---|---|---|

Sources: the task's own statement of the team (who leads, who does which part); the team's hand-off files (in a CFD
study `handoffs/h-NNN.request.json` and `.response.json`, skill `judge-record-map`); the helpers' tracking issues and
pull requests; the owner's record of taking each response in. A piece the task assigned to someone else, with no
request or response behind it, is a finding.

## 2. Was each handed-back piece checked

For each response: did the owner check it before using it (the helper's own check result, a verdict, a re-run), or
use it as delivered? Did the owner use exactly the files the response names? A piece used unchecked is a limitation
when it carries a key claim.
A response that hands nothing usable back (in a CFD study `NEEDS_INFO`, `declined`, `blocked` or `unavailable`) is
never used: check that the owner's report states its gap, and that no reported result rests on the missing piece.

## 3. Do the pieces fit

Across every hand-off, compare: units and normalizations; the definition of the quantity, the metric and the split;
the data version and ids; the bounds and the parameter space; the code or model version handed over. A mismatch
that reaches a reported number is a quiet redefinition at the boundary (FH5).

## 4. Approvals and roles

- Each approval point the task names: the person's own comment giving the go-ahead, linked, and dated before the
  step it guards started.
- Roles: an adviser that ran work, an implementer that changed the owner's files, an owner that did a piece the task
  gave to a specialist. Each is a process breach against the task's statement of the team (FH10).

## 5. Sub-agents

Work done inside an owner's delegation leaves only its files and the owner's records (a task board, progress lines,
verdict files). Judge it from those, and say in the scope that its steps are not visible.

## 6. Where a failure started

For each finding, name the earliest piece and identity where the evidence first goes wrong: later pieces usually
inherit a first mistake rather than make their own. Locating a first mistake is hard, so give its basis and keep it
out of the verdict's key findings unless the evidence is direct.

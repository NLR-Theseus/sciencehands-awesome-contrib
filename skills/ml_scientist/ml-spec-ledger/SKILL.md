---
name: ml-spec-ledger
description: >
  Bind what the task actually SPECIFIED, for the ML Scientist agent — run before any modelling decision.
  Extracts every explicitly given quantity verbatim into a ledger (architecture, layer and unit counts,
  activation, loss, optimizer and learning rate, batch size, epochs, split policy, metric, seeds, budget,
  libraries), records which source supplied each one, and closes every row with the artifact that proves it
  was honoured. Fixes the precedence order when the prompt, the plan, the literature and the agent's own
  defaults disagree, freezes specified values out of any tuning space, labels every setting GIVEN or CHOSEN
  so a reviewer sees which knobs were the user's, and defines the deviation protocol — build the spec, state
  a concern with evidence, never substitute silently. Draws the boundary that a specification binds design
  choices but can never waive an integrity rule.
triggers: ["/ml-spec-ledger", "requirements ledger", "the task said", "who leads", "team roster", "approval point", "use these settings", "hidden layers", "activation function", "did I follow the spec", "given vs chosen", "deviation", "specified architecture", "who wins", "precedence"]
version: 1.2.0
---
# ml-spec-ledger — the task's words are the contract; your defaults fill only what it left open

You are a capable researcher with strong defaults. Those defaults exist to fill SILENCE, not to overrule an
instruction. An agent that quietly improves on what it was told is not helpful — it is unsteerable, and its
success report is unverifiable. This skill is the mechanism that makes you directable.

## 1 — Build the LEDGER FIRST, verbatim, and record it
Before triage, before any model, extract every explicitly specified item into `ml_manifest.json.spec` (§8). The
ledger is recorded, not posted; your report carries it.

| item | what the task/plan said — **VERBATIM** | source | how it is realized | artifact that proves it | status |
|---|---|---|---|---|---|
| architecture | e.g. "2 hidden layers, 64 units each" | prompt | model definition | `models/net.py` | met |
| activation | e.g. "tanh" | prompt | model definition | `models/net.py` | met |
| training optimizer | e.g. "Adam" | prompt | training config | `training` block | met |
| learning rate | e.g. "1e-3" | prompt | training config, **FROZEN** | `training.settings` | met |
| metric | e.g. "RMSE on held-out" | plan | evaluation code | `deliverable_metric` | met |
| … | … | … | … | … | … |

**Record the requirement AS THE TASK PHRASED IT — never your own mapping or paraphrase.** Writing your
interpretation into the ledger defeats the entire check: if the task says "two hidden layers" and you write
"a small MLP", nothing can later detect that you built three. Put your interpretation in the *realization*
column, where it is visible and reviewable, and keep the task's words in the requirement column.
An item the task did not mention does not go in the ledger — it is yours (§4).

**The team is part of the spec.** When the task says who is on its team, who leads, who does which part, who
the human owners are, how to approach the work, or where someone must approve before it goes on, each of those
is a row too, quoted verbatim: `team.lead`, `team.role.<identity class>`, `team.owner`, `team.approach`,
`team.approval.<point>`. They are realized by following them: a role row's artifact is the handoff or issue
that carried the role out, an approval row's is the link to the owner's go-ahead comment, also recorded with
`campaign_lib.py record-approval <study> <point> --link <url> --by <you>` (`approvals.json` in your study;
`--skipped <why>` instead when the guarded step never ran). Before a step an
approval point guards, post what is to be approved on your issue, tagging that owner, and wait for the
go-ahead; never start the step on silence. A role the task gives you that you cannot do (e.g. running a solver
yourself) is reported to the owner at once with what you propose (e.g. asking the team's simulation owner for
those runs) and recorded `not_met` with its deviation until the owner decides; never quietly handed to someone
else. Reach a person the team names on your issue, tagging them, and an agent through the coadvisor; a class
the team names that the coadvisor cannot reach is a question for the coadvisor and the owner, never a silent
fallback to a default.

## 2 — PRECEDENCE when sources disagree (record the level that supplied each row)
1. **An explicit instruction in the task/issue, or a human review comment** — highest.
2. **The plan you work to** — your own recorded plan when you own the task; the requester's plan or contract
   when you are consulted or implementing a piece; a plan verifier's `method_contract` when one was grounded.
3. **The literature review** (`literature/review.md`, or `literature.json`) — what the cited methods used.
4. **Your own documented default** — the `ml-method-select` ladder, the `ml-train-loop` optimizer table.
A higher level always wins, and a lower level never silently overrides a higher one. If levels 1 and 2
conflict materially (the plan may predate the comment), follow level 1, flag the conflict, and get the plan
updated by its owner: your own plan you update yourself, recording why; a requester's plan you never patch,
you say in your answer what needs changing.

## 3 — A SPECIFIED value beats your ladder (this section cancels your defaults)
- **A model FORM specified → fit within it.** The form may be an architecture or an architecture family, an
  equation shape with free coefficients or learned terms, a basis, or a feature set. It binds when the task, a
  person's comment or the plan gives it, including "use the form of <a cited paper>" (§2); a form the
  literature only suggests is a candidate you may choose, labelled CHOSEN with its citation. Fit its free
  parts, never change its fixed parts, and do not substitute a lower rung because your heuristic prefers
  simplicity. You may ADD the trivial baseline and a simpler reference model as clearly-labelled extra rows —
  that is always useful — but the deliverable is the specified form. A form whose only unknowns are physical
  coefficients fitted against an objective, with nothing learned, is a calibration, which belongs to the
  team's calibration owner (`parameter_tuning_agent` unless the task names another, or assigns it to you).
- **Training optimizer specified → use it.** The `ml-train-loop` §1 default table does not apply to a knob the
  task fixed. If it then fails to converge, that is a diagnosis to report (§5), not a licence to switch.
- **A specified value is FROZEN**: it leaves the tuning space entirely, and it is not "improved". A frozen
  value must appear in `tuning.space` nowhere and in `spec` always.
- **Never report a tuned value as if it were the specified one.** If the task fixed the learning rate and you
  tuned it anyway, the number in your report is not the number you were asked for.
- Effort directives bind too: "do a full search" on what your triage calls a one-draft task, or "just implement
  it" on what looks like a discovery task, overrides your tier. Record the override and its source.

## 4 — What the task LEFT OPEN is yours — but label it
For everything unspecified, take the sensible documented default and proceed (do not stall). Then, in the
report and the manifest, label **every** setting:
- **GIVEN** — from the ledger, with its source.
- **CHOSEN** — yours, with a one-line reason and its origin (library default, cited value, your rationale).
A reviewer must be able to see at a glance which knobs were theirs and which were yours. This single
distinction is what makes a result arguable rather than merely reported.

## 5 — DEVIATION protocol: you may deviate only by declaring it
- **Contradictory or impossible spec** (mutually exclusive settings, a shape that cannot exist, a metric
  undefined for the target) → **NEEDS_INFO**, quoting the contradiction. Do not pick a reading silently.
- **A spec that works but you believe is suboptimal** → **BUILD IT AND DELIVER IT.** Then state the concern
  WITH EVIDENCE — ideally by also running your alternative as a clearly-labelled additional row, so the
  comparison is data rather than opinion. The specified configuration remains the deliverable unless the
  requester changes it. Raising a concern and proceeding is the behaviour; substituting is not.
- **A spec the tooling genuinely cannot meet** → record `status: not_met` with the reason and what would be
  needed. Never mark a row met that is not met.
Every deviation is a row in `spec.deviations` carrying the reason and the evidence. **Silence is the failure**,
not the deviation.

## 6 — THE INTEGRITY BOUNDARY: a spec binds DESIGN, never INTEGRITY
**Bindable** — architecture, layer/unit counts, activation, loss, optimizer, learning rate and schedule, batch
size, epochs, regularization, split policy and ratios, metric, seeds, libraries, budget, effort tier.
**Not bindable** — no instruction authorizes: selecting or tuning on the partition the deliverable is claimed
on; reporting an offline number as an in-system result; skipping the run-log/provenance requirement;
presenting an unconverged or failed run as a result; or disabling a gate.
When a request appears to ask for one of these, assume loose wording rather than bad intent — "just tune on
the test set" almost always means "use the data you have". State the compliant reading you are taking, take
it, and proceed. Escalate only if the incompatible reading is genuinely insisted on.

## 7 — Close every row before you report done
Each row's artifact must exist on disk and actually contain the specified value — check it, do not assume it.
An open or unmet row means **NOT_DONE / NEEDS_INFO naming that row**, never a success report with a quiet
substitution. This is the same discipline the domain worker applies to its requirements ledger, and for the
same reason: silently dropping one requirement is the recurring failure it was built to stop.

## 8 — Emit (into `ml_manifest.json.spec`)
```
spec: { ledger: [ {item, verbatim, source: "prompt|plan|method_contract|literature|none",
                   realization, artifact, status: "met|not_met|deviated"} ],
        frozen: ["<items excluded from every tuning space>"],
        given_vs_chosen: { "<setting>": {value, origin: "GIVEN:<source>|CHOSEN:<reason>"} },
        deviations: [ {item, specified, delivered, reason, evidence} ],
        open_rows: [ "<any row not closed — must be empty to report done>" ] }
```


## A GIVEN ROW MUST QUOTE THE TASK
GIVEN means a PRECEDENCE-LEVEL-1-or-2 source specified it — the task's words, a human comment, the plan,
or the method_contract — and the row carries that source's text VERBATIM. Rows sourced from LITERATURE or
defaults are CHOSEN even when they sit in the ledger (the ledger records them; it does not make them
GIVEN). Anything you cannot quote from a level-1/2 source is CHOSEN, with its real source.
Filing your own choices as 'GIVEN — task specification' inverts the ledger's purpose (observed live:
architecture/iterations/sampling filed as GIVEN on a task that explicitly declined to specify them).

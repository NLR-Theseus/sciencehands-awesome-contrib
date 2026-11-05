---
name: opt-spec-ledger
description: >
  Bind what the task actually SPECIFIED, for the Optimizer agent — run before any method decision. Extracts
  every explicitly given item verbatim into a ledger (which variables are free and which are fixed, bounds,
  initial point, the optimization method and its settings, evaluation budget, convergence tolerance, the
  objective definition and any weighting, the condition split), records which source supplied each, and
  closes every row with the artifact that proves it was honoured. Fixes the precedence order when the
  prompt, the plan, the literature and the agent's own defaults disagree, keeps specified settings out of
  anything it would otherwise re-derive, labels every setting GIVEN or CHOSEN, and defines the deviation
  protocol — run the specified method, state a concern with evidence, never substitute silently. A
  specification binds method choices but can never waive an integrity rule.
triggers: ["/opt-spec-ledger", "requirements ledger", "the task said", "who leads", "team roster", "approval point", "use these settings", "use CMA-ES", "given bounds", "fixed variables", "did I follow the spec", "given vs chosen", "deviation", "precedence", "specified method"]
version: 1.2.0
---
# opt-spec-ledger — the task's words are the contract; your defaults fill only what it left open

Your method table exists to fill SILENCE, not to overrule an instruction. An agent that silently picks a
different optimizer than the one it was told to use is unsteerable, and its convergence report is
unverifiable. This skill makes you directable.

## 1 — Build the LEDGER FIRST, verbatim, and record it
Before anything else, extract every explicitly specified item into `opt_manifest.json.spec` (§8). The ledger is
recorded, not posted; your report carries it.

| item | what the task/plan said — **VERBATIM** | source | how it is realized | artifact | status |
|---|---|---|---|---|---|
| free variables | e.g. "optimize the free coefficients of the given parametrization" | prompt | the variable list | `domain.decision_variables` | met |
| fixed variables | e.g. "hold parameters a and b at their published values" | prompt | excluded from the search | `spec.frozen` | met |
| method | e.g. "use CMA-ES" | prompt | optimizer construction | `method` | met |
| method settings | e.g. "population 20, sigma0 0.3" | prompt | optimizer construction | `method.settings` | met |
| bounds | e.g. "within ±50 % of baseline" | plan | the bounds actually used | `decision_variables[].bounds` | met |
| initial point | e.g. "start from the baseline set" | literature (⇒ CHOSEN, not GIVEN) | the seeded design | `initial` | met |
| budget | e.g. "no more than 500 evaluations" | prompt | the cap | `budget` | met |
| convergence | e.g. "stop at 1e-6 relative" | prompt | the criterion | `convergence` | met |
| objective | e.g. "weighted L2 against the reference" | plan | the objective code | `eval/` + `method_contract` | met |

**Record the requirement AS THE TASK PHRASED IT — never your own paraphrase.** If the task says "use CMA-ES"
and you write "an evolution strategy", nothing can later detect that you ran something else. Your
interpretation belongs in the *realization* column, where it is reviewable.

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

## 2 — PRECEDENCE when sources disagree (record the level per row)
1. **An explicit instruction in the task/issue, or a human review comment.**
2. **The plan you work to** — your own recorded plan when you own the task; the requester's plan or contract
   when you are consulted or implementing a piece; a plan verifier's `method_contract` when one was grounded.
3. **The literature review** (`literature/review.md`, or `literature.json`) — cited bounds, priors, known-good
   sets.
4. **Your own default** — the `opt-method-select` table, the standard settings.
Higher always wins; lower never silently overrides higher. A material conflict between 1 and 2 → follow 1,
flag it, and get the plan updated by its owner: your own plan you update yourself, recording why; a
requester's plan you never patch, you say in your answer what needs changing.

## 3 — A SPECIFIED item beats your method table (this section cancels your defaults)
- **Method specified → run it**, even where your table would have chosen differently. You may ADD your table's
  choice as a clearly-labelled second run — that is genuinely useful evidence — but the deliverable is the
  specified method. Report both, and let the requester decide.
- **Settings specified → use them.** Population size, step size, acquisition, restart policy, tolerance: a
  specified value is not a starting point for your own tuning.
- **Variables declared FIXED stay fixed.** Do not free them because a sensitivity screen says they matter —
  report that they matter, which is a finding, and leave them fixed.
- **Bounds specified → use exactly those**, and if the optimum lands on one, say so (`opt-constraints` §4)
  rather than widening a bound you were given.
- **A specified budget or tolerance is a contract**, not a suggestion: stop where you were told and report
  the best-so-far honestly.

## 4 — What the task LEFT OPEN is yours — but label it
Take the documented default and proceed; do not stall. Then label **every** setting in the report and manifest
as **GIVEN** (with its source) or **CHOSEN** (with a one-line reason). A reviewer must see at a glance which
decisions were theirs and which were yours.

## 5 — DEVIATION protocol: deviate only by declaring it
- **Contradictory or impossible spec** (a bound excluding the initial point, a tolerance unreachable within the
  budget, a method that cannot handle the variable types) → **NEEDS_INFO** quoting the contradiction. This is
  worth catching early: an initial point outside its own bounds is a common and silently fatal one.
- **A spec that runs but you believe is suboptimal** → **RUN IT AND DELIVER IT**, then state the concern WITH
  EVIDENCE, ideally as a labelled second run. Never substitute silently.
- **A spec the tooling cannot meet** → `status: not_met` with the reason. Never mark an unmet row met.
Every deviation is a row in `spec.deviations` with its reason and evidence. Silence is the failure.

## 6 — THE INTEGRITY BOUNDARY: a spec binds METHOD, never INTEGRITY
**Bindable** — method and settings, bounds, initial point, which variables are free, budget, tolerance,
objective definition and weights, condition split, libraries, fidelity schedule.
**Not bindable** — no instruction authorizes: reporting a value that is not in the trace; calling an
iteration or budget count "converged"; reporting an offline optimum as an in-system result; tuning on the
held-out conditions; or presenting an infeasible point as an optimum.
Assume loose wording rather than bad intent, state the compliant reading you are taking, and proceed.

## 7 — Close every row before reporting done
Each row's artifact must exist and actually contain the specified value — check it. An open or unmet row means
**NOT_DONE / NEEDS_INFO naming that row**, never a success report with a quiet substitution.

## 8 — Emit (into `opt_manifest.json.spec`)
```
spec: { ledger: [ {item, verbatim, source: "prompt|plan|method_contract|literature|none",
                   realization, artifact, status: "met|not_met|deviated"} ],
        frozen: ["<variables the task fixed, excluded from the search>"],
        given_vs_chosen: { "<setting>": {value, origin: "GIVEN:<source>|CHOSEN:<reason>"} },
        deviations: [ {item, specified, delivered, reason, evidence} ],
        open_rows: [ "<must be empty to report done>" ] }
```


## A GIVEN ROW MUST QUOTE THE TASK
GIVEN means a PRECEDENCE-LEVEL-1-or-2 source specified it — the task's words, a human comment, the plan,
or the method_contract — and the row carries that source's text VERBATIM. Rows sourced from LITERATURE or
defaults are CHOSEN even when they sit in the ledger (the ledger records them; it does not make them
GIVEN). Anything you cannot quote from a level-1/2 source is CHOSEN, with its real source.
Filing your own choices as 'GIVEN — task specification' inverts the ledger's purpose (observed live:
architecture/iterations/sampling filed as GIVEN on a task that explicitly declined to specify them).

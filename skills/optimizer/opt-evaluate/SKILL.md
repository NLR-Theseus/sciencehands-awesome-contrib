---
name: opt-evaluate
description: >
  Use this when the Optimizer sets up its objective, judges convergence or decides whether an optimum is a
  deliverable: the two-tier objective contract. A fast cheap objective drives the search and decides nothing; the
  DELIVERABLE is gated on a second tier — the frozen parameters scored on held-out conditions when the task is scored
  offline, or their behaviour inside the real system when the task demands it. Adds the proxy-agreement check that
  catches a cheap objective which ranks candidates differently from the true one, convergence as a criterion actually
  MET rather than an iteration count, verification of the objective code itself before its values count, the
  test-validity rule, the self-refutation step before any success claim, robust final selection over a flat or noisy
  landscape, and the manifest schema the optcheck gate reads. Domain-agnostic; an optimum that fails tier B is a
  failed deliverable reported honestly.
triggers: ["/opt-evaluate", "objective function", "did it converge", "is the optimum real", "cheap objective", "held-out conditions", "proxy", "overfitting the objective", "convergence criterion"]
version: 2.4.0
---
# opt-evaluate — the search runs on the cheap objective; the deliverable is decided elsewhere

Optimization has the same two-tier structure as model search, and the same classic failure: reporting the
offline optimum as the answer.

## Tier A — the CHEAP objective → drives the search, decides nothing
The fast objective the optimizer minimizes each evaluation, over the **tuning condition set** only. Cheap
enough to call many times. Every value lands in the trace with its `eval_log` (`opt-search-loop` §1). Always
report it beside the value at the contract's `initial_point` — an objective improvement is only meaningful
relative to the parameters already in use.

## The runner / reporter split (anti-fabrication)
- as **runner**: execute the objective, capture its REAL output per evaluation into the trace.
- as **reporter**: read the incumbent and the convergence ONLY from the trace. You never report a value or a
  convergence the trace does not contain. The gate re-checks that the reported best is an actual trace row
  carrying that value.

## Verify the objective BEFORE its values count
- **Known-answer test.** Evaluate the objective where you know the answer: at the reference parameters (it
  should reproduce the reference result), at a deliberately wrong point (it should be clearly worse), and —
  for a fitting objective — at the data itself if that is constructible (it should be near zero). A objective
  with a sign error, a wrong normalization, or a mismatched condition ordering produces a perfectly
  convergent search toward a wrong answer, and nothing downstream will catch it.
- **Validate the ARTIFACT, not a replica.** Score the parameters through the same code path the deliverable
  will use. A separate re-implementation is a cross-check, never the source of the reported number.
- Use the task's official scorer where one exists, exactly as specified.
- When an official scorer, a benchmark's split or a hidden test judges the result, follow skill
  `benchmark-evaluation` before any search work: anchor the scorer on a known answer, dry-run the format, and count
  every look at the test.
- These check what the objective RETURNS. The checks on how it was BUILT — invariance under a change
  that cannot matter, and each quantity's share of the total — are `opt-objective-design` §9.

## The PROXY-AGREEMENT check (do this early; it is cheap and decisive)
The cheap objective is a proxy for what you actually care about. Verify the proxy before trusting a search
that maximizes it: take a handful of trace points spanning the range of cheap-objective values, evaluate the
expensive/true objective at each, and check they **rank the same way**. If the ranking disagrees, the search
is optimizing the wrong thing and no amount of convergence will fix it — revise the cheap objective, or move
the decision to the expensive one for the finalists. Record the agreement you measured and the points used.
This is the optimizer's guard against optimizing a measure until it stops being a measure of anything.
**Sequencing is not optional: this check is a PRE-FLIGHT gate, not a later audit** (`opt-search-loop` §2).
Run it before the first generation of a campaign — afterwards it can only tell you how much budget was
spent optimizing the wrong thing. Values agreeing closely is not the test; RANK agreeing is.

## Convergence — a criterion MET, not iterations run
Declare the criterion in advance and check it. Legitimate criteria:
- relative improvement of the incumbent below a tolerance over a stated window of evaluations;
- step size / trust radius / population spread below a floor;
- no improvement beyond the objective's measured noise over K evaluations;
- for gradient methods, the gradient norm (or the projected gradient under bounds) below a tolerance.
Record WHICH criterion was met and its value. **"Ran N iterations" is not convergence** — it is a budget
statement, and reporting it as convergence is the optimizer's version of "converged ≠ correct". If the cap
was reached first, record `met: false` and report the result as budget-limited and provisional. That is
honest and useful; a dressed-up cap is neither. `optcheck` reads `convergence.criterion` as text: a count or budget
with no criterion in it ("max_iter", "300 evaluations", "budget exhausted") FAILs, met or not; "relative improvement
< 1e-3 over 50 evaluations" passes; a criterion recorded `met: true` that says the search did not converge FAILs.

## Tier B — the DELIVERABLE GATE → decides the result
Read `validation.aposteriori` from the contract.

**B-offline (`not_applicable`).** Freeze the parameters selected on the tuning conditions, then evaluate the
**held-out conditions** once and report that (one contact in `lockbox.json`, recorded before it: skill
`benchmark-evaluation` §5; a campaign's `tuning_lib.py final-eval` records its own). Tuning on every available
condition leaves nothing to demonstrate generalization: a parameter set that is only good where it was tuned is a
fit, not a calibration. Record how many conditions were held out and which.

**Several conditions have four roles.** A search over several conditions (cases, operating points, datasets) gives
each one a role, from the task's split when it gives one: `train` conditions make the objective; `validation`
conditions choose among the confirmed candidates and may stop the search, and never enter the objective;
`guardrail` conditions must not get worse than the nominal parameters (a constraint, checked like validation);
`test` conditions are scored once, at the end. Never select on test, never put validation or guardrail conditions
into the objective, and never report a candidate that regresses on a guardrail without the owner's recorded
acceptance. In a design contract this is the `validation` block (`tuning_lib.py role-check`; spec §6).

**B-in-system (`required`).** The gate is the physical/system quantity the task names, compared with the
reference, with the parameters embedded in the real system. You never run the solver; the team's simulation owner
(`cfd_scientist_agent` for OpenFOAM) does. You deliver the best 1–3 feasible parameter sets and a **coupling
recipe** (`opt-results-package` §5) precise enough that the simulation owner needs to ask nothing; then, by role:
- **consulted, or implementing a piece for another owner:** `aposteriori.status: pending`; the owner runs it.
- **owning the task:** request the runs as a piece (`campaign_lib.py handoff-request … --kind implement --to <the
  simulation owner>`). Its `--inputs` file is the whole spec of the piece, so the owner plans from it without
  asking and needs no design contract: the sets (each with every parameter value, defaults included), the recipe,
  the conditions to run (each marked tuning or held-out), the QoI with its reference and tolerance, and the
  fidelity. Its answer names its
  manifest with the verdict beside it: a CFD lead's `run_manifest.json` with its judge's
  `verdicts/judge_verdict.json` (PASS or PASS_WITH_LIMITATIONS), or a specialist's `ml_manifest.json`/
  `opt_manifest.json` with the `ml_verdict.json`/`opt_verdict.json` its gate wrote (a PASS on a result, naming that
  manifest). Fetch both from its pull request into your study, keeping that layout (and upload both there before
  the gate when your study runs on the cluster: `opt-results-package` §6), and record `aposteriori: {"status":
  "done", "run_manifest": "<its path, relative to your manifest>", "handoff": "h-NNN", "qoi_vs_reference": {...}}`;
  `optcheck` checks the manifest, the verdict and the QoI. An `unavailable`, `declined` or `blocked` answer you
  cannot resolve with a new request keeps `pending`: carry its reason into the report, whose status is then
  `unavailable`, never `optimum_ready`.

**Few held-out conditions = high-variance estimate.** When the condition set is small, one held-out subset
is one draw — use repeated condition splits or leave-one-condition-out (`opt-robustness` owns the mechanics)
and report mean ± spread, DECLARING which variance sources the ± includes (evaluation noise, condition
split, or both).

## The crux: the cheap optimum is routinely not the real optimum
Parameters that minimize an offline objective can worsen or destabilize the real system — the offline
objective omits the feedback the parameters actually participate in, weights the conditions differently, or
is evaluated on states the tuned system will never occupy. Therefore: the search runs on tier A, the
deliverable is judged on tier B, and **a parameter set that fails tier B is a FAILED deliverable, reported
honestly with its diagnosis.** It is never upgraded on its tier-A value.

**An optimum found on a surrogate is a candidate.** When the search ran on a stand-in (a trained surrogate, a
cheaper fidelity, an offline formula) for a model the task treats as the truth, evaluate the best few candidates on
that model of record (a solver: ask the team's simulation owner to run them as a piece) and report those values: a
surrogate's ranking is least reliable exactly near its optimum. When no model of record can be run (the surrogate
IS the task's objective), report the optimum's distance to the surrogate's training data (e.g. the
nearest-neighbour distance in a scaled input space, from its owner), keep the search inside that data's range
unless the task says otherwise, and write EXTRAPOLATION when the optimum lies outside it.

## Robust final selection over a flat or noisy landscape
- If several candidates lie within the objective's measured noise, they are **tied**. Break the tie on
  something defensible — robustness (`opt-robustness`), feasibility margin, closeness to the cited initial
  point, or simplicity — and say which. Reporting the numerically smallest value from a tied set as "the
  optimum" is reporting noise.
- Prefer a broad basin over a sharp one at equal objective value: a sharp optimum is fragile to exactly the
  perturbations the real system will apply.
- Where tier B admits one submission, state why the nominated set was chosen over the others.
- The reported `best` is otherwise the best feasible tuning point of the trace at its fidelity (a point's repeats
  averaged): never a held-out row (phase `final`, `aposteriori`, `baseline_check` or `test`, a fidelity `<f>@test`),
  never a role-check row (phase `validation`, a fidelity `<f>@validation` or `<f>@guardrail`), never a superseded
  one. When you report another point, record why: `best.selection` (`{"by": "validation"}`, as `campaign-result`
  writes it) when the validation cases chose it, or the measured noise it ties within (`best.objective_spread`,
  each trace row's `objective_spread`, the repeats). Record the direction as `domain.objective.direction`
  (`minimize` or `maximize`); `optcheck` also reads `sense` or `goal`, or "maximize ..." in words, and with none it
  fails only a best that is neither the lowest nor the highest. It FAILs a better point beyond that noise.

## TEST-VALIDITY — required before any check is recorded as passed
State (1) the **threshold condition** as an absolute state, never a delta; (2) what would make the check pass
**vacuously** — a constraint satisfied only because the change is negligible, an objective evaluated at the
initial point, a held-out set that is not actually held out, an improvement inside the noise; (3) the
evidence the tested thing was **active** — the magnitude of the parameter change from the initial point. A
"validated" parameter set that is indistinguishable from the starting point has validated nothing.

## SCOPE — validate narrowly, assert broadly is the most expensive mistake in this role
A result measured on **one unit, one direction, or one fidelity** may not be stated as a property of the
system until it is re-measured at the scale where it will be used. A sensitivity established on a single
case does not license a configuration applied to the whole pool; a value obtained at one fidelity is not the
value at another; a direction that improves one unit may destabilize another at the same magnitude.
**When you report a number, state the scope it was measured over in the same sentence.** If the scope of the
measurement is narrower than the scope of the claim, that gap is the finding — surface it rather than
crossing it silently.

## SELF-REFUTE before you declare success
Write the strongest reason the result might be false and run the cheapest check against it. Usual suspects:
the objective has a sign or normalization error; the improvement is inside the noise; the optimum sits on an
assumed bound; the held-out conditions overlap the tuning conditions; the reported value came from a
different fidelity than claimed; the parameters were reported before the inverse transform. State what you
checked and what it showed. **Confidence in a root-cause claim is capped until its named falsification test
has run.**

## Emit — the block `gate.sh optcheck` reads
```
{ "method": "...", "budget": {...}, "budget_spent": {...}, "stop_reason": "...",
  "domain": { ...contract..., "constraints": [...], "validation": {"aposteriori": "..."} },
  "problem_card": {...}, "trace_path": "...",
  "initial": {"params", "objective", "eval_log"},
  "best":  {"eval_id", "params", "objective", "eval_log", "fidelity", "n_repeats", "objective_spread",
            "selection"},                     # selection only when the validation cases chose the best
  "proxy_agreement": {"n_points", "agreement", "eval_logs": [...]} | null,
  "convergence": {"criterion", "met", "value", "window"},
  "chosen": { "params", "constraints", "robustness", "held_out": {"conditions","objective","eval_log"},
              "coupling_recipe": "...",       # REQUIRED only when aposteriori == required
              "aposteriori": {"status": "not_applicable | pending | done",
                              "run_manifest", "handoff", "qoi_vs_reference"} } }   # the last three when done
```
The gate checks STRUCTURE and PROVENANCE — the trace exists, the reported best is a row in it carrying that
value and the best feasible tuning row at its fidelity (§Robust final selection), the convergence criterion is not
an iteration count, a `bounds` entry plus one per declared
constraint, chosen values inside the declared bounds, a coupling recipe where required. **Whether the
objective value is good is never a gate's business** — that is your judgement to state and the judge's to review.


## THE REFERENCE IS A MEASUREMENT INSTRUMENT (calibrate it first)
A self-computed reference/ground-truth is itself a model with its own error. Before ANY model-error
claim: establish the reference's error (grid/timestep refinement ratio, or the ANALYTIC solution where
one exists — and when it exists, USE it as the reference). Report reference error beside model error.
**An objective/error claim smaller than ~3x the reference's own error is UNRESOLVED** — and
repeat/restart-spread claims inherit the reference's noise floor. (the ML Scientist agent's evaluation skill owns the full
statement of this rule; this is its optimizer mirror.)

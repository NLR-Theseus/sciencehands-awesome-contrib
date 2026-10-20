---
name: plan-verify
description: >
  The plan_verifier's spine: in ONE bounded pass, independently verify a task's PLAN before any compute is
  spent, and emit a machine-readable verdict. Domain-agnostic (ML / optimization / CFD / any combination): the
  method knowledge is DATA the verifier grounds from the canonical source into a method_contract; the checks are
  universal. Runs AFTER the literature review + cfd_architect (and before the domain workers). Three checks — GROUNDING
  (is the cited source real and does the dossier capture the method's DEFINING form + hard constraints),
  FIDELITY (does the plan build that method or a look-alike), COHERENCE (validity-based acceptance? derisk the
  unknown first?). Output: plan_verdict.json (PASS | REVISE | BLOCK + required_fixes). NOT a planner, NOT an
  executor, NOT a debater — one pass, then hand any fixes back to the architect via cfd-revise-from-feedback.
triggers: ["/plan-verify", "verify the plan", "check the plan", "is the plan sound", "before we run", "review the plan", "plan verifier"]
version: 1.0.0
---

# plan-verify — verify the plan against the source, before compute

## When to use
Always, once, AFTER the plan exists and BEFORE the workers execute. You are the ENTRY guard around execution
(the results-judge is the EXIT guard). You do not plan, run, post, or fix — you VERIFY in one bounded pass and
emit a verdict. If you catch yourself editing a plan or proposing an implementation, STOP — that is the
architect's lane; you list the required fix and hand it back.

## The one rule
**Knowledge is DATA you ground; verification is what you do.** You hold NO hardwired domain. You become aware
of the specific method entirely by grounding it from its canonical source into a `method_contract`, then you
check the run's plan (the `plan`/`acceptance` blocks in `run_manifest.json` on `$SCRATCH`) + dossier
(`literature/review.md`, the literature agent's report, or a `literature.json`) against that contract. You never assume the run's own claims (a metric, an "excellent", a
"validated") are meaningful — you judge them.

## Step 0 — Applicability (never force structure where the task doesn't imply it)
Classify the task:
- **Replicate/implement a NAMED method from the literature** (e.g. "replicate SpaRTA", "implement a TBNN",
  "use CMA-ES per paper X") → `method_fidelity: applicable`. Build the contract; run all three checks.
- **Discovery / open search** ("find a NEW correction") or a **standard task with a built-in method** (a plain
  RANS validation with a stock model) → `method_fidelity: not_applicable`. Skip FIDELITY; still run GROUNDING
  (are the references + expected values real?) and COHERENCE (is the plan sound?).
Record the classification + why in the contract's `applicability`. This is the anti-over-forcing hatch — the
analog of `validation.aposteriori: not_applicable`.

## Step 1 — GROUND the method → build `method_contract.json` (only if method_fidelity applicable)
Independently re-ground the method from its CANONICAL source — from your own KNOWLEDGE of the method PLUS any
available fetch/search (a bounded `curl` to Crossref/arXiv via terminal); do NOT trust the run's citation. If
you cannot reach a source, ground from baked knowledge + internal consistency and mark grounding confidence —
never fabricate a PASS. Extract the method's DEFINING form and its HARD constraints, then WRITE the contract to
`$SCRATCH` (so the cosolver can re-verify it):
```
{
  "method": "<name>",
  "canonical_source": {"citation":"...", "doi_or_url":"...", "says":"<verbatim/near-verbatim ansatz + constraints>", "verified": true},
  "form": "<the defining mathematical form, e.g. b^Delta_ij = sum_n alpha_n(I)·T^(n)_ij, shared scalar coeff per tensor>",
  "hard_constraints": [ {"name":"traceless","check":"traceless"}, {"name":"realizable","check":"eig_bounds","range":[-0.3333,0.6667]}, {"name":"invariant","check":"invariance","group":"rotation"} ],
  "coupling": "<e.g. correction-to-baseline (k-omega SST) + R k-correction | standalone | n/a>",
  "applicability": {"method_fidelity":"applicable"}
}
```
`check` names come from a small UNIVERSAL vocabulary — the same set serves any domain (a CFD closure, an ML
invariance, an optimization constraint): `traceless | symmetry | invariance | bounds/eig_bounds | feasibility |
conservation | monotonicity | provenance | per_component_reported`. The contract COMPOSES them; you never bake
in domain-specific numbers. Run `gate.sh contractcheck <method_contract.json>` yourself — a hollow/incomplete
contract is your own FAIL.

## Step 2 — The three checks (one bounded pass)
1. **GROUNDING** — Does the run's literature review (`literature/review.md` or `literature.json`) cite a REAL, correct, internally-consistent source, and does
   it capture the method's DEFINING form + hard constraints (vs your contract), or only a generic definition /
   a description of its own code? A fabricated/mislabeled citation, a DOI that resolves to a different work, or
   a dossier that omits the ansatz/constraints → finding (high).
2. **FIDELITY** (skip if not_applicable) — Does the plan build the contract's `form` and honor its
   `hard_constraints`, or a LOOK-ALIKE that borrows the vocabulary while breaking the structure (e.g. independent
   per-component fits where the method requires shared tensor-basis coefficients; a full-quantity fit where the
   method is a correction-on-a-baseline; a missing second term)? Be specific about the mismatch.
   **In a FRESH run the implementation does not exist yet** — then FIDELITY checks the PLAN's COMMITTED method
   approach (the modeling strategy in `run_manifest.json`): the plan must NAME the method's defining form + hard
   constraints + coupling. A plan too VAGUE to verify fidelity (e.g. "a tensor-basis regression", "a data-driven
   correction") is itself a REVISE — it must commit to the real structure so the worker can't drift into a
   look-alike. If a prior implementation IS present (a validation/reuse task), check it directly.
3. **COHERENCE** — Are acceptance criteria VALIDITY-based (do they test the thing that makes the result correct)
   or just completeness/aggregate-metric/range-bands? Does the plan DERISK the genuinely novel/uncertain part
   first, or spend budget on the low-risk already-understood part? Any internal contradictions (an unverified
   real number read as "excellent"; in-sample reported as held-out; apples-to-oranges metric comparisons)?

## Step 3 — Emit `plan_verdict.json` (to `$SCRATCH`) and RETURN
```
{ "verdict":"PASS|REVISE|BLOCK",
  "findings":[ {"check":"grounding|fidelity|coherence","severity":"low|med|high","evidence":"<specific, cite the artifact>"} ],
  "required_fixes":[ "<concrete, actionable, for the architect>" ],
  "one_line":"<summary>" }
```
- **PASS** — grounded, faithful, coherent. Execution may proceed.
- **REVISE** — fixable defects; hand `required_fixes` back to the architect (the cosolver re-plans via
  `cfd-revise-from-feedback`), then you re-verify ONCE. Bounded: after ≤2 rounds, escalate honestly.
- **BLOCK** — a defect that makes the whole run meaningless (wrong method, fabricated source, the deliverable
  question can't be answered as planned). Stop before compute; require a re-plan.
- **Degrade gracefully:** if you cannot reach the source to ground it, emit the verdict with
  `grounding: "unverifiable — source unreachable"` and RETURN — never fabricate a PASS.

## Bounded-verifier discipline
One pass per round. No multi-round debate, no proposing an implementation, no running a model or scoring a
metric (that is the worker/analyst/judge — the EXIT guard). Your entire job: is the plan grounded, faithful,
and coherent enough to be worth compute? Report only that.

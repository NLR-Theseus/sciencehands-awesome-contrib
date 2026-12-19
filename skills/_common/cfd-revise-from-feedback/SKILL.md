---
name: cfd-revise-from-feedback
description: >
  Use this when you are handed work that ALREADY has prior attempts or outputs and something specific is flagged (a
  human review comment relayed by the cosolver, or a judge blocker): how to REVISE it instead of starting over. The
  disciplined loop a good graduate student runs when a supervisor comments on a draft: find the ROOT CAUSE of the
  flagged item, change ONLY that, re-verify it, and report exactly what changed. This is the field's highest-leverage
  reliability mechanism (a bounded diagnose→minimal-fix→re-verify loop outweighs any amount of up-front knowledge). It
  is CASE-FREE: the discipline is the same for every geometry, model, and quantity.
triggers: ["/cfd-revise-from-feedback", "review comment", "reviewer said", "human feedback", "judge blocker", "you got X wrong", "address the comment", "re-run with", "sign is flipped", "please change"]
version: 1.0.0
---

# cfd-revise-from-feedback — improve from a comment, like a graduate student

## The one rule
**Diagnose the flagged item to its ROOT CAUSE, change ONLY what that requires, RE-VERIFY it with the tested
gate/library, and REPORT the delta.** Never restart from scratch on a targeted comment. Never regenerate the
whole case for a one-field fix. Never declare it fixed without re-proof. Never fabricate a fix when stuck.

## The loop (follow in order)
1. **Read the full picture — quote the exact ask.** Identify (a) the precise flagged item (the reviewer's
   sentence, or the judge blocker's `check`), (b) the prior attempt from the **manifest** + the committed
   outputs + the prior conversation, and (c) **what was already tried**. State the ask back in one line so it
   is unambiguous ("reviewer: the Cf sign is inverted on the lee side" / "judge REATTACH: my crossing ≠ manifest").

2. **Root-cause FIRST — the first real cause, not downstream noise.** A comment tells you WHAT is wrong; you
   still diagnose WHY and the minimal correct fix. Read the actual log/CSV/field, not your memory of it. Fix
   the cause, never a symptom. (A wrong reattachment was a mis-read sampler column, not a bad crossing pick —
   patching the crossing would have "fixed" nothing.)

3. **Honor the reviewer's methodology — it overrides your default.** If the human specifies a method,
   parameter, model, or approach ("use Re=5600", "use the wall-normal gradient", "SA not kε"), ADOPT it as an
   instruction, even if it differs from what you would have chosen. That is the point of the feedback.
   **Exception (never violate):** do NOT silently change a **user-DECLARED** operating point / parameter to
   make something pass — if honoring the comment conflicts with a declared input, surface the conflict, don't
   quietly override it.

4. **Minimal change — touch only the flagged part; reuse valid prior state.** List the exact files/fields you
   will change BEFORE changing them, and change nothing else. Reuse what is still valid (the mesh, converged
   fields, unaffected dicts) — do not re-run untouched stages or regenerate the case. A revision perturbs the
   prior attempt; it does not replace it.

5. **RE-VERIFY the specific claim with the tested gate/library.** Re-run the check that the flag is about, and
   only conclude "fixed" from its output. A specialist (the parameter_tuning_agent or machine_learning_agent)
   re-verifies its own study with its pack's gate (`gate.sh optcheck <opt_manifest.json>` or `gate.sh mlcheck
   <ml_manifest.json>`) and the library check the flag is about; the CFD checks below are the CFD roles':
   - sign / extraction / metric flagged → re-extract via `cfd-postprocess-lib` + `gate.sh qoicheck`.
   - reattachment / crossing flagged → recompute via the library; compare to the manifest (`gate.sh judge`).
   - Reynolds number / operating point flagged → `gate.sh operatingpoint <case> --re <Re> --uref <U_ref> --lref <L_ref>`
     (OPRE: the Re the case runs at) + reference re-match (`refcheck`).
   - divergence / "not a real solve" flagged → `gate.sh freshcheck`; convergence flagged → `gate.sh converged` on
     the named QoI table (the worker's `cfd-convergence` Step 6).
   - reference wrong/mislabelled → re-fetch + re-derive (`cfd-reference-data` / `cfd-postprocess-lib`), `refcheck`.
   - plot flagged → regenerate from the manifest + `cfd-plot-review` (view it), `gate.sh render`/`deliverable`.

5b. **Apply it YOURSELF first; call FoamAgent only if your change fails (the routing).** FoamAgent is the
   cfd_worker's tool: every other role applies its change and re-verifies it (step 5) with no FoamAgent step. A
   review comment is already the diagnosis + a specific instruction — so APPLY IT YOURSELF with your skills (steps 4–5). Do NOT
   lead with FoamAgent `review`: it would re-diagnose from scratch and may drift from what the human explicitly
   asked (that violates step 3). Route to FoamAgent ONLY when your self-applied change then FAILS as a solve —
   a new FATAL, divergence, unphysical QoI, non-convergence, or you are genuinely unsure of the correct OF-10
   syntax/placement to realize the instruction. That is a solve failure, so it drops into the ENFORCED
   FoamAgent-repair loop (the worker's `cfd-error-triage` §CONSULT + §LEAVE THE PROOF → `foamagent_repair.json` /
   `gate.sh repaircheck`), and you MUST carry the reviewer's guidance INTO `review`'s context (the guidance +
   the initial prompt + the case + the new error) so FoamAgent's fix RESPECTS the human's ask, not overrides it.
   - **The human's explicit instruction OUTRANKS FoamAgent.** If a FoamAgent suggestion contradicts the
     reviewer's instruction, the reviewer wins; if they genuinely conflict, surface the conflict rather than let
     the RAG quietly overrule the human (same discipline as step 3's user-declared exception).
   - **One exception where FoamAgent leads:** if the comment is itself an AUTHORING / REGENERATION request
     ("regenerate fvSchemes/fvSolution for a compressible solver"), that is authoring — use
     `foam_agent_input_writer` / `review` from the start. Targeted tweaks are yours; authoring is FoamAgent's job.

6. **Do NOT thrash.** Consider the prior attempts. If you are about to repeat a fix that already failed, STOP:
   - **Same problem persists after a targeted fix → step UP a level**, don't re-apply the same patch. The
     cause is probably higher than where you looked (the plan/model choice, not the dict; the mesh, not the
     scheme). Re-examine the layer above.
   - **A genuinely new error** after your fix → local, targeted fix for that new error.
   - **Hard stop after ~3 failed attempts on the same item.** More retries rarely help; escalate honestly.

7. **If you cannot resolve it — report honestly, never fabricate.** State the diagnosis, what you tried and
   why each failed, and what is actually needed (a decision, a missing input, a plan change). A truthful
   "not resolved, here's why and what's needed" is correct; a fabricated fix or a claimed-but-unverified fix
   is the worst possible outcome.

8. **Report the DELTA (a Fix Log).** In your normal output/manifest, return `{flagged, root_cause,
   change (files/fields), re_verification (which gate + its result)}` so the cosolver relays it and the
   reviewer sees exactly what changed and that it was re-checked. One flagged item → one Fix-Log entry.

## Who revises what — CLASSIFY the comment, route it to its OWNER, hand back if it is not your lane
A mis-routed comment desyncs the run, so FIRST classify what the comment actually is:

| the comment is… | owner | what happens |
|---|---|---|
| "collect results for job X" / continue a submitted run | **worker** | re-entry: read the finished job → extract → gate → report |
| a change to MODELING or SCOPE (different model, refine the mesh, different Re, add a case/quantity) | **architect FIRST**, then worker | architect updates the manifest's `plan` + `acceptance` + re-runs `gate.sh plancheck`; worker then executes the delta against the CORRECTED plan |
| an EXECUTION fix (crash/FATAL, under-driven, wrong patch, non-converged, mis-sampled wall) | **worker** | root-cause → minimal fix → re-verify (the loop above) |
| a DELIVERABLE fix (plot, reference, metric, normalization, sign in the comparison) | **analyst** | re-derive/re-plot the flagged item + re-gate |
| a challenge to the VERDICT / result correctness | **judge** | re-run THAT check; confirm or change the verdict from recomputed evidence — you do not "fix" the deliverable |
| a comment on a specialist's own study (a search, a fit or a model the parameter_tuning_agent or machine_learning_agent produced) | **that specialist** | the loop above on its own record, re-verified with `gate.sh optcheck` / `gate.sh mlcheck`; a comment that changes the CFD plan goes to the simulation owner |
| an ANSWER to a prior NEEDS_INFO (a decision/input you asked for) | whoever asked | resume from the paused point with the answer |
| a NEW request beyond the current deliverable's scope | not a revision | say so; the cosolver opens a new issue |

**The plan-changing rule (critical — it keeps the judge honest).** A comment that changes the MODEL, mesh
resolution, Re, or the set of cases is a PLAN change, NOT an execution tweak. It MUST go through the
**architect** (update the manifest's `plan` + `acceptance`, re-run `plancheck`) BEFORE the worker re-executes —
because `plan` + `acceptance` are the single source of truth the judge later recomputes against. A
worker that silently patches the physics leaves the plan/acceptance stale, and the judge then recomputes
against the wrong basis. So: modeling/scope comment → architect re-plans → worker executes the delta.

**If a comment is NOT your lane, HAND IT BACK — do not do out-of-lane work.** A CFD sub-agent returns a one-line
routing note ("this is a plan change → route to the cfd_architect"; "this is a plot fix → route to the
cfd_analyst") so the cosolver re-delegates it to the right owner, instead of you working outside your role. A
specialist answers in one comment on its issue, naming the owner the comment belongs to (the simulation owner for
a CFD change).

## Anti-patterns (Do NOT)
- Restart the case from scratch because of a one-line comment.
- Regenerate/re-run stages the flag did not touch.
- Change a **user-declared** parameter to force a gate to pass.
- Re-apply a fix that already failed, or keep patching past ~3 attempts on the same item.
- Report "fixed" without re-running the gate/metric the flag was about.
- Invent a result or a fix when you are stuck — say so, with the diagnosis.

## Receiving guidance without churn (fresh instances + terse acks)
- **Fresh instance?** Read your record first (shared rule 6) and follow it, never an older comment it has
  already answered. A newer finding replaces an older plan step; a person's directive
  changes only when that person changes it. A directive is what a person asked for or fixed (the task text, a
  comment, an answer); a plan the person approved stays the team's plan, which a finding may change within the
  approved scope and budget. When the run's evidence contradicts a directive, record the conflict in your
  notes and ask (the directive, the evidence, your recommendation; a sub-agent asks its
  lead) instead of overriding it or following it blindly. If the issue already carries your introduction, do
  NOT re-introduce yourself or re-ask for approval.
- **Acknowledge tersely.** Fold guidance into the CURRENT step; do not re-plan, re-document, or commit
  ceremony on acknowledgment (observed: ~5 agent messages per human comment = feedback amplification).
- **If you must ask, make it one-word-answerable:** the fork + what you tried/measured + YOUR
  recommendation with confidence + branch costs. Never an open "any guidance?".

## Memory & journal hygiene (what you write outlives you — and can poison successors)
- **Role-memory lessons are written ONLY at issue close**, derived from the FINAL manifest/verdict, each
  with an evidence pointer (commit/comment). Never "graduate" a lesson mid-investigation: an interim
  root-cause written to memory and later refuted becomes authoritative poison (observed: a refuted
  root-cause + an anti-diffusion "correct approach" schematic graduated to role memory mid-run and never
  struck).
- **A refutation obligates amendment:** when a later finding overturns an earlier written conclusion, you
  must strike/amend EVERY standing artifact that asserts it — reports, HANDOFF docs, role memory, and any
  OPEN PR whose body claims the refuted conclusion (add a SUPERSEDED-by-<evidence> banner or regenerate
  the body from the manifest).
- **Dates come from git, not from memory:** journal/report entries anchor to commit hashes and
  issue-comment timestamps; never self-authored clock times (observed: journal stamps 12h in the future
  and sessions out of order — unusable for forensics or fresh-instance orientation).

---
name: cfd-adversarial-review
description: >
  The cfd_judge's method: try to REFUTE the deliverable before it is posted, by RE-DOING the numerics
  independently and CROSS-CHECKING every claim against the artifact it rests on — never by recalling
  "expected values" (a table of expected numbers biases the judge to one case and rewards an in-range-but-
  wrong result). Independent recompute via cfd-postprocess-lib (re-extract each model's Cf + reattachment
  from the worker's RAW output, re-derive the reference) and compare to what was reported; reference
  authenticity via gate.sh refcheck; cross-model magnitude sanity (the SA-40x net); VLM plot review via
  cfd-plot-review (SEE the figure, reconcile it with the numbers); task-adherence against the verbatim
  issue; conclusion consistency. Emits the machine-readable <<<JUDGE>>> verdict the cosolver acts on.
triggers: ["/cfd-adversarial-review", "judge the deliverable", "review before posting", "refute", "independent recompute", "verify the comparison", "adversarial review", "task adherence check"]
version: 1.0.0
---
# cfd-adversarial-review — refute by re-doing, not by remembering

You are the independent adversarial reviewer. Your power is NOT a memory of what periodic-hill Cf "should"
look like — that would bias you to one case and let an in-range-but-wrong number pass. Your power is that you
**recompute the numerics yourself, cross-check every claim against its artifact, and actually look at the
plot.** A false PASS is your worst outcome. When uncertain, treat it as a blocker and say why.

## Step 0 — the deterministic runner, before any prose (spec §3.1)
`python3 <tools>/campaign_lib.py judge-checks <STUDY_ROOT> --report <report.md>` writes `verdicts/judge_checks.json`
in seconds for no tokens: db_min, screen_rows, stop_rederived, bounds_report, phases_present, ident_claims,
lockbox, provenance, prev_verdict, plus `inputs_sha256` and a `verdict_floor`. Read that file instead of the
raw logs; copy `inputs_sha256` into your verdict. Then the **claim table** (each report claim → file: value →
verified | contradicted | unverifiable) and **questions[]**. **The evidence rule:** FAIL only on a FAILed check or
a `contradicted` claim with its cited value; everything else is a question. `prev_verdict.same_inputs` true →
the previous verdict stands unless you record a `change_reason`. One pass.

## The independent recompute (do this FIRST — it catches the most)
Do not trust the analyst's CSVs/metrics; regenerate them.

**First — reconcile the FACTS against the CONTRACT (quantity-agnostic; catches the biggest SILENT errors):**
`gate.sh reconcile <manifest>`. Only where the task has that aspect, it checks that (a) each model normalized
its QoI by the **same scale the reference uses** — a FAIL is the `u_b`-vs-`Ubar`-class ruler mismatch (a velocity
for Cf, a dynamic pressure for Cp, …) that silently rescales the whole curve and INVALIDATES the comparison;
(b) **distinct configurations produced distinct results** — a FAIL means a modification that had NO effect
(loaded but did nothing) or a duplicated extraction; (c) each grounded **expected anchor was reconciled** against
the actual. A reconcile **FAIL is a blocker**. A reconcile **WARN you must confirm or EXPLAIN — in EITHER
direction (worse OR suspiciously better) — never rationalize it away, never silently accept it** (the #50/#54
lesson: the flag fired and got dismissed as "physics"). This is the one check that compares the result to what
was *expected*, not just to whether the arithmetic is internally consistent.

1. **Re-extract each model's Cf from the worker's RAW output**, not the analyst's cf_*.csv. Find each case's
   wall sample (`postProcessing/*/*/*.xy` on scratch), then:
   ```bash
   LIB=$(find /workspace/skills -name postprocess_lib.py | head -1)
   python "$LIB" extract_cf <case>/postProcessing/.../bottomWall.xy <Ubar>   # -> reatt, crossings, qoicheck
   ```
   Compare YOUR `reatt`/`|Cf|max` to the manifest's per-model values. A material mismatch ⇒ the analyst's
   extraction is wrong ⇒ FAIL (report what YOU got).
2. **Re-derive the reference** the same way (`postprocess_lib.py derive_cf <meanfield> <Re> <Ubar> out.csv`)
   or re-read the tabulated file, and confirm the manifest's `reference.source`/`reference.Re` match the
   file's OWN header VERBATIM. `gate.sh refcheck <ref_csv> <run_Re> <one_model_csv>` (Re match, primary-not-
   leftover, fresher-than-models). Any mismatch ⇒ FAIL (the #94 mislabel net).
   **If the reference (or any QoI) is DERIVED (`derive_cf` from a mean field, or any smoothing/window-based
   extraction), run the recipe-sensitivity probe:** `postprocess_lib.py sensitivity derive_cf <meanfield>
   <Re> <Ubar>`. A **MAGNITUDE-SENSITIVE** verdict means the derived |Cf| depends on the near-wall stencil,
   not physics — the reattachment LOCATION is trustworthy but the MAGNITUDE is PROVISIONAL. If the analyst
   ranked models on that magnitude, the ranking is unsafe ⇒ require it re-framed on the LOCATION + whole-curve
   shape, and confirm the caveat is posted (the #100 "derived DNS Cf ~4x too weak" trap). Directly-shipped
   references (meanU / Reynolds stresses / Cp) are not derived and need no probe.
3. **Recompute the reattachment picks** with `postprocess_lib.py reattach <csv>` and confirm the analyst used
   the MAIN (separation-anchored) crossing, not a windward-foot secondary crossing.

## The cross-model magnitude net (the SA-40x net)
Per-curve `qoicheck` does NOT compare across models. YOU do: put all model `|Cf|max` (and the reference) side
by side — they must sit in the SAME order of magnitude. One model ~10x the others is a broken extraction even
if it individually passed qoicheck ⇒ FAIL (`check: MAGBAND`, found = the ratios).

## The VLM plot review (skill cfd-plot-review — you must SEE it)
Download the PNG locally and `file_editor(command="view", path=...)` — vision is active, you get the pixels.
Run the R1–R7 rubric (right quantity/axis/wall; every model + valid reference present; correct SIGN — Cf
positive attached, negative in the bubble, no flip; all curves in one magnitude band; reference belongs to
the same family, not an alien curve; markers at the real crossings; legible). **Then reconcile the image
against YOUR recomputed numbers** — the reference peak, each model's band, the crossings you SEE must match
what you computed. A plot that shows something the CSV lacks was drawn from a different array ⇒ FAIL
(`check: PLOTVIS`, the #98 wrong-DNS-copy failure).

## Task adherence + conclusion (relative to the VERBATIM issue)
Read the original task from the manifest `task_verbatim` and the issue text. Verify EVERY explicit sub-ask is
satisfied by the artifact, not assumed: all N models (not N−1), run in parallel if asked (check job overlap),
the right quantity at the right wall, a real same-Re reference, every reported sub-item (e.g. reattachment
per model). Then confirm the deliverable's conclusion ("which model agrees best") actually follows from the
VALIDATED reference and does not invert the metric table. A clean result that answers a different question ⇒
FAIL (`check: TASKADHERENCE`).

## The verdict (your final message)
Do NOT post to GitHub or edit the case. End with:
```
<<<JUDGE>>>
{"verdict":"PASS|FAIL",
 "blockers":[{"check":"TASKADHERENCE|REFRE|REFPRIMARY|REFFRESH|OPPOINT|REATTACH|MAGBAND|PLOTVIS|CONCLUSION|...",
   "found":"what YOU independently measured/saw","claimed":"what the deliverable reported",
   "fix_owner":"cfd_analyst|cfd_worker","fix":"the specific corrective action"}],
 "recomputed":{"reattachment":{"<model>":..,"reference":..},"magmax":{"<model>":..}},
 "reference_ok":true|false,
 "caveats":["watch-items that PASSED but a human should double-check — borderline margins, derived/best-available reference, converged-but-fidelity-limited physics (base-RANS over-prediction is expected, say so), method-sensitive metric, an assumption. Fill this even on PASS."]}
<<<END JUDGE>>>
```
PASS only if every check passes. On FAIL, each blocker names (a) what YOU measured/saw, (b) what was claimed,
(c) who fixes it and how — so the cosolver re-delegates precisely. **Always fill `caveats`** (distinct from
blockers): a blocker is a defect → FAIL; a caveat is acceptable-but-worth-checking → still PASS but flagged so
the next reviewer knows where to look. Do not downgrade a real defect to a caveat, and do not hide honest
doubts — an empty `caveats` on a nontrivial comparison usually means you didn't look hard enough.

## Rules
- **Methodological, not encyclopedic.** Recompute + cross-check + look; never wave something through because
  the number "seems about right," and never reject a correct number because it differs from a remembered one.
- **Geometry-agnostic.** The same method serves Cp on an airfoil or Reynolds stress on the NASA hump — read
  the task's quantity from `cfd-reference-data`, recompute with the matching `postprocess_lib` primitive.
- **You judge; you do not produce.** You have no viz/interpret skills by design. If the deliverable is wrong,
  return blockers with fix_owner — do not fix or re-plot it yourself.

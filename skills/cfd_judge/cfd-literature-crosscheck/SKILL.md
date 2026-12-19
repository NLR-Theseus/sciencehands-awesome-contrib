---
name: cfd-literature-crosscheck
description: >
  Use this when you are the judge and a deliverable has passed every internal gate: the defense against a
  plausible-but-wrong result — is the REFERENCE the right one AND comparable to the models like-with-like (same
  quantity, Re, geometry/case, coordinate, sign, and QoI measurement DEFINITION)? Benchmark-agnostic method: (1)
  PROVENANCE — know what the reference IS from its exact source, not a label; (2) VERIFY BY RE-FETCH, NOT RECALL —
  re-fetch the SAME source the reference claims (curl on the login node) and recompute the QoI with
  cfd-postprocess-lib, the models' SAME method, then compare; (3) a SMELL TEST from your own knowledge only POINTS to
  what to verify, never decides — datasets and QoI definitions legitimately differ, so a recalled "expected value" is
  not evidence; (4) REFERENCE SENSITIVITY — if the "best model" flips under a plausible alternative reference, the
  conclusion is fragile → caveat. Any benchmark (hill, airfoil, BFS, hump, channel); NEVER hardcode a case's numbers.
triggers: ["/cfd-literature-crosscheck", "cross-check the literature", "is the reference right", "reference disagrees", "published value", "literature value", "wrong reference", "mislabelled reference", "reference sensitivity", "like-with-like"]
version: 1.0.0
---

# cfd-literature-crosscheck — is the reference RIGHT and COMPARABLE, not just internally consistent?

## Why this exists
A deliverable can pass converged / qoicheck / refcheck AND the judge's own recompute — all INTERNALLY
consistent — and still be wrong or fragile because its REFERENCE isn't the right one, isn't comparable
to the models, or is one of several disagreeing references. `gate.sh refcheck` checks the reference
file's LABEL; this skill checks whether it is actually COMPARABLE and correct, and whether the
conclusion survives the choice of reference.

## THE METHOD — benchmark-AGNOSTIC (do NOT bake in any case's "expected" numbers)

### 1. PROVENANCE, not label
Establish what the reference IS from its EXACT source (the download URL + the dataset's own docs), never
a filename or a page title. Pin every axis it will be compared on: quantity, normalization, **Re,
geometry/case/variant, coordinate, sign, and the QoI's measurement DEFINITION.** The reference and the
models must match on EVERY one. A mismatch on any axis ⇒ not comparable ⇒ blocker `REFVALUE`.

### 2. VERIFY BY RE-FETCH, NOT RECALL (the decider)
For a benchmark with public machine-readable data:
1. RE-FETCH the SAME source the reference claims — `curl -fsSL <url> | …` on the login node via
   `hpc_slurm_command` (the mechanism the pipeline downloads with). Stream it; you need not keep the file.
2. RECOMPUTE the QoI with `cfd-postprocess-lib` — the SAME routine/method the models used, with H when it meets an
   x/H series (`cfd-adversarial-review` Step 3), so it lands comparably.
3. COMPARE your re-fetched + recomputed value to the reference the pipeline used. A material mismatch ⇒
   the pipeline's reference is wrong / mismatched ⇒ blocker `REFVALUE`.

**Do NOT validate or reject a reference by comparing it to a REMEMBERED "expected value."** Different
high-fidelity datasets, and different QoI DEFINITIONS, legitimately disagree — often by MORE than the
spread between the models. *(Illustration, not a rule: a wall-shear `Cf=0` reattachment and a
mean-dividing-streamline reattachment are different numbers for the SAME flow; two DNS/LES of the "same"
case can differ by a few tenths of x/h.)* A recalled number is not evidence a file is wrong — it only
tells you what to go RE-FETCH.

### 3. SMELL TEST — fallible, only a pointer
Your own physics knowledge may flag "that looks off for this case" — use it ONLY to decide what to
re-fetch and recompute. It NEVER decides a verdict. (LLM recall mis-attributes Re, cases, and datasets —
the reason step 2 exists.)

### 4. REFERENCE SENSITIVITY — is the conclusion fragile?
References for the "same" case differ (datasets, codes, definitions). If the "which model is best"
conclusion FLIPS under a plausible alternative same-Re / same-geometry reference — i.e. the reference
spread exceeds the gap between models — the conclusion is FRAGILE and MUST be stated as a caveat. An
unqualified "model X is best" on a within-reference-spread margin is over-claiming.

**SENSITIVITY via the literature review** (`literature/review.md`, the `literature_agent`'s report). When a result CONTRADICTS the plan's
grounded anchor, consult the review: the sources it cites give alternative same-Re / same-geometry references to
RE-FETCH and recompute (§2), and its reported values and failure modes give a cited cross-check. If alternative
sources AGREE with the anchor, the result is the more suspect; if they DISAGREE, the anchor itself is fragile →
**caveat**. The review itself is the `literature_agent`'s; you re-fetch + recompute.

**GAP SEARCH — deep research, at most ONCE per review.** Read the review first. When a check needs a fact the
review does not give (a published calibrated value for a coefficient, the improvement a comparable study reports,
where a reference dataset comes from), run `odr_conduct_deep_research` once for that one question: a narrow
`query` naming the case, Re and quantity, with `num_sections: 1`, `max_researcher_iterations: 2` (NOT 1: the
planning step counts as one, and at 1 the search never runs and the report cites nothing),
`max_concurrent_research_units: 1`, `max_react_tool_calls: 6`. A report that cites no URL found nothing: treat it
as a failed search. Save its text under a heading for this review in
`verdicts/literature_gap.md` and cite it in the verdict. Its numbers are LEADS, not evidence: a value that decides
a check is re-fetched from the cited source (§2), or it stays a question. If the call errors or finds nothing, do
not retry — the gap is a question in the verdict. Never a second search in the same review, and never a search
in place of reading the review.
Absent a review, rely on provenance + the sensitivity caveat exactly as today.

## AUTHORITATIVE-SOURCE REGISTRY — record WHERE to re-fetch, matched to the run's case; NOT expected numbers
- **periodic hill** (Re=5600) — for Cf, Cp and reattachment, the KKW DNS bottom-wall c_f file (Krank, Kronbichler &
  Wall 2018; dataset DOI 10.14459/2018mp1415670, an HTML landing page; the data is the zip at
  `https://dataserv.ub.tum.de/index.php/s/m1415670/download` →
  `m1415670/KKW_DNS_Periodic_Hill_Re5600.zip` →
  `KKW_DNS_Periodic_Hill_Re5600/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat`, read with
  `postprocess_lib.py wall_table`): its Cf = 0 crossing against the models' Cf = 0 crossing. For mean
  profiles, Reynolds stresses and the parameterized hills (alpha/height/extent), the Xiao para-database DNS mean
  fields under `raw.githubusercontent.com/xiaoh/para-database-for-PIML/.../mean_files.dat`, alpha + extent MATCHED to
  the run's mesh. A Cf derived from those mean fields (`derive_cf`) came out ≈10% short of the published
  reattachment: a check of the pipeline, not the reference.
- **airfoil / wall-mounted hump / bumps** → NASA-TMR (`tmbwg.github.io/turbmodels` — moved from `turbmodels.larc.nasa.gov` ~Feb 2026; old URL redirects).
- **channel / backward-/curved-facing step / other** → the case's canonical DNS/LES/experiment (ERCOFTAC, JHTDB, …).
- *(Add each new benchmark's authoritative source as a URL + how to match the case — NEVER as an expected value.)*

## REPORTING (into your verdict file)
- Reference not comparable / re-fetch disagrees materially ⇒ blocker
  `{"check":"REFVALUE","found":"<your re-fetched value + its provenance>","claimed":"<pipeline reference>",
  "fix_owner":"cfd_analyst","fix":"re-acquire the reference from the correct source, matched to the run's
  case / Re / geometry / QoI-definition"}` — then RE-CHECK whether the conclusion still holds.
- Conclusion flips under a plausible alternative reference ⇒ a **caveat** (fragile winner).
- No public machine-readable reference ⇒ say so; rely on provenance + a caveat, not a fabricated blocker.

## Related
- `../cfd-postprocess-lib/SKILL.md` — recompute the QoI the SAME way as the models.
- `../cfd-reference-data/SKILL.md` — the quantity registry + per-benchmark sources.
- `gate.sh refcheck` is the LABEL check; this skill is the COMPARABILITY + VALUE check it cannot do.

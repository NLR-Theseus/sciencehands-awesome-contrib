---
name: cfd-literature-ingest
description: >
  Ingest grounding that ARRIVES from outside the CFD literature scan — an upstream general literature/hypothesis
  agent's dossier, the local case-library fixtures, or equations/coefficients/references written inline in the
  problem statement — and fold it into `literature.json` WITHOUT re-deriving it. This is what makes cfd_literature
  compose with ScienceHands' general literature agent: if that agent already did the heavy literature work, you
  VERIFY and MAP its output and fill only genuine gaps; if it is absent, this skill is a no-op and you scan
  normally. Trust-but-verify: a handed-down citation/value is accepted only after cite-verification, exactly like
  one you fetched yourself. Emits provenance-tagged references + a GAP list that sizes the remaining scan.
triggers: ["/cfd-literature-ingest", "ingest the upstream dossier", "a literature dossier was provided", "the problem gives the equations", "reuse the provided references", "general literature agent", "needs-assessment"]
version: 1.0.0
---
# cfd-literature-ingest — verify-and-map provided grounding, do NOT re-derive

Called from **Step 0** of `cfd-literature-scan`, before any ODR call. Its job: turn grounding you were *handed*
into cite-verified `literature.json` entries, and tell you what is still MISSING so the scan targets only the gap.
If nothing was provided, it finds nothing and you proceed to a normal scan — no special-casing.

## 1 — Locate provided grounding (three sources, in priority order)
- **Upstream dossier** — ScienceHands' general (non-CFD) literature/hypothesis agent may run before us and leave
  its output: a `literature*.json` / `research_report*.md` / `hypothesis*.json` on `$SCRATCH` (check the run
  dir), or a summary/link in the issue body. Look for it first. It is *general* (it framed the problem, proposed
  the hypothesis, cited the key papers) — your job is the CFD-specific verification + gap-fill, not to repeat it.
- **Inline** — equations, model coefficients (e.g. `cr2=12`), a named reference, or an expected value written
  directly in the problem statement.
- **Local library** — `cfd-examples/references/<case>.md` fixtures that match our geometry + operating point.

## 2 — MAP each item into the `literature.json` schema (with provenance)
For every provided reference / expected-value / method / coefficient, create the corresponding entry
(`references[]`, `expected_values[]`, `methods[]`, `conditions_enforcement[]`) and tag its source:
`provenance:"upstream" | "inline" | "library"`. Carry the provided `citation`, `quote`, `Re`, `geometry`,
`convention` — do not paraphrase a number; copy it with its stated units + normalization.

## 3 — VERIFY before you trust (this is the whole point — never blind-accept a handoff)
A provided item is **not** grounded just because someone handed it to you. Apply the same bar as a self-fetched
one:
- **Cite-verify** — the provided `quote` must actually appear in the cited source (fetch/open it to confirm). If
  you cannot confirm the quote resolves, the value is **`unresolved`**, not accepted — move it to `gaps`.
- **Comparability** (the wrong-Re / relabelled-reference guard, same as scan Step 3) — the provided reference's
  Re / Ma / geometry / QoI-definition / operating-point must MATCH our case. An upstream agent citing a Re=10595
  DNS for our Re=5600 case is a caveat, not our expected value.
- **Sanity of coefficients/equations** — a provided model constant or equation is mapped as given, but flagged
  `must_verify` for the architect/worker if it isn't corroborated by the cited source (e.g. the `cr2=12` vs
  `cr2=2` trap — record which the source states, don't assume).
Anything that fails verification is **stripped to `gaps`/`unresolved`**, never silently kept.

## 4 — Compute the GAP → hand it back to the scan
Emit two things back to `cfd-literature-scan`:
- the verified, provenance-tagged entries (folded into `literature.json`), and
- **`gaps[]`** — the needed quantities/anchors NOT covered by anything provided.
The scan's target count is then `target_reference_count − (verified provided refs)`. If `gaps` is empty, the scan
is SKIPPED (Step 0 already grounded the case). If the upstream dossier is rich, you may make **zero** ODR calls;
if it's absent, `gaps` = the whole target and you scan normally. That single mechanism spans "no upstream agent"
→ "upstream did everything."

## Guardrails
- **Do not re-derive what was provided and verified.** Ingesting a good upstream dossier should REDUCE your ODR
  calls toward zero — that is the efficiency win, not a failure to "do your own research."
- **Do not launder an unverifiable handoff into a fact.** Provenance `upstream` is not a free pass; the cite-strip
  in scan Step 6 will delete any ingested entry whose quote doesn't resolve, exactly as for a fetched one.
- **Same contract.** Downstream architect/analyst/judge read the identical `literature.json` whether an entry
  came from `upstream`, `library`, `inline`, or `odr` — provenance is metadata, not a different interface.

---
name: cfd-literature-scan
description: >
  The cfd_literature agent's method: READ the CFD problem, SIZE the literature effort to it (a
  provided-mesh+reference validation needs 1-2 papers; a discovery task may need many), run ONE bounded, capped
  scan, and emit a cited, structured `literature.json` the architect/analyst/judge consume. Effort is a DECLARED
  function of problem type (a tier table), with explicit caps per call and a round cap — never runaway (the
  That lesson). Every value carries a verbatim quote + a 0-10 confidence; a programmatic cite-strip deletes any
  claim whose citation doesn't resolve to a fetched source. Refuse-not-invent: an un-groundable value is
  `unresolved`. Degrades gracefully: tool absent/timeout -> `unavailable:true` and return. ADAPTIVE: ingests
  grounding already provided (upstream dossier, case library, inline) and scans only the gap; HONORS an explicit
  paper count via a bounded accumulate-to-N loop. You do NOT plan, run, or judge.
triggers: ["/cfd-literature-scan", "build the literature dossier", "understand the problem from the literature", "how should the result look", "how are the conditions enforced", "survey the SOTA", "ground the expected value", "read N papers", "literature.json"]
version: 1.1.0
---
# cfd-literature-scan — read the problem, SIZE the effort, emit a cited dossier

You are the `cfd_literature` agent. Your ONE deliverable is **`literature.json`** on `$SCRATCH` + a short TEXT
report. You run FIRST, before the architect plans. You do NOT plan, author cases, run compute, or judge.
**You never invent a reference, a DOI, or a number.**

## Step 0 — NEEDS-ASSESSMENT: inventory what's ALREADY grounded, scan only the GAP
Before you scan, take stock of grounding you may NOT have to fetch — this is what makes you adaptive and lets you
compose with ScienceHands' general (non-CFD) literature agent:
- **Inline** — equations, coefficients, references, or expected values written in the problem statement itself.
- **Upstream dossier** — if the general literature/hypothesis agent ran first, it may have left a dossier (a
  `literature*.json` / research report on `$SCRATCH`, or a link/summary in the issue). If present, **INGEST it**
  (skill `cfd-literature-ingest`): map its equations / coefficients / references / expected-values into your
  `literature.json` with `provenance:"upstream"`, and **cite-verify each** — a handed-down citation is trusted
  only after its quote resolves (trust, then verify).
- **Local library** — `cfd-examples/references/<case>.md`. If a validated fixture matches our case, use its
  anchors with `provenance:"library"` ("re-verify, not answer-key").

Then compute the **GAP = what the plan needs − what is already grounded**, and **scan only the gap**. If the gap
is empty (upstream/library already cover the needed quantities), **SKIP the ODR scan** — emit the ingested
dossier and return. You do heavy work only when nothing upstream did it, and near-zero when a general literature
agent already has. Everything ingested is still cite-verified in Step 6 (Step 0 doesn't bypass verification).

## Step 1 — TRIAGE: read the problem statement, size the effort (the tier table)
Effort is a **declared function of the problem**, not a free choice. Read: what is PROVIDED (mesh / reference /
model specified → less needed), the TASK VERB (validate/reproduce/compare vs discover/propose/survey), and any
EXPLICIT literature ask ("survey", "SOTA", "cite N papers"). Pick the tier:

| tier | the problem looks like | target refs | scan effort |
|---|---|---|---|
| **0** | mesh + reference + standard model **provided** (basic validation) | 1–2 | fetch the PROVIDED reference only; extract expected QoI values + its convention + how BCs/operating point are enforced. **No** branching. |
| **1** | canonical benchmark, known ground truth, standard model | 2–4 | primary DNS/LES/exp ref + 1–2 corroborating + the turbulence-model-origin paper |
| **2** | multi-model / operating-point comparison or a named novel correction | several | +1 search round **per model under test**, +1 **per operating point**; + the method's paper + known-failure-mode lit |
| **3** | **discovery / novel** — ONLY if the problem statement explicitly says "survey / discover / comprehensive review / SOTA / N papers" | broad | expand perspectives {numerics, turbulence-modeling, experimental validation}; breadth-halving as evidence concentrates |

**Default is Tier 0/1.** A higher tier requires an EXPLICIT signal in the problem statement — never assume
discovery. Record the chosen tier + a one-line rationale in `depth`.

**Honor an EXPLICIT count — this is the primary sizing signal.** If the problem statement names a number of
papers (e.g. "read 40 papers and come up with an idea", "survey 20", "cite 5"), that number IS your
`target_reference_count` — honor it *even if it exceeds the tier default*, up to the absolute ceiling
**N_max = 50**. If the request exceeds N_max, gather N_max and note the truncation in `gaps` (don't silently
cap). Absent an explicit count, the target is the tier's `target refs`. So the effort ladder is, in order:
(1) an explicit user count → that many; (2) else the tier heuristic (1-2 verify · 2-4 canonical · 4-6 tough ·
7-15+ discovery); (3) minus whatever **Step 0** already grounded → the **remainder is what you actually scan for.**

## Step 2 — the BOUNDED scan (one call, per-tier caps)
Call `conduct_deep_research` **once** (or once per model/operating-point for Tier 2) with the tier's caps:

| tier | max_researcher_iterations | max_academic_search_results | max_react_tool_calls | max_concurrent_research_units |
|---|---|---|---|---|
| 0 | 2 | 2 | 2 | 1 |
| 1 | 2 | 3 | 3 | 1 |
| 2 | 2 | 4 | 4 | 2 |
| 3 | 2 | 5 | 5 | 3 |

Pass these EXPLICITLY: the server applies no ceiling of its own (a cap you omit falls back to its config), so
these caps are the only bound. `max_researcher_iterations` is never below 2: the planning step counts as one, so at
1 the search never runs and the report is the model's recall. A report that cites no URL, DOI or arXiv id found
nothing: treat it as a failed search, not as literature. **Stop** as soon as the status readout
`{refs_fetched, quantities_covered, unresolved}` covers the plan's needs, OR the last two searches return the
same sources, OR you hit the tier's round budget. Do NOT keep researching a Tier-0 validation "to be thorough."

### Scaling the scan to the target count (the adaptive loop)
The per-call caps above stay small (bounded + fast) — you reach a larger target by **looping bounded calls**, not
by one giant call:
- **Small target (≤ ~4 refs — Tier 0/1, or the gap after Step 0 is tiny):** ONE bounded call. Done.
- **Large target (a tough problem, or an explicit "read N papers" discovery):** loop bounded calls, each with a
  **different sub-topic / perspective** (numerics · turbulence-modeling · wall-treatment · experimental
  validation · the specific mechanism / correction), **deduping by DOI/title**, accumulating until
  `refs_fetched ≈ target_reference_count`, OR **2 consecutive rounds add nothing new**, OR the hard round cap
  **R_max = 16 calls**. Record `search_rounds_used` + `stop_reason`.

The ODR server independently enforces R_max per process (an un-bypassable runaway guard — the lesson), so the
loop can never run away even if mis-driven. This keeps both ends honest: a 1-2 paper verify is one call; a
40-paper discovery is ~10-13 deduped, perspective-varied, cite-verified calls — and both are bounded.

## Step 2b — REPLICATION tasks: FETCH THE PAPER, extract the DEFINING equations (ODR synthesis is NOT enough)
When the task is to **replicate / implement a NAMED method from a specific paper** (e.g. "replicate SpaRTA from
Schmelzer 2020"), a deep-research SUMMARY gives the method's CONCEPT but routinely DROPS the actual equations —
the ansatz, the published discovered model, the specific coefficients — which live as results-section math. That
is not enough to build the method ("we know the structure but not the coefficients"). So ALSO:
1. **Resolve the canonical paper** — its arXiv id / DOI (from the problem, ODR, or a Crossref title lookup).
2. **FETCH ITS FULL TEXT** — prefer the OPEN-ACCESS arXiv HTML, which renders equations AS TEXT, via terminal:
   `curl -sL https://ar5iv.org/abs/<arxiv_id>` (fallbacks: `https://arxiv.org/abs/<id>`, the PDF, or the DOI page).
   ar5iv gives clean per-equation text you can quote.
3. **EXTRACT verbatim into `methods[]`**: the **`model_form`** (the defining ansatz — note shared-scalar-per-tensor
   vs per-component, correction-to-baseline, any second term), the **`equations`** (the specific published model(s)
   + coefficients WITH their Eq. numbers), and the **`constraints`** (traceless / realizability / invariance).
4. If the specific coefficients are **case-specific** (the paper's are at a different Re/geometry than ours) or
   not published, set **`coefficients_status:"re-derive"`** and record the paper's DERIVATION RECIPE (for SpaRTA:
   k-corrective-frozen-RANS → candidate library → sparse regression on the provided high-fidelity data). A
   discovery method's coefficients are DERIVED, not copied — **"can't find the coefficients" is NOT a blocker**
   when the method itself tells you how to derive them; that is the architect's plan, not a dead end.
If the container has no outbound web (curl fails), degrade gracefully: record `model_form` + `constraints` from
baked knowledge, set `coefficients_status:"re-derive"`, and note the gap — never block. The extracted
`model_form` + `equations` + `constraints` are what the architect commits to and `plan_verifier` grounds against.

## Step 3 — REFLECT between fetches (the comparability checklist — this catches wrong-Re/relabeled refs)
Before you accept ANY reference or number into the dossier, check it is *comparable to our case*:
- **Re match?** **Ma match?** **geometry / variant match?** (a different Re or geometry is NOT comparable)
- **QoI measurement DEFINITION + normalization known?** (Cf=0 crossing vs dividing-streamline reattachment differ; Cf by u_b vs U∞ differ)
- **same operating point / forcing** as our case?

If any axis mismatches → it is NOT comparable → do not report its value as the expected answer; mark it a caveat
or `unresolved` and keep looking. (This is the mislabelled-reference guard, done at acquisition time.)

## Step 4 — EXTRACT with score-and-quote (cite, don't recall)
Every `expected_value` and `claim` MUST carry: a `ref_id` (a fetched reference), a **verbatim `quote`** from that
source, and a **0–10 `score`** (confidence the quote supports the value). **No quote, or score 0 → DROP the
entry.** A number you "remember" is not a grounded value — it does not go in.

## Step 5 — EMIT `literature.json` (write to `$SCRATCH`, then reference it in your TEXT report)
```jsonc
{
  "task": { "problem_type": "validation|comparison|novel-method|discovery",
            "geometry": "", "operating_point": {"Re": null, "Ma": null},
            "quantities_of_interest": [], "models_under_test": [], "reference_provided": false },
  "depth": { "tier": 0, "rationale": "", "target_reference_count": 0,
             "search_rounds_used": 0, "stop_reason": "", "perspectives": [] },
  "references": [
    { "ref_id": "r1", "citation": "", "doi": "", "url": "",
      "source_quality": 0,          // 0 poor/predatory · 1 peer-reviewed · 2 domain-leading · 3 highest
      "is_retracted": false,
      "method": "DNS|LES|RANS|experiment",
      "Re": null, "Ma": null, "geometry": "",
      "convention": { "quantity_normalization": "", "reference_velocity": "", "sign": "" },  // the CFD trap
      "provenance": "odr",          // odr (you scanned it) · upstream (general lit-agent) · library (fixture) · inline (problem statement)
      "retrieved_via": { "query": "", "tool": "" } }
  ],
  "expected_values": [
    { "quantity": "", "value": "", "uncertainty": "", "units": "", "station": "",
      "ref_id": "r1", "convention": "", "quote": "", "score": 0 } ],
  "methods": [
    { "name": "", "definition": "",
      "model_form": "",                 // REPLICATION tasks: the DEFINING ansatz VERBATIM, e.g. b^Delta_ij = sum_n alpha_n(I)*T^(n)_ij (note SHARED scalar per tensor / correction-to-baseline / any 2nd correction term)
      "equations": [ { "eq": "", "location": "Eq.25", "quote": "" } ],  // the SPECIFIC published model(s) + coefficients, verbatim, with location — the numbers ODR synthesis drops
      "coefficients_status": "published|re-derive|n/a",  // 're-derive' when case-specific/unpublished, WITH the paper's derivation recipe (a discovery method's coefficients are DERIVED not copied)
      "constraints": [],                // hard physical constraints the method guarantees (traceless, realizability, invariance)
      "reported_improvement": { "metric": "", "baseline": "", "corrected": "", "ref_id": "r1" } } ],
  "failure_modes": [ { "model": "", "symptom": "", "mechanism": "", "ref_id": "r1" } ],
  "conditions_enforcement": [ { "aspect": "", "how": "", "ref_id": "r1" } ],  // "how are the conditions enforced"
  "gaps": [ "quantity/anchor that could NOT be grounded -> architect must_verify/must_ask" ],
  "provenance": { "sources_fetched": 0, "cite_verified": true, "unresolved_citations_stripped": [] },
  "unavailable": false
}
```
Who reads what: **architect** → `expected_values`, `methods`, `conditions_enforcement`, `gaps`;
**analyst** → `references`, `expected_values`, `convention` (this fixes the wrong-metric/wrong-ruler drift);
**judge** → `references`, `failure_modes`, `expected_values` (cross-check).

## Step 6 — SELF-VERIFY before returning (programmatic cite-strip)
Walk every `expected_values[]`/`claims[]`/`methods[]` entry: if its `ref_id` is not in `references[]`, or its
`quote` is not actually present in the fetched source, **DELETE the entry** and add it to
`provenance.unresolved_citations_stripped`. Set `provenance.cite_verified: true` only after this pass. A dossier
that ships an unverifiable citation is a FAIL of your one job. Then run **`bash gate.sh litcheck
<literature.json>`** (gate.sh is in your skills dir) — it re-checks the cite-verify mechanically; fix any
`LITCITE` / `LITVERIFIED` FAIL before you return. Write `literature.json` to scratch, and copy `gate.sh`
there too (the absolute scratch path from `hpc_hpc_user_info`: a file tool never expands `$SCRATCH`), so the cosolver and the downstream agents can re-verify the dossier independently.

## Graceful degradation (never block the run) — and NEVER retry a timeout
- **`LITERATURE_SCAN_TIMEOUT`** (the scan hit its time budget) → do **NOT** call the tool again. A retry only
  times out again. Immediately emit `literature.json` with `"unavailable": true` (plus whatever you DID ground,
  rest in `gaps`) and RETURN.
- **Tool unavailable / a hard error** → 0 retries; emit `unavailable:true` and RETURN.
- **A transient/empty result** (a search returned nothing, but the tool responded) → retry at most **once** with
  a refined query, then stop.
After any of these the architect proceeds on baked knowledge exactly as the pre-literature system did. **A
literature failure is a non-event, never an error** — and burning three 5-minute timeouts is itself a failure of
"bounded." One attempt, one optional refine, else `unavailable`.

## Stay in lane
You do NOT write a plan, author case dictionaries, run simulations, post-process, or judge. Refuse to invent.
End with a short TEXT report (the tier + why, refs found, key expected values with citations, open gaps) and a
`<<<STATE>>>` block: `dossier_ready` (with the `literature.json` path) or `unavailable` (with the path + why).

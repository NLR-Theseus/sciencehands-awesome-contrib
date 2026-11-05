---
name: ml-domain-ingest
description: >
  STEP 0 for the ML Scientist agent: become domain-aware for ANY science by building the DOMAIN CONTRACT
  from the task + literature.json + the provided data — the agent has NO hardwired domain. Fills the
  contract slots (target quantity, candidate model forms, input representation and required symmetries,
  admissibility constraints, the fast selection metric, the deliverable gate and its validation depth,
  the reference yardstick, the three data domains, resources), acquires what the task points at as LOCAL
  paths, and records the result in ml_manifest.json.domain so every other skill reads the CONTRACT and
  never a domain name. Also carries the template for AUTHORING a new ml-domain-<x> pack, so a new science
  plugs in without touching the general skills. Use whenever grounding a task, running standalone on a
  non-CFD problem, or when no domain pack exists.
triggers: ["/ml-domain-ingest", "ground the agent", "domain contract", "what domain is this", "no domain skill", "standalone use", "new domain pack", "what is the target", "what data do we have"]
version: 2.2.0
---
# ml-domain-ingest — become domain-aware for ANY science, from the task + literature + data

The layer that makes this agent **domain-agnostic yet aware**. Run it FIRST, before any triage or code.
Its output is the **DOMAIN CONTRACT** — the only thing the other skills read. They never mention a science
by name; they read contract slots. That indirection is the whole generality mechanism.

## 1 — Fill the DOMAIN CONTRACT (every slot, for ANY domain)

| Slot | What it is | Source (in priority order) |
|---|---|---|
| `target` | the quantity the model must predict, with UNITS and shape | task → literature → data files |
| `candidate_forms` | model forms worth drafting (each with a `ref_id`) | literature.json methods/results |
| `inputs` | the feature/state representation the cited methods use | literature.json + task |
| `required_symmetries` | invariances/equivariances the science demands of ANY valid model | literature + task physics |
| `admissibility` | the hard constraints a prediction must satisfy to be physically meaningful (bounds, signs, conservation, monotonicity, positivity of a variance/rate) — the domain's analogue of "this answer is not merely inaccurate, it is impossible" | literature + task |
| `selection_metric` | the FAST offline score that ranks candidates during search (+ its direction) | task QoI + literature |
| `deliverable_gate` | what the DELIVERABLE is judged on — see §2 | **the TASK** |
| `validation.aposteriori` | `not_applicable` \| `required` — see §2 | **the TASK** |
| `reference` | the yardstick the deliverable is compared against, with its citation | literature / provided data |
| `data_domains` | `training`, `validation`, `application` — see §3 | task + data |
| `evaluation_protocol` | who scores (`self` / `official` / `hidden`), the official metric, the format, published scores, what the test generalizes over, the submission budget, timing: field by field in skill `benchmark-evaluation` | task, then the benchmark's documentation |
| `resources` | datasets / repos / code the task points at, as LOCAL paths | task |
| `constraints` (list) | the NAMES of the checks the deliverable must record — the gate requires one `validity` entry per name | derived from `required_symmetries` + `admissibility` |

Write the filled contract to `ml_manifest.json.domain`. **A slot you cannot fill is a `GAP`, recorded as
such — never an invented value.** A `candidate_forms` entry with no `ref_id` is marked `uncited: true`.

## 1b — INSPECT FEATURE STRUCTURE while filling the representation slot
Two cheap checks that change models and interpretation, in any domain:
- **Scale structure:** a variable spanning decades, or spectral/rate-like in nature, is a log/transform
  candidate. Transform sensitivity differs by model class (monotone transforms barely affect trees but
  reshape linear/distance/kernel models) — record the transform decision per candidate class, and hand the
  fairness rule to `ml-compare-models` §3b when comparing.
- **Mutual predictability:** a feature largely determined by the others (fit it from them; R² high ⇒
  near-collinear) carries SHARED, arbitrarily-attributed importance — say so before interpreting any
  importance ranking, and note whether it is constant within independence units (see `ml-data-discipline`
  §2 group-fingerprint note).
A transform or collinearity you noticed but did not act on is a recorded decision, not an omission.

This is an INSPECTION, not the design. What to build from what you find — dimensional reduction,
invariant features, derived quantities, per-class transforms, target transforms and their
back-transform bias — is `ml-feature-representation`.

## 2 — The DELIVERABLE GATE and validation depth are READ FROM THE TASK
Nothing about depth is hardcoded. Set it from what the task, the literature, and the provided resources
actually say. Two modes, and you must choose explicitly:
- **`validation.aposteriori: not_applicable`** — the task is scored OFFLINE (an official benchmark scorer,
  a held-out test set, a prescribed submission). Then the deliverable gate is the **locked held-out score**
  (see `ml-evaluate`, Tier B, the B-offline branch). There is no downstream system run; say so, don't invent one.
- **`validation.aposteriori: required`** — the task says the model must then be run inside the real system
  ("…then run it in the solver / the plant model / the experiment and compare <QoI>"). Then the deliverable
  gate is that in-system result. You never run the solver; the team's simulation owner does. Owning the task, you
  request the runs from it as a piece and record `aposteriori.status: done` from its answer; consulted or
  implementing a piece, you emit the best 1–3 models + a **coupling recipe** and mark `aposteriori.status: pending`
  (`ml-evaluate`, B-in-system).
- The task says neither → default to `not_applicable`, FLAG the default in the manifest, and proceed.

## 3 — The THREE data domains (record them; they decide whether you are interpolating)
Adapted from scientific-ML V&V practice: separate **where the model was fit** from **where it is judged**
from **where it will be used**.
- `training` — the conditions/ranges the fitting data covers.
- `validation` — the independent conditions the deliverable is scored on (must NOT be in `training`).
- `application` — the conditions the model will actually be deployed at.
If `application` is not inside `training`, the task is an **EXTRAPOLATION** task: say so in the manifest and
require the extrapolation evidence from `ml-robustness`. An unstated domain mismatch is the quiet way a
good-looking model becomes a wrong one.

## 4 — ACQUIRE the resources (paths, not URLs)
For every dataset / repo / model the task points at: fetch it (clone / download on the compute site's login
node), record the **LOCAL path** + size + a checksum if one was given, and note the licence/citation. The
contract stores paths. A resource you could not acquire is a `GAP` with the reason — never a placeholder path.
Then run `ml-data-discipline` before you look at any of it as train/test.

## 5 — Grounding sources, in priority order
1. **A matching `ml-domain-<x>` pack** (e.g. `ml-domain-cfd`) — a pre-filled contract + worked example.
   A CONVENIENCE, never a requirement, and never authoritative over the task.
2. **The literature review** (`literature/review.md`, the literature agent's report; or `literature.json`) — the PRIMARY source, surveyed per THIS task. Works for any domain.
3. **The task/issue text** — equations, constraints, target, data paths given directly.
4. **The data itself** — shapes, ranges, units, missingness. Read it to CHECK 1–3, never to replace them.
Conflict rule: the **TASK wins** over a pack; the **literature wins** over your prior; a measured property of
the data wins over a claim about the data. Record which source filled each slot.

## 6 — AUTHORING a new `ml-domain-<x>` pack (how a new science plugs in)
A pack is a contract pre-filled for one science plus its pitfalls. It must contain, and contain only:
1. the contract slots of §1 filled for that domain, with citations;
2. the domain's **admissibility** checks written as testable predicates;
3. the **offline→in-system pitfall** for that domain (why a good offline score can still fail in place);
4. the **hand-off/coupling** description: what the simulation owner needs in order to embed the model;
5. worked-example numbers, each labelled **"worked example, re-verify — not an answer key."**
It must NOT contain method logic (that lives in the general skills) or a required case. Adding a pack must
require **zero** edits to ANY general (non-domain) skill. If a new pack would force such an edit, the general skill is
under-abstracted — fix the general skill, don't special-case the domain.

## 7 — Degrade gracefully
- No pack, rich literature → ground fully from the literature (the standalone case; this is normal).
- No literature either → ground from the task + data alone and mark every assumed slot `uncited`.
- No usable ground truth at all → you cannot produce a scored deliverable. Emit
  `ml_manifest.json` with `unavailable: true` + the specific gap, and report it. That is a correct outcome.

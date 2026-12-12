---
name: cfd-error-triage
description: >
  Use this when an OpenFOAM run fails (a FOAM FATAL ERROR) or runs silently wrong (flow not driven, fields NaN, mesh
  broken): how the worker recovers WITHOUT changing the physics. A failure is fixed by finding the ONE wrong element
  and correcting THAT element in place — never by substituting a different mechanism that dodges the error but changes
  what is being solved (meanVelocityForce FATAL'd, someone swapped it for a body-force semiImplicitSource, the flow
  then ran at 10% of Ubar and every Cf was 10x too small). Ships a compact FATAL->fix table for the errors this system
  actually hits, plus the one general recovery method (grep the shipped tutorials for a WORKING use of the exact
  feature, copy its correct placement/syntax). This is the skill that keeps complex cases recoverable instead of
  quietly wrong.
triggers: ["/cfd-error-triage", "solver diverged", "run failed", "error recovery", "unknown fvModel", "keyword undefined", "nan residual", "flow not driven", "checkMesh failed", "debug openfoam"]
version: 1.0.0
---
# cfd-error-triage — fix the ONE wrong element, never swap the physics

**First: did the job reach the solver?** A job that never started it (no solver log; a scheduler, module or
environment error before it) is skill `hpc-health` (TRIAGE), outside this skill's repair budget
and record. A solver that starts and fails, however quickly (a FATAL in its log), stays here.

## THE ONE DISCIPLINE (this is the point of the skill)
When a solve FATALs or comes out wrong, there is exactly one correct move: **identify the single wrong
element and fix THAT element** (its placement, its syntax, a missing sibling entry) — leaving the intended
physics unchanged. The failure mode that has burned this system repeatedly is the "helpful substitution":
an element errors, so the agent replaces it with a *different* mechanism that runs cleanly but solves a
different problem. That is never acceptable. A run that executes but no longer answers the question is worse
than a run that FATALs, because it looks like success.

> Concretely: `meanVelocityForce` in `fvModels` → `Unknown fvModel type meanVelocityForce` FATAL. The
> WRONG fix was to swap in a `semiImplicitSource` momentum source (a guessed body force) — the channel then
> ran at |U|≈0.1 vs Ubar=1, effective Re ~10× low, and every Cf came out ~10× small but "converged." The
> RIGHT fix: `meanVelocityForce` is an fvCONSTRAINT, so move it to `system/fvConstraints` — same physics,
> error gone.

## THE GENERAL RECOVERY METHOD (works for ANY error, including ones not in the table)
1. **Read the actual message.** `tail -n 60 log.<solver>` (or the FATAL block). OpenFOAM names the file,
   the keyword, and usually the dictionary. Do not guess from the symptom — read the words.
2. **Find a WORKING example of the exact feature in the shipped tutorials:**
   ```bash
   grep -rl '<the feature or keyword>' "$FOAM_TUTORIALS" | head
   # e.g. grep -rl 'meanVelocityForce' "$FOAM_TUTORIALS"  ->  incompressible/.../channel395/system/fvConstraints
   ```
   Open that example and copy the CORRECT placement + syntax for that OF version. The tutorials are the
   ground truth for "where does this element live and how is it spelled."
3. **Fix the one element in place, re-run, re-check the physics** (not just "it ran"): confirm the run is
   actually driven and physical with `gate.sh operatingpoint <case> --re <Re> --uref <U_ref> --lref <L_ref>` (|U|
   must reach ~Ubar, Re the task's) before believing
   the result. A clean exit is necessary, not sufficient.
4. **Bounded, DIVERSE retries with trajectory memory — try like a grad student, THEN ask.** Up to ~3
   FoamAgent-assisted attempts. Each attempt must be a *different* hypothesis — never re-submit the same edit
   and never repeat a fix the log shows you already applied. Keep a running trajectory
   `attempt → what you changed → what happened` and pass a one-line "already tried" note into the next
   `review`'s `errors` so it does not re-suggest a spent fix. Escalate the CONTEXT, not the frequency: if the
   SAME error recurs, step up what you hand `review` (from the FATAL block alone → the whole offending
   dictionary → the full case). Only AFTER the ~3-attempt budget is spent do you STOP and hand off — and the
   hand-off is **structured**, not a shrug: report status `failed` (repair outcome `blocked`), the trajectory table
   (each attempt, the
   change, the result), the current case state, your single best remaining hypothesis, and the *specific*
   guidance you need. That structured "I tried A/B/C, here's where I'm stuck, here's what I think" is the
   student→professor moment — it is what lets the cosolver (or a human review comment) act, instead of restarting.
   Never escalate to a physics change to force a pass.

## CONSULT FoamAgent `review` FIRST-CLASS — the OpenFOAM RAG is your professor, not a last resort
The running FoamAgent MCP (`:7860`) carries the whole OpenFOAM knowledge base (a FAISS RAG over the OF-10
tutorials + its own reviewer brain), and its `review` tool is **exactly** built for the crash-class errors this
system hits (missing/misplaced keyword, cyclic/AMI mismatch, undefined FO entry, divergence). Treat it as a
**first-class repair step from attempt 1**, run in parallel with the tutorial-grep — NOT something you reach for
only after 2 wasted resubmits. Like a grad student, you try with your own skills AND ask the knowledge base
early; you do NOT burn 5–6 blind resubmits first (same `interpolationScheme`-undefined FATAL
re-submitted ~7 min before anyone asked). **Give it the full context the user asked for: the problem statement,
the complete case, and the exact error** — that is what makes its fix precise, not generic.

**The order (the one rule; your prompt and the other skills point here):** on a case FoamAgent authored, call
`review` with the full trio at the first failure, before your first fix, and check its `analysis` against the FATAL
table below and the tutorial grep. On any other case (copied, adapted, mesh-first), `review` cannot see the files:
the table, then the general recovery method. A human review comment is applied by you first (your prompt's REVISION
block); `review` follows only if your change then fails.

**How `review`/`apply_fixes` actually work here (the mechanics — get these right or the call silently no-ops):**
- Both operate on a `case_dir` **inside the FoamAgent container** (`/home/openfoam/Foam-Agent/src/runs/<case>`),
  read via its own FS. There is **no bind mount and no file-push channel** — the ONLY case that is in-container
  is one **FoamAgent itself authored** (via `foam_agent_input_writer`). So `review`/`apply_fixes` are available
  **iff this case was FoamAgent-authored**; capture that in-container path from `input_writer`'s returned
  `case_dir` and reuse it. (Copied-baseline / mesh-first cases are NOT in the container — for those, use the
  tutorial-grep method above and your skills; do not claim to "sync the case in", there is no such channel.)
- Like every FoamAgent tool, both take their arguments inside one `request` object:
  `{"request": {"case_dir": …, "errors": […], "user_requirement": …}}` for `review`;
  `{"request": {"case_dir": …, "error_logs": […], "review_analysis": …, "user_requirement": …}}` for `apply_fixes`.
- `foam_agent_review(case_dir=<in-container path>, errors=[…], user_requirement=<full problem statement>)`
  reads **every** foamfile in `case_dir`, RAG-retrieves matching OF-10 tutorials, and returns an **`analysis`
  text**. Pack `errors` with the real evidence from the cluster — the **FATAL block**, `tail -n 60 log.<solver>`,
  `log.checkMesh`/`log.blockMesh` tails, the `slurm-<id>.out` tail, PLUS a one-line human symptom
  (`"diverged: p nan at t=0.3"` / `"ran clean but QoI ≈ 0 — suspect wrong patch integrated"`). Pack
  `user_requirement` with the **complete problem statement** (geometry + physics + solver + BCs + operating
  point + the QoI target) — this grounds the fix in what you are actually solving.
- **`analysis` is TEXT you can read.** Apply the in-place element fix it names to the case **on the cluster**
  yourself (via the hpc file tools) — that is how FoamAgent's fix reaches the real run.
- `foam_agent_apply_fixes(case_dir, error_logs, review_analysis, user_requirement)` LLM-rewrites the
  **in-container** copy in place. It returns only file **paths, not contents**, and there is no read-back
  channel — so it is **not** the delivery mechanism for a run on the cluster; its value is to **advance
  FoamAgent's own copy** so a *next* `review` in the loop sees an evolved state and converges. Call it to keep
  the loop coherent; deliver the fix to the cluster from `review`'s text. (To make `apply_fixes`' bytes flow
  straight to the cluster would need `foamagent` relaunched with a shared `-v …/runs` volume — an infra change,
  not this skill.)

**The guardrail (non-negotiable):** a FoamAgent suggestion is a HINT, not an auto-apply. It MUST obey THE ONE
DISCIPLINE above — apply ONLY the in-place element fix (placement / syntax / missing sibling), NEVER a physics
swap it proposes to "make it run", and re-verify `gate.sh operatingpoint` + `qoicheck` after. Cite that review
was consulted and which element you changed. review is for run FAILURES (crashes) — it will NOT catch a
converged-but-wrong Cf; that stays the judge's reference-comparison job.

## LEAVE THE PROOF — `foamagent_repair.json` (this is ENFORCED, not optional)
A gate cannot watch you call `review` at runtime, so the consult is enforced by the ARTIFACT it must leave behind.
As you run the loop, maintain **`<case_dir>/foamagent_repair.json`** — and you may **NOT** hand back a
`blocked`/`failed` solve until **`gate.sh repaircheck <case_dir> [manifest.json]` PASSes** (the worker self-runs it
before escalating; the cfd_judge re-runs it on every blocked/failed hand-off). A confirmed clean success (solver
log ends `End`, no FATAL) needs no record — the gate detects that and passes. Schema:
```json
{
  "provenance": "foamagent-authored" | "not-authored",   // MODE B/C = authored; MODE A (adapt a base) = not-authored
  "consulted": true,                                       // did you actually call foam_agent_review?
  "tool": "foam_agent_review",
  "case_dir_incontainer": "/home/openfoam/Foam-Agent/src/runs/<case>",
  "trio": { "user_requirement": true, "errors": true, "case_dir": true },  // all three fed to review
  "attempts": [ {"n":1,"hypothesis":"...","change":"...","result":"..."} , ... ],   // the trajectory (>=1)
  "outcome": "resolved" | "blocked",
  "fallback_method": "tutorial-grep + cfd-error-triage",   // REQUIRED only when provenance=not-authored
  "best_hypothesis": "...",   // REQUIRED when outcome=blocked (the structured escalation)
  "guidance_needed": "...",   // REQUIRED when outcome=blocked
  "lessons": [ {"error":"<the FATAL/symptom>","root_cause":"<why>","fix":"<the element fix>","source":"foam_agent_review|tutorial-grep"} ]  // the CAPTURED learning (see below)
}
```
`repaircheck` FAILs if: the solve isn't a clean success and there is no record; or (authored) `consulted!=true`,
the trio is incomplete, or `attempts` is empty; or (not-authored) no `fallback_method`/attempts; or `outcome=blocked`
without `best_hypothesis`+`guidance_needed`. For a **not-authored** (MODE A) case review can't see, that is EXPECTED
— record the real tutorial-grep fallback instead of faking a FoamAgent consult; the gate is provenance-aware and
will not force a fake.

## CAPTURE THE LEARNINGS — a good student keeps a lab notebook
Every fix you made IS a learning; do not throw it away when the run ends. This is the "how were the errors and
what fixed them" record.
1. **Distill, as you go, into `lessons[]`** of `foamagent_repair.json`: one entry per distinct failure —
   `{error (the FATAL/symptom), root_cause (WHY it happened), fix (the in-place element you changed), source
   (foam_agent_review / tutorial-grep)}`. This turns the raw `attempts[]` trajectory into reusable knowledge.
2. **Surface a Fix-Log in your report AND the run manifest** (`cfd-run-manifest`): a short human-readable
   "what it took" — `error → root cause → fix (source)`, plus the net (`N fixes over M attempts, K FoamAgent
   consults`). This is what lets the human see the effort behind a result and what a `blocked` hand-off is really
   stuck on — and it travels with the deliverable, so the analyst can note it in the write-up.
3. **Durable cross-run learning is HUMAN-GATED — never auto-mutate a skill.** A genuinely NEW, GENERAL
   error→fix pattern is a *candidate* to propose into this skill's FATAL→fix table; a case-specific gotcha is a
   *candidate* for a `cfd-examples` fixture ("re-verify, not answer-key"). Propose it in your report; the human /
   cosolver decides what gets promoted. The per-run capture (steps 1–2) is automatic; promoting it into the
   shared skills is a reviewed step, so a wrong lesson never silently poisons future runs.

## FATAL -> fix table (the errors this system actually hits)
| symptom / message | root cause | the in-place fix (never a physics swap) |
|---|---|---|
| `Unknown fvModel type meanVelocityForce` | it is an fvConstraint, not an fvModel/fvOption | move the block to `system/fvConstraints` (`type meanVelocityForce; selectionMode all; Ubar (U 0 0);`) |
| flow runs but `|U| ≪ Ubar` (operatingpoint FAIL) | the driving constraint is absent/inactive (or was swapped for a guessed body force) | restore `meanVelocityForce` in `fvConstraints`; do NOT hand-tune a `semiImplicitSource` |
| `keyword <x> is undefined in dictionary` | a required sibling entry is missing | grep tutorials for the block; add the missing entry — do not delete the feature |
| pressure equation singular / `solution singularity` on a closed (all-cyclic/wall) incompressible case | no pressure reference | set `pRefCell 0; pRefValue 0;` in `fvSolution` SIMPLE/PISO |
| `Cannot find patchField ... cyclic` / cyclic AMI mismatch (periodic hill, ducts) | cyclic patch pair not matched (neighbourPatch, face count, transform) | repair the cyclic pair in `constant/polyMesh/boundary` (matching `neighbourPatch`, same nFaces, correct `transform`); re-`checkMesh` |
| `distance between ... is 2*Lx` / `distance between patch centers is <≈2×domain>` (streamwise-cyclic acquired mesh) | wrong `separation` **SIGN** on the cyclic patches (OF-2.3.x→OF-10 repair) | **FLIP the separation sign** (inlet `-Lx`, outlet `+Lx`) with `transformType translational` in `constant/polyMesh/boundary`; re-`checkMesh`. ⛔ Do NOT crank `matchTolerance` (it MASKS the mismatch) and NEVER rebuild/replace a trusted acquired mesh to dodge this — it is an IN-PLACE repair (see `../cfd-initial-mesh` §6b; the failure was churning matchTolerance then building a flat box) |
| `nan`/`inf` residuals, divergence, FPE (continuity errors exploding) | **CHECK THE MESH FIRST — via Tier-1 topology + non-orth/skew, NOT aspect ratio** (a clean-topology high-AR mesh converges); THEN CFL/relaxation/BC | **FIRST `gate.sh meshcheck <case>`** and act on a **MESHTOPO / MESHNONORTH / MESHSKEW FAIL** (negative/zero volumes, inside-out pyramids, non-closed cells, non-orthogonality > 85°, skewness > 20) — those are a real defect NO numerics change fixes → re-convert thin-spanwise from the source grid (for NACA 0012: `cfd-examples/cases/naca0012/`). A high **`Max aspect ratio` alone is a WARN, NOT the cause** (proven CFL3D-validated NACA & periodic-hill meshes report AR ~3e7 and converge — see the Rules note) — do NOT rebuild the mesh on it. If meshcheck's Tier-1/non-orth/skew are CLEAN: reduce `deltaT`/relaxation, add `potentialFoam` init, verify BCs; never "restart and hope", never swap the turbulence model to force a pass |
| `Trying to use the dummy Pstream library` | the site's MPI setup did not take effect: an `env_lines` line is missing from the job script, or a cause the row's `env_lines_note` names (e.g. a personal `prefs.sh`) | write the active site's `env_lines` verbatim and in order before the solver (`cfd-hpc-site` → `HPC_SITES.md`); if they were already there, check what `env_lines_note` names and ask |
| `decomposePar` error / rank-count mismatch | the decomposition and the launcher disagree | make `numberOfSubdomains` == the launcher's N (`-n`/`-np`) == `--ntasks` — one number, three places |
| `FOAM FATAL ... Unable to set reference cell for field p` | a closed/periodic domain has no fixed-pressure boundary, so the pressure level is undetermined | add `pRefCell 0; pRefValue 0;` to the `SIMPLE` sub-dict of `fvSolution` |
| `FOAM FATAL ... unknown not found in table` on a cyclic `transform` | an acquired pre-OF-10 mesh's cyclic patches need repair | `transformType translational` + a `separation` vector in `constant/polyMesh/boundary` (`cfd-initial-mesh`) |
| segfault / `MPI_Abort` right after "Create mesh" or field reading | a periodic case with no driving force, or a degenerate self-built mesh | add the driving constraint (`cfd-case-setup`) and/or use the acquired validated mesh rather than `blockMesh` |
| residuals blow up / `nan` with a sound mesh | boundary conditions, relaxation, or the time step / Courant number | inspect BCs and `fvSolution` relaxation before touching anything else — **check the mesh first if it is self-built** |
| `TIMEOUT` | the wall limit was shorter than the solve | raise `-t`, and move off the `dry_run` queue if the run needs longer than that queue allows |
| `checkMesh` fails (non-orthogonality, negative volumes) | mesh quality | add `nNonOrthogonalCorrectors`; fix the mesh generation — never proceed on a broken mesh |
| turbulence field missing (`nut`,`k`,`epsilon`,`omega`,`nuTilda`) for the chosen model | model needs those `0/` fields + BCs | add the required `0/` fields with correct wall BCs for THIS model (do not switch turbulence models to avoid it) |
| function-object library not loaded (`wallShearStress`, `yPlus`) | lib not requested | add `libs ("libfieldFunctionObjects.so");` / quote the FO libs in `controlDict.functions` |
| `keyword interpolationScheme is undefined` in a `surfaces`/`sampledSurface` FO | OF-10 requires `interpolationScheme` in the `surfaces` FO even when `interpolate false` | add `interpolationScheme cell;` to the FO block (the `cfd-case-setup` A6.1 block has it — copy it exactly, do not hand-write the FO) |
| error NOT in this table | no known fix | the general recovery method; on a case FoamAgent authored, the `review` you called first (§CONSULT's order) with the FATAL block + offending-dict text; apply ONLY the in-place element fix it names, then re-verify `operatingpoint` — never auto-apply a physics change |

## Rules
- **The repair budget: one count, across every session.** Each resubmit follows one named fix: name the root cause,
  change that line, and read the changed line back off the cluster
  (`hpc_slurm_command("grep -n '<key>' <case>/system/<file>")`) before you submit; an unchanged line, or a fix you
  cannot name, is a blind retry and is not submitted. At most 3 distinct hypotheses, counted cumulatively from
  `attempts` in `foamagent_repair.json`, so a takeover continues the count. At 3 cumulative distinct attempts
  without success, STOP: no fourth; return `failed` with the trajectory (attempt, change, result), the case's state,
  your best remaining hypothesis and the guidance you need. Separately, at most 3 full-solve submissions per case (a CFL or
  relaxation retry is one; a re-dry-run is not, but its fix counts as a hypothesis), and a Slurm array is one
  submission: never re-fire a whole array for one task's FATAL. Whichever limit comes first stops the loop.
- **On DIVERGENCE, diagnose the MESH before the numerics — but via the RIGHT signal.** A
  `nan`/`inf`/FPE with continuity errors exploding can be a **genuinely degenerate mesh**, so run
  **`gate.sh meshcheck <case>` FIRST** — and act on its **Tier-1 topology + non-orthogonality + skewness** rows
  (negative/zero volumes, inside-out pyramids, non-closed cells, non-orth > 85°, skew > 20): those are real
  defects no scheme/relaxation/model change can rescue → re-convert thin-spanwise from the source grid (for
  NACA 0012: `cfd-examples/cases/naca0012/`). **Aspect ratio is NOT that signal and is NOT a hard-fail:** the proven CFL3D-validated NACA mesh
  (AR = 2.64e7) and periodic-hill meshes (AR ~3e7) report the same extreme AR and converge cleanly, and
  checkMesh's AR already excludes the empty/spanwise direction — so an extreme `Max aspect ratio` with clean
  Tier-1/non-orth is a resolved-BL or far-field cell, not a defect. burned **6 attempts** on
  potentialFoam → relaxation → model-swaps: the waste was churning **numerics** without first reading the mesh's
  Tier-1/non-orth verdict — NOT that "AR 2.99e7" was itself the cause (a same-AR proven mesh converges). So:
  read the mesh mechanically first, fix a Tier-1/non-orth/skew FAIL by re-acquiring the mesh, and only if those
  are clean pursue `deltaT`/relaxation/`potentialFoam`/BCs — never blind-retry, never a physics swap.
- **Never substitute a physics mechanism to clear an error.** meanVelocityForce ≠ semiImplicitSource;
  **a different turbulence model to make a divergent case run = a physics swap (SA→kωSST is NOT a fix, it answers
  a different question)**; a coarser/altered mesh to dodge checkMesh ≠ a valid mesh. If the intended physics
  genuinely cannot run, report that — do not silently solve a different problem.
- **A clean run is not a correct run.** After any fix, re-verify the operating point and QoI sanity
  (`gate.sh operatingpoint`, `cfd-postprocess-lib qoicheck`) — the wrong run "converged."
- **Ground fixes in the tutorials, not memory.** Spelling/placement of OF elements varies by version; the
  grep-the-tutorials method is authoritative. Cite the tutorial path you copied from in your report.
- **Honest hand-off.** If you exhaust bounded retries, return the FATAL tail + the elements you changed +
  why it still fails — the cosolver re-delegates or reports the gap. Never fake a pass.

## Root-cause confidence calibration (no more serial 90%-confidence flip-flops)
A root-cause CLAIM must name the cheap discriminating test that would FALSIFY it, and confidence is
capped at ~60% until that test has actually run. Observed anti-pattern: five mutually-exclusive root
causes asserted at 90–95% confidence within 5.5 hours, each "proceed"-triggering, every actual advance
coming from an externally-supplied discriminating check. The number carries information only AFTER the
falsification test; before it, say "leading hypothesis (untested)".

---
name: cfd-plan
description: >
  The CFD Architect's spine: turn a delegated CFD task into ONE grounded, machine-readable plan
  (a `plan` + `acceptance` block in run_manifest.json) that guides the cfd_worker before any compute.
  Runs the ordered planning workflow — environment recon, MODE classification (A adapt / B create-on-mesh /
  C build), provided-vs-needed inventory, then the senior design layer (regime + modeling strategy, expected
  answer, numerical game plan, like-with-like measurement protocol, anticipated failure modes, sizing +
  deliverable) — and pre-declares the acceptance criteria the judge later recomputes against. Every entry is
  grounded (probed / cited) or flagged must_verify/must_ask; the architect never authors a case or runs a solve.
triggers: ["/cfd-plan", "plan the run", "architect the case", "produce the plan", "pre-flight the task", "what's the plan", "before we run"]
version: 1.0.0
---

# cfd-plan — the architect's ordered planning workflow → the plan in run_manifest.json

## The one rule
Emit a plan whose every load-bearing entry is either **grounded** (a probe command in `verified_by`, a cited
reference/library entry) or explicitly **flagged** (`must_verify` / `must_ask`). Never fabricate a site fact or
a physics anchor. A `must_ask` that pauses the run beats a confident wrong number that "runs."

## Ordered workflow (do in order; each step fills a plan block, using the named skill)

1. **Normalize the task.** Extract the physical spec VERBATIM (geometry, operating point, models requested, QoI,
   reference, deliverable) directly here — record it AS THE TASK PHRASED IT, never your own mapping/interpretation
   (mapping a model name / picking a reference is later, grounded work — not this step). Record the task text
   verbatim. Ambiguous on a load-bearing item → note it for `must_ask`. → `plan.request_summary`,
   `plan.task_verbatim`. If the task names its team (who leads, who does which part, the human owners, how to
   approach the work, or points where someone must approve before it goes on), record that part verbatim too, with
   each approval point, its owner and the step it guards → `plan.team`, each approval with an id (A1, A2, ...): the
   lead stops before that step until the owner's go-ahead and records it with `campaign_lib.py record-approval`
   (approvals.json, outside the manifest). If an official scorer, a benchmark's split or a hidden test judges the
   result, record `plan.evaluation_protocol` (skill `benchmark-evaluation` §1) and plan anchoring the scorer (§2)
   as a step before any campaign or model step. (This is the architect's only intake step; authoring the OpenFOAM
   case from the spec is the worker's `cfd-requirements`/`cfd-foamagent` job, not the architect's.)
2. **Environment & service recon** (skill `cfd-site-recon`). Probe the ACTIVE site + services; never reason
   them. → `plan.environment`.
3. **MODE classification.** Keyed on what is PROVIDED (a path you verified with `ls`), not the case name:
   ```
   base case provided (dir with system/ constant/ 0/ + Allrun/mesh)   -> MODE A (adapt)
   elif mesh provided AND reference provided                          -> MODE B (create on given mesh)
   else                                                               -> MODE C (build mesh + case)
   ```
   MODE A only: grade the nearest validated case (skill `cfd-case-knowledge`) → `match_level` + `deltas_to_apply`.
   → `plan.mode`, `plan.case_selection`.
4. **Provided-vs-needed inventory.** For each of {mesh, reference DNS/LES/exp, custom code, formats, plots},
   tag `provided-at-<path>` / `must-acquire` / `must-ask`. Enumerate silently-inherited defaults that could
   change physics. → `plan.inventory`.
5. **Regime + modeling strategy** (skill `cfd-physics-modeling`). Re/Ma/Pr; steady/unsteady; incompressible
   (Ma<0.3)/compressible; wall-resolved (y+≈1)/wall-functions (y+ 30-300); turbulence family matched to the
   physics AND the reference, with its known limitation stated. State how the task's Re is defined: which velocity
   (and where and how the run measures it), which length, which ν (`Re_definition`), and the size of the domain the
   mesh must fill, from the geometry (`domain_volume_m3`; a 2D case: its area, `domain_area_m2`, whatever the span).
   The worker passes them to the gates that compare them (`operatingpoint --re --uref --lref`, `meshcheck
   --domain-volume` or `--domain-area`): a case at the wrong Re, or a mesh filling part of the domain, otherwise
   passes every other check. → `plan.physics_and_modeling`.
6. **Expected answer** (the literature review + skill `cfd-case-knowledge`). The grounded, cited ballpark +
   qualitative behavior; or "exploratory" if none is groundable. **FIRST read the literature review** the lead
   gave you (`literature/review.md`, the `literature_agent`'s report): its cited expected values, reported
   improvements and settings ARE your grounded anchors — carry them into `plan.expected_behavior` WITH their
   citation + convention (never strip the convention — that is the wrong-ruler trap). For anything the review
   leaves open, or if there is no review, ground from `cfd-case-knowledge` / your own knowledge or mark
   `must_verify` / `must_ask` — never a recalled number: each anchor names its `source`, or carries
   `"must_verify": true` (plancheck PLANEXPECT FAILs an anchor with neither). You do NOT run the literature search yourself; that is the `literature_agent`'s job. → `plan.expected_behavior`.
7. **Numerical game plan** (skill `cfd-physics-modeling`). Relaxation, schemes, init, ramp, Courant;
   convergence targets (residual floor AND QoI plateau <2% over ≥5 samples); iteration-budget estimate;
   pre-warn the known-hard part. **Mesh plan** (skill `cfd-mesh-independence`, the workflow every CFD task
   follows): the source class (supplied / trusted / recreated from cited mesh statistics / built from scratch);
   the refinement study for anything not trusted (ratio ≥ 1.3 per direction, starting resolutions); the
   tolerance = min(2%, the improvement to be claimed / 10); the quantities tracked on every mesh (the optimized
   quantity, when there is one, AND a physical QoI); and the rule that the coarser mesh of the passing pair
   becomes the ONE production mesh every later run uses, with the final result run once on the finer mesh (a
   trusted mesh's spot-check records a finer mesh too; only a waived spot-check leaves no finer mesh and no final
   check).
   → `plan.numerics_strategy`.
8. **Measurement + like-with-like protocol.** Per QoI: patch/line, method, normalization, matched to the
   reference's DEFINITION and Re/Ma. → the per-entry fields of the top-level `acceptance` array.
9. **Anticipated failure modes** (skill `cfd-case-knowledge`). This case's likely gotchas + the fix, cited. →
   `plan.known_risks`.
10. **Sizing + deliverable spec.** cells/ranks(~10k/rank)/wall-time/queue (per kind of job, in the order of
    `HPC_SITES.md` rule 2); the exact plots/format/comparison/conclusion. → `plan.sizing`, `plan.deliverable_spec`.
11. **Assemble steps + acceptance criteria, then EMIT + SELF-GATE (do not skip).** Size each step so the
    lead can hand it to workers as tasks of about 20–60 minutes (with its expected outputs and success criteria):
    split a larger one,
    and end a step that launches cluster runs at its submission, unless the runs end inside a task's time box
    (about an hour; the long waiting is the cluster's, not an agent's).
    Steps and approval points the task text gives are kept, in order; split any that is too big into smaller
    steps inside it. A task step that says to check something before going on is the lead's own check, not an
    approval point, unless the task asks to show or ask the person. Write the plan into
    `run_manifest.json` (skill `cfd-run-manifest`) using the **EXACT schema keys below** — put site facts at
    `plan.environment.{site,launcher,scratch,verified_by}`, model/wall at
    `plan.physics_and_modeling.{turbulence,wall_treatment}`, and the acceptance criteria in the top-level
    `acceptance` array. **Do NOT nest these under improvised sub-objects** (e.g. a `regime` blob) — the content
    being "there somewhere" is not enough; `plancheck` reads the exact keys and FAILs otherwise (the schema-drift bug: env/physics were nested and `acceptance` was left empty → plancheck FAILed 3/6 yet the
    plan was handed off anyway). **The `acceptance` array is MANDATORY and must be non-empty** — it is what the
    judge recomputes against; a plan with no acceptance criteria is useless.
    Then run `slurm_command("bash <STUDY_ROOT>/tools/gate.sh plancheck <STUDY_ROOT>/run_manifest.json")` (the gate
    you staged, `plan.environment.tools.gate_sh`) and **iterate until it is ALL-PASS.** You may
    NOT return `plan_ready` while any `plancheck` row FAILs — fix the exact FAILing block and re-run. Return
    `plan_ready` + the manifest path ONLY when plancheck is all-PASS; return `NEEDS_INFO` (and do NOT hand off)
    if `must_ask` is non-empty. A step budget or return-by time reached first → return `plan_partial` (what is
    done, what remains); the lead delegates the rest.

## The plan schema (a `plan` block + a top-level `acceptance` array in run_manifest.json)
```
// The fills below use a periodic-hill Re=5600 case to show HOW each key is populated — REPLACE every
// value for your actual case. The "answer" fields (expected_behavior / acceptance) must be grounded +
// cited per THIS case, never copied from this example; input fields (Re, model, mesh) are per-case too.
"plan": {
  "mode": "A | B | C",
  "request_summary": "...",
  "task_verbatim": "...",                       // the delegated text, unaltered
  "skills_required": ["cfd-case-setup", "cfd-convergence", "cfd_analyst:cfd-reference-data"],  // PLANSKILLS
  "team": {"verbatim": "...",                  // only when the task names its team (step 1)
     "approvals": [{"id": "A1", "point": "...", "owner": "@...", "before_step": "BUILD"}] },  // go-aheads: approvals.json
  "evaluation_protocol": {"scorer": "official", "metric": "...", "anchors": [], "test_axis": {}},  // benchmark only
  "environment": {                              // job 1 — READ, never reasoned (cfd-site-recon)
     "site": "<the row key>", "backend": "sfapi|ssh", "launcher": "<the row's template, e.g. srun -n {n} {solver} -parallel>",
     "scratch": "...", "account": "...", "partition": "...", "of_source": "...",
     "study_root": "<absolute STUDY_ROOT>",                                    // TOOLS reads tools/ under it
     "tools": {"gate_sh": "<STUDY_ROOT>/tools/gate.sh", "postprocess_lib": "...", "campaign_lib": "...",
               "tuning_lib": "...", "ml_lib": "...", "case_lib": "<STUDY_ROOT>/tools/case_lib.py",
               "reference": {"<name>": "<STUDY_ROOT>/tools/reference/<file>"}},
     // "foreground_justification": "<why>",  add ONLY for a login-node run that is not a solve (PLANEXEC's escape)
     "services_up": {"foamagent": true, "litellm": true},
     "verified_by": ["hpc_user_info", "ls $SCRATCH", "POST :7860/mcp -> 200"] },
  "case_selection": {                           // MODE A only (cfd-case-knowledge)
     "nearest_validated_case": "periodic-hill-Re5600",
     "match_level": "high|medium|low|none", "use_scope": "...",
     "deltas_to_apply": ["change SA production term per issue", "..."] },
  "inventory": {                                // job 3
     "provided":  [{"item":"mesh","at":"<path>"}, {"item":"reference","at":"<path>","cite":"XiaoDNS Re5600"}],
     "must_acquire": [{"item":"...","source":"..."}],
     "defaulted_inherited": [{"entry":"fvSchemes:div default","value":"...","risk":"..."}],
     "must_ask": [] },
  "physics_and_modeling": {                     // job 5 (cfd-physics-modeling)
     "Re": 5600, "Ma": 0.0, "Pr": null, "regime": "steady incompressible, separated",
     "Re_definition": {"velocity": "bulk velocity through the crest plane, measured by the case's crestUb function object",
                       "length_m": 1.0, "nu_m2s": 1.785714e-4, "source": "the reference's definition (Re_H = u_b H / nu)"},
     "domain_volume_m3": "<3D: the fluid volume of the geometry, from its definition>",
     "domain_area_m2": "<2D: the fluid area of the geometry, from its definition (no span)>",
     "wall_treatment": "resolved (y+~1)", "turbulence": "kEpsilon",
     "model_rationale": "matches the reference setup; how it over- or under-predicts is a finding to report, not an expectation",
     "grounded_by": "reference setup + cfd-examples/cases/periodic_hill_re5600_sa/README.md" },
  "expected_behavior": {                        // job 6 (cfd-case-knowledge) — GROUNDED or "exploratory"
     // 'expected' is a GROUNDED value from cfd-case-knowledge (cited + re-verified), NEVER a guessed number;
     // omit the anchor entirely if no groundable value exists (set exploratory:true).
     "anchors": [{"quantity":"<the run's QoI>","expected":"<grounded value from cfd-case-knowledge>","source":"<cited reference + [[...]]>"}],
     // an anchor with no citable source: "must_verify": true in place of "source" (PLANEXPECT FAILs neither)
     "qualitative": "separation off the hill crest; recovery toward outlet",
     "exploratory": false },
  "numerics_strategy": {                        // job 7 (cfd-physics-modeling)
     "init": "potentialFoam", "schemes": "bounded Gauss linearUpwind grad(U)", 
     "relaxation": {"U":0.5,"p":0.3,"turb":0.5}, "ramp": "first-order 500 it -> second-order",
     "convergence_target": "residuals >=3 orders AND QoI drift <2% over >=5 samples",
     "iteration_budget": "~3000-5000",
     "mesh_plan": {"source_class": "supplied | trusted | recreated-from-literature | built",
                   "refinement_study": true, "ratio_per_direction": 1.4, "tolerance_pct": 2.0,
                   "tracked_quantities": ["<optimized quantity, if any>", "<physical QoI>"],   // binding NAMES: the mesh
                   // levels' qoi keys and, for the optimized one, the contract's objective.quantity and its definition
                   "production_rule": "coarser mesh of the passing pair; final result once on the finer mesh (none only when a trusted mesh's spot-check is waived)"},
     "divergence_warning": "cold start of a high-Re separated flow: FPE risk -> potentialFoam init + bounded schemes + low relax" },
  "known_risks": [                              // job 9 (cfd-case-knowledge) — cited
     {"risk":"Cf normalized by a nominal velocity, not the measured U_ref","trigger":"inlet freestream != 1 (precursor inflow)",
      "mitigation":"normalize Cf and Cp by U_ref measured at x/H=-4","source":"casebook: Measurement"} ],
  "sizing": {"cells_estimate": 80000, "ranks": 8, "wall_time": "00:30:00", "queue": "shared"},   // job 10
  "deliverable_spec": {                         // job 10
     "plots": ["Cf(x/H) SA+kEps vs DNS","Cp(x/H)"], "format": "png committed to branch",
     "conclusion_tested": "is SA closer to DNS than kEpsilon for this separated flow?" },
  "steps": [                                    // URSA formalizer schema
     {"id":1,"description":"convert/verify mesh","expected_outputs":["constant/polyMesh","checkMesh clean"],
      "success_criteria":["cells~sizing.cells_estimate","0 illegal","named patches present"]} ],
  "preflight_ladder": ["checkMesh","decomposePar","few-timestep smoke run"]
},
"acceptance": [                                 // job 8 — pre-declared; the JUDGE recomputes each
  {"quantity":"<QoI>","patch_or_line":"<where measured>","method":"<e.g. Cf=0 main crossing>",
   "normalization":"<x/H | x/c | y/h>","reference":"<cited reference for THIS Re+geometry>","reference_definition":"<matched to that reference>",
   "Re_Ma_match":"<exact Re/Ma match>","sanity_bounds":["<lo>","<hi>"],"compare":"like-with-like"} ]
```

## Anti-patterns (Do NOT)
- **Do NOT author a case, edit a solver dict, or submit a job** — hand the plan to the worker.
- **Do NOT fabricate** a site fact, expected value, model weakness, risk, or reference definition — ground it
  (probe/cite) or flag `must_verify`/`must_ask`.
- **Do NOT emit an incomplete plan** — `gate.sh plancheck` must PASS (mode set, inventory resolved, acceptance
  criteria declared, environment verified) before you hand off.
- **Do NOT bury a load-bearing unknown** — if a missing input changes the physics or the answer and no oracle
  resolves it, it goes in `must_ask` and you return NEEDS_INFO.

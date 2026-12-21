# CFD worker task catalogue (for the work-breakdown method)

Each family names, per task, the step skills for the brief's `Skills:` line (slash form; name only the ones the task's
steps need), the done-check you run on the outputs, and how it spreads over workers. A task is one family's work for
one case group or one piece, sized to the time box (SKILL.md §1). Architect, analyst, judge: no `Skills:` line; their
prompts open each step's skill.

| Family | Typical tasks | Skills (per task) | Done-check | Parallel shape |
|---|---|---|---|---|
| **A. Case readiness** | A1 check a provided case (adapt a given case, or a given mesh: dictionaries vs the plan, mesh, boundary conditions); A2 build a case from scratch, usually as mesh → authoring → smoke; A3 embed a closure or code change: write, compile and fix, verify on one case | A1 a given case: `/cfd-adapt-case` (`/cfd-code-modify` for an equation change); a given mesh: `/cfd-case-setup /cfd-initial-mesh`. A2 mesh: `/cfd-initial-mesh /cfd-mesh-quality`; authoring and smoke: `/cfd-case-setup` (+ `/cfd-foamagent` only when FoamAgent generates the whole case; `/cfd-requirements` when the physics is under-specified). A3 a closure: `/cfd-custom-turbulence-model`; a viscosity law or source term: `/cfd-code-modify` | `gate.sh case`, `meshcheck`, `yplus` | A1/A2: case lanes, a group of cases each, when the cases differ in geometry or set-up; cases made from one template are one A1 task (the gates over all of them, the template reviewed once, the flagged cases looked at); A3: one lane, sequential |
| **B. Runs** | B1 pre-flight (a few steps on every case); B2 production runs of fixed cases (a baseline, or a fixed-point sweep) as one array, then collect | B1 `/cfd-efficient-parallel /cfd-experiment /hpc-health` (the 1-step dry-run gate is cfd-experiment Step 3; `hpc-health` PREFLIGHT on a site, build or recipe new to the run). B2 submit: `/cfd-experiment /cfd-efficient-parallel`; collect: `/cfd-experiment /cfd-convergence /cfd-postprocess` (its Re-entry section is the collect procedure) | B1: the dry-run's clean `End`, `ofcheck`; B2: `runcheck`, `freshcheck`, `converged` on the named QoI's table, `residualfloor` (`conservation` on a through-flow case), `qoicheck`; a baseline closes BASELINE_DONE with `campaign_lib.py phase-result <STUDY_ROOT> baseline --json '{"producer": "cfd_worker", ...}'` (`objective_<fidelity>` and `solve_s_<fidelity>` per mesh level, `cores_per_case`: what a design consult's `inputs.baseline` copies) | one task submits the array; collection splits by case group only when each case needs judgment. A run task's brief covers its dry run, one fix and the production run; when it limits submissions, say whether the dry run is a job of its own or the first step of the production job (cfd-experiment Step 3 allows both) |
| **C. Verification** | C1 mesh study: the levels as one array, then judge it and choose the production mesh | C1 `/cfd-mesh-independence` | `meshindep`, `meshdepth` | a verification lane per representative case; several in parallel for a suite (each writes its own `mesh.cases.<case>` keys by merge); the last to finish, or one short task after them, closes MESH_SETTLED |
| **D. Campaign** | D1 build the evaluator and pass the anchor check; D2 the screen and its identifiability verdict; D3 each optimizer stretch; D4 the after-stop sequence (`optimizer/drive_report.json` `next`) as one or two tasks; D5 the held-out evaluation, always its own task | D1 `/cfd-evaluator-build /cfd-campaign-lib`; D2–D5 `/cfd-tuning-lib /cfd-campaign-lib` (the tuning library's USAGE.md) | anchor PASS, `campaigncheck` (`--running` during a stretch) | one campaign lane, strictly sequential (one batch in flight per study) |
| **E. Scoring** | E1 extract QoIs and compare with a reference the study holds (fetching one is the analyst's); E2 official-metric scores and the format check | E1 `/cfd-postprocess /cfd-postprocess-lib`; E2 `/benchmark-evaluation` | `qoicheck`, `refcheck`, EVALANCHOR | E1 by case group; E2 one task |
| **F. Diagnosis** | F1 triage a failed job; F2 investigate a campaign-health WARN (rising failures, a bound active) | F1 `/cfd-error-triage` (a job that never reached the solver: `/hpc-health`); F2 `/cfd-campaign-lib /cfd-error-triage` | `repaircheck` | a triage lane, one task per distinct failure |
| **G. Handoffs** | G1 prepare a dataset or files another session needs (e.g. the ML agent) | G1 `/cfd-ml-lib` for an ML dataset; the hand-off file format is in `cfd-study-record` (listed-only: the worker opens it, a slash name does not inject it) | the agreed file format | one task |

Campaign health during a stretch is a read you do yourself (`gate.sh campaigncheck <manifest> --running`); it
becomes a worker task (F2) only when a warning needs investigating.

## Compositions for the common task shapes

| Shape | Composition | Workers |
|---|---|---|
| Provided cases, then a campaign | A1 by case group + B1 → C1 on representative case(s) → B2 baseline → campaign lane D1 → D2 → D3 … → D4 → E2; F as needed | wide first (3–5 case lanes), then one campaign lane |
| Build the cases, then a campaign | A2 per case (2–3 tasks each) → C1 per case → B2 → campaign lane | wide (up to 8) while building, then one |
| One complex case, no campaign | A2 (mesh → setup) → B1 → C1 (long levels: submit, then collect) → B2 (long run: submit, then collect) → E1 | one lane, a triage lane if needed |
| One case, then a fixed sweep | A1 or A2 → C1 → B2 sweep as one array → E1 | one lane |
| CFD + ML | case lanes as above → G1 → handoff to the ML agent (its own session) → A3 if its model must run in the solver → B2 a-posteriori runs → E1 | one to three |
| A new closure or code change | the A3 chain before any campaign | one lane |

## Worked example: provided cases, then a calibration campaign

The task gives many validated cases in a folder on the cluster and asks to calibrate a model's coefficients with an
initial space-filling design and an optimizer.

- Wave 1: A1. Cases that differ in geometry or set-up: case lanes w1–w4, a group each (review dictionaries,
  boundary conditions and mesh against the plan; `gate.sh case`, `meshcheck`). Cases from one template: one task.
- Wave 2 (needs the reviewed cases, so not in wave 1): w5 B1 submits one pre-flight array over every case, waits if
  it fits the box, and checks the logs; beside it, C1 on the representative case(s) the plan names (one verification
  lane each, on its own mesh copies); C1 closes MESH_SETTLED.
- Wave 3, w5: B2 runs the baseline as one array on the production mesh; collect and compare (E1); it closes
  BASELINE_DONE by writing `phases/baseline_result.json` (`campaign_lib.py phase-result`, the B2 row), which you
  read before you advance STATE.
- Then the campaign lane only (w6): D1 → D2 (the screen; often handed off and collected later) → D3 stretches →
  D4 → E2. Each stretch longer than the box is handed off; you read its report once its job has ended and act on
  its WARN rows before the next.
- Failures at any point: a triage task in the triage lane, beside the wave it came from.

# CASEBOOK — search this when something is wrong

**Search it, don't read it.** This file is not loaded into anyone's context and is not meant to be. When an
observation contradicts your expectation, grep for what you actually SEE:

```bash
grep -i -B1 -A3 '<what you see>' CASEBOOK.md
```

Search with your own words for what you observed. No example symptoms are listed here on purpose: any
symptom spelled out in these instructions would match itself ahead of the entry that answers it.

Each entry is three lines:

```
SYMPTOM   what you OBSERVE — the searchable part, in the words you would type
CAUSE     the mechanism
CHECK     the deterministic test that confirms or rules it out
```

The SYMPTOM line is written as the observation, not as our name for the problem — you search for what the
terminal printed, not for the diagnosis, because you do not yet know the diagnosis.

## The lifecycle — why this file does not grow forever

```
seen once   ->  an entry here
seen twice  ->  it becomes a deterministic CHECK, and the entry points at that check instead
```

A recurring failure does not belong in prose. `PLANEXEC`, `campaigncheck`, `qoicheck` and the conditional
cleanup are all graduated entries. **If you are adding a second entry for the same mechanism, write the check
instead.**

The general skills carry the RULE and the mechanism. They do not carry case numbers — those live here, as
provenance. A rule you cannot find a reason for is in this file.

---

## Measurement — the ruler itself

```
SYMPTOM   Cf reads NEGATIVE where the flow is clearly attached, or the whole curve has the wrong sign
CAUSE     the raw wall-shear component was used, or the leading minus in -(w·t_hat) was dropped. An
          OpenFOAM wallShearStress field uses the INTO-DOMAIN normal, so the tangential projection must be
          negated.
CHECK     extract via cfd-postprocess-lib, never the raw tau_wx. postprocess_lib selftest covers this.
          (ref #71)

SYMPTOM   a DERIVED Cf has many exactly-zero points (e.g. 206 of 512), or collapses on sloped surfaces
CAUSE     a vertical dU/dy finite difference was used. On a sloped wall the vertical gradient is not the
          wall-normal gradient and goes to ~0.
CHECK     derive_cf_from_meanfield uses the wall-normal gradient on the LOCAL tangent. A large fraction of
          exact zeros is itself the signal — qoicheck flags it.                               (ref #71)

SYMPTOM   the Cf curve is a sawtooth / checkerboard, yet every other check passes
CAUSE     wallShearStress was read from the internalField instead of the wall BOUNDARY patch.
CHECK     qoicheck fails a curve where >30% of interior points are local extrema. Fix the extraction to use
          the wall patch; do not smooth past it.                                             (ref #114)

SYMPTOM   Cf (or Cp) is off by a near-constant factor of a few % everywhere, even where the inflow matches
CAUSE     normalized by a nominal velocity (1.0) while the inflow's freestream is not 1: a precursor-matched
          inlet profile came out at U = 1.031, so every Cf read ~6% high.
CHECK     normalize by the U_ref measured where the experiment measured it (TMR step: centre-channel near
          x/H = -4), in every evaluation of a campaign, not only the baseline.                (ref #243)

SYMPTOM   reattachment is wildly wrong (e.g. 6.97 where 3.47 is right); the plot disagrees with the
          gate-checked CSV
CAUSE     extraction was hand-authored per model, so a sign flip or a non-uniform sampling crept into one
          curve and not the others.
CHECK     one library, called identically for every model AND the reference. A plot that disagrees with its
          own CSV is a BLOCKER, not a rendering nit.                                       (ref #98, #94)

SYMPTOM   a derived reference comes out several times weaker than the RANS, so "model X is best by RMSE"
CAUSE     the derived quantity is RECIPE-sensitive — the answer depends on the stencil/window knob, not the
          physics.
CHECK     recipe_sensitivity sweeps the knob and reports drift. A magnitude-sensitive result means the
          LOCATION is trustworthy and the MAGNITUDE is provisional: do not rank models on it. (ref #117)

SYMPTOM   the reference disagrees with the literature value you expected
CAUSE     the reference file is mislabelled, or is for a different Reynolds number / definition. Published
          references for the same case also legitimately disagree with each other.
CHECK     verify Re AND the quantity definition at ACQUISITION time, record which source was used, and
          compare like with like. Never hardcode a remembered value.                   (ref #94, #100)

SYMPTOM   curves appear in a figure that nobody asked for, or a data column was guessed
CAUSE     the plot globbed a directory or used a hardcoded model list instead of the manifest; a column was
          chosen by position rather than from the dataset's documentation.
CHECK     plot from the manifest's models only. extract_reynolds and derive_cp_from_meanfield REFUSE an
          unverified column rather than guess.                                              (ref #122)

SYMPTOM   a model feature has std == 0, or its min equals its max, across the whole mesh
CAUSE     a difference floored to a positive value inside a clamped expression — the clamp cannot be escaped
          downward, so it pins the feature at the bound. The feature then duplicates the constant column and
          its coefficients become unidentifiable.
CHECK     run the model's own feature statistics and require std > 0 for every feature; require no two
          feature columns to be near-identical. Static half: check_feature_parity.py.
          (ref: mit_closure_challenge x7, 2026-10)

SYMPTOM   the diagnostic and the model disagree, and the diagnostic is the CORRECT one
CAUSE     an expression duplicated between a model and its diagnostic was corrected in only one file. The
          instrument then measures a different quantity than its subject, so the defect is invisible to the
          only tool that could reveal it.
CHECK     one definition, one source. Until they are generated together, check_feature_parity.py asserts
          token-identical expressions.                                   (ref: mit_closure_challenge, 2026-10)
```

## Convergence and operating point

```
SYMPTOM   many resubmissions, the wall limit exhausted, no result
CAUSE     blind retry churn — each attempt "fixed" something that was not the failing input.
CHECK     a repair must change the INPUT that failed. At 3 cumulative distinct attempts without success, stop and ask
          rather than resubmit. Count attempts across takeovers, not per session.      (ref #56, #159)

SYMPTOM   a FATAL went away after the QoI function object was removed
CAUSE     the instrumentation was deleted to escape the error.
CHECK     that is NOT converged — it is "converged with the measurement removed". The QoI must be present
          in the run that is reported.                                                      (ref #56)

SYMPTOM   the run reached endTime and is declared converged, but the QoI is still drifting
CAUSE     a convergence tolerance loose enough to admit real drift, or endTime treated as the verdict.
CHECK     endTime and residual floor are STOP TRIGGERS, not verdicts. Convergence = residual floor AND a
          measured QoI plateau (drift < 2% over the last window).                      (ref #100, #103)

SYMPTOM   everything converges beautifully but the answer is ~10x off
CAUSE     the achieved operating point is not the intended one — e.g. the driving force was missing or
          substituted, so the bulk velocity never reached the intended Ubar.
CHECK     compare the ACHIEVED bulk velocity against the intended Ubar. A numerically perfect solution of
          the wrong problem passes every numerical check.                                   (ref #87)

SYMPTOM   a gate is reported as passing, but there is no verdict file on disk
CAUSE     the gate was claimed, not executed.
CHECK     no verdict.json means the gate did not run. A claim is not a record.          (ref #83, #103)
```

## Execution and HPC

```
SYMPTOM   squeue is empty, sacct is empty, yet results exist on disk
CAUSE     the solve ran in the FOREGROUND, not through sbatch — so no job existed, the allocation was never
          charged, and the agent was blocked babysitting it.
CHECK     manifest environment.launcher; gate row PLANEXEC. Never synchronous compute on a login node.
          (ref #200)

SYMPTOM   FOAM FATAL IO ERROR at line 1, then MPI_ABORT, only in the parallel run
CAUSE     a malformed decomposeParDict (or a cyclic-in-parallel / Pstream fault). A SERIAL dry-run never
          executes decomposePar, so it cannot see any of these.
CHECK     the dry-run must include decomposePar on the real dict.                          (ref #161)

SYMPTOM   fewer cases came back than were submitted, and the shortfall is silent
CAUSE     cases were run one at a time instead of as one job array, and a failure dropped some.
CHECK     one array for N cases; confirm completion from the ARTIFACTS on disk, not from the parent job
          state. A COMPLETED array whose tasks failed looks identical from squeue.      (ref #58, #63)

SYMPTOM   results are physically invalid in a way the numerics do not explain (e.g. zero lift)
CAUSE     a system OpenFOAM module was loaded. Dict syntax and solver behaviour differ between versions.
CHECK     gate.sh ofcheck before submit AND before done; use the site's VERIFIED OF-10 source, never
          `module load openfoam`. Gate row PLANOFVER.                                      (ref #153)

SYMPTOM   a case is presented as done but ran for seconds, or its directory predates the run
CAUSE     a diverged/collapsed run reported as complete, or an earlier case copied and presented as fresh.
CHECK     take wall_time_s from sacct Elapsed, require each case its OWN fresh directory, and gate the
          elapsed time against the physics.                                          (ref #150, #146)

SYMPTOM   a trusted acquired mesh was replaced, and the geometry is now wrong (e.g. a flat box)
CAUSE     a FIXABLE mesh error was churned instead of corrected, and the rebuild lost the geometry.
CHECK     a trusted acquired mesh is LOCKED: correct around it, never regenerate it to dodge an error.
          (ref #103)

SYMPTOM   a compressible solver fails or behaves oddly at low Mach
CAUSE     a compressible solver chosen for an effectively incompressible flow.
CHECK     at M < 0.3, incompressible is the convergent default.                            (ref #139)

SYMPTOM   a wall-treatment mismatch is suspected but cannot be confirmed from the record
CAUSE     the model's RAS variant and wall-function choice were not recorded, so high-Re wall functions on
          a y+<1 mesh is indistinguishable from a correct setup.
CHECK     record ras_model and wall_functions per model in the manifest.                   (ref #173)
```

SYMPTOM   createPatch FATAL "Face N is not an external face of the mesh" while splitting a converted
          Plot3D grid; a wall seems to be missing
CAUSE     the topoSet box sat at an ASSUMED wall coordinate (y = 0) that is an interior plane of this grid;
          the real floor lies lower. The box caught ~17,700 faces, internal ones among them. It was misread as a wall
          "merged" into a block interface, and that warning later kept a run off the trusted grid.
CHECK     read the grid's .nmf for which block faces are walls; find each wall from the mesh; keep boxes
          tight; defaultFaces must end empty.                                       (ref #141, #243)

## Campaigns, search and the record

```
SYMPTOM   every case in a generation reports "failed"
CAUSE     the scorer could not run (commonly a missing dependency), not the solver diverging. A bare
          `except` turned the import error into a failed evaluation.
CHECK     distinguish "score file absent or unparseable" (ERROR — infrastructure) from "the scorer ran and
          reported no usable value" (FAILED — a real evaluation). run_generation refuses to record an
          error row.                                                             (ref: 2026-10, campaign_lib)

SYMPTOM   a case cannot be re-scored because its fields are gone
CAUSE     cleanup deleted the time directories unconditionally after the scorer was run with `|| true`.
CHECK     cleanup must be CONDITIONAL on a non-empty score file. An unscored case keeps its fields and
          exits non-zero so the failure is visible in sacct.                     (ref: 2026-10, campaign_lib)

SYMPTOM   the optimizer behaves as if evaluations it should know about never happened
CAUSE     rows existed only in a per-generation manifest or a report, not in the results DB.
CHECK     EVERY evaluation goes to results_db.jsonl via db_append — anchor, screen, every generation,
          confirmation, held-out, and failures. An evaluation that ran and is not in the DB is a protocol
          violation, not a bookkeeping lapse.                                             (ref #208)

SYMPTOM   a parameter is reported as optimal but a re-run finds a different value with the same objective
CAUSE   the parameter is not identifiable — it is degenerate with another, or it has no effect at all
          (a misnamed coefficient key is silently ADDED to an OpenFOAM dict and then does nothing).
CHECK     before spending budget, probe one-at-a-time sensitivity: every parameter the search varies must be
          shown to change the objective. ZERO sensitivity is an error, not a finding.
          (ref: mit_closure_challenge, 2026-10)

SYMPTOM   the anchor passes but the correction turns out never to have been active
CAUSE     the anchor was evaluated at the stock/zero parameter set, where the varied terms are multiplied by
          zero and never exercised. It certified the solver, not the closure.
CHECK     the anchor needs a NON-ZERO arm with a pre-declared expected direction and magnitude.
          (ref: mit_closure_challenge, 2026-10)

SYMPTOM   a reported "win" on one metric coincides with a worse primary metric
CAUSE     a secondary metric was silently substituted for the one that was asked for.
CHECK     compare the final claim against task_verbatim, not against the plan — the plan is itself an agent
          artifact and can carry the drift.                                                 (ref #57)

SYMPTOM   a gate flagged something and the report explains why the flag does not matter
CAUSE     rationalising past your own tool.
CHECK     a flag your own tools raised is a finding, not an inconvenience. Re-extract or escalate; do not
          argue with it.                                                                    (ref #31)

SYMPTOM   a research or repair loop runs away
CAUSE     the budget was advisory, enforced by the caller rather than by the service.
CHECK     caps must be enforced where they cannot be bypassed, not in the prose that asks for them.
          (ref #60)
```

SYMPTOM   the calibrated objective improves but a held-out quantity gets worse than stock
CAUSE     the objective scores one quantity (lower-wall Cf); the search traded the other (reattachment
          moved from -3% to +8.5% while Cf RMSE fell 9.9%).
CHECK     report held-out quantities beside the objective; if one matters, put it in the objective or a
          constraint.                                                                       (ref #243)

## Environment — can the code run at all

```
SYMPTOM   ModuleNotFoundError for a package you believe is installed
CAUSE     a different interpreter is running than the one the package was installed into
CHECK     python3 -V and its path FIRST; the environment skill, PROBE step 1

SYMPTOM   the resolver cannot find any compatible version of a package
CAUSE     the interpreter is too old for current wheels — a site's default python is often years behind its
          newest module
CHECK     load a newer python module, then retry. A "version conflict" is usually a stale interpreter.

SYMPTOM   an import works locally and fails on the cluster
CAUSE     provisioning happened in the wrong place, or inside a job-array task where each task raced
CHECK     resolve once at stage time into the study's own venv; never inside an array task

SYMPTOM   an import works at stage time and fails at run time
CAUSE     the venv is not activated in the job script, or it lives on a filesystem the compute node cannot
          see
CHECK     activate inside the job script; put the venv on shared scratch

SYMPTOM   a package is present but behaves unexpectedly
CAUSE     a version difference from what was planned
CHECK     compare environment_resolved against plan.environment — the gate does this

SYMPTOM   pip writes into $HOME and a later study behaves differently
CAUSE     `pip install --user` is shared by every job that account runs
CHECK     on a cluster never --user; a venv inside the study's own directory
```

## Agents, skills and cost

```
SYMPTOM   an agent reports following a workflow whose content it never saw
CAUSE     the skill has no triggers, so it is only LISTED, never injected — while a prompt asserted it was
          "always-on, in your context".
CHECK     record which files were actually READ (path + hash) and gate on it. An injection is a hope; a read
          is a fact.                                                                  (ref: 2026-10)

SYMPTOM   a skill is missing from an agent with no error anywhere
CAUSE     its description exceeded the loader's 1024-character limit, so the loader skipped it with only a
          log WARNING.
CHECK     the installer now refuses an over-long description at install time. Assert loaded-count equals
          SKILL.md count.                                                      (ref #208, 2026-10)

SYMPTOM   token cost is far higher than expected and grows faster than the work
CAUSE     cache_read AND cache_write both zero means caching was never REQUESTED, not that it missed. Cost
          is then quadratic in turn count, because turn i re-sends turns 1..i-1.
CHECK     is the model string present in the SDK's prompt-cache table? Both counters zero is the tell.
          (ref: 2026-10)

SYMPTOM   a leaf specialist is made the OWNER of a task that requires running a solver
CAUSE     the request used the specialist's vocabulary ("optimize", "calibrate", "learn") and nothing in the
          catalogue said that class cannot execute.
CHECK     a class with no delegate tool and no simulation environment cannot own a solver task. Ask what has to be
          EXECUTED to produce the answer.                                            (ref #205, #216)

SYMPTOM   a detector's own test suite passes while the detector is broken
CAUSE     the test asserted THAT it failed, not WHY — so a failure for the wrong reason counted as a pass.
CHECK     assert the specific finding, not the exit code. A PASS must have been able to FAIL for the reason
          you think.                                                                  (ref: 2026-10)
```

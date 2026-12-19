#!/usr/bin/env python3
"""Generate the two fixture studies under tests/fixtures/ (deterministic; re-run after editing).

study_defective  reproduces issue #208 as the study record would have shown it:
  * campaign_result.best = the optimizer's incumbent 2.4179e-3 at COARSE, while the screen row
    screen_morris_06 sits in the same results_db at 2.1303e-3 ON THREE UPPER BOUNDS (Cb1, Cb2, Cs)
    with no bounds_decision;
  * STOP-A threshold 0.00249 labelled coarse, but 0.9 x baseline.objective_coarse = 0.0024624
    (0.00249 is 0.9 x the FINE baseline 0.002769 -- a mislabelled fidelity);
  * no fine-fidelity confirmation; judge verdict written by the cosolver on a stale manifest;
    design consult requested before the baseline was measured; no staged tools recorded;
  * the report claims all 7 coefficients jointly identifiable while the verdict modelled 5;
  * the report's campaign numbers are hand-typed (no block rendered by `gate.sh render`).
study_corrected  is the same study done per docs/shared-source-of-truth/STUDY_RECORD_SPEC.md; its report carries the Campaign result
block `gate.sh render` prints from the record, so the gate it is generated with must be the one tested.

Expected: gate-cfd.sh plancheck/campaigncheck/deliverable FAIL the defective twin on CAMPSTOPFID,
CAMPDBMIN, CAMPBOUNDS (and VERDICTS/JUDGECHECKS/HANDOFFSEQ/IDENTCLAIM/REPORTCAMP) and PASS the corrected one.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
GATE = HERE.parents[2] / "_gate" / "cfd" / "gate-cfd.sh"

NOMINAL = {"Cb1": 0.1355, "Cb2": 0.622, "Cv1": 7.1, "sigmaNut": 0.6667, "Cw2": 0.3, "Cw3": 2.0, "Cs": 0.3}
BOUNDS = {"Cb1": [0.095, 0.175], "Cb2": [0.5, 0.9], "Cv1": [5.0, 10.0], "sigmaNut": [0.5, 1.0],
          "Cw2": [0.2, 0.5], "Cw3": [1.0, 3.0], "Cs": [0.10, 0.60]}
SOURCES = {"Cb1": "Schaefer et al. AIAA 2017-1710; Spalart & Allmaras 1992", "Cb2": "Schaefer et al. AIAA 2017-1710",
           "Cv1": "Schaefer et al. AIAA 2017-1710", "sigmaNut": "Schaefer et al. AIAA 2017-1710",
           "Cw2": "Schaefer et al. AIAA 2017-1710", "Cw3": "Schaefer et al. AIAA 2017-1710",
           "Cs": "analogy to Cw2/Cw3; OF-10 SpalartAllmaras.C role confirmed"}
GROUND = {k: ("assumed" if k == "Cs" else "cited") for k in NOMINAL}
BASELINE = {"objective_fine": 0.002769, "objective_coarse": 0.002736, "solve_s_fine": 142, "solve_s_coarse": 72, "cores_per_case": 4}

# the #208 screen point: Cb1, Cb2, Cs all within 8 % of their upper bound
MORRIS_06 = {"Cb1": 0.1731, "Cb2": 0.8915, "Cv1": 9.58, "sigmaNut": 0.769, "Cw2": 0.241, "Cw3": 1.598, "Cs": 0.572}
# the optimizer's incumbent on #208 (interior point)
OPT_208 = {"Cb1": 0.142, "Cb2": 0.70, "Cv1": 7.9, "sigmaNut": 0.71, "Cw2": 0.28, "Cw3": 1.9, "Cs": 0.41}
# the corrected study's interior optimum, found by CMA-ES started from morris_06
OPT_FIX = {"Cb1": 0.1602, "Cb2": 0.812, "Cv1": 8.4, "sigmaNut": 0.74, "Cw2": 0.262, "Cw3": 1.72, "Cs": 0.49}
RUNNER = {"Cb1": 0.1575, "Cb2": 0.79, "Cv1": 8.1, "sigmaNut": 0.73, "Cw2": 0.27, "Cw3": 1.80, "Cs": 0.47}

T = {"baseline": "2026-10-02T23:50:00Z", "consult_ok": "2026-10-03T00:30:00Z", "consult_early": "2026-10-02T22:00:00Z",
     "screen": "2026-10-03T01:53:00Z", "gen0": "2026-10-03T03:10:00Z", "gen1": "2026-10-03T04:20:00Z",
     "confirm": "2026-10-03T05:40:00Z", "analyst": "2026-10-03T06:10:00Z", "judge": "2026-10-03T06:32:00Z"}


def stop_rules(threshold):
    return [{"id": "STOP-A", "type": "target_met", "fidelity": "coarse", "basis": "0.9 * baseline.objective_coarse", "threshold": threshold},
            {"id": "STOP-B", "type": "budget", "max_generations": 15},
            {"id": "STOP-C", "type": "stall", "window": 4, "min_rel_improvement": 0.01, "max_restarts": 2},
            {"id": "STOP-D", "type": "feasibility_collapse", "min_feasible_fraction": 0.5}]


def contract(defective):
    return {
        "schema": 1, "producer": "SACoefficientCalibrationAgent", "identity_class": "parameter_tuning_agent",
        "for_handoff": "h-001", "produced_at": "2026-10-03T00:40:00Z",
        "parameters": {k: {"nominal": NOMINAL[k], "bounds": BOUNDS[k], "source": SOURCES[k], "grounding": GROUND[k]} for k in NOMINAL},
        "frozen": {"kappa": 0.41, "Cw1": "derived: Cb1/kappa^2 + (1+Cb2)/sigmaNut"},
        "objective": {"quantity": "Cf_RMSE", "aggregate": "rms", "normalization": "tau_w/(0.5*rho*u_b^2)",
                      "reference": "references/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat"},
        "screen": {"method": "morris+lhs", "n_morris": 24, "n_lhs": 6, "fidelity": "coarse", "seed": 20261002,
                   "identifiability": {"individual": "morris_mu_star", "joint": "hessian_active_set", "min_points_per_param": 5}},
        "optimizer": {"method": "cmaes", "popsize_rule": "max(4+3ln(n), 8) rounded to array width", "maxiter": 15,
                      "x0": "db_best", "screen_fidelity": "coarse", "target_fidelity": "fine", "batch": "one sbatch array per generation"},
        "stop_rules": stop_rules(0.00249 if defective else 0.0024624),
        "anchor": {"quantity": "Cf_RMSE", "fidelity": "coarse", "expected": 0.002736, "tol_frac": 0.02},
        "bounds_protocol": {"near_bound_frac": 0.08, "action": "report; widen and re-search only with a recorded bounds_decision"},
        "confirmation": {"fidelity": "fine", "candidates": "db_best + up to 2 runners-up", "robustness": "two initial fields within 1%"},
        "failure_policy": "report best-found as budget-limited; 3-hypothesis diagnosis; escalate only on repeated feasibility collapse",
        "library_calls": ["tuning_lib.screen_design", "tuning_lib.identifiability", "tuning_lib.cmaes_ask", "tuning_lib.cmaes_tell",
                          "campaign_lib.incumbent", "campaign_lib.stop_check", "campaign_lib.bound_report"],
    }


def manifest(defective, ct):
    camp = {
        "parameters": {k: {"bounds": BOUNDS[k], "source": SOURCES[k], "nominal": NOMINAL[k]} for k in NOMINAL},
        "objective": {"quantities": {"Cf_RMSE": {"reference": 0.0, "normalization": 1.0, "weight": 1.0,
                                                 "source": "Cf = tau_w/(0.5 rho u_b^2) vs KKW DNS Re_b=5600 bottom wall; RMSE over x/h in [0,9]"}},
                      "aggregate": "rms", "failure_policy": {"mode": "skip"}},
        "split": {"train": ["pehill_re5600"], "test": ["pehill_re10595_holdout"], "test_peek": False},
        "identifiability": {"rung": "morris", "run_first": True},
        "budget": {"cost_per_eval_s": 72, "measured_from": "phases/baseline_result.json solve_s_coarse (4 cores)", "max_generations": 15},
        "anchor": {"Cf_RMSE": 0.002736, "tol_frac": 0.02, "source": "stock SA on the coarse mesh, phases/baseline_result.json"},
        "stop_rules": ct["stop_rules"],
        "screen": {"method": "morris+lhs", "n_morris": 24, "n_lhs": 6, "fidelity": "coarse", "seed": 20261002},
        "optimizer": {"method": "cmaes", "x0": "db_best", "screen_fidelity": "coarse", "target_fidelity": "fine", "maxiter": 15},
        "bounds_protocol": {"near_bound_frac": 0.08, "action": "report; widen and re-search only with a recorded bounds_decision"},
    }
    env = {"site": "anvil", "scratch": "/anvil/scratch/x-user/pehill_issue208_sa_calib",
           "launcher": "sbatch array, one array per generation, 4 cores per case",
           "verified_by": ["hpc_user_info", "scontrol show config | grep MaxArraySize"],
           "of_source": "source ~/OpenFOAM-10/etc/bashrc", "study_root": "."}
    if not defective:
        env["tools"] = ["tools/gate.sh", "tools/campaign_lib.py", "tools/tuning_lib.py"]
    plan = {"mode": "E", "environment": env, "inventory": {"must_ask": []},
            "physics_and_modeling": {"turbulence": "SpalartAllmaras", "wall_treatment": "wall-resolved (y+ ~ 1)"},
            "expected_behavior": {"anchors": [{"quantity": "Cf_RMSE", "expected": 0.002736,
                                               "source": "stock SA on the coarse mesh, measured 2026-10-02 (phases/baseline_result.json)"}]},
            "campaign": camp}
    acceptance = [{"quantity": "Cf_RMSE", "criterion": "calibrated Cf_RMSE at fine fidelity <= 0.9 x stock (0.002769)",
                   "reference": "references/KKW_DNS_Periodic_Hill_Re5600_cf_cp_bottom.dat",
                   "reference_definition": "Cf = tau_w / (0.5 rho u_b^2) vs KKW DNS Re_b=5600"}]
    if defective:
        best = {"eval_id": "gen01_02", "parameters": OPT_208, "objective": 0.0024179, "fidelity": "coarse"}
        gens = [{"generation": 0, "objective": 0.0025001, "failure_rate": 0.25}, {"generation": 1, "objective": 0.0024179, "failure_rate": 0.25}]
        stop_reason = "STOP-A target_met: 0.0024179 <= 0.00249 (coarse)"
        bd = None
    else:
        best = {"eval_id": "confirm_gen01_03", "parameters": OPT_FIX, "objective": 0.0022810, "fidelity": "fine"}
        gens = [{"generation": 0, "objective": 0.0021105, "failure_rate": 0.25}, {"generation": 1, "objective": 0.0020950, "failure_rate": 0.0}]
        stop_reason = ("STOP-A target_met at coarse: incumbent 0.0020950 (gen01_03) <= 0.0024624 = 0.9 x 0.002736 (provisional); "
                       "confirmed at fine: 0.0022810 <= 0.9 x 0.002769 = 0.0024921")
        bd = ("screen best screen_morris_06 sits on Cb1/Cb2/Cs upper bounds; CMA-ES started from it inside the contract bounds "
              "and its incumbent moved interior (gen01_03), so the bounds were NOT widened — decision CFDScientistAgent 2026-10-03T02:10Z")
    cr = {"anchor_result": {"anchor_pass": True, "tol_frac": 0.02,
                            "rows": [{"quantity": "Cf_RMSE", "status": "PASS", "expected": 0.002736, "got": 0.002736393, "rel_error": 0.00014, "tol_frac": 0.02}]},
          "generations": gens, "results_db": "results_db.jsonl", "best": best, "test_evaluations": 1,
          "plot": "plots/cf_rmse_history.png", "stop_reason": stop_reason}
    if bd is not None:
        cr["bounds_decision"] = bd
    return {"study": "pehill_issue208_sa_calib Re5600 — SA coefficient calibration against KKW DNS Cf",
            "issue": 208, "plan": plan, "acceptance": acceptance, "campaign_result": cr,
            "deliverable": {"plot": "plots/cf_rmse_history.png"},
            "provenance": {"branch": "issue-208-sa-calib", "commit": "0b552fd"}}


def row(eid, phase, gen, fid, params, obj, job, wall, case_dir, ts):
    return {"eval_id": eid, "phase": phase, "generation": gen, "fidelity": fid, "params": params,
            "objective": obj, "feasible": obj is not None, "status": "converged" if obj is not None else "failed",
            "job_id": job, "wall_s": wall, "case_dir": case_dir, "ts": ts}


def db_rows(defective):
    rows = [row("anchor_stock", "anchor", None, "coarse", NOMINAL, 0.002736393, "21023800", 70, "phaseA_screen/anchor", T["screen"]),
            row("screen_morris_06", "screen", None, "coarse", MORRIS_06, 0.0021303, "21023831_6", 64, "phaseA_screen/morris_06", T["screen"]),
            row("screen_morris_07", "screen", None, "coarse", {**NOMINAL, "Cb1": 0.100, "Cs": 0.12}, None, "21023831_7", 12, "phaseA_screen/morris_07", T["screen"]),
            row("screen_morris_11", "screen", None, "coarse", {**NOMINAL, "Cb2": 0.80}, 0.0027950, "21023831_11", 66, "phaseA_screen/morris_11", T["screen"]),
            row("screen_lhs_02", "screen", None, "coarse", {**NOMINAL, "Cb1": 0.140, "Cb2": 0.70}, 0.0029000, "21023831_30", 61, "phaseA_screen/lhs_02", T["screen"]),
            row("screen_lhs_05", "screen", None, "coarse", {**NOMINAL, "Cv1": 9.0, "Cw2": 0.45}, 0.0036120, "21023831_33", 63, "phaseA_screen/lhs_05", T["screen"])]
    if defective:
        g0 = [("gen00_00", OPT_208 | {"Cb1": 0.150}, 0.0025001), ("gen00_01", OPT_208 | {"Cs": 0.35}, 0.0026000),
              ("gen00_02", OPT_208 | {"Cw3": 2.4}, 0.0031000), ("gen00_03", OPT_208 | {"Cb1": 0.098}, None)]
        g1 = [("gen01_00", OPT_208 | {"Cv1": 8.3}, 0.0025000), ("gen01_01", OPT_208 | {"Cw2": 0.31}, 0.0027000),
              ("gen01_02", OPT_208, 0.0024179), ("gen01_03", OPT_208 | {"Cb2": 0.65}, None)]
    else:
        g0 = [("gen00_00", MORRIS_06 | {"Cb1": 0.168}, 0.0021105), ("gen00_01", MORRIS_06 | {"Cs": 0.51}, 0.0022000),
              ("gen00_02", MORRIS_06 | {"Cw3": 2.1}, 0.0024000), ("gen00_03", MORRIS_06 | {"Cb1": 0.175, "Cb2": 0.90}, None)]
        g1 = [("gen01_00", OPT_FIX | {"Cv1": 8.9}, 0.0021400), ("gen01_01", RUNNER, 0.0021200),
              ("gen01_02", OPT_FIX | {"Cw2": 0.29}, 0.0021800), ("gen01_03", OPT_FIX, 0.0020950)]
    for i, (eid, p, o) in enumerate(g0):
        rows.append(row(eid, "optimize", 0, "coarse", p, o, f"21023950_{i}", 68 if o else 9, f"phaseB_cmaes/gen00/{eid}", T["gen0"]))
    for i, (eid, p, o) in enumerate(g1):
        rows.append(row(eid, "optimize", 1, "coarse", p, o, f"21023999_{i}", 69 if o else 11, f"phaseB_cmaes/gen01/{eid}", T["gen1"]))
    if not defective:
        rows += [row("confirm_gen01_03", "confirm", None, "fine", OPT_FIX, 0.0022810, "21024100_0", 139, "phaseC_confirm/gen01_03", T["confirm"]),
                 row("confirm_gen01_01", "confirm", None, "fine", RUNNER, 0.0023900, "21024100_1", 141, "phaseC_confirm/gen01_01", T["confirm"]),
                 row("confirm_morris_06", "confirm", None, "fine", MORRIS_06, 0.0023650, "21024100_2", 140, "phaseC_confirm/morris_06", T["confirm"])]
    return rows


def phases(defective):
    ph = {"baseline": {"schema": 1, "phase": "baseline", "producer": "CFDScientistAgent", "produced_at": T["baseline"],
                       "baseline": BASELINE, "cases": {"coarse": "cases/pehill_coarse", "fine": "cases/pehill_fine"}},
          "screen": {"schema": 1, "phase": "screen", "producer": "cfd_worker", "produced_at": T["screen"], "job_ids": ["21023831"],
                     "n_cases": 31, "n_converged": 30, "n_failed": 1, "fidelity": "coarse",
                     "db_range": {"min": 0.0021303, "min_eval_id": "screen_morris_06", "max": 0.0036120},
                     "anchor": {"expected": 0.002736, "got": 0.002736393, "rel_error": 0.00014, "pass": True},
                     "bound_report": [{"eval_id": "screen_morris_06", "objective": 0.0021303, "near": ["Cb1@ub", "Cb2@ub", "Cs@ub"]}],
                     "bounds_decision": None,
                     "next_inputs": {"x0": "nominal" if defective else "screen_morris_06", "fixed": [], "free": list(NOMINAL)},
                     "cost": {"core_s": 2232, "lead_turns": 1}},
          "optimize_gen00": {"schema": 1, "phase": "optimize_gen00", "producer": "cfd_worker", "produced_at": T["gen0"], "job_ids": ["21023950"],
                             "n_cases": 4, "n_converged": 3, "n_failed": 1, "fidelity": "coarse",
                             "db_range": {"min": 0.0025001 if defective else 0.0021105, "min_eval_id": "gen00_00"}},
          "optimize_gen01": {"schema": 1, "phase": "optimize_gen01", "producer": "cfd_worker", "produced_at": T["gen1"], "job_ids": ["21023999"],
                             "n_cases": 4, "n_converged": 3 if defective else 4, "n_failed": 1 if defective else 0, "fidelity": "coarse",
                             "db_range": {"min": 0.0024179 if defective else 0.0020950, "min_eval_id": "gen01_02" if defective else "gen01_03"}}}
    if not defective:
        ph["screen"]["bounds_decision"] = ("screen best screen_morris_06 sits on Cb1/Cb2/Cs upper bounds; start CMA-ES from it with the contract "
                                           "bounds unchanged and revisit after the first generation — decision CFDScientistAgent 2026-10-03T02:10Z")
        ph["confirm"] = {"schema": 1, "phase": "confirm", "producer": "cfd_worker", "produced_at": T["confirm"], "job_ids": ["21024100"],
                         "n_cases": 3, "n_converged": 3, "n_failed": 0, "fidelity": "fine",
                         "db_range": {"min": 0.0022810, "min_eval_id": "confirm_gen01_03", "max": 0.0023900},
                         "candidates": ["gen01_03 (db_best)", "gen01_01 (runner-up)", "screen_morris_06 (screen best)"]}
    return ph


def handoff(defective):
    return {"schema": 1, "id": "h-001", "status": "consumed", "from": "CFDScientistAgent", "from_issue": 208,
            "to_identity_class": "parameter_tuning_agent", "tracking_issue": 211,
            "question": "Design the identifiability screen, bounds, optimizer schedule and stop rules for calibrating 7 SA coefficients against Cf-RMSE on the periodic hill.",
            "inputs": {"manifest": "run_manifest.json", "baseline": BASELINE, "parameters": list(NOMINAL),
                       "frozen": {"kappa": 0.41, "Cw1": "derived"}, "target": {"relative_improvement": 0.10, "fidelity": "fine"},
                       "constraints": ["parallelize across cases as one array per generation", "coarse screen, fine confirm"]},
            "deliverable": "contracts/design.contract.json",
            "requested_at": T["consult_early"] if defective else T["consult_ok"]}


def verdicts(defective, sha):
    analyst = {"schema": 1, "role": "analyst", "producer": "cfd_analyst", "producer_kind": "subagent", "produced_at": T["analyst"],
               "subject": {"manifest_sha256": "0" * 64 if defective else sha, "commit": "0b552fd"}, "verdict": "PASS", "blockers": [],
               "caveats": ["Cs bound is 'assumed' (analogy to Cw2/Cw3)"],
               "recomputed": {"cf_rmse_stock_fine": 0.002769, "cf_rmse_calibrated_fine": 0.0024314 if defective else 0.0022810},
               "checks_run": ["recompute_rmse_raw", "re_extract_cf", "refcheck", "plot_viewed"]}
    if defective:
        judge = {"schema": 1, "role": "judge", "producer": "CFDScientistAgent", "producer_kind": "cosolver", "produced_at": T["judge"],
                 "subject": {"manifest_sha256": "deadbeef" * 8, "commit": "0b552fd"}, "verdict": "PASS", "blockers": [],
                 "caveats": [], "checks_run": ["refcheck", "plot_viewed"]}
    else:
        judge = {"schema": 1, "role": "judge", "producer": "cfd_judge", "producer_kind": "subagent", "produced_at": T["judge"],
                 "subject": {"manifest_sha256": sha, "commit": "0b552fd"}, "verdict": "PASS", "blockers": [], "stage": "final",
                 "axes": {"integrity": "PASS", "scientific_validity": "PASS"},
                 "caveats": ["calibration leaves reattachment at 7.72H vs DNS 5.04H; the gain is curve-shape, not topology",
                             "Cs bound grounding is 'assumed'; the incumbent Cs=0.49 is interior"],
                 "recomputed": {"cf_rmse_stock_fine": 0.0027692246, "cf_rmse_calibrated_fine": 0.0022810, "db_min_coarse": 0.0020950,
                                "stop_threshold_coarse": 0.0024624},
                 "checks_run": ["recompute_rmse_raw", "re_extract_cf", "checkMesh", "yplus", "refcheck", "plot_viewed", "db_min", "stop_rederived"]}
    return analyst, judge


IDENT = {"schema": 1, "producer": "cfd_worker", "produced_at": "2026-10-03T01:58:00Z", "method": "morris_mu_star + hessian_active_set",
         "individual": {"ranked": ["Cb1", "Cb2", "Cs", "Cv1", "Cw2", "Cw3", "sigmaNut"]},
         "joint_identifiability": {"active_vars_modelled": ["Cb1", "Cb2", "Cv1", "Cs", "Cw2"], "fixed_at_nominal": ["sigmaNut", "Cw3"],
                                   "condition_number": 2.1e3, "min_points_per_param": 5}}

REPORT_DEFECTIVE = """## SA coefficient calibration — periodic hill Re_b=5600

All 7 SA coefficients are jointly identifiable from the Morris screen, so the CMA-ES searched the full
7-dimensional box. The calibrated set reduces Cf-RMSE from 2.736e-3 to 2.4179e-3 on the coarse mesh,
meeting the 10% target (threshold 2.49e-3). Best parameters: Cb1=0.142, Cb2=0.70, Cv1=7.9, sigmaNut=0.71,
Cw2=0.28, Cw3=1.9, Cs=0.41.
"""
REPORT_CORRECTED = """## SA coefficient calibration — periodic hill Re_b=5600

5 of 7 coefficients are jointly identifiable (Cb1, Cb2, Cv1, Cs, Cw2); sigmaNut and Cw3 were held at nominal.
The results_db incumbent at the target (fine) fidelity is confirm_gen01_03 with Cf-RMSE 2.2810e-3 against
the stock 2.769e-3 (17.6% lower; the STOP-A target 0.9 x 2.736e-3 = 2.4624e-3 was met at coarse by gen01_03
at 2.0950e-3 and confirmed at fine). The screen best screen_morris_06 (2.1303e-3 coarse) sat on the Cb1, Cb2
and Cs upper bounds; the recorded bounds_decision kept the contract bounds and the optimizer moved interior.
"""

TOOL_STUB = "#!/usr/bin/env bash\n# fixture placeholder — the installer stages the real copy of this tool here (plan.environment.tools)\n"
PY_STUB = "# fixture placeholder — the installer stages the real copy of this library here (plan.environment.tools)\n"


def rendered_campaign_block(root):
    """The Campaign result block `gate.sh render` prints from the study's record, as the lead puts it in the report."""
    out = subprocess.run(["bash", str(GATE), "render", str(root / "run_manifest.json")], capture_output=True, text=True,
                         check=True).stdout.splitlines()
    i = next(k for k, line in enumerate(out) if line.startswith("### Campaign result"))
    j = next((k for k in range(i + 2, len(out)) if not out[k].startswith("|")), len(out))
    return "\n".join(out[i:j]) + "\n"


def dump(p, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")


def build(name, defective):
    root = FIX / name
    if root.exists():
        shutil.rmtree(root)
    ct = contract(defective)
    dump(root / "contracts" / "design.contract.json", ct)
    dump(root / "run_manifest.json", manifest(defective, ct))
    (root / "results_db.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in db_rows(defective)))
    for ph, doc in phases(defective).items():
        dump(root / "phases" / f"{ph}_result.json", doc)
    dump(root / "handoffs" / "h-001.request.json", handoff(defective))
    dump(root / "handoffs" / "h-001.response.json", {"schema": 1, "id": "h-001", "status": "answered", "contract": "contracts/design.contract.json",
                                                      "pr": "NLR-Theseus/sciencehands-awesome-contrib#211", "answered_at": "2026-10-03T00:40:00Z"})
    dump(root / "identifiability_verdict.json", IDENT)
    # §3.1 lockbox: the defective twin over-spent its test-set budget; the corrected twin recorded one allowed contact
    dump(root / "lockbox.json", {"schema": 1, "max_contacts": 2, "test_cases": ["alpha_05_4071_2024", "alpha_15_13929_4048"],
                                 "allowed_phases": ["baseline_check", "final"],
                                 "contacts": ([{"when": T["judge"], "purpose": "peek", "by": "lead", "phase": "optimize", "cases": ["alpha_05_4071_2024"]}] * 3) if defective
                                 else [{"when": "2026-10-02T21:00:00Z", "purpose": "stock baseline pipeline check", "by": "operator", "phase": "baseline_check", "cases": ["alpha_05_4071_2024", "alpha_15_13929_4048"]}]})
    sha = hashlib.sha256((root / "run_manifest.json").read_bytes()).hexdigest()
    a, j = verdicts(defective, sha)
    (root / "report.md").write_text(REPORT_DEFECTIVE if defective else REPORT_CORRECTED + "\n" + rendered_campaign_block(root))
    # §3.1: the deterministic runner's file. Both twins get one (built by the real library); the corrected
    # twin's judge verdict carries the claim table, questions and the matching inputs_sha256; the defective
    # twin's verdict (cosolver-written, stale, PASS over FAILed checks) must trip JUDGECHECKS.
    sys.path.insert(0, str(HERE.parent))
    import campaign_lib  # noqa: E402
    cdoc = campaign_lib.judge_checks(root, report="report.md")
    # The runner records absolute paths; a committed fixture keeps them relative to its study (no machine's checkout).
    _jc = root / "verdicts" / "judge_checks.json"
    _jd = json.loads(_jc.read_text())
    _jd.update(study_root=".", manifest="run_manifest.json")
    _jc.write_text(json.dumps(_jd, indent=2) + "\n")
    if not defective:
        j["subject"]["inputs_sha256"] = cdoc["inputs_sha256"]
        j["claims"] = [
            {"claim": "incumbent at target (fine) fidelity is confirm_gen01_03 with Cf-RMSE 2.2810e-3", "evidence": "results_db.jsonl: confirm_gen01_03 objective 2.2810e-3, fidelity fine, feasible", "status": "verified"},
            {"claim": "5 of 7 coefficients jointly identifiable", "evidence": "identifiability_verdict.json: active_vars_modelled has 5 entries", "status": "verified"},
            {"claim": "the gain is curve-shape, not topology", "evidence": "no reattachment field in results_db or phases/", "status": "unverifiable"}]
        j["questions"] = ["Record the reattachment position of the incumbent in phases/confirm_result.json so the topology claim can be checked."]
        j["previous"] = {"verdict": None, "produced_at": None, "inputs_sha256": None}
        j["change_reason"] = None
        j["checks_run"] = ["judge_checks"] + [c for c in j.get("checks_run", []) if c != "judge_checks"]
    dump(root / "verdicts" / "analyst_verdict.json", a)
    dump(root / "verdicts" / "judge_verdict.json", j)
    (root / "plots").mkdir()
    (root / "plots" / "cf_rmse_history.png").write_bytes(b"\x89PNG\r\n\x1a\n fixture placeholder\n")
    if not defective:
        (root / "tools").mkdir()
        (root / "tools" / "gate.sh").write_text(TOOL_STUB)
        (root / "tools" / "campaign_lib.py").write_text(PY_STUB)
        (root / "tools" / "tuning_lib.py").write_text(PY_STUB)
    dump(root / "STATE.json", {"schema": 1, "study_id": "pehill_issue208_sa_calib", "issue": 208, "shape": "4",
                               "state": "JUDGE" if defective else "POST", "generation": 1, "entered_at": T["judge"],
                               "entered_by": "CFDScientistAgent", "open": {"handoffs": [], "verdicts_pending": [], "must_ask": []},
                               "artifacts": {"manifest": "run_manifest.json", "results_db": "results_db.jsonl", "tools": "tools/", "last_commit": "0b552fd"},
                               "next": "gate.sh deliverable + reportcheck, then post" if not defective else "re-derive the incumbent from results_db; re-run the judge as a sub-agent",
                               "history": [{"state": "INTAKE", "entered_at": "2026-10-02T20:47:00Z", "by": "CFDScientistAgent", "cost_usd": 0.19},
                                           {"state": "PLAN", "entered_at": "2026-10-02T21:05:00Z", "by": "CFDScientistAgent", "cost_usd": 1.20}]})
    print(f"wrote {root.relative_to(HERE.parent)} (manifest sha {sha[:12]})")


if __name__ == "__main__":
    build("study_defective", True)
    build("study_corrected", False)

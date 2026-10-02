#!/usr/bin/env python3
"""cfd-campaign-lib — the ONE tested library for running MANY cases as a campaign.

WHY THIS EXISTS
    A single hard case is worth an agent's full attention: plan it, build it, repair
    it, judge it. A campaign is the opposite problem. Ten thousand evaluations of a
    KNOWN-GOOD case template must cost the same agent attention as ten, or the
    campaign is unaffordable. Measured on issue #195: one from-scratch case took 159
    LLM turns. At that rate 1000 evaluations is tens of thousands of dollars for
    arithmetic a loop could do.

    So the division of labour is:
      * the agent DESIGNS the campaign (parameters, objective, split, budget) and
        BUILDS + VALIDATES the evaluator -- expensive, once;
      * THIS LIBRARY expands the design, stages the cases, emits the array script,
        harvests the results and assembles the objective -- deterministic, free;
      * the agent takes ONE turn per GENERATION to submit and poll via the hpc MCP.
    One turn per generation (not per case) is what makes the cost independent of N.

WHAT THIS LIBRARY DELIBERATELY DOES NOT DO
    It never talks to the cluster. Submission and polling stay on the audited hpc
    MCP path so HPC credentials and site resolution live in exactly one place, and
    so this module is testable offline with no cluster and no OpenFOAM.
    It never invents a sentinel for a failed case, and never invents a
    normalization -- both are scientific decisions the campaign spec must state
    (see opt-objective-design). A missing decision raises; it does not default.

CALL IT, DO NOT RE-AUTHOR IT. Re-deriving a campaign loop per task is how two runs
stop being comparable.

TYPICAL USE (one generation)
    spec   = {"mode": "grid", "parameters": {"a1": [0.28, 0.31, 0.34]}}
    sets   = expand_design(spec)                         # 3 parameter dicts
    man    = stage_generation(base_case, sets, root, generation=0,
                              sbatch_header=hdr, run_cmd="./Allrun",
                              coeff_dict="constant/campaignCoeffs")
    # --- agent submits man["array_script"] with slurm_submit, polls slurm_status ---
    rows   = harvest_generation(man, extract_fn)
    obj    = aggregate(rows, objective_spec)

SELFTEST
    python3 campaign_lib.py selftest      # known-answer suite, no HPC, no OpenFOAM
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import sys
from pathlib import Path

SCHEMA_VERSION = 1


class CampaignError(RuntimeError):
    """A campaign spec is incomplete or inconsistent. Never silently defaulted."""


# ----------------------------------------------------------------------------- design expansion
def expand_design(spec):
    """Turn a parameter spec into an ordered list of parameter dicts.

    spec["mode"]:
      "grid"     -- full factorial over spec["parameters"] = {name: [values...]}
      "explicit" -- spec["sets"] = [ {name: value, ...}, ... ] used verbatim
    Order is deterministic so a resumed campaign re-derives the same task indices.
    """
    mode = spec.get("mode")
    if mode == "explicit":
        sets = spec.get("sets")
        if not isinstance(sets, list) or not sets:
            raise CampaignError("explicit design needs a non-empty 'sets' list")
        for s in sets:
            if not isinstance(s, dict) or not s:
                raise CampaignError(f"each explicit set must be a non-empty dict: {s!r}")
        return [dict(s) for s in sets]
    if mode == "grid":
        params = spec.get("parameters")
        if not isinstance(params, dict) or not params:
            raise CampaignError("grid design needs a non-empty 'parameters' mapping")
        names = sorted(params)                     # sorted => stable task indices
        for n in names:
            if not isinstance(params[n], (list, tuple)) or not params[n]:
                raise CampaignError(f"parameter {n!r} needs a non-empty list of values")
        return [dict(zip(names, combo))
                for combo in itertools.product(*(params[n] for n in names))]
    raise CampaignError(f"unknown design mode {mode!r} (want 'grid' or 'explicit')")


# ----------------------------------------------------------------------------- parameter application
def _of_value(v):
    """Format a Python value the way OpenFOAM reads it.

    Python's repr gives `'laminar'` (single quotes) and `True` -- neither of which
    OpenFOAM parses. A mis-formatted value is a case that fails at runtime at best,
    and silently reads a different setting at worst.
    """
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return v                      # bare word/token; quote it in the template if needed
    return repr(v) if isinstance(v, float) else str(v)


# Staging noise: copying these into N cases wastes disk (a 500 MB case x 1000 = 500 GB)
# and, worse, a stale time directory or postProcessing output can be harvested as if it
# were this evaluation's result. Dropped by default; `stage_ignore=` adds more.
_STAGE_IGNORE_DEFAULT = ("postProcessing", "processor*", "log.*", "*.foam",
                         "*.OpenFOAM", "dynamicCode", "__pycache__")


def _ignore_factory(extra):
    import fnmatch

    pats = list(_STAGE_IGNORE_DEFAULT) + list(extra or [])

    def _ignore(dirname, names):
        drop = set()
        for n in names:
            if any(fnmatch.fnmatch(n, p) for p in pats):
                drop.add(n)
                continue
            # numeric time directories other than 0 are previous results, not input
            if os.path.isdir(os.path.join(dirname, n)):
                try:
                    if float(n) != 0.0:
                        drop.add(n)
                except ValueError:
                    pass
        return drop

    return _ignore


def _write_of_dict(path, values, dict_name="campaignCoeffs"):
    """Write parameters as an OpenFOAM dictionary the case can #include at RUNTIME.

    Runtime-read coefficients are what make a campaign affordable: one compiled
    solver serves every evaluation. Baking coefficients into source costs a wmake
    per evaluation, which dominates everything else at campaign scale.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "FoamFile", "{", "    version     2.0;", "    format      ascii;",
        "    class       dictionary;", f"    object      {path.name};", "}", "",
        "// written by cfd-campaign-lib -- do not hand-edit", "",
    ]
    for k in sorted(values):
        lines.append(f"{k}    {_of_value(values[k])};")
    path.write_text("\n".join(lines) + "\n")
    return str(path)


def _apply_substitutions(case_dir, values, files):
    """Replace @@name@@ tokens in the named files. Raises on an unused parameter.

    An unreplaced parameter means the case silently ran with the template's value,
    which is a wrong result that looks fine -- so it is an error, not a warning.
    """
    case_dir = Path(case_dir)
    seen = set()
    for rel in files:
        f = case_dir / rel
        if not f.is_file():
            raise CampaignError(f"substitution target missing: {f}")
        text = f.read_text()
        for k, v in values.items():
            tok = f"@@{k}@@"
            if tok in text:
                text = text.replace(tok, _of_value(v))
                seen.add(k)
        f.write_text(text)
    missing = set(values) - seen
    if missing:
        raise CampaignError(
            f"parameters never substituted (no @@name@@ token found): {sorted(missing)}. "
            "The case would have run with template values -- a wrong result that looks correct."
        )


# ----------------------------------------------------------------------------- staging
def stage_generation(base_case, parameter_sets, root, generation, *,
                     sbatch_header, run_cmd, coeff_dict=None, substitutions=None,
                     case_prefix="case", stage_ignore=None):
    """Copy the template once per parameter set and emit ONE sbatch array script.

    sbatch_header -- list of '#SBATCH ...' lines, resolved by the CALLER from the
                     live site (hpc_hpc_user_info). Never hardcoded here: a
                     Perlmutter header on Anvil fails, and vice versa.
    Returns a manifest dict; also written to <root>/gen<N>/manifest.json.
    """
    if not sbatch_header:
        raise CampaignError(
            "sbatch_header is required -- resolve account/partition from the ACTIVE "
            "site (hpc_hpc_user_info) rather than assuming a cluster")
    if coeff_dict is None and not substitutions:
        raise CampaignError(
            "state how parameters reach the case: coeff_dict=<path> (runtime-read "
            "OpenFOAM dict, preferred) and/or substitutions=[files with @@name@@]")
    if not parameter_sets:
        raise CampaignError("parameter_sets is empty — nothing to stage (an empty design "
                            "would emit a malformed '--array=0--1' directive)")
    base_case = Path(base_case)
    if not base_case.is_dir():
        raise CampaignError(f"base case not found: {base_case}")

    gen_root = Path(root) / f"gen{generation}"
    gen_root.mkdir(parents=True, exist_ok=True)
    cases = []
    for i, values in enumerate(parameter_sets):
        cdir = gen_root / f"{case_prefix}_{i:04d}"
        if cdir.exists():
            shutil.rmtree(cdir)
        shutil.copytree(base_case, cdir, ignore=_ignore_factory(stage_ignore))
        if coeff_dict:
            _write_of_dict(cdir / coeff_dict, values)
        if substitutions:
            _apply_substitutions(cdir, values, substitutions)
        (cdir / "campaign_params.json").write_text(
            json.dumps({"generation": generation, "task_id": i, "parameters": values},
                       indent=2, sort_keys=True) + "\n")
        cases.append(str(cdir))

    script = gen_root / "run_array.sh"
    body = ["#!/bin/bash"]
    body += [h if h.startswith("#SBATCH") else f"#SBATCH {h}" for h in sbatch_header]
    body += [f"#SBATCH --array=0-{len(cases) - 1}", "",
             "set -euo pipefail",
             '# Case paths are RELATIVE to this script, so the whole generation',
             '# directory can be staged locally and uploaded to $SCRATCH unchanged.',
             'cd "$(dirname "$(readlink -f "$0")")"',
             "CASES=(" + " ".join(f'"{Path(c).name}"' for c in cases) + ")",
             'CASE="${CASES[$SLURM_ARRAY_TASK_ID]}"',
             'cd "$CASE"',
             f"{run_cmd} > log.campaign 2>&1",
             'echo "task $SLURM_ARRAY_TASK_ID done in $CASE"']
    script.write_text("\n".join(body) + "\n")
    os.chmod(script, 0o755)

    manifest = {"schema_version": SCHEMA_VERSION, "generation": generation,
                "base_case": str(base_case), "n_cases": len(cases),
                "cases": cases, "array_script": str(script),
                "parameter_sets": [dict(p) for p in parameter_sets]}
    (gen_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


# ----------------------------------------------------------------------------- harvesting
def harvest_generation(manifest, extract_fn):
    """Call extract_fn(case_dir) per case and record what came back.

    extract_fn returns {quantity: value, ...} for a completed case, or raises /
    returns None for a case that did not produce a usable result. A failed case is
    recorded as status='failed' and NOT given a value here -- what a failure
    contributes to the objective is a declared decision, applied in aggregate().
    """
    rows = []
    for i, cdir in enumerate(manifest["cases"]):
        params = manifest["parameter_sets"][i]
        try:
            vals = extract_fn(cdir)
            if vals is None:
                rows.append({"task_id": i, "case_dir": cdir, "parameters": params,
                             "status": "failed", "reason": "extractor returned None"})
            else:
                rows.append({"task_id": i, "case_dir": cdir, "parameters": params,
                             "status": "ok", "quantities": dict(vals)})
        except Exception as exc:                                    # noqa: BLE001
            rows.append({"task_id": i, "case_dir": cdir, "parameters": params,
                         "status": "failed", "reason": f"{type(exc).__name__}: {exc}"})
    return rows


# ----------------------------------------------------------------------------- objective
def aggregate(rows, objective):
    """Assemble ONE scalar from the harvested rows, per a DECLARED objective spec.

    objective = {
      "quantities": {name: {"reference": float, "normalization": float|"reference",
                            "source": "<where the reference/normalization came from>",
                            "weight": float}},
      "aggregate": "mean" | "rms" | "max",
      "failure_policy": {"mode": "sentinel"|"skip"|"fail", "value": float (sentinel)},
    }
    Every quantity needs a SOURCED normalization: summing residuals in different
    units silently optimises whichever has the biggest numbers. Nothing is defaulted.
    """
    quants = objective.get("quantities")
    if not isinstance(quants, dict) or not quants:
        raise CampaignError("objective needs a non-empty 'quantities' mapping")
    for name, q in quants.items():
        if "reference" not in q:
            raise CampaignError(f"quantity {name!r} needs a 'reference'")
        if "normalization" not in q:
            raise CampaignError(
                f"quantity {name!r} needs a 'normalization' -- un-normalised "
                "multi-quantity objectives optimise whichever has the biggest units")
        if not str(q.get("source", "")).strip():
            raise CampaignError(
                f"quantity {name!r} needs a non-empty 'source' for its reference/normalization")
    agg = objective.get("aggregate")
    if agg not in ("mean", "rms", "max"):
        raise CampaignError(f"aggregate must be mean|rms|max, got {agg!r}")
    fp = objective.get("failure_policy")
    if not isinstance(fp, dict) or fp.get("mode") not in ("sentinel", "skip", "fail"):
        raise CampaignError(
            "failure_policy.mode must be sentinel|skip|fail -- what a failed "
            "evaluation contributes is a design decision, never a default")
    if fp["mode"] == "sentinel" and not isinstance(fp.get("value"), (int, float)):
        raise CampaignError("failure_policy mode 'sentinel' needs a numeric 'value'")

    out = []
    n_failed = 0
    for r in rows:
        if r["status"] != "ok":
            n_failed += 1
            if fp["mode"] == "fail":
                raise CampaignError(
                    f"case {r['task_id']} failed and failure_policy is 'fail': {r.get('reason')}")
            if fp["mode"] == "skip":
                continue
            out.append({"task_id": r["task_id"], "parameters": r["parameters"],
                        "value": float(fp["value"]), "status": "failed_sentinel"})
            continue
        terms, total_w = [], 0.0
        for name, q in quants.items():
            if name not in r["quantities"]:
                raise CampaignError(
                    f"case {r['task_id']} is 'ok' but is missing quantity {name!r}")
            norm = q["normalization"]
            scale = float(q["reference"]) if norm == "reference" else float(norm)
            if scale == 0:
                raise CampaignError(f"quantity {name!r} has a zero normalization")
            w = float(q.get("weight", 1.0))
            terms.append(w * abs(float(r["quantities"][name]) - float(q["reference"])) / abs(scale))
            total_w += w
        if total_w == 0:
            raise CampaignError("total weight is zero")
        out.append({"task_id": r["task_id"], "parameters": r["parameters"],
                    "value": sum(terms) / total_w, "status": "ok",
                    "per_quantity": {n: r["quantities"][n] for n in quants}})

    if not out:
        raise CampaignError("no usable cases after applying failure_policy")
    vals = [o["value"] for o in out]
    if agg == "mean":
        objective_value = sum(vals) / len(vals)
    elif agg == "rms":
        objective_value = (sum(v * v for v in vals) / len(vals)) ** 0.5
    else:
        objective_value = max(vals)
    return {"objective": objective_value, "aggregate": agg, "n_used": len(out),
            "n_failed": n_failed, "failure_rate": n_failed / max(len(rows), 1),
            "per_case": out}


# ----------------------------------------------------------------------------- evaluator validation
def validate_anchor(quantities, anchor, *, tol_frac):
    """THE evaluator gate: on KNOWN parameters, does the evaluator return the KNOWN answer?

    anchor = {quantity: expected_value}. tol_frac is REQUIRED and has no default:
    how close counts as reproducing a known answer is a scientific judgement about
    that quantity, and a library must not quietly pick one for you.

    Until this passes, the campaign is only a
    fast way to generate wrong numbers. Run it before the first generation and
    record the result; a campaign whose ruler was never checked is not a result.
    """
    if not isinstance(anchor, dict) or not anchor:
        raise CampaignError("validate_anchor needs a non-empty {quantity: expected} mapping")
    rows, ok = [], True
    for name, expected in anchor.items():
        if name not in quantities:
            rows.append({"quantity": name, "status": "FAIL",
                         "detail": "absent from the evaluator's output"})
            ok = False
            continue
        got = float(quantities[name])
        exp = float(expected)
        denom = abs(exp) if exp != 0 else 1.0
        rel = abs(got - exp) / denom
        passed = rel <= tol_frac
        ok = ok and passed
        rows.append({"quantity": name, "status": "PASS" if passed else "FAIL",
                     "expected": exp, "got": got, "rel_error": rel, "tol_frac": tol_frac})
    return {"anchor_pass": ok, "rows": rows}


# ----------------------------------------------------------------------------- results db
def record(db_path, row):
    """Append one JSON row. Append-only so a crashed campaign keeps every result."""
    p = Path(db_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return str(p)


def read_db(db_path):
    p = Path(db_path)
    if not p.is_file():
        return []
    return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]


def completed_task_ids(db_path, generation):
    """Task ids already recorded for a generation -- so a resume re-runs only gaps."""
    return {r["task_id"] for r in read_db(db_path)
            if r.get("generation") == generation and r.get("status") == "ok"}


# ----------------------------------------------------------------------------- CASE SUITE (multi-case campaigns)
# A single-case campaign sweeps parameters over ONE validated setup. A closure
# calibration (the MIT-closure-challenge shape) scores EVERY parameter set on a SUITE
# of validated flows, each with its OWN reference. One "evaluation" is then M
# simulations, not one, and the objective aggregates across the suite.
#
# The suite manifest is the handoff artifact: phase 1 (build + validate each flow,
# one ordinary case task each) PRODUCES it; phase 2 (the campaign) CONSUMES it. It
# exists so "is the suite ready?" is CHECKABLE rather than believed -- every entry
# must name the gate verdict that validated it.
#
# suite = [ {"id": "pehill_re5600",
#            "base_case": "/path/to/validated/case",
#            "role": "train" | "test",
#            "reference": {"<quantity>": <value>, ...},   # per-case reference
#            "validated_by": "<gate verdict / commit that validated this case>",
#            "anchor": {"<quantity>": <known value>},     # optional, per case
#            "anchor_tol_frac": <float>}, ... ]

def load_suite(path):
    """Read a suite manifest. Accepts either a bare list or {"cases": [...]}."""
    d = json.loads(Path(path).read_text())
    cases = d.get("cases") if isinstance(d, dict) else d
    if not isinstance(cases, list):
        raise CampaignError(f"suite manifest must be a list or have a 'cases' list: {path}")
    return cases


def validate_suite(suite, quantities, *, roles=("train", "test"), require_paths=True):
    """Refuse a suite that is not demonstrably ready. Returns the filtered cases.

    Each case must carry: a unique id, an existing base_case, a role, a reference for
    EVERY objective quantity, and a non-empty validated_by. The last one is the point:
    a campaign over a case nobody validated is N wrong answers, and "I think it was
    fine" is not a record.
    """
    if not isinstance(suite, list) or not suite:
        raise CampaignError("suite is empty -- phase 1 must build and validate the cases first")
    seen, out = set(), []
    for i, c in enumerate(suite):
        if not isinstance(c, dict):
            raise CampaignError(f"suite[{i}] must be a mapping")
        cid = c.get("id")
        if not cid:
            raise CampaignError(f"suite[{i}] has no 'id'")
        if cid in seen:
            raise CampaignError(f"duplicate suite id {cid!r} -- ids key the task mapping")
        seen.add(cid)
        if c.get("role") not in ("train", "test"):
            raise CampaignError(f"case {cid!r}: role must be 'train' or 'test' (got {c.get('role')!r})")
        if not str(c.get("validated_by", "")).strip():
            raise CampaignError(
                f"case {cid!r} has no 'validated_by' -- name the gate verdict/commit that "
                "validated it. A campaign over an unvalidated case is N wrong answers.")
        if require_paths and not Path(c.get("base_case", "")).is_dir():
            raise CampaignError(f"case {cid!r}: base_case not found: {c.get('base_case')!r}")
        ref = c.get("reference") or {}
        missing = [q for q in quantities if q not in ref]
        if missing:
            raise CampaignError(
                f"case {cid!r} has no reference for {missing} -- each flow needs its OWN "
                "reference; one shared reference across different flows is not a comparison")
        if c["role"] in roles:
            out.append(c)
    if not out:
        raise CampaignError(f"no suite cases with role in {roles}")
    if "train" in roles and not any(c["role"] == "train" for c in out):
        raise CampaignError("suite has no 'train' case")
    return out


def stage_suite_generation(suite, parameter_sets, root, generation, *,
                           sbatch_header, run_cmd, coeff_dict=None, substitutions=None,
                           stage_ignore=None, roles=("train",)):
    """Stage parameter_sets x suite: one directory per (parameter set, case).

    Layout  <root>/gen<N>/p<pppp>/<case_id>/   and ONE array over all M*N tasks.
    task_id = param_index * n_cases + case_index, recorded in the manifest so the
    mapping is reproducible on a resume rather than re-derived.
    """
    if not sbatch_header:
        raise CampaignError("sbatch_header is required -- resolve it from the ACTIVE site")
    if coeff_dict is None and not substitutions:
        raise CampaignError("state how parameters reach the case: coeff_dict= and/or substitutions=")
    if not parameter_sets:
        raise CampaignError("parameter_sets is empty — nothing to stage")
    # Structural validation BEFORE anything is copied: unique ids, a role, an EXISTING
    # base_case, and a non-empty validated_by. Quantities are not known here, so the
    # per-case reference check happens in aggregate_suite. Staging an unvalidated suite
    # is the one thing this library exists to prevent.
    cases = validate_suite(suite, [], roles=roles)

    gen_root = Path(root) / f"gen{generation}"
    gen_root.mkdir(parents=True, exist_ok=True)
    tasks = []
    for pi, values in enumerate(parameter_sets):
        pdir = gen_root / f"p{pi:04d}"
        for ci, c in enumerate(cases):
            cdir = pdir / str(c["id"])
            if cdir.exists():
                shutil.rmtree(cdir)
            cdir.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(c["base_case"], cdir, ignore=_ignore_factory(stage_ignore))
            if coeff_dict:
                _write_of_dict(cdir / coeff_dict, values)
            if substitutions:
                _apply_substitutions(cdir, values, substitutions)
            tid = pi * len(cases) + ci
            (cdir / "campaign_params.json").write_text(json.dumps(
                {"generation": generation, "task_id": tid, "param_index": pi,
                 "case_id": c["id"], "role": c["role"], "parameters": values},
                indent=2, sort_keys=True) + "\n")
            tasks.append({"task_id": tid, "param_index": pi, "case_id": c["id"],
                          "role": c["role"], "case_dir": str(cdir),
                          "rel_dir": f"p{pi:04d}/{c['id']}"})

    script = gen_root / "run_array.sh"
    body = ["#!/bin/bash"]
    body += [h if h.startswith("#SBATCH") else f"#SBATCH {h}" for h in sbatch_header]
    body += [f"#SBATCH --array=0-{len(tasks) - 1}", "",
             "set -euo pipefail",
             "# Paths are RELATIVE to this script so the whole generation directory",
             "# can be staged locally and uploaded to $SCRATCH unchanged.",
             'cd "$(dirname "$(readlink -f "$0")")"',
             "CASES=(" + " ".join(f'"{t["rel_dir"]}"' for t in sorted(tasks, key=lambda x: x["task_id"])) + ")",
             'CASE="${CASES[$SLURM_ARRAY_TASK_ID]}"',
             'cd "$CASE"',
             f"{run_cmd} > log.campaign 2>&1",
             'echo "task $SLURM_ARRAY_TASK_ID done in $CASE"']
    script.write_text("\n".join(body) + "\n")
    os.chmod(script, 0o755)

    manifest = {"schema_version": SCHEMA_VERSION, "generation": generation,
                "suite_roles": list(roles), "n_parameter_sets": len(parameter_sets),
                "n_cases": len(cases), "n_tasks": len(tasks),
                "case_ids": [c["id"] for c in cases],
                "parameter_sets": [dict(p) for p in parameter_sets],
                "tasks": tasks, "array_script": str(script)}
    (gen_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def harvest_suite_generation(manifest, extract_fn):
    """Call extract_fn(case_dir) per TASK; rows carry param_index and case_id."""
    rows = []
    for t in manifest["tasks"]:
        params = manifest["parameter_sets"][t["param_index"]]
        base = {"task_id": t["task_id"], "param_index": t["param_index"],
                "case_id": t["case_id"], "role": t["role"],
                "case_dir": t["case_dir"], "parameters": params}
        try:
            vals = extract_fn(t["case_dir"])
            if vals is None:
                rows.append({**base, "status": "failed", "reason": "extractor returned None"})
            else:
                rows.append({**base, "status": "ok", "quantities": dict(vals)})
        except Exception as exc:                                    # noqa: BLE001
            rows.append({**base, "status": "failed",
                         "reason": f"{type(exc).__name__}: {exc}"})
    return rows


def aggregate_suite(rows, objective, suite, *, roles=("train",)):
    """One objective value PER PARAMETER SET, aggregated over the suite cases.

    Each case's error uses THAT case's reference (from the suite), normalized per the
    objective's `normalization` ("reference" means that case's own reference). The
    objective's `aggregate` then combines across cases. Use `roles=("train",)` for the
    search and evaluate the test cases ONCE, separately -- a parameter set chosen with
    any sight of the test cases is not a result.
    """
    quants = objective.get("quantities")
    if not isinstance(quants, dict) or not quants:
        raise CampaignError("objective needs a non-empty 'quantities' mapping")
    for name, q in quants.items():
        if "normalization" not in q:
            raise CampaignError(f"quantity {name!r} needs a 'normalization'")
        if not str(q.get("source", "")).strip():
            raise CampaignError(f"quantity {name!r} needs a non-empty 'source'")
    agg = objective.get("aggregate")
    if agg not in ("mean", "rms", "max"):
        raise CampaignError(f"aggregate must be mean|rms|max, got {agg!r}")
    fp = objective.get("failure_policy")
    if not isinstance(fp, dict) or fp.get("mode") not in ("sentinel", "skip", "fail"):
        raise CampaignError("failure_policy.mode must be sentinel|skip|fail")
    if fp["mode"] == "sentinel" and not isinstance(fp.get("value"), (int, float)):
        raise CampaignError("failure_policy mode 'sentinel' needs a numeric 'value'")

    cases = validate_suite(suite, list(quants), roles=roles, require_paths=False)
    by_id = {c["id"]: c for c in cases}
    want_ids = set(by_id)

    groups = {}
    for r in rows:
        if r.get("case_id") not in want_ids:
            continue                       # a different role (e.g. test) -- not this objective
        groups.setdefault(r["param_index"], {})[r["case_id"]] = r

    def _combine(vals):
        if agg == "mean":
            return sum(vals) / len(vals)
        if agg == "rms":
            return (sum(v * v for v in vals) / len(vals)) ** 0.5
        return max(vals)

    out, n_failed, n_total = [], 0, 0
    for pi in sorted(groups):
        per_case, params = [], None
        for cid in sorted(want_ids):
            n_total += 1
            r = groups[pi].get(cid)
            params = params or (r or {}).get("parameters")
            if r is None or r["status"] != "ok":
                n_failed += 1
                why = "no harvested row" if r is None else r.get("reason")
                if fp["mode"] == "fail":
                    raise CampaignError(
                        f"param set {pi} case {cid!r} failed and failure_policy is 'fail': {why}")
                if fp["mode"] == "skip":
                    continue
                per_case.append({"case_id": cid, "value": float(fp["value"]),
                                 "status": "failed_sentinel", "reason": why})
                continue
            terms, tw = [], 0.0
            for name, q in quants.items():
                if name not in r["quantities"]:
                    raise CampaignError(
                        f"param set {pi} case {cid!r} is 'ok' but missing quantity {name!r}")
                ref = float(by_id[cid]["reference"][name])
                norm = q["normalization"]
                scale = ref if norm == "reference" else float(norm)
                if scale == 0:
                    raise CampaignError(
                        f"case {cid!r} quantity {name!r}: zero normalization "
                        "(a reference of 0 needs an EXPLICIT normalization)")
                w = float(q.get("weight", 1.0))
                terms.append(w * abs(float(r["quantities"][name]) - ref) / abs(scale))
                tw += w
            if tw == 0:
                raise CampaignError("total weight is zero")
            per_case.append({"case_id": cid, "value": sum(terms) / tw, "status": "ok",
                             "per_quantity": {n: r["quantities"][n] for n in quants}})
        usable = [c["value"] for c in per_case]
        if not usable:
            out.append({"param_index": pi, "parameters": params, "objective": None,
                        "status": "no_usable_cases", "n_cases_used": 0,
                        "per_case": per_case})
            continue
        out.append({"param_index": pi, "parameters": params,
                    "objective": _combine(usable), "status": "ok",
                    "n_cases_used": len(usable), "per_case": per_case})

    scored = [o for o in out if o["objective"] is not None]
    if not scored:
        raise CampaignError("no parameter set produced a usable objective")
    best = min(scored, key=lambda o: o["objective"])
    return {"per_parameter_set": out, "best": best, "aggregate": agg,
            "case_ids": sorted(want_ids), "roles": list(roles),
            "n_parameter_sets_scored": len(scored),
            "n_failed_cases": n_failed,
            "failure_rate": n_failed / max(n_total, 1)}


# ----------------------------------------------------------------------------- selftest
def _selftest():
    import tempfile
    passed = failed = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL {name}: {detail}")

    def raises(fn):
        try:
            fn()
            return False
        except CampaignError:
            return True
        except Exception:
            return False

    # --- design expansion
    sets = expand_design({"mode": "grid", "parameters": {"b": [1, 2], "a": [10, 20]}})
    check("grid size", len(sets) == 4, sets)
    check("grid stable order (sorted names)", sets[0] == {"a": 10, "b": 1}, sets[0])
    check("explicit passthrough",
          expand_design({"mode": "explicit", "sets": [{"a": 1}]}) == [{"a": 1}])
    check("bad mode raises", raises(lambda: expand_design({"mode": "lhs"})))
    check("empty grid raises", raises(lambda: expand_design({"mode": "grid", "parameters": {}})))

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "base"
        (base / "system").mkdir(parents=True)
        (base / "constant").mkdir(parents=True)
        (base / "system" / "fvSolution").write_text("relax @@relax@@;\n")

        # --- staging requires a site-resolved header
        check("missing sbatch_header raises", raises(
            lambda: stage_generation(base, [{"relax": 0.7}], td, 0,
                                     sbatch_header=None, run_cmd="./Allrun",
                                     substitutions=["system/fvSolution"])))
        # --- staging requires a stated parameter route
        check("no coeff_dict and no substitutions raises", raises(
            lambda: stage_generation(base, [{"relax": 0.7}], td, 0,
                                     sbatch_header=["--account=x"], run_cmd="./Allrun")))

        man = stage_generation(base, expand_design(
            {"mode": "explicit", "sets": [{"relax": 0.7}, {"relax": 0.9}]}),
            td, 0, sbatch_header=["--account=acct", "--partition=shared"],
            run_cmd="./Allrun", substitutions=["system/fvSolution"],
            coeff_dict="constant/campaignCoeffs")
        check("staged n cases", man["n_cases"] == 2, man["n_cases"])
        script = Path(man["array_script"]).read_text()
        check("array directive present", "#SBATCH --array=0-1" in script)
        check("header passed through", "#SBATCH --account=acct" in script)
        check("no hardcoded site in script",
              "perlmutter" not in script.lower() and "anvil" not in script.lower())
        c0 = Path(man["cases"][0])
        check("substitution applied", "relax 0.7;" in (c0 / "system" / "fvSolution").read_text(),
              (c0 / "system" / "fvSolution").read_text())
        check("runtime coeff dict written", (c0 / "constant" / "campaignCoeffs").is_file())
        check("coeff dict has FoamFile header",
              "FoamFile" in (c0 / "constant" / "campaignCoeffs").read_text())
        check("params recorded per case", json.loads(
            (c0 / "campaign_params.json").read_text())["parameters"] == {"relax": 0.7})

        # --- the array script must be RELOCATABLE (staged locally, run on $SCRATCH)
        check("script has no absolute staging path", td not in script,
              [l for l in script.splitlines() if td in l])
        check("script cds to its own directory",
              'cd "$(dirname "$(readlink -f "$0")")"' in script)
        check("CASES are bare case names",
              'CASES=("case_0000" "case_0001")' in script,
              [l for l in script.splitlines() if l.startswith("CASES=")])

        # --- staging noise must NOT be copied into every case
        noisy = Path(td) / "noisy"
        (noisy / "system").mkdir(parents=True)
        (noisy / "constant").mkdir()
        (noisy / "0").mkdir()
        (noisy / "500").mkdir()                      # a previous result
        (noisy / "postProcessing").mkdir()
        (noisy / "system" / "fvSolution").write_text("relax @@r@@;\n")
        (noisy / "0" / "U").write_text("initial\n")
        (noisy / "500" / "U").write_text("stale\n")
        (noisy / "postProcessing" / "big.dat").write_text("x" * 5000)
        (noisy / "log.simpleFoam").write_text("y" * 5000)
        nman = stage_generation(noisy, [{"r": 0.7}], td, 5,
                                sbatch_header=["--account=a"], run_cmd="./Allrun",
                                substitutions=["system/fvSolution"])
        nc = Path(nman["cases"][0])
        check("stale time dir NOT copied", not (nc / "500").exists())
        check("postProcessing NOT copied", not (nc / "postProcessing").exists())
        check("solver log NOT copied", not (nc / "log.simpleFoam").exists())
        check("time 0 IS copied", (nc / "0" / "U").is_file())
        check("constant/system ARE copied",
              (nc / "constant").is_dir() and (nc / "system" / "fvSolution").is_file())
        check("stage_ignore adds patterns",
              not (Path(stage_generation(noisy, [{"r": 0.7}], td, 6,
                                         sbatch_header=["--account=a"], run_cmd="./Allrun",
                                         substitutions=["system/fvSolution"],
                                         stage_ignore=["constant"])["cases"][0])
                   / "constant").exists())

        # --- an unused parameter is an ERROR (silent wrong result otherwise)
        check("unsubstituted parameter raises", raises(
            lambda: stage_generation(base, [{"nothere": 1.0}], td, 9,
                                     sbatch_header=["--account=x"], run_cmd="./Allrun",
                                     substitutions=["system/fvSolution"])))

        # --- harvesting records failures rather than inventing values
        rows = harvest_generation(man, lambda d: {"xr": 7.0} if "0000" in d else None)
        check("harvest ok row", rows[0]["status"] == "ok" and rows[0]["quantities"]["xr"] == 7.0)
        check("harvest failed row", rows[1]["status"] == "failed", rows[1])
        rows_raise = harvest_generation(man, lambda d: (_ for _ in ()).throw(ValueError("boom")))
        check("extractor exception captured", all(r["status"] == "failed" for r in rows_raise))

    # --- objective: every guard fires
    base_obj = {"quantities": {"xr": {"reference": 5.0, "normalization": "reference",
                                      "source": "DNS Krank 2018", "weight": 1.0}},
                "aggregate": "mean",
                "failure_policy": {"mode": "skip"}}
    ok_rows = [{"task_id": 0, "parameters": {"a": 1}, "status": "ok", "quantities": {"xr": 6.0}}]
    res = aggregate(ok_rows, base_obj)
    check("objective value", abs(res["objective"] - 0.2) < 1e-12, res["objective"])
    check("n_used/n_failed", res["n_used"] == 1 and res["n_failed"] == 0, res)

    def mutate(**kw):
        import copy
        o = copy.deepcopy(base_obj)
        o.update(kw)
        return o

    check("missing normalization raises", raises(lambda: aggregate(ok_rows, mutate(
        quantities={"xr": {"reference": 5.0, "source": "s"}}))))
    check("missing source raises", raises(lambda: aggregate(ok_rows, mutate(
        quantities={"xr": {"reference": 5.0, "normalization": 1.0, "source": "  "}}))))
    check("missing reference raises", raises(lambda: aggregate(ok_rows, mutate(
        quantities={"xr": {"normalization": 1.0, "source": "s"}}))))
    check("zero normalization raises", raises(lambda: aggregate(ok_rows, mutate(
        quantities={"xr": {"reference": 5.0, "normalization": 0.0, "source": "s"}}))))
    check("bad aggregate raises", raises(lambda: aggregate(ok_rows, mutate(aggregate="median"))))
    check("missing failure_policy raises", raises(lambda: aggregate(ok_rows, mutate(failure_policy={}))))
    check("sentinel without value raises", raises(lambda: aggregate(
        ok_rows, mutate(failure_policy={"mode": "sentinel"}))))
    check("ok row missing a quantity raises", raises(lambda: aggregate(
        [{"task_id": 0, "parameters": {}, "status": "ok", "quantities": {}}], base_obj)))

    bad = [{"task_id": 0, "parameters": {}, "status": "failed", "reason": "diverged"}]
    check("policy fail raises", raises(lambda: aggregate(bad, mutate(failure_policy={"mode": "fail"}))))
    check("policy skip with nothing left raises", raises(lambda: aggregate(bad, base_obj)))
    sent = aggregate(bad, mutate(failure_policy={"mode": "sentinel", "value": 99.0}))
    check("sentinel applied", sent["objective"] == 99.0 and sent["failure_rate"] == 1.0, sent)

    # Asymmetric errors on purpose: 6.0 -> 0.2 and 7.0 -> 0.4, so mean, rms and max
    # are all DIFFERENT (0.3, 0.3162..., 0.4). With symmetric errors all three agree
    # and the check could not fail -- a PASS must have been able to FAIL.
    multi = [{"task_id": 0, "parameters": {}, "status": "ok", "quantities": {"xr": 6.0}},
             {"task_id": 1, "parameters": {}, "status": "ok", "quantities": {"xr": 7.0}}]
    m_mean = aggregate(multi, mutate(aggregate="mean"))["objective"]
    m_rms = aggregate(multi, mutate(aggregate="rms"))["objective"]
    m_max = aggregate(multi, mutate(aggregate="max"))["objective"]
    check("mean of asymmetric errors", abs(m_mean - 0.3) < 1e-12, m_mean)
    check("rms of asymmetric errors", abs(m_rms - (0.1 ** 0.5)) < 1e-12, m_rms)
    check("max picks the worst case", abs(m_max - 0.4) < 1e-12, m_max)
    check("the three aggregates genuinely differ",
          len({round(m_mean, 9), round(m_rms, 9), round(m_max, 9)}) == 3,
          (m_mean, m_rms, m_max))

    # --- the evaluator gate
    check("anchor passes within tol",
          validate_anchor({"xr": 7.665}, {"xr": 7.66}, tol_frac=0.02)["anchor_pass"])
    v = validate_anchor({"xr": 8.5}, {"xr": 7.66}, tol_frac=0.02)
    check("anchor fails outside tol", v["anchor_pass"] is False, v)
    check("anchor flags absent quantity",
          validate_anchor({"other": 1}, {"xr": 7.66}, tol_frac=0.02)["rows"][0]["status"] == "FAIL")
    check("empty anchor raises", raises(lambda: validate_anchor({"xr": 1}, {}, tol_frac=0.02)))
    # a library must not pick a scientific tolerance for you
    try:
        validate_anchor({"xr": 1.0}, {"xr": 1.0})            # noqa  (tol_frac omitted)
        check("tol_frac is required", False, "no TypeError raised")
    except TypeError:
        check("tol_frac is required", True)
    # the same numbers pass or fail depending ONLY on the declared tolerance
    check("tolerance actually decides",
          validate_anchor({"xr": 7.8}, {"xr": 7.66}, tol_frac=0.05)["anchor_pass"] is True
          and validate_anchor({"xr": 7.8}, {"xr": 7.66}, tol_frac=0.001)["anchor_pass"] is False)

    # --- OpenFOAM value formatting (repr would emit 'laminar' and True)
    check("bool -> true/false", _of_value(True) == "true" and _of_value(False) == "false",
          _of_value(True))
    check("str -> bare word", _of_value("kOmegaSST") == "kOmegaSST", _of_value("kOmegaSST"))
    check("int stays int", _of_value(3) == "3")
    check("float round-trips", float(_of_value(0.31)) == 0.31, _of_value(0.31))

    # --- results db + resume
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "results.jsonl"
        record(db, {"generation": 0, "task_id": 0, "status": "ok", "value": 1.0})
        record(db, {"generation": 0, "task_id": 1, "status": "failed"})
        record(db, {"generation": 1, "task_id": 0, "status": "ok", "value": 2.0})
        check("db append-only", len(read_db(db)) == 3)
        check("resume sees only ok rows of that generation",
              completed_task_ids(db, 0) == {0}, completed_task_ids(db, 0))
        check("missing db reads empty", read_db(Path(td) / "nope.jsonl") == [])

    # ============================ CASE SUITE (the MIT-closure shape) ============================
    with tempfile.TemporaryDirectory() as td:
        def mk(cid):
            b = Path(td) / cid
            (b / "system").mkdir(parents=True)
            (b / "system" / "fvSolution").write_text("a1 @@a1@@;\n")
            return str(b)

        suite = [
            {"id": "pehill", "base_case": mk("pehill"), "role": "train",
             "reference": {"xr": 5.036}, "validated_by": "issue195 gate.sh case PASS"},
            {"id": "bfs",    "base_case": mk("bfs"),    "role": "train",
             "reference": {"xr": 6.00},  "validated_by": "issue188 gate.sh case PASS"},
            {"id": "naca",   "base_case": mk("naca"),   "role": "test",
             "reference": {"xr": 1.00},  "validated_by": "issue150 gate.sh case PASS"},
        ]
        sobj = {"quantities": {"xr": {"normalization": "reference",
                                     "source": "per-case DNS", "weight": 1.0}},
                "aggregate": "mean", "failure_policy": {"mode": "skip"}}

        # --- validate_suite refuses what is not demonstrably ready
        check("suite validates", len(validate_suite(suite, ["xr"])) == 3)
        check("roles filter", [c["id"] for c in validate_suite(suite, ["xr"], roles=("train",))] == ["pehill", "bfs"])
        import copy as _cp
        def bad_suite(fn):
            s = _cp.deepcopy(suite); fn(s); return s
        check("no validated_by raises", raises(lambda: validate_suite(
            bad_suite(lambda s: s[0].__setitem__("validated_by", "  ")), ["xr"])))
        check("missing per-case reference raises", raises(lambda: validate_suite(
            bad_suite(lambda s: s[1]["reference"].pop("xr")), ["xr"])))
        check("duplicate id raises", raises(lambda: validate_suite(
            bad_suite(lambda s: s[1].__setitem__("id", "pehill")), ["xr"])))
        check("bad role raises", raises(lambda: validate_suite(
            bad_suite(lambda s: s[0].__setitem__("role", "validation")), ["xr"])))
        check("missing base_case dir raises", raises(lambda: validate_suite(
            bad_suite(lambda s: s[0].__setitem__("base_case", "/nope")), ["xr"])))
        check("empty suite raises", raises(lambda: validate_suite([], ["xr"])))

        # --- staging: parameter_sets x TRAIN cases
        psets = expand_design({"mode": "explicit", "sets": [{"a1": 0.28}, {"a1": 0.31}]})
        sman = stage_suite_generation(suite, psets, td, 0,
                                      sbatch_header=["--account=a"], run_cmd="./Allrun",
                                      substitutions=["system/fvSolution"], roles=("train",))
        check("suite tasks = n_params x n_train", sman["n_tasks"] == 4, sman["n_tasks"])
        check("test case NOT staged for the search", "naca" not in sman["case_ids"], sman["case_ids"])
        sscript = Path(sman["array_script"]).read_text()
        check("suite array directive", "#SBATCH --array=0-3" in sscript)
        check("suite script relocatable", 'readlink -f "$0"' in sscript and td not in sscript)
        check("suite rel dirs used", 'CASES=("p0000/pehill" "p0000/bfs" "p0001/pehill" "p0001/bfs")' in sscript,
              [l for l in sscript.splitlines() if l.startswith("CASES=")])
        check("task_id mapping is reproducible",
              [(x["task_id"], x["param_index"], x["case_id"]) for x in sman["tasks"]]
              == [(0,0,"pehill"),(1,0,"bfs"),(2,1,"pehill"),(3,1,"bfs")],
              sman["tasks"])
        check("per-case params written",
              json.loads((Path(sman["tasks"][3]["case_dir"]) / "campaign_params.json").read_text())
              == {"generation":0,"task_id":3,"param_index":1,"case_id":"bfs","role":"train",
                  "parameters":{"a1":0.31}})

        # --- harvest + aggregate with PER-CASE references
        #   p0: pehill 5.036 (exact) + bfs 6.60 (10% high)  -> mean(0, 0.1)  = 0.05
        #   p1: pehill 5.540 (10% high) + bfs 6.00 (exact)  -> mean(0.1, 0)  = 0.05  -> tie
        truth = {(0,"pehill"):5.036, (0,"bfs"):6.60, (1,"pehill"):5.540, (1,"bfs"):6.00}
        def ext(case_dir):
            m = json.loads((Path(case_dir) / "campaign_params.json").read_text())
            return {"xr": truth[(m["param_index"], m["case_id"])]}
        srows = harvest_suite_generation(sman, ext)
        check("suite harvest rows carry case_id", all("case_id" in r for r in srows) and len(srows) == 4)
        sres = aggregate_suite(srows, sobj, suite, roles=("train",))
        check("one objective per parameter set", len(sres["per_parameter_set"]) == 2)
        p0 = [o for o in sres["per_parameter_set"] if o["param_index"] == 0][0]
        check("per-case reference used (not a shared one)", abs(p0["objective"] - 0.05) < 1e-9,
              p0["objective"])
        check("suite case_ids recorded", sres["case_ids"] == ["bfs", "pehill"], sres["case_ids"])

        # a shared reference would give a DIFFERENT answer -- proves per-case refs matter
        shared = [dict(c, reference={"xr": 5.036}) for c in suite]
        alt = aggregate_suite(srows, sobj, shared, roles=("train",))
        p0alt = [o for o in alt["per_parameter_set"] if o["param_index"] == 0][0]
        check("shared reference genuinely differs", abs(p0alt["objective"] - p0["objective"]) > 0.1,
              (p0alt["objective"], p0["objective"]))

        # --- best selection, with an asymmetric truth so there is a unique winner
        truth[(1,"pehill")] = 5.036                      # p1 now exact on both
        srows2 = harvest_suite_generation(sman, ext)
        best = aggregate_suite(srows2, sobj, suite, roles=("train",))["best"]
        check("best parameter set picked", best["parameters"] == {"a1": 0.31}, best["parameters"])
        check("best objective is 0", abs(best["objective"]) < 1e-12, best["objective"])

        # --- failure handling per case
        def ext_fail(case_dir):
            m = json.loads((Path(case_dir) / "campaign_params.json").read_text())
            if m["case_id"] == "bfs":
                return None
            return {"xr": truth[(m["param_index"], m["case_id"])]}
        frows = harvest_suite_generation(sman, ext_fail)
        fskip = aggregate_suite(frows, sobj, suite, roles=("train",))
        check("skip drops the failed case only", fskip["n_failed_cases"] == 2
              and all(o["n_cases_used"] == 1 for o in fskip["per_parameter_set"]), fskip["n_failed_cases"])
        check("suite failure_rate", abs(fskip["failure_rate"] - 0.5) < 1e-9, fskip["failure_rate"])
        fsent = aggregate_suite(frows, dict(sobj, failure_policy={"mode":"sentinel","value":9.0}),
                               suite, roles=("train",))
        p0s = [o for o in fsent["per_parameter_set"] if o["param_index"] == 0][0]
        check("sentinel enters the suite mean", abs(p0s["objective"] - 4.5) < 1e-9, p0s["objective"])
        check("policy fail raises on a suite", raises(lambda: aggregate_suite(
            frows, dict(sobj, failure_policy={"mode":"fail"}), suite, roles=("train",))))

        # --- a reference of 0 needs an EXPLICIT normalization, per case
        z = [dict(c, reference={"xr": 0.0}) for c in suite]
        check("zero per-case reference caught", raises(lambda: aggregate_suite(srows2, sobj, z, roles=("train",))))

        # --- load_suite round-trips both shapes
        sp = Path(td) / "suite.json"; sp.write_text(json.dumps({"cases": suite}))
        check("load_suite reads {cases:[...]}", len(load_suite(sp)) == 3)
        sp.write_text(json.dumps(suite))
        check("load_suite reads a bare list", len(load_suite(sp)) == 3)

    # --- regression guards for defects found in review
    with tempfile.TemporaryDirectory() as td:
        b = Path(td) / "b"
        (b / "system").mkdir(parents=True)
        (b / "system" / "f").write_text("x @@a@@;\n")
        ok_suite = [{"id": "a", "base_case": str(b), "role": "train",
                     "reference": {}, "validated_by": "gate PASS"}]
        check("empty design refused (single)", raises(lambda: stage_generation(
            b, [], td, 90, sbatch_header=["--account=a"], run_cmd="./R", substitutions=["system/f"])))
        check("empty design refused (suite)", raises(lambda: stage_suite_generation(
            ok_suite, [], td, 91, sbatch_header=["--account=a"], run_cmd="./R", substitutions=["system/f"])))
        check("staging refuses a suite with no validated_by", raises(lambda: stage_suite_generation(
            [dict(ok_suite[0], validated_by=" ")], [{"a": 1}], td, 92,
            sbatch_header=["--account=a"], run_cmd="./R", substitutions=["system/f"])))
        check("staging refuses a duplicate suite id", raises(lambda: stage_suite_generation(
            ok_suite + [dict(ok_suite[0])], [{"a": 1}], td, 93,
            sbatch_header=["--account=a"], run_cmd="./R", substitutions=["system/f"])))
        check("staging refuses a missing base_case", raises(lambda: stage_suite_generation(
            [dict(ok_suite[0], base_case="/nope")], [{"a": 1}], td, 94,
            sbatch_header=["--account=a"], run_cmd="./R", substitutions=["system/f"])))
        # a VALID suite still stages, so the guards above are not just blanket refusals
        gm = stage_suite_generation(ok_suite, [{"a": 1}], td, 95,
                                    sbatch_header=["--account=a"], run_cmd="./R",
                                    substitutions=["system/f"])
        check("a valid suite still stages", gm["n_tasks"] == 1 and
              "#SBATCH --array=0-0" in Path(gm["array_script"]).read_text(), gm["n_tasks"])

    total = passed + failed
    if failed:
        print(f"FAIL selftest: {failed} of {total} checks failed")
        return 1
    print(f"PASS selftest: campaign_lib agrees with all {total} known-answer cases")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(_selftest())
    print(__doc__)

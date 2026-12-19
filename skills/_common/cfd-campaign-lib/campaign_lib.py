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

STUDY RECORD (docs/shared-source-of-truth/STUDY_RECORD_SPEC.md) -- the artifacts are the protocol
    db_append(db, row)                    # §4 row, validated, append-only
    incumbent(rows, fidelity)             # THE best: feasible DB minimum at that fidelity
    x0_from_db(rows, screen_fidelity)     # the optimizer starts from the DB incumbent
    stop_check(contract, rows, gen, hist, baseline=...)   # §6 stop rules, thresholds recomputed
    bound_report(rows, parameters, near_frac)             # who sits on a bound
    write_phase_result / require_phase    # §7: no phase starts without the previous file
    read_state / write_state              # §2 STATE.json
    verdict_valid(path, manifest, role)   # §3: fresh sha, right producer_kind, owned blockers
    migrate_legacy_db(trace, screen_csv, out, screen_fidelity=...)  # #208 artifacts -> §4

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
# How a relocatable array script (stage_generation, stage_suite_generation) finds its generation folder with no
# absolute path in it; $CASE (this task's case, relative to that folder) must be set first. Run directly, it is the
# script's own folder. Under sbatch, Slurm runs a spooled COPY (/var/spool/slurm*/job<id>/slurm_script) whose folder
# holds no cases: then the folder of the script sbatch was given (scontrol's Command=, e.g. a script submitted by
# absolute path from the home folder), then the folder sbatch ran in ($SLURM_SUBMIT_DIR). Such a folder counts only
# when it holds this task's case AND a script byte-identical to the running one: each staging writes a unique
# `# staging id` line, so another generation's folder (same case names) never qualifies. When none does, the task
# stops with a message saying where it looked.
_ARRAY_CD_LINES = (
    "# Under sbatch, Slurm may run a spooled COPY of this script (/var/spool/slurm*/job<id>/slurm_script) whose folder",
    "# holds no cases: then look beside the script sbatch was given, then in the folder sbatch ran in, and accept a",
    "# folder only when it holds this case and a byte-identical copy of this script (its staging id is unique).",
    'HERE="$(dirname "$(readlink -f "$0")")"',
    'same_script() { if command -v cmp >/dev/null 2>&1; then cmp -s "$1" "$2"; '
    'else [ -f "$2" ] && [ "$(cat "$1")" = "$(cat "$2")" ]; fi; }',
    'if [ ! -d "$HERE/$CASE" ] && [ -n "${SLURM_JOB_ID:-}" ]; then',
    '  SUBMITTED="$(scontrol show job "$SLURM_JOB_ID" 2>/dev/null | sed -n \'s/^ *Command=//p\' | head -n 1 || true)"',
    '  case "$SUBMITTED" in /*|"") ;; *) SUBMITTED="${SLURM_SUBMIT_DIR:-.}/$SUBMITTED" ;; esac',
    '  if [ -n "$SUBMITTED" ] && [ -d "$(dirname "$SUBMITTED")/$CASE" ] && same_script "$0" "$SUBMITTED"; then',
    '    HERE="$(dirname "$SUBMITTED")"',
    "  fi",
    "fi",
    'if [ ! -d "$HERE/$CASE" ] && [ -n "${SLURM_SUBMIT_DIR:-}" ] && [ -d "$SLURM_SUBMIT_DIR/$CASE" ] \\',
    '    && same_script "$0" "$SLURM_SUBMIT_DIR/run_array.sh"; then',
    '  HERE="$SLURM_SUBMIT_DIR"',
    "fi",
    'if [ ! -d "$HERE/$CASE" ]; then',
    '  echo "case folder $CASE not found beside the script ($HERE), beside the script sbatch was given, or in '
    'SLURM_SUBMIT_DIR (${SLURM_SUBMIT_DIR:-unset}) next to an identical run_array.sh: submit from the generation '
    'folder (cd <it> && sbatch run_array.sh)" >&2',
    "  exit 2",
    "fi",
    'cd "$HERE"',
)


def _staging_id_line():
    """A comment unique to one staging, so two generations' scripts (same case names) are never byte-identical."""
    import uuid
    return f"# staging id {uuid.uuid4().hex}: a spooled copy runs only beside a byte-identical run_array.sh"


def stage_generation(base_case, parameter_sets, root, generation, *,
                     sbatch_header, run_cmd, coeff_dict=None, substitutions=None,
                     case_prefix="case", stage_ignore=None):
    """Copy the template once per parameter set and emit ONE sbatch array script.

    sbatch_header -- list of '#SBATCH ...' lines, resolved by the CALLER from the
                     live site (hpc_user_info). Never hardcoded here: a
                     Perlmutter header on Anvil fails, and vice versa.
    Returns a manifest dict; also written to <root>/gen<N>/manifest.json.
    The array script holds no absolute path and finds its generation folder itself
    (_ARRAY_CD_LINES): its own folder, else $SLURM_SUBMIT_DIR, else the folder of the
    script sbatch was given -- Slurm runs a spooled copy, so its own folder is not enough.
    """
    if not sbatch_header:
        raise CampaignError(
            "sbatch_header is required -- resolve account/partition from the ACTIVE "
            "site (hpc_user_info) rather than assuming a cluster")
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
             _staging_id_line(),
             '# Case paths are RELATIVE to this script, so the whole generation',
             '# directory can be staged locally and uploaded to $SCRATCH unchanged.',
             "CASES=(" + " ".join(f'"{Path(c).name}"' for c in cases) + ")",
             'CASE="${CASES[$SLURM_ARRAY_TASK_ID]}"',
             *_ARRAY_CD_LINES,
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
def _sigma_of(sigma, name):
    if not _is_finite(sigma) or float(sigma) <= 0:
        raise CampaignError(f"quantity {name!r}: normalization 'uncertainty' needs the reference's 'uncertainty' (sigma > 0, "
                            "with its source)")
    return float(sigma)


def reference_floor(objective, suite=None):
    """The objective value a model scores when it agrees with the reference to within the reference's own uncertainty:
    1.0 for a quantity normalized by its uncertainty, sigma/|scale| for one normalized otherwise but given an
    uncertainty (a suite case's reference_uncertainty wins); the weighted mean over quantities within a case, then the
    objective's `aggregate` (mean, rms, max) over a suite's training cases, as aggregate_suite combines them. An
    improvement below it is not resolved. Returns {floor, basis}; floor is None when a quantity carries no
    uncertainty."""
    quants = (objective or {}).get("quantities") if isinstance(objective, dict) else None
    if not isinstance(quants, dict) or not quants:
        return {"floor": None, "basis": "no objective quantities"}
    agg = objective.get("aggregate") or "mean"
    if agg not in ("mean", "rms", "max"):
        return {"floor": None, "basis": f"aggregate {agg!r} is not mean|rms|max"}
    cases = [c for c in (suite or []) if isinstance(c, dict) and c.get("role", "train") == "train"] or [None]
    vals = []
    for case in cases:
        num = den = 0.0
        for name, q in quants.items():
            norm = q.get("normalization")
            ref = float((case or {}).get("reference", {}).get(name, q.get("reference", 0.0)) or 0.0)
            sig = ((case or {}).get("reference_uncertainty") or {}).get(name, q.get("uncertainty"))
            if not (_is_finite(sig) and float(sig) > 0):
                return {"floor": None, "basis": f"quantity {name!r} carries no reference uncertainty"}
            if norm == "uncertainty":
                term = 1.0
            else:
                scale = ref if norm == "reference" else (float(norm) if _is_finite(norm) else None)
                if not scale:
                    return {"floor": None, "basis": f"quantity {name!r}: no usable scale"}
                term = float(sig) / abs(scale)
            w = float(q.get("weight", 1.0))
            num, den = num + w * term, den + w
        vals.append(num / den if den else 0.0)
    floor = (sum(vals) / len(vals) if agg == "mean" else (sum(v * v for v in vals) / len(vals)) ** 0.5 if agg == "rms"
             else max(vals))
    return {"floor": floor, "basis": f"the reference's own uncertainty, in the objective's units ({agg} over "
                                     f"{len(vals)} case(s))"}


def aggregate(rows, objective):
    """Assemble ONE scalar from the harvested rows, per a DECLARED objective spec.

    objective = {
      "quantities": {name: {"reference": float, "normalization": float|"reference"|"uncertainty",
                            "uncertainty": float (sigma: required for "uncertainty", optional otherwise),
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
            scale = (float(q["reference"]) if norm == "reference" else
                     _sigma_of(q.get("uncertainty"), name) if norm == "uncertainty" else float(norm))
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
#            "role": "train" | "validation" | "guardrail" | "test",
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
        if c.get("role") not in CASE_ROLES:
            raise CampaignError(f"case {cid!r}: role must be one of {CASE_ROLES} (got {c.get('role')!r})")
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
             _staging_id_line(),
             "# Paths are RELATIVE to this script so the whole generation directory",
             "# can be staged locally and uploaded to $SCRATCH unchanged.",
             "CASES=(" + " ".join(f'"{t["rel_dir"]}"' for t in sorted(tasks, key=lambda x: x["task_id"])) + ")",
             'CASE="${CASES[$SLURM_ARRAY_TASK_ID]}"',
             *_ARRAY_CD_LINES,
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
    objective's `aggregate` then combines across cases (`normalization: "uncertainty"` divides by sigma: the
    case's `reference_uncertainty`, else the quantity's `uncertainty`). Use `roles=("train",)` for the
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
                sig = (by_id[cid].get("reference_uncertainty") or {}).get(name, q.get("uncertainty"))
                scale = ref if norm == "reference" else _sigma_of(sig, f"{cid}:{name}") if norm == "uncertainty" else float(norm)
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
            "n_cases_declared": n_total,
            "failure_rate": n_failed / max(n_total, 1)}


# ============================================================================= STUDY RECORD (docs/shared-source-of-truth/STUDY_RECORD_SPEC.md)
# The artifacts ARE the protocol. Every function below produces or consumes one of the typed
# files in the study record: results_db.jsonl (§4), STATE.json (§2), verdicts/ (§3),
# phases/ (§7), and the stop rules / bounds protocol of contracts/design.contract.json (§6).
# Issue #208 is why: a screen row that beat the optimizer never entered the DB, a stop
# threshold computed from the FINE baseline was labelled COARSE, and a judge verdict lived
# only in a chat reply. Each of those is now a refusal or a flag here, and a gate row in
# gate-cfd.sh reads the same files.

import ast
import csv
import datetime
import hashlib
import math
import re

DB_ROW_KEYS = ("eval_id", "phase", "generation", "fidelity", "params", "objective",
               "feasible", "status", "job_id", "wall_s", "case_dir", "ts")
STATES = ("INTAKE", "PLAN", "PLAN_VERIFIED", "BUILD", "VALIDATE", "MESH_SETTLED", "BASELINE_DONE", "SWEEP",
          "CONSULT_REQUESTED", "CONTRACT_RECEIVED", "CAMPAIGN_PLANNED", "DESIGN_REVIEWED", "SCREEN", "OPTIMIZE",
          "CONFIRM", "FINAL_EVAL", "MODEL_TRAIN", "APOSTERIORI", "ANALYZE", "JUDGE", "POST", "REVISE",
          "NEEDS_INFO", "DONE")
VERDICT_ROLES = ("plan", "analyst", "judge")  # STUDY_RECORD_SPEC §3
VERDICT_VALUES = ("PASS", "PASS_WITH_LIMITATIONS", "FAIL", "REVISE")
SCIENCE_VALUES = ("PASS", "PASS_WITH_LIMITATIONS", "FAIL")
# judge_checks rows by verdict axis (spec §3.1): INTEGRITY = the record (files, provenance, process) — decided by the
# runner alone and fixable without a scientific re-review; SCIENCE = whether the result is right and what limits it.
INTEGRITY_CHECKS = ("manifest", "contract", "screen_rows", "phases_present", "bounds_report", "provenance",
                    "design_review", "issue_record", "db_without_campaign")
SCIENCE_CHECKS = ("db_min", "stop_rederived", "bound_active", "ident_claims", "lockbox", "metric_recompute")
PRODUCER_KINDS = ("subagent", "cosolver", "human")
STOP_TYPES = ("target_met", "budget", "stall", "feasibility_collapse", "validation_stall")
JUDGE_CAMPAIGN_CHECKS = ("db_min", "stop_rederived")


def _utcnow():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _is_finite(x):
    return _is_num(x) and math.isfinite(float(x))


def _write_json_atomic(path, doc):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, p)
    return str(p)


# ----------------------------------------------------------------------------- §1 progress.log (the live trace)
# STUDY_ROOT/progress.log: one line per finished piece of a long step, appended, never rewritten. Agents append their
# own lines by hand; the libraries' long commands append theirs here, so work done inside a batch job (a driver
# stretch, a harvested array) leaves a trace even when the turn that started it is cut off.
PROGRESS_FILE = "progress.log"


def _is_study_root(root):
    """A study record (STUDY_RECORD_SPEC §1) has STATE.json or run_manifest.json at its top."""
    root = Path(root)
    return (root / "STATE.json").is_file() or (root / "run_manifest.json").is_file()


def _progress_field(v, n=300):
    s = " ".join(str("-" if v is None else v).split()).replace("|", "/")
    return (s[: n - 3] + "...") if len(s) > n else (s or "-")


def append_progress(study_root, who, piece, result, ref=None):
    """Append one line to STUDY_ROOT/progress.log, in the agents' format
    `<UTC time> | <who> | - | <piece> | <result> | <file or job id>` (the task id is `-`: the lead's task board maps job
    ids to tasks); the reference gains `job $SLURM_JOB_ID` when the command runs inside a Slurm job. Written only when
    progress.log exists or the folder is a study (STATE.json or run_manifest.json). Best effort: never raises (an
    unwritable log is skipped) and returns the line written, else None."""
    try:
        root = Path(study_root)
        path = root / PROGRESS_FILE
        if not path.is_file() and not _is_study_root(root):
            return None
        refs = [str(ref)] if ref not in (None, "") else []
        jid = str(os.environ.get("SLURM_JOB_ID") or "").strip()
        if jid:
            refs.append(f"job {jid}")
        line = " | ".join(_progress_field(x) for x in (_utcnow(), who, "-", piece, result, "; ".join(refs)))
        with open(str(path), "a") as f:
            f.write(line + "\n")
        return line
    except Exception:                     # noqa: BLE001 - a progress line is a trace, never the reason a command fails
        return None


# ----------------------------------------------------------------------------- shared records: a file lock
# Several workers can finish at the same time (one wave of tasks). A read-modify-write of a shared record (the run
# manifest, skills_read.json) then loses whichever write lands first. _locked_file serializes the writers with an
# O_EXCL lock file next to the record, which works on any shared filesystem.
LOCK_STALE_S = 600          # a locked write takes well under a second; a lock this old was left by a dead writer


class _locked_file:
    """`with _locked_file(path):` holds `<path>.lock` for a few lines; waits up to wait_s for another holder, takes
    over a lock older than LOCK_STALE_S, and removes only its own lock."""

    def __init__(self, path, wait_s=120):
        self.lock = Path(path).with_name(Path(path).name + ".lock")
        self.wait_s = float(wait_s)
        self.token = None

    def __enter__(self):
        import time as _t
        import uuid
        self.lock.parent.mkdir(parents=True, exist_ok=True)
        self.token = uuid.uuid4().hex
        deadline = _t.time() + self.wait_s
        while True:
            try:
                fd = os.open(str(self.lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                try:
                    age = _t.time() - self.lock.stat().st_mtime
                except FileNotFoundError:
                    continue
                if age > LOCK_STALE_S:
                    try:
                        self.lock.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                if _t.time() > deadline:
                    raise CampaignError(f"{self.lock} is held ({age:.0f} s old): another writer is updating it, so run "
                                        f"the command again; delete the lock only if no task is running")
                _t.sleep(0.5)
                continue
            with os.fdopen(fd, "w") as f:
                f.write(self.token)
            return self

    def __exit__(self, *exc):
        try:
            if self.lock.read_text() == self.token:
                self.lock.unlink()
        except OSError:
            pass
        return False


def _merge_keys(dst, src, prefix, overwritten):
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            _merge_keys(dst[k], v, f"{prefix}{k}.", overwritten)
        else:
            if k in dst and dst[k] != v:
                overwritten.append(f"{prefix}{k}")
            dst[k] = v


def manifest_merge(manifest, part, *, replace=(), wait_s=120):
    """Merge `part` (a JSON object of the keys you write) into the run manifest under a lock, so tasks writing it at
    the same time never lose each other's keys. Objects merge key by key (models.<model>, mesh.cases.<case>); any
    other value replaces the old one; a top-level key named in `replace` is replaced whole (a block its writer
    recomputes, such as campaign_result). Creates the manifest when it does not exist. Returns {"path", "changed",
    "overwritten"}: the dotted keys whose earlier value differed -- a key there you did not mean to change was another
    writer's, so say so in your report."""
    if not isinstance(part, dict) or not part:
        raise CampaignError("manifest_merge: the part must be a non-empty JSON object of the keys you write")
    mp = Path(manifest)
    with _locked_file(mp, wait_s) as lk:
        doc = json.loads(mp.read_text()) if mp.exists() else {}
        if not isinstance(doc, dict):
            raise CampaignError(f"manifest_merge: {mp} is not a JSON object")
        before = json.dumps(doc, sort_keys=True)
        overwritten = []
        for k in replace:
            if k in part:
                if k in doc and doc[k] != part[k]:
                    overwritten.append(k)
                doc[k] = part[k]
        _merge_keys(doc, {k: v for k, v in part.items() if k not in replace}, "", overwritten)
        changed = json.dumps(doc, sort_keys=True) != before
        if changed:
            tmp = mp.with_name(f"{mp.name}.{lk.token}.tmp")
            tmp.write_text(json.dumps(doc, indent=2) + "\n")
            os.replace(tmp, mp)
    return {"path": str(mp), "changed": changed, "overwritten": overwritten}


# The design contract's envelope stays in the contract; plan.campaign carries every other key verbatim
# (STUDY_RECORD_SPEC §6), the optional ones too (e.g. `validation`, which a validation_stall stop rule needs).
CONTRACT_ENVELOPE = ("schema", "producer", "identity_class", "for_handoff", "produced_at")
# plan.campaign keys that are the architect's own: built from the validated cases (PHASE 1), never from the contract.
PLAN_CAMPAIGN_OWN = ("suite", "split")


def promote_contract(manifest, contract, *, wait_s=120):
    """Copy the design contract into `plan.campaign` under the manifest lock, so the plan IS the contract, never a
    retyping of it (plancheck CAMPCONTRACT compares the two). Every key of the contract except its envelope
    (CONTRACT_ENVELOPE) is copied whole, plus `contract` (its path: relative to the manifest's folder when inside it,
    else absolute) and `for_handoff`. The
    architect's own keys (`suite`, `split`) are kept; any other key of an earlier plan.campaign is dropped and listed,
    so no draft value survives beside the contract's. Refuses a contract that is not a JSON object or lacks
    parameters or stop_rules, and a manifest that does not exist or whose `plan` is not an object. Returns {"path",
    "copied", "kept", "dropped", "beside_manifest"}: beside_manifest is False when the contract is not the
    contracts/design.contract.json plancheck compares: the one under plan.environment.study_root when that is an
    existing folder (relative to the manifest's), else the one next to the manifest."""
    cp, mp = Path(contract), Path(manifest)
    try:
        ct = json.loads(cp.read_text())
    except (OSError, ValueError) as e:
        raise CampaignError(f"promote_contract: cannot read {cp} as JSON ({e})")
    if not isinstance(ct, dict):
        raise CampaignError(f"promote_contract: {cp} is not a JSON object")
    missing = [k for k in ("parameters", "stop_rules") if not ct.get(k)]
    if missing:
        raise CampaignError(f"promote_contract: {cp} has no {' or '.join(missing)}; check it with "
                            f"`gate.sh contractcheck` before promoting it")
    if not mp.is_file():
        raise CampaignError(f"promote_contract: no manifest at {mp}; write the plan first")
    base = mp.resolve().parent
    try:
        sr = str(((json.loads(mp.read_text()).get("plan") or {}).get("environment") or {}).get("study_root") or "")
    except (OSError, ValueError, AttributeError):
        sr = ""
    if sr and (base / sr).is_dir():                       # an absolute study_root replaces base, as in the gate
        base = (base / sr).resolve()
    beside = cp.resolve() == (base / "contracts" / "design.contract.json").resolve()
    rel = os.path.relpath(cp.resolve(), mp.resolve().parent)
    camp = {k: v for k, v in ct.items() if k not in CONTRACT_ENVELOPE}
    camp["contract"] = str(cp.resolve()) if rel.startswith("..") else rel
    camp["for_handoff"] = ct.get("for_handoff")
    with _locked_file(mp, wait_s) as lk:
        doc = json.loads(mp.read_text())
        if not isinstance(doc, dict) or not isinstance(doc.get("plan", {}), dict):
            raise CampaignError(f"promote_contract: {mp} is not a JSON object with a `plan` object")
        plan = doc.setdefault("plan", {})
        old = plan.get("campaign") if isinstance(plan.get("campaign"), dict) else {}
        kept = {k: old[k] for k in PLAN_CAMPAIGN_OWN if k in old}
        dropped = sorted(k for k in old if k not in camp and k not in kept)
        plan["campaign"] = {**camp, **kept}
        tmp = mp.with_name(f"{mp.name}.{lk.token}.tmp")
        tmp.write_text(json.dumps(doc, indent=2) + "\n")
        os.replace(tmp, mp)
    return {"path": str(mp), "copied": sorted(camp), "kept": sorted(kept), "dropped": dropped,
            "beside_manifest": beside}

# ----------------------------------------------------------------------------- §4 results_db.jsonl
def validate_db_row(row):
    """Return `row` if it is a §4 row; raise CampaignError naming the first defect.

    The two refusals that matter most: a row with status "failed" MUST carry objective
    null (a failed case never gets a made-up value), and a row with no objective can never
    be feasible (there is nothing for incumbent() to rank).
    """
    if not isinstance(row, dict):
        raise CampaignError("db row must be a mapping")
    missing = [k for k in DB_ROW_KEYS if k not in row]
    if missing:
        raise CampaignError(f"db row {row.get('eval_id')!r} is missing keys {missing} (§4 schema)")
    eid = row["eval_id"]
    if not isinstance(eid, str) or not eid.strip():
        raise CampaignError("db row needs a non-empty string eval_id")
    if not isinstance(row["phase"], str) or not row["phase"].strip():
        raise CampaignError(f"db row {eid!r}: phase must be a non-empty string")
    gen = row["generation"]
    if gen is not None and (not isinstance(gen, int) or isinstance(gen, bool) or gen < 0):
        raise CampaignError(f"db row {eid!r}: generation must be null or a non-negative int")
    if not isinstance(row["fidelity"], str) or not row["fidelity"].strip():
        raise CampaignError(f"db row {eid!r}: fidelity must be a non-empty string (contract fidelity name)")
    if not isinstance(row["params"], dict) or not row["params"]:
        raise CampaignError(f"db row {eid!r}: params must be a non-empty mapping")
    obj = row["objective"]
    if obj is not None and not _is_finite(obj):
        raise CampaignError(f"db row {eid!r}: objective must be null or a finite number (got {obj!r})")
    if not isinstance(row["feasible"], bool):
        raise CampaignError(f"db row {eid!r}: feasible must be a bool")
    if not isinstance(row["status"], str) or not row["status"].strip():
        raise CampaignError(f"db row {eid!r}: status must be a non-empty string")
    if row["status"] == "failed":
        if obj is not None:
            raise CampaignError(
                f"db row {eid!r}: status 'failed' with objective {obj!r} — a failed case is recorded "
                "with objective null, feasible false; never a made-up value (§4)")
        if row["feasible"] is not False:
            raise CampaignError(f"db row {eid!r}: status 'failed' must have feasible false")
    if obj is None and row["feasible"] is True:
        raise CampaignError(f"db row {eid!r}: feasible true with no objective — nothing to rank")
    if row["job_id"] is not None and not isinstance(row["job_id"], str):
        raise CampaignError(f"db row {eid!r}: job_id must be null or a string")
    if row["wall_s"] is not None and not _is_finite(row["wall_s"]):
        raise CampaignError(f"db row {eid!r}: wall_s must be null or a finite number")
    if not isinstance(row["case_dir"], str):
        raise CampaignError(f"db row {eid!r}: case_dir must be a string")
    if not isinstance(row["ts"], str) or not row["ts"].strip():
        raise CampaignError(f"db row {eid!r}: ts must be a non-empty ISO-8601 string")
    sup = row.get("supersedes")
    if sup is not None and not (isinstance(sup, list) and all(isinstance(x, str) and x.strip() for x in sup)):
        raise CampaignError(f"db row {eid!r}: supersedes must be a list of eval_ids")
    return row


_DB_PROVENANCE_DEFAULTS = {"job_id": None, "wall_s": None, "case_dir": ""}


def db_append(db_path, row):
    """Append ONE validated §4 row to results_db.jsonl. Append-only: the file is never rewritten.

    The eight scientific keys (eval_id, phase, generation, fidelity, params, objective, feasible,
    status) are strict. The four provenance keys are bookkeeping, not science, so an absent one is
    filled rather than refused: job_id/wall_s -> null, case_dir -> "", ts -> now (UTC). A row with
    a wrong objective is a wrong result; a row with no job id is merely harder to audit.
    eval_id is unique within a DB (phase files and bound reports key on it); a re-run of a failed
    point gets a new eval_id (e.g. '<id>_r1'), it does not replace the old row.
    """
    if isinstance(row, dict):
        row = {**_DB_PROVENANCE_DEFAULTS, "ts": _utcnow(), **row}
    validate_db_row(row)
    p = Path(db_path)
    for r in read_db(p):
        if r.get("eval_id") == row["eval_id"]:
            raise CampaignError(
                f"eval_id {row['eval_id']!r} is already in {p} — results_db is append-only and "
                "eval_ids are unique; record a re-run under a new eval_id")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return str(p)


# Phases that touch held-out (lockbox) cases: their rows are a TEST score, never a candidate for "best".
LOCKBOX_PHASES = ("final", "aposteriori", "baseline_check")
# Case roles in a suite: `train` cases make the objective; `validation` cases choose among candidates and may stop the
# search; `guardrail` cases must not get worse than the nominal parameters; `test` cases are scored once (lockbox).
# Validation and guardrail rows are phase CHECK_PHASE with fidelity role_fidelity(target, role): their own objective.
CASE_ROLES = ("train", "validation", "guardrail", "test")
CHECK_ROLES = ("validation", "guardrail")
CHECK_PHASE = "validation"


def superseded_ids(db_rows):
    """The eval_ids a later row supersedes: a row's optional `supersedes` list names earlier rows that are not results
    (e.g. a case that ignored the parameters, run again after the fix with `tuning_lib.py confirm --rerun`). The DB
    stays append-only: those rows are kept, but they are never the best (incumbent), never count as done, and are
    left out of HEALTHRESPONSE."""
    out = set()
    for r in db_rows or ():
        s = r.get("supersedes") if isinstance(r, dict) else None
        if isinstance(s, (list, tuple)):
            out.update(str(x) for x in s)
    return out


def incumbent(db_rows, fidelity):
    """THE definition of best: the feasible row with the minimum objective at `fidelity`.

    None if no feasible row exists at that fidelity (fidelity=None ranks across all
    fidelities, which is only meaningful for a single-fidelity study). Ties keep the first
    row recorded. There is no other definition — not the optimizer's internal best, not the
    last generation's best, not a number in a chat reply. On #208 the optimizer's incumbent
    (2.4179e-3) was reported while a screen row at 2.1303e-3 sat in the same DB.
    A row another row supersedes (superseded_ids) is skipped.
    """
    db_rows = db_rows if isinstance(db_rows, (list, tuple)) else list(db_rows)
    gone = superseded_ids(db_rows)
    best = None
    for r in db_rows:
        if (fidelity is not None and r.get("fidelity") != fidelity) or r.get("feasible") is not True:
            continue
        if gone and r.get("eval_id") in gone:
            continue
        if r.get("phase") in LOCKBOX_PHASES or r.get("phase") == CHECK_PHASE:   # a held-out or role-check score is
            continue                                                            # never the calibrated best
        o = r.get("objective")
        if not _is_finite(o):
            continue
        if best is None or o < best["objective"]:
            best = r
    return best



def x0_from_db(db_rows, fidelity):
    """The optimizer's starting point: incumbent(db, fidelity).params. Raises if there is none."""
    inc = incumbent(db_rows, fidelity)
    if inc is None:
        raise CampaignError(
            f"no feasible row at fidelity {fidelity!r} — cannot choose x0; the screen (or anchor) "
            "must enter results_db before the optimizer starts")
    return dict(inc["params"])


def db_range(db_rows, fidelity):
    """{min, min_eval_id, max, n} over feasible rows at `fidelity` — the phase-result summary (§7)."""
    vals = [(r["objective"], r["eval_id"]) for r in db_rows
            if r.get("fidelity") == fidelity and r.get("feasible") is True and _is_finite(r.get("objective"))]
    if not vals:
        return {"min": None, "min_eval_id": None, "max": None, "n": 0}
    lo = min(vals, key=lambda t: t[0])
    return {"min": lo[0], "min_eval_id": lo[1], "max": max(v for v, _ in vals), "n": len(vals)}


# ----------------------------------------------------------------------------- §6 stop rules
def role_fidelity(fidelity, role):
    """The fidelity label of a row scored on the `role` cases (validation, guardrail): its own objective, so it never
    competes with training rows at `fidelity` (incumbent, confirmations and stop rules all compare by fidelity)."""
    return f"{fidelity}@{role}"


def check_roles(contract):
    """The role checks a contract asks for: the validation/guardrail roles contract.validation.roles names, in that
    order. Nothing is defaulted: a role the contract does not name is neither checked nor used to choose."""
    val = contract.get("validation") if isinstance(contract, dict) else None
    named = val.get("roles") if isinstance(val, dict) else None
    return [r for r in CHECK_ROLES if r in (named or [])]


def nominal_params(contract):
    """The contract's nominal parameter values {name: nominal}: the reference the role checks compare with. A row
    with these parameters is the nominal reference, whatever its eval_id (a re-run included). {} when none is named."""
    ps = contract.get("parameters") if isinstance(contract, dict) else None
    return {k: v["nominal"] for k, v in (ps or {}).items() if isinstance(v, dict) and _is_finite(v.get("nominal"))}


def _is_nominal(row, nominal):
    return bool(nominal) and _health_same_params(row.get("params"), nominal)


def validation_selection(db_rows, contract, accept_breach=False):
    """Choose the deliverable among the points checked on the role cases the contract names (check_roles): with
    `validation`, the lowest validation score; with `guardrail` alone, the lowest training score at the target
    fidelity; with `guardrail` named, only among the points whose guardrail score is not worse than the nominal
    reference's (the row with the contract's nominal parameters) by more than validation.guardrail_tol_frac. Ties keep
    the better training score. Only points with a training row at the target fidelity count. Returns {status: chosen
    | chosen_accepted | no_candidate | all_breach, by, chosen, candidates, reason}; chosen = {params, eval_id,
    objective (training, target fidelity), validation, guardrail, breach}. With every point in breach, nothing is
    chosen unless `accept_breach` (the owner accepted it: their decision is recorded)."""
    c = contract if isinstance(contract, dict) else {}
    val = c.get("validation") if isinstance(c.get("validation"), dict) else {}
    tf = (c.get("optimizer") or {}).get("target_fidelity")
    tol = float(val.get("guardrail_tol_frac") or 0.0) if _is_finite(val.get("guardrail_tol_frac") or 0.0) else 0.0
    roles = check_roles(c)
    if not roles:
        return {"status": "no_candidate", "by": None, "chosen": None, "candidates": [],
                "reason": "the contract names no validation or guardrail role (contract.validation.roles)"}
    by = "validation" if "validation" in roles else "guardrail"
    nom = nominal_params(c)

    def ok_row(r, fid):
        return r.get("fidelity") == fid and r.get("feasible") is True and _is_finite(r.get("objective"))
    grows = [r for r in db_rows if ok_row(r, role_fidelity(tf, "guardrail"))]
    gref = next((r for r in reversed(grows) if _is_nominal(r, nom)), None)      # the latest check of the reference
    srows = [r for r in db_rows if ok_row(r, role_fidelity(tf, by))]
    train = [r for r in db_rows if ok_row(r, tf) and r.get("phase") not in LOCKBOX_PHASES and r.get("phase") != CHECK_PHASE]
    cands = []
    for v in reversed(srows):                  # the latest check of a point counts
        p = v.get("params")
        if not isinstance(p, dict) or any(_health_same_params(p, x["params"]) for x in cands):
            continue
        tr = [r for r in train if _health_same_params(p, r.get("params"))]
        if not tr:
            continue
        t_best = min(tr, key=lambda r: float(r["objective"]))
        g = next((r for r in reversed(grows) if _health_same_params(p, r.get("params"))), None)
        breach = None
        if "guardrail" in roles:
            if gref is None:
                breach = "no guardrail reference (the contract's nominal parameters on the guardrail cases)"
            elif g is None:
                breach = "guardrail not checked"
            else:
                ref = float(gref["objective"])
                if float(g["objective"]) > ref + tol * abs(ref):
                    breach = f"guardrail {float(g['objective']):.6g} > nominal {ref:.6g} (tolerance {tol:g})"
        cands.append({"params": dict(p), "eval_id": t_best["eval_id"], "objective": float(t_best["objective"]),
                      "validation": float(v["objective"]) if by == "validation" else None,
                      "validation_eval_id": v.get("eval_id") if by == "validation" else None,
                      "guardrail": float(g["objective"]) if g else None, "breach": breach})
    if not cands:
        return {"status": "no_candidate", "by": by, "chosen": None, "candidates": [],
                "reason": f"no point with a training row at {tf!r} has a {by} score: run role-check"}
    ok = [x for x in cands if not x["breach"]]
    if not ok and not accept_breach:
        return {"status": "all_breach", "by": by, "chosen": None, "candidates": cands,
                "reason": "every checked point breaches a guardrail: the owner decides"}
    pool = ok or cands
    ch = min(pool, key=(lambda x: (x["validation"], x["objective"])) if by == "validation" else (lambda x: x["objective"]))
    what = "validation score" if by == "validation" else "training score among the guardrail-checked points"
    return {"status": "chosen" if ok else "chosen_accepted", "by": by, "chosen": ch, "candidates": cands,
            "reason": (f"lowest {what}: {len(ok)} admissible of {len(cands)} checked point(s)" if ok else
                       f"every checked point breaches a guardrail; the owner accepted the lowest {what}")}


_BASIS_TOKEN = re.compile(r"baseline\.([A-Za-z_][A-Za-z0-9_]*)")


def eval_basis(basis, baseline):
    """Evaluate a stop-rule `basis` ('0.9 * baseline.objective_coarse') against a baseline dict.

    Only numbers, + - * /, parentheses and baseline.<key> names are allowed. An unknown key
    raises — a basis that names a baseline nobody measured is not a threshold.
    """
    if not isinstance(basis, str) or not basis.strip():
        raise CampaignError("basis must be a non-empty string such as '0.9 * baseline.objective_coarse'")

    def _sub(m):
        k = m.group(1)
        if not isinstance(baseline, dict) or k not in baseline:
            raise CampaignError(
                f"basis names baseline.{k} but the baseline has no {k!r} (have {sorted(baseline or {})})")
        if not _is_finite(baseline[k]):
            raise CampaignError(f"baseline.{k} is not a finite number: {baseline[k]!r}")
        return repr(float(baseline[k]))

    expr = _BASIS_TOKEN.sub(_sub, basis)
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise CampaignError(f"basis {basis!r} is not an arithmetic expression: {e}") from None
    # Python < 3.8 parses a number as ast.Num (value in .n), not ast.Constant, so a valid basis was refused there.
    # Looked up only there: ast.Num is deprecated from 3.8 and removed in 3.14 (the gate's _basis_eval does the same).
    _num_node = getattr(ast, "Num", None) if sys.version_info < (3, 8) else None

    def _ev(n):
        if isinstance(n, ast.Expression):
            return _ev(n.body)
        if isinstance(n, ast.Constant) and _is_num(n.value):
            return float(n.value)
        if _num_node is not None and isinstance(n, _num_node) and _is_num(n.n):
            return float(n.n)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = _ev(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            a, b = _ev(n.left), _ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if b == 0:
                raise CampaignError(f"basis {basis!r} divides by zero")
            return a / b
        raise CampaignError(f"basis {basis!r}: only numbers, + - * / and baseline.<key> are allowed")

    return _ev(tree)


def _history_bests_and_restarts(history):
    bests, restarts = [], 0
    for h in history or []:
        if isinstance(h, dict):
            b = h.get("best", h.get("objective"))
            if _is_finite(b):
                bests.append(float(b))
            r = h.get("restarts", 0)
            if _is_num(r):
                restarts = max(restarts, int(r))
            if h.get("restart") is True:
                restarts = max(restarts, sum(1 for x in history if isinstance(x, dict) and x.get("restart") is True))
        elif _is_finite(h):
            bests.append(float(h))
    return bests, restarts


def _restarts_of(state, history):
    if isinstance(state, dict):
        for k in ("restarts_used", "restarts"):
            v = state.get(k)
            if isinstance(v, int) and not isinstance(v, bool):
                return v
            if isinstance(v, list):
                return len(v)
    return _history_bests_and_restarts(history)[1]


def _baseline_of(baseline):
    """Accept the handoff request (inputs.baseline), a contract (baseline), or a plain dict."""
    if not isinstance(baseline, dict):
        return None
    inp = baseline.get("inputs")
    if isinstance(inp, dict) and isinstance(inp.get("baseline"), dict):
        return inp["baseline"]
    if isinstance(baseline.get("baseline"), dict):
        return baseline["baseline"]
    return baseline if any(_is_num(v) for v in baseline.values()) else None


def stop_check(contract, db_rows, state=None, baseline=None):
    """Evaluate every contract stop rule against the results_db after a generation completed.

    contract  -- the design contract (or plan.campaign) carrying `stop_rules` and, optionally,
                 `optimizer.{screen_fidelity,target_fidelity}` and `baseline`.
    state     -- the optimizer's JSON sidecar (tuning_lib): {generation, history, restarts_used |
                 restarts: [{at_generation}], incumbent_obj, ...}. `history` is one entry per
                 completed generation ({"generation", "best", ...} or a bare best objective) and
                 drives `stall` (judged since the last restart). The DB decides how many
                 generations ran (distinct optimize generations) and which is current (the
                 latest); state.generation/history are used only when the DB has no optimize rows.
    baseline  -- the handoff request dict (inputs.baseline is used), the contract, or a plain
                 {objective_coarse, objective_fine, ...}; every target_met threshold is
                 RECOMPUTED from its `basis` against it.

    Rule semantics
      target_met           needs `fidelity`; incumbent(db, fidelity).objective <= threshold, rows
                           of other fidelities never count. With basis + baseline the threshold
                           is recomputed; a stated threshold more than 1 % off is FLAGGED (the
                           #208 mislabel: 0.00249 = 0.9 x FINE baseline, labelled coarse) and the
                           recomputed value is the one compared.
      budget               generations_done (distinct optimize generations in the DB) >=
                           max_generations, or optimize rows >= max_evals.
      stall                running best improved by < min_rel_improvement over the last
                           `window` generations; fires only once `max_restarts` restarts are
                           used, otherwise action is "restart".
      feasibility_collapse feasible fraction of THIS generation's rows < min_feasible_fraction.
      validation_stall     the best validation score (role checks at the target fidelity, the nominal reference excluded) improved by
                           < min_rel_improvement over the last `window` role-check batches (one batch, one job, is one check).
    Precedence of `rule_id`/`reason`: target_met, feasibility_collapse, budget, stall, validation_stall.

    Returns {"stop": bool, "action": "continue"|"restart"|"stop", "rule_id", "reason",
             "checked": [per-rule detail dicts], "incumbent": DB incumbent row at the optimizer's
             screen fidelity (or the first target_met fidelity), "generations_done", "fired": [ids],
             "provisional": bool, "flags": [...], "evaluated": {id: detail}, "generation"}.
    `provisional` is True when a target_met fired at a fidelity other than
    optimizer.target_fidelity (confirm there before claiming) or when any flag was raised.
    A state.incumbent_obj that is WORSE than the DB incumbent is flagged: the optimizer's
    internal best is not the campaign's best.
    """
    rules = contract.get("stop_rules") if isinstance(contract, dict) else None
    if not isinstance(rules, list) or not rules:
        raise CampaignError("contract has no stop_rules — a campaign without a declared stop runs until the budget kills it")
    opt = contract.get("optimizer") or {}
    target_fid, screen_fid = opt.get("target_fidelity"), opt.get("screen_fidelity")
    bl = _baseline_of(baseline) or _baseline_of(contract.get("baseline"))
    state = state if isinstance(state, dict) else {}
    opt_rows = [r for r in db_rows if r.get("phase") == "optimize"
                and isinstance(r.get("generation"), int) and not isinstance(r.get("generation"), bool)]
    gens = sorted({r["generation"] for r in opt_rows})
    history = state.get("history") or []
    # The DB is the source of truth for "how many generations ran" and "which is current": the
    # optimizer's state.generation is the NEXT index in an ask/tell loop. Only without optimize
    # rows do we fall back to the state (generation) and the history (count).
    if gens:
        generation, done = gens[-1], len(gens)
    else:
        generation = state.get("generation")
        if generation is not None and (not isinstance(generation, int) or isinstance(generation, bool) or generation < 0):
            raise CampaignError("state.generation must be a non-negative generation index")
        done = len(_history_bests_and_restarts(history)[0])
    if not history and gens:
        history = []
        for g in gens:
            inc_g = incumbent([r for r in opt_rows if r["generation"] <= g], screen_fid)
            history.append({"generation": g, "best": inc_g["objective"] if inc_g else None})
    restarts = _restarts_of(state, history)
    # stall is judged on the history SINCE the last restart (state.restarts[-1].at_generation), else all of it
    rs = state.get("restarts")
    last_restart = None
    if isinstance(rs, list) and rs and isinstance(rs[-1], dict) and _is_num(rs[-1].get("at_generation")):
        last_restart = int(rs[-1]["at_generation"])
    hist_since = [h for h in history if last_restart is None or not isinstance(h, dict)
                  or not _is_num(h.get("generation")) or h["generation"] >= last_restart]
    n_opt = len(opt_rows)

    fired, flags, evaluated, checked, reasons = [], [], {}, [], {}
    provisional, restart_advised, restart_rid, restart_reason = False, False, None, None
    seen_ids = set()
    for i, rule in enumerate(rules):
        if not isinstance(rule, dict):
            raise CampaignError(f"stop_rules[{i}] must be a mapping")
        rid = str(rule.get("id") or f"stop_rules[{i}]")
        if rid in seen_ids:
            raise CampaignError(f"duplicate stop rule id {rid!r}")
        seen_ids.add(rid)
        typ = rule.get("type")
        if typ not in STOP_TYPES:
            raise CampaignError(f"{rid}: type must be one of {STOP_TYPES} (got {typ!r})")
        detail = {"id": rid, "type": typ, "fired": False}

        if typ == "target_met":
            fid = rule.get("fidelity")
            if not isinstance(fid, str) or not fid.strip():
                raise CampaignError(
                    f"{rid}: target_met needs 'fidelity' — a threshold compared against rows of an "
                    "unstated fidelity is the #208 mislabel (coarse rows judged by a fine-derived number)")
            thr, basis = rule.get("threshold"), rule.get("basis")
            if thr is None and basis is None:
                raise CampaignError(f"{rid}: target_met needs a 'threshold' and/or a 'basis'")
            if thr is not None and not _is_finite(thr):
                raise CampaignError(f"{rid}: threshold must be a finite number")
            recomputed, mismatch = None, False
            if basis is not None and bl:
                recomputed = eval_basis(basis, bl)
                if thr is not None:
                    rel = abs(float(thr) - recomputed) / (abs(recomputed) or 1.0)
                    if rel > 0.01:
                        mismatch = True
                        flags.append(
                            f"{rid}: stated threshold {float(thr):.7g} differs from basis {basis!r} = "
                            f"{recomputed:.7g} by {100 * rel:.1f}% — mislabelled fidelity or stale baseline; "
                            "the recomputed value is used")
                        provisional = True
            elif thr is None:
                raise CampaignError(f"{rid}: has only a basis but no baseline to evaluate it against")
            use = recomputed if (thr is None or mismatch) else float(thr)
            inc = incumbent(db_rows, fid)
            met = inc is not None and inc["objective"] <= use
            detail.update({"fidelity": fid, "threshold_used": use, "threshold_stated": thr,
                           "threshold_recomputed": recomputed, "incumbent": (inc or {}).get("objective"),
                           "incumbent_eval_id": (inc or {}).get("eval_id"), "fired": met})
            if met:
                fired.append(rid)
                msg = f"{rid}: incumbent {inc['objective']:.7g} ({inc['eval_id']}) <= {use:.7g} at {fid}"
                if target_fid and fid != target_fid:
                    provisional = True
                    msg += f" (provisional: confirm at {target_fid})"
                reasons[rid] = msg

        elif typ == "budget":
            mg, me = rule.get("max_generations"), rule.get("max_evals")
            if mg is None and me is None:
                raise CampaignError(f"{rid}: budget needs max_generations and/or max_evals")
            hit_g = isinstance(mg, int) and not isinstance(mg, bool) and done >= mg
            hit_e = isinstance(me, int) and not isinstance(me, bool) and n_opt >= me
            detail.update({"generations_done": done, "max_generations": mg, "optimize_rows": n_opt,
                           "max_evals": me, "fired": bool(hit_g or hit_e)})
            if hit_g or hit_e:
                fired.append(rid)
                reasons[rid] = f"{rid}: budget reached ({done} generations, {n_opt} optimize rows)"

        elif typ == "stall":
            w, mri = rule.get("window"), rule.get("min_rel_improvement")
            mr = rule.get("max_restarts", 0)
            if not isinstance(w, int) or isinstance(w, bool) or w < 1:
                raise CampaignError(f"{rid}: stall needs an integer window >= 1")
            if not _is_finite(mri) or mri < 0:
                raise CampaignError(f"{rid}: stall needs min_rel_improvement >= 0")
            if not isinstance(mr, int) or isinstance(mr, bool) or mr < 0:
                raise CampaignError(f"{rid}: max_restarts must be a non-negative int")
            detail.update({"window": w, "min_rel_improvement": mri, "max_restarts": mr,
                           "restarts_used": restarts, "since_restart_at": last_restart})
            stalled, rel = None, None
            if gens:
                # the DB decides: incumbent BEFORE the window (screen/anchor rows + earlier generations)
                # vs the incumbent now, over the last `w` generations since the last restart
                since = [g for g in gens if last_restart is None or g >= last_restart]
                detail["generations_since_restart"] = len(since)
                if len(since) >= w:
                    window = since[-w:]
                    # The FIRST window after a start or restart measures from the end of its first generation:
                    # otherwise the optimizer's opening jump away from the screen counts as progress and a plateau
                    # is detected a generation late. Later windows compare with everything before them, as before.
                    cut = window[0] + 1 if (window[0] == since[0] and w >= 2) else window[0]
                    if cut != window[0]:
                        detail["window_baseline"] = f"incumbent after generation {window[0]} (first window)"
                    before = [r for r in db_rows if r.get("phase") != "optimize"
                              or (isinstance(r.get("generation"), int) and r["generation"] < cut)]
                    inc_b, inc_n = incumbent(before, screen_fid), incumbent(db_rows, screen_fid)
                    if inc_b is not None and inc_n is not None:
                        ob, on = inc_b["objective"], inc_n["objective"]
                        rel = (ob - on) / abs(ob) if ob else 0.0
                        detail["window_generations"] = window
                        stalled = rel < mri
            else:   # no optimize rows yet: judge the history the optimizer kept
                bests, _ = _history_bests_and_restarts(hist_since)
                detail["generations_in_history"] = len(bests)
                if len(bests) > w:
                    ref, cur = min(bests[:-w]), min(bests)
                    rel = (ref - cur) / abs(ref) if ref else 0.0
                    stalled = rel < mri
            if rel is not None:
                detail["rel_improvement_over_window"] = rel
            if stalled is None:
                detail["note"] = f"not enough generations for a stall window of {w}"
            else:
                detail["stalled"] = stalled
                if stalled and restarts >= mr:
                    detail["fired"] = True
                    fired.append(rid)
                    reasons[rid] = (f"{rid}: incumbent improved {100 * rel:.2f}% (< {100 * mri:g}%) over the last "
                                    f"{w} generations with {restarts}/{mr} restarts used")
                elif stalled:
                    detail["advice"] = f"restart ({restarts}/{mr} used)"
                    restart_advised, restart_rid = True, rid
                    restart_reason = (f"{rid}: incumbent improved {100 * rel:.2f}% (< {100 * mri:g}%) over the last "
                                      f"{w} generations; restart {restarts + 1}/{mr}")

        elif typ == "validation_stall":
            w, mri = rule.get("window"), rule.get("min_rel_improvement")
            if not isinstance(w, int) or isinstance(w, bool) or w < 1:
                raise CampaignError(f"{rid}: validation_stall needs an integer window >= 1")
            if not _is_finite(mri) or mri < 0:
                raise CampaignError(f"{rid}: validation_stall needs min_rel_improvement >= 0")
            _vf = role_fidelity(((contract or {}).get("optimizer") or {}).get("target_fidelity"), "validation")
            _nom = nominal_params(contract)
            seq, _last = [], None
            for r in db_rows:                # one role-check batch (one job) is one check: its best point counts
                if not (r.get("phase") == CHECK_PHASE and r.get("fidelity") == _vf and r.get("feasible") is True
                        and _is_finite(r.get("objective")) and not _is_nominal(r, _nom)):
                    continue
                j = re.sub(r"_\d+$", "", str(r["job_id"])) if r.get("job_id") else None   # an array: <job>_<task>
                if seq and ((j is not None and j == _last) or re.search(r"_r\d+$", str(r.get("eval_id", "")))):
                    seq[-1] = min(seq[-1], float(r["objective"]))   # the same batch, or a re-run of its failed point
                else:
                    seq.append(float(r["objective"]))
                _last = j
            detail.update({"window": w, "min_rel_improvement": mri, "validation_checks": len(seq)})
            if len(seq) > w:
                ref, cur = min(seq[:-w]), min(seq)
                rel = (ref - cur) / abs(ref) if ref else 0.0
                detail["rel_improvement_over_window"] = rel
                if rel < mri:
                    detail["fired"] = True
                    fired.append(rid)
                    reasons[rid] = (f"{rid}: the validation score improved {100 * rel:.2f}% (< {100 * mri:g}%) over the "
                                    f"last {w} checks")
            else:
                detail["note"] = f"{len(seq)} validation check(s); the rule needs more than {w}"

        else:  # feasibility_collapse
            mf = rule.get("min_feasible_fraction")
            if not _is_finite(mf) or not 0 < mf <= 1:
                raise CampaignError(f"{rid}: feasibility_collapse needs min_feasible_fraction in (0, 1]")
            if gens:
                scope_rows, scope = [r for r in opt_rows if r["generation"] == generation], f"generation {generation}"
            else:
                scope_rows, scope = [r for r in db_rows if r.get("phase") == "screen"], "screen"
            if not scope_rows:
                flags.append(f"{rid}: no rows in scope ({scope}) — feasibility not evaluated")
                detail.update({"n_rows": 0, "scope": scope})
            else:
                frac = sum(1 for r in scope_rows if r.get("feasible") is True) / len(scope_rows)
                hit = frac < mf
                detail.update({"n_rows": len(scope_rows), "scope": scope, "feasible_fraction": frac,
                               "min_feasible_fraction": mf, "fired": hit})
                if hit:
                    fired.append(rid)
                    reasons[rid] = f"{rid}: feasible fraction {frac:.2f} < {mf:g} in {scope}"
        evaluated[rid] = detail
        checked.append(detail)

    inc_fid = screen_fid or next((r.get("fidelity") for r in rules if r.get("type") == "target_met"), None)
    db_inc = incumbent(db_rows, inc_fid)
    s_inc = state.get("incumbent_obj")
    if _is_finite(s_inc) and db_inc is not None and float(s_inc) > db_inc["objective"] + 1e-12:
        flags.append(f"optimizer incumbent_obj {float(s_inc):.7g} is worse than the DB incumbent "
                     f"{db_inc['objective']:.7g} ({db_inc['eval_id']}, {db_inc['phase']}) — the campaign's best is "
                     "the DB minimum, not the optimizer's internal best")
    order = {"target_met": 0, "feasibility_collapse": 1, "budget": 2, "stall": 3, "validation_stall": 4}
    first = min(fired, key=lambda rid: order[evaluated[rid]["type"]]) if fired else None
    action = "stop" if fired else ("restart" if restart_advised else "continue")
    reason = "; ".join(reasons[r] for r in sorted(fired, key=lambda rid: order[evaluated[rid]["type"]])) \
        if fired else (restart_reason if restart_advised else "no stop rule fired")
    if not fired and restart_advised:
        first = restart_rid
    return {"stop": bool(fired), "action": action, "rule_id": first, "reason": reason, "checked": checked,
            "incumbent": db_inc, "generations_done": done, "fired": fired, "provisional": provisional,
            "flags": flags, "evaluated": evaluated, "generation": generation}


# ----------------------------------------------------------------------------- §6 bounds protocol
def _bounds_of(parameters):
    out = {}
    for name, spec in (parameters or {}).items():
        b = spec.get("bounds") if isinstance(spec, dict) else spec
        if not (isinstance(b, (list, tuple)) and len(b) == 2 and all(_is_finite(x) for x in b)) or not b[1] > b[0]:
            raise CampaignError(f"parameter {name!r}: bounds must be [lb, ub] with ub > lb (got {b!r})")
        out[name] = (float(b[0]), float(b[1]))
    if not out:
        raise CampaignError("no parameters with bounds")
    return out


def bound_report(rows, parameters, near_frac, fidelity=None, top_k=None):
    """Feasible rows (best first) whose params sit within `near_frac` of a bound:
    [{eval_id, objective, near: ['Cb1@ub', ...]}].

    Position is fractional in [lb, ub]: <= near_frac is '@lb', >= 1-near_frac is '@ub'; a value
    outside the bounds is reported the same way. `parameters` is the contract's
    {name: {"bounds": [lb, ub], ...}} (or {name: [lb, ub]}). `fidelity` restricts the rows,
    `top_k` keeps the k best. An incumbent on a bound means the optimum may lie outside the
    box — report it, and widen only with a recorded bounds_decision (§6 bounds_protocol).
    """
    if not _is_finite(near_frac) or not 0 <= near_frac < 0.5:
        raise CampaignError("near_frac must be in [0, 0.5) — e.g. the contract's bounds_protocol.near_bound_frac")
    if top_k is not None and (not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1):
        raise CampaignError("top_k must be a positive int or None")
    bounds = _bounds_of(parameters)
    cand = [r for r in rows if r.get("feasible") is not False and _is_finite(r.get("objective"))
            and (fidelity is None or r.get("fidelity") == fidelity)]
    cand.sort(key=lambda r: float(r["objective"]))
    out = []
    for r in cand:
        params = r.get("params") or r.get("parameters") or {}
        near = []
        for name, (lb, ub) in bounds.items():
            v = params.get(name)
            if not _is_finite(v):
                continue
            frac = (float(v) - lb) / (ub - lb)
            if frac <= near_frac:
                near.append(f"{name}@lb")
            elif frac >= 1.0 - near_frac:
                near.append(f"{name}@ub")
        if near:
            out.append({"eval_id": r.get("eval_id"), "objective": r.get("objective"), "near": near})
            if top_k is not None and len(out) >= top_k:
                break
    return out


# ----------------------------------------------------------------------------- §7 phase result files
_PHASE_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def phase_result_path(study_root, phase):
    return Path(study_root) / "phases" / f"{phase}_result.json"


def write_phase_result(study_root, phase, payload):
    """Write phases/<phase>_result.json (schema, phase, produced_at added; producer required)."""
    if not isinstance(phase, str) or not _PHASE_NAME.fullmatch(phase):
        raise CampaignError(f"phase must be an identifier like 'screen' or 'optimize_gen02' (got {phase!r})")
    if not isinstance(payload, dict):
        raise CampaignError("phase result payload must be a mapping")
    if not str(payload.get("producer", "")).strip():
        raise CampaignError("phase result needs a 'producer' — a result nobody owns cannot be re-run or questioned")
    if "phase" in payload and payload["phase"] != phase:
        raise CampaignError(f"payload.phase {payload['phase']!r} != {phase!r}")
    old = _json_or_none(phase_result_path(study_root, phase))
    if isinstance(old, dict) and old.get("producer") == "import" and payload.get("producer") != "import":
        raise CampaignError(f"{phase_result_path(study_root, phase)} is an imported piece (import_piece): a phase of "
                            "this study needs its own name, and an import is never overwritten")
    doc = dict(payload)
    doc["schema"] = SCHEMA_VERSION
    doc["phase"] = phase
    doc.setdefault("produced_at", _utcnow())
    return _write_json_atomic(phase_result_path(study_root, phase), doc)


def require_phase(study_root, phase):
    """Refuse to proceed unless phases/<phase>_result.json exists; return its contents."""
    p = phase_result_path(study_root, phase)
    if not p.is_file():
        raise CampaignError(
            f"cannot start: required phase result is missing — {p} (phase {phase!r} was never recorded; "
            "run it, or write its result file with write_phase_result, before the next phase)")
    try:
        d = json.loads(p.read_text())
    except Exception as e:
        raise CampaignError(f"{p} is not valid JSON: {e}") from None
    if d.get("phase") != phase:
        raise CampaignError(f"{p} records phase {d.get('phase')!r}, expected {phase!r}")
    return d


def record_phase_from_db(study_root, phase, *, producer, db_path=None, generation=None, contract=None, extra=None):
    """Write phases/<phase>_result.json summarising that phase's results-DB rows (count, feasible, fidelity, best).

    Every phase that put rows in the DB needs this file (judge_checks phases_present, gate row CAMPPHASES); call it
    after each batch instead of hand-writing the file. For phase 'optimize' pass `generation` (file optimize_genNN).
    With the design `contract`, a bounds_decision is recorded from its bounds_protocol: rows at or better than the
    incumbent that sit near a bound are reported, not widened (judge_checks bounds_report); widening a bound is a
    separate, explicit decision."""
    rows = read_db(db_path or Path(study_root) / "results_db.jsonl")
    if phase == "optimize":
        if generation is None:
            raise CampaignError("phase 'optimize' needs the generation")
        sel = [r for r in rows if r.get("phase") == "optimize" and r.get("generation") == int(generation)]
        name = f"optimize_gen{int(generation):02d}"
    else:
        sel = [r for r in rows if r.get("phase") == phase]
        name = phase
    if not sel:
        raise CampaignError(f"no results_db rows for phase {name!r}: run it before recording it")
    feas = [r for r in sel if r.get("feasible") is True and _is_finite(r.get("objective"))]
    best = min(feas, key=lambda r: float(r["objective"])) if feas else None
    objs = [float(r["objective"]) for r in feas]
    payload = {"producer": str(producer), "source": "results_db", "n_cases": len(sel), "n_rows": len(sel),
               "n_converged": sum(1 for r in sel if r.get("status") in ("converged", "ok")),   # the driver writes ok
               "n_failed": sum(1 for r in sel if r.get("status") in ("failed", "error")), "n_feasible": len(feas),
               "fidelity": sorted({str(r.get("fidelity")) for r in sel}),
               "job_ids": sorted({str(r["job_id"]).split("_")[0] for r in sel if r.get("job_id")}),
               "db_range": {"min": min(objs), "min_eval_id": best.get("eval_id"), "max": max(objs)} if best else None,
               "eval_ids": [r.get("eval_id") for r in sel],
               "best": {"eval_id": best.get("eval_id"), "objective": float(best["objective"])} if best else None}
    if generation is not None:
        payload["generation"] = int(generation)
    if isinstance(contract, dict) and contract.get("parameters"):
        bp = contract.get("bounds_protocol") or {}
        fids = {r.get("fidelity") for r in sel}
        inc = incumbent(rows, next(iter(fids)) if len(fids) == 1 else None)
        near = [b for b in bound_report(sel, contract["parameters"], bp.get("near_bound_frac", 0.05))
                if inc is None or float(b["objective"]) <= float(inc["objective"])]
        payload["bounds_decision"] = {"decision": "reported_not_widened" if near else "none_needed",
                                      "basis": bp.get("action") or "contract bounds_protocol", "near_bound_rows": near[:5]}
    if extra:
        payload.update(extra)
    return write_phase_result(study_root, name, payload)


# ----------------------------------------------------------------------------- §2 STATE.json
def _validate_state(d):
    if not isinstance(d, dict):
        raise CampaignError("STATE must be a mapping")
    if d.get("schema") != SCHEMA_VERSION:
        raise CampaignError(f"STATE.schema must be {SCHEMA_VERSION} (got {d.get('schema')!r})")
    if not str(d.get("study_id", "")).strip():
        raise CampaignError("STATE.study_id is required")
    if d.get("state") not in STATES:
        raise CampaignError(f"STATE.state {d.get('state')!r} is not one of {STATES}")
    g = d.get("generation")
    if g is not None and (not isinstance(g, int) or isinstance(g, bool) or g < 0):
        raise CampaignError("STATE.generation must be null or a non-negative int")
    hist = d.get("history", [])
    if not isinstance(hist, list):
        raise CampaignError("STATE.history must be a list")
    for i, h in enumerate(hist):
        if not isinstance(h, dict) or h.get("state") not in STATES:
            raise CampaignError(f"STATE.history[{i}] must be a mapping with a valid state")
    if not isinstance(d.get("open", {}), dict):
        raise CampaignError("STATE.open must be a mapping")
    return d


def read_state(study_root):
    """STATE.json as a dict, validated; None when absent (which means the state is INTAKE, §2.2)."""
    p = Path(study_root) / "STATE.json"
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text())
    except Exception as e:
        raise CampaignError(f"{p} is not valid JSON: {e}") from None
    return _validate_state(d)


def write_state(study_root, state):
    """Validate and write STATE.json (atomic replace). The turn ends here."""
    _validate_state(state)
    return _write_json_atomic(Path(study_root) / "STATE.json", state)


def advance_state(study_root, new_state, *, by, study_id=None, generation=None, next_step=None, note=None, cost_usd=None):
    """Move STATE.json to `new_state`: stamp entered_at from the clock, record who, append the history entry.

    The same state and generation again (a turn that only writes `next`) keeps entered_at, so the time per state
    stays readable; it adds a history entry (`at`, not `entered_at`) only with a note or a cost figure. A new
    generation is a transition. Never type a timestamp into the record: a hand-typed time once preceded the event it recorded and was then
    hand-'corrected' to pass a gate. Creates STATE.json when it is absent (then `study_id` is required)."""
    if new_state not in STATES:
        raise CampaignError(f"state {new_state!r} is not one of {STATES}")
    if not str(by or "").strip():
        raise CampaignError("advance_state needs `by` (the identity making the transition)")
    cur = read_state(study_root)
    if cur is None:
        if not str(study_id or "").strip():
            raise CampaignError("STATE.json is absent: pass study_id to create it")
        cur = {"schema": SCHEMA_VERSION, "study_id": str(study_id), "state": new_state, "generation": None,
               "open": {}, "history": []}
    now = _utcnow()
    moved = (cur.get("state") != new_state or not cur.get("entered_at")
             or (generation is not None and int(generation) != cur.get("generation")))
    if moved:
        cur["state"], cur["entered_at"], cur["entered_by"] = new_state, now, str(by)
    if generation is not None:
        cur["generation"] = int(generation)
    if next_step is not None:
        cur["next"] = str(next_step)
    if moved or note or cost_usd is not None:
        h = {"state": new_state, ("entered_at" if moved else "at"): now, "by": str(by)}
        if generation is not None:
            h["generation"] = int(generation)
        if note:
            h["note"] = str(note)
        if cost_usd is not None:
            h["cost_usd"] = float(cost_usd)
        cur.setdefault("history", []).append(h)
    write_state(study_root, cur)
    return cur


# ----------------------------------------------------------------------------- §5 handoffs
_HANDOFF_ID = re.compile(r"h-\d{3,}")


def handoff_path(study_root, hid, kind):
    """handoffs/<hid>.<kind>.json, kind in {'request', 'response'}."""
    if not isinstance(hid, str) or not _HANDOFF_ID.fullmatch(hid):
        raise CampaignError(f"handoff id must look like 'h-001' (got {hid!r})")
    if kind not in ("request", "response"):
        raise CampaignError("handoff kind must be 'request' or 'response'")
    return Path(study_root) / "handoffs" / f"{hid}.{kind}.json"


HANDOFF_KINDS = ("design", "advice", "implement")
# A handoff addresses an identity CLASS of whatever team the task uses (cfd_scientist_agent, machine_learning_agent,
# materials_discovery_agent, chemist, ...): lowercase snake or kebab case, the convention every team uses (the engine
# also allows capitals), never a session or display name. The
# responder records its reads under this exact role, so a malformed target ("ParameterTuningAgent") could never be
# answered. Literature questions go to the coadvisor in plain words, not a handoff.
_IDENTITY_CLASS = re.compile(r"[a-z][a-z0-9]*(?:[_-][a-z0-9]+)*")
# A typo guard, never a restriction: a class CLOSE to one of these but not equal is refused as a likely misspelling
# (a misspelt tuner would also skip the design consult's baseline check); any other class is accepted as written.
_KNOWN_CLASSES = ("cfd_scientist_agent", "machine_learning_agent", "parameter_tuning_agent", "data_analysis_agent")
_SUBAGENT_ROLES = ("cfd_architect", "cfd_worker", "cfd_analyst", "cfd_judge")   # delegated by their lead, no session


def write_handoff_request(study_root, hid, *, frm, to_identity_class, question, inputs, deliverable,
                          from_issue=None, tracking_issue=None, kind="design"):
    """Write handoffs/<hid>.request.json (§5) with requested_at from the clock.

    kind: `design` (default) — a contract the requester will run a campaign or train from; `advice` — a complete
    written answer (or a contract); `implement` — a self-contained piece the helper runs itself, with its own
    tools (solver-free for a specialist; the CFD lead runs simulations).
    A DESIGN consult to parameter_tuning_agent must carry the MEASURED baseline in inputs.baseline and is refused
    before phases/baseline_result.json exists (HANDOFFSEQ): the order is enforced here, not by a typed time.
    Advice and implementation requests (e.g. the ML agent asking the tuner) carry no CFD baseline.
    An existing request is never overwritten; use a new id."""
    p = handoff_path(study_root, hid, "request")
    if p.exists():
        raise CampaignError(f"{p} already exists — a handoff is a record; use a new id instead of rewriting it")
    for k, v in (("frm", frm), ("to_identity_class", to_identity_class), ("question", question), ("deliverable", deliverable)):
        if not str(v or "").strip():
            raise CampaignError(f"handoff request needs {k}")
    if not isinstance(inputs, dict) or not inputs:
        raise CampaignError("handoff request needs a non-empty inputs mapping (the measured facts the helper designs against)")
    if kind not in HANDOFF_KINDS:
        raise CampaignError(f"handoff kind must be one of {HANDOFF_KINDS} (got {kind!r})")
    if to_identity_class == "literature_agent":
        raise CampaignError("a literature question goes to the coadvisor in plain words (message_coadvisor; cosolver_message_coadvisor where "
                            "tools carry the server prefix): literature_agent "
                            "answers with a report, not a handoff response")
    if not isinstance(to_identity_class, str) or not _IDENTITY_CLASS.fullmatch(to_identity_class):
        raise CampaignError(f"--to must be an identity class as the team's roster names it, e.g. machine_learning_agent "
                            f"(got {to_identity_class!r}); a literature question goes to the coadvisor in plain words")
    if to_identity_class in _SUBAGENT_ROLES:
        raise CampaignError(f"{to_identity_class} is a sub-agent its lead delegates to, not a session a handoff can reach: "
                            "address its lead")
    import difflib
    _near = difflib.get_close_matches(to_identity_class, _KNOWN_CLASSES, n=1, cutoff=0.85)
    if _near and _near[0] != to_identity_class:
        raise CampaignError(f"--to {to_identity_class!r} looks like a misspelling of {_near[0]!r}; any other class the "
                            "team names is accepted as written")
    if to_identity_class == "parameter_tuning_agent" and kind == "design":
        if not isinstance(inputs.get("baseline"), dict) or not inputs["baseline"]:
            raise CampaignError("a design consult needs inputs.baseline: the measured objective per fidelity, solve time, cores (§5); "
                                 "a request that is not a CFD design consult is --kind advice or --kind implement")
        if not phase_result_path(study_root, "baseline").is_file():
            raise CampaignError("design consult requested before the baseline is measured: phases/baseline_result.json "
                                "is missing (§5, gate row HANDOFFSEQ) — measure the baseline first")
        # a settled mesh is part of the measured facts: the design searches on the production mesh (cfd-mesh-independence)
        man = _json_or_none(Path(study_root) / "run_manifest.json")
        mesh_ = (man.get("mesh") or {}) if isinstance(man, dict) and isinstance(man.get("mesh"), dict) else {}
        prod = mesh_.get("production")
        im = inputs.get("mesh") if isinstance(inputs.get("mesh"), dict) else {}
        if isinstance(mesh_.get("cases"), dict) and mesh_.get("cases"):
            ic = im.get("cases") if isinstance(im.get("cases"), dict) else {}

            def _cells(x):
                try:
                    return None if isinstance(x, bool) else float(x)
                except (TypeError, ValueError):
                    return None

            def _studied(blk):            # the case's own study recorded a mesh finer than its production mesh
                raw = blk.get("levels") if isinstance(blk.get("levels"), list) else []
                lv = sorted((l for l in raw if isinstance(l, dict) and l.get("name") and (_cells(l.get("cells")) or 0) > 0),
                            key=lambda l: _cells(l["cells"]))
                nm = [str(l["name"]) for l in lv]
                return str(blk.get("production")) in nm and nm.index(str(blk.get("production"))) < len(nm) - 1
            studied = {c for c, b in mesh_["cases"].items() if isinstance(b, dict) and _studied(b)}
            ok = (im.get("production") == "production" and set(ic) == set(mesh_["cases"])
                  and ((im.get("finer") == "finer") if studied else not im.get("finer"))
                  and all(isinstance(v, dict) and v.get("production") for v in ic.values())
                  and all(isinstance(ic[c].get("change_pct"), dict) and ic[c]["change_pct"] and ic[c].get("finer") for c in studied))
            if not ok:
                raise CampaignError("a design consult on a suite with settled meshes needs inputs.mesh = {\"production\": "
                                    "\"production\", \"cases\": {<case id>: {\"production\": <mesh>, ...}}} with every case "
                                    f"of the manifest ({sorted(mesh_['cases'])}); a case with its own refinement study "
                                    f"({sorted(studied) or 'none here'}) also gives \"finer\": <mesh> and \"change_pct\": "
                                    "{<quantity>: <%>}, and then the block has \"finer\": \"finer\" and \"tolerance_pct\"; a "
                                    f"suite on trusted meshes whose spot-check is waived has no finer mesh — got {im or None}")
        elif prod and str(im.get("production")) != str(prod):
            raise CampaignError(f"a design consult on a study with a settled mesh needs inputs.mesh (production {prod!r}, the finer "
                                f"mesh, change_pct per tracked quantity, tolerance_pct) — got {im or None}")
    doc = {"schema": SCHEMA_VERSION, "id": hid, "status": "requested", "from": str(frm), "from_issue": from_issue,
           "to_identity_class": str(to_identity_class), "tracking_issue": tracking_issue, "question": str(question),
           "inputs": inputs, "deliverable": str(deliverable), "kind": kind, "requested_at": _utcnow()}
    return _write_json_atomic(p, doc)


def write_handoff_response(study_root, hid, *, by, status="answered", contract=None, pr=None, note=None, missing=None,
                           manifest=None, outputs=None, kind=None, request_source=None):
    """Write handoffs/<hid>.response.json with answered_at from the clock. `answered` names what it delivers, by the
    request's kind: a `design` request (or one with no kind) needs the contract path; an `advice` request needs the
    contract or a `note` linking the complete written answer; an `implement` request needs the helper's own `manifest`
    and its `outputs`. `NEEDS_INFO` needs the `missing` list. `unavailable` is the helper's finished result that the
    request cannot be met: it names the manifest that declares the gap (`manifest`) and the gap in one line (`note`).
    Only `answered` is ever consumed.

    A request file that never reached this checkout (not pushed, or another path) does not stop the answer: with
    `request_source` (the link of the tracking issue or comment that carries the request's text) the response is
    written anyway, recording that source, with `kind` as given (else read from what it delivers) and `by` as the
    answering role. The requester consumes it against its own request file as usual.

    The response also CARRIES the responder's skill reads (`skills_read`): the rows of this study's skills_read.json
    whose role is the request's to_identity_class, recorded in the responder's own checkout. The requester never copies
    that file (two copies overwrite each other); mark_handoff_consumed adds the carried rows to the requester's record,
    where its gate (SKILLREAD) checks them. An answered design or advice response without one is still written, with a
    printed warning (SKILLREAD then WARNs; a read record is never something to make up); an implemented piece's reads
    live in the helper's own study, under its own gate."""
    req = handoff_path(study_root, hid, "request")
    source = str(request_source or "").strip()
    if not req.is_file() and not source:
        raise CampaignError(f"no request {req} here: fetch it from the requester's pushed branch (the coadvisor's relay "
                            "names the branch and the path). If it is not there, answer from the tracking issue's text "
                            "anyway: give --request-source <the issue or comment link that carries the request> and "
                            "--kind advice|implement|design; the response records that source")
    if status not in ("answered", "NEEDS_INFO", "declined", "blocked", "unavailable"):
        raise CampaignError("response status must be answered, NEEDS_INFO, declined, blocked or unavailable")
    if status == "NEEDS_INFO" and not missing:
        raise CampaignError("a NEEDS_INFO response must list what is missing")
    if status == "unavailable" and not (str(manifest or "").strip() and str(note or "").strip()):
        raise CampaignError("an unavailable response names the manifest that declares the gap (--manifest) and the gap "
                            "in one line (--note)")
    if req.is_file():
        reqd = _json_or_none(req)
        if not isinstance(reqd, dict):
            raise CampaignError(f"{req} is not a JSON object — cannot answer it")
        rkind = reqd.get("kind") or "design"
        reader = str(reqd.get("to_identity_class") or "").strip()
        source = ""
    else:                         # answered from the tracking issue's text
        rkind = kind or ("implement" if manifest and outputs else "advice" if note else "design")
        reader = str(by or "").strip() if _IDENTITY_CLASS.fullmatch(str(by or "").strip()) else ""
    if rkind not in HANDOFF_KINDS:
        raise CampaignError((f"{req} has kind {rkind!r}" if req.is_file() else f"--kind {rkind!r}")
                            + f"; it must be one of {HANDOFF_KINDS}")
    # the helper's OWN reads: its role, recorded here (`via` marks a row an earlier consumption relayed in)
    carried = [r for r in _skills_read_for_update(study_root)["read"]
               if isinstance(r, dict) and reader and r.get("role") == reader and r.get("name") and r.get("sha256")
               and not r.get("via")]
    outs = [str(o) for o in (outputs if isinstance(outputs, (list, tuple)) else [outputs]) if str(o or "").strip()] \
        if outputs else []
    no_reads = False
    if status == "answered":
        if rkind == "design" and not str(contract or "").strip():
            raise CampaignError("an answered design consult must name the contract it delivers")
        if rkind == "advice" and not (str(contract or "").strip() or str(note or "").strip()):
            raise CampaignError("an answered advice request names its contract, or links the complete written answer (note)")
        if rkind == "implement" and not (str(manifest or "").strip() and outs):
            raise CampaignError("an answered implementation names the helper's own manifest and its outputs")
        no_reads = rkind in ("design", "advice") and not carried
    if not str(by or "").strip():
        raise CampaignError("handoff response needs `by`")
    if no_reads:
        print(f"WARNING: no skill read recorded here for role {reader or '<your role>'}: the response carries none, so the "
              f"requester's SKILLREAD row will WARN. If you opened skills for this answer, record them (campaign_lib.py "
              f"record_skill_read {study_root} <SKILL.md> [...] --role {reader or '<your role>'}) and write the response "
              f"again; never record a skill you did not open", file=sys.stderr)
    doc = {"schema": SCHEMA_VERSION, "id": hid, "status": status, "by": str(by), "kind": rkind, "contract": contract,
           "pr": pr, "answered_at": _utcnow()}
    if manifest:
        doc["manifest"] = str(manifest)
    if outs:
        doc["outputs"] = outs
    if note:
        doc["note"] = str(note)
    if missing:
        doc["missing"] = list(missing) if isinstance(missing, (list, tuple)) else [str(missing)]
    if source:
        doc["request_source"] = source
        if not kind:
            doc["kind_inferred"] = True       # read from what it delivers; the requester's consume step compares
    if carried:
        doc["skills_read"] = carried
    return _write_json_atomic(handoff_path(study_root, hid, "response"), doc)


def push_hint(path, why):
    """The commands that commit and push one record file the other side reads from your pushed branch, with your
    repo, branch and path filled in (a generic line outside a git checkout). Printed by handoff-request and
    handoff-response; it runs nothing."""
    import shlex
    import subprocess
    p = Path(path).resolve()

    def _git(*a):
        try:
            r = subprocess.run(["git", "-C", str(p.parent), *a], capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""
    top = _git("rev-parse", "--show-toplevel")
    if not top:
        return f"NEXT: commit and push {p.name} — {why}"
    branch = _git("symbolic-ref", "--short", "HEAD")     # also on a branch with no commit yet; empty when detached
    rel, q = os.path.relpath(p, top), shlex.quote(os.path.relpath(p, top))
    msg = shlex.quote((p.name[:-5] if p.name.endswith(".json") else p.name).replace(".", " "))   # "h-001 request"
    commit = f"cd {shlex.quote(top)} && git add {q} && git commit -m {msg} -- {q}"
    check = f"board.py commit-check {shlex.quote(top)}   (the shared rule before any push)"
    if not branch:
        return (f"NEXT: commit and push it now — {why}. This checkout is on no branch (detached HEAD): first\n"
                f"  git switch -c <your issue's branch>\n  {commit}\n  {check}\n"
                f"  git push -u origin <your issue's branch>\n  (path {rel})")
    return (f"NEXT: commit and push it now — {why}:\n  {commit}\n  {check}\n"
            f"  git push -u origin {shlex.quote(branch)}\n  (branch {branch}, path {rel})")


def mark_handoff_consumed(study_root, hid, *, by):
    """Set the request's status to consumed (after its contract passes its check), stamped from the clock, and add
    the skill reads its response carries (the addressed role's only) to this study's skills_read.json, once each
    (tagged `via: <hid>`); upload that file to STUDY_ROOT again. Refused until the answered response is here: fetch it
    from the helper's pull request first. Never copy the responder's own skills_read.json."""
    req = handoff_path(study_root, hid, "request")
    if not req.is_file():
        raise CampaignError(f"no request {req}")
    d = _json_or_none(req)
    if not isinstance(d, dict):
        raise CampaignError(f"{req} is not a JSON object")
    rp = handoff_path(study_root, hid, "response")
    resp = _json_or_none(rp)
    if isinstance(resp, dict) and resp.get("status") not in (None, "answered"):
        raise CampaignError(f"no answered response at {rp}: this one is {resp.get('status')!r}, and a NEEDS_INFO, declined, "
                            f"blocked or unavailable response is not consumed")
    if not isinstance(resp, dict) or resp.get("status") != "answered":
        raise CampaignError(f"no answered response at {rp} — fetch it from the helper's pull request first (it carries "
                            f"the helper's skill reads)")
    reader = str(d.get("to_identity_class") or "").strip()
    # never refused here: a response written without the request (from the tracking issue's text) may answer another
    # kind, or carry reads under another role name; say so, so the requester checks before relying on it
    rk, pk = d.get("kind") or "design", resp.get("kind") or "design"
    has = {"design": bool(resp.get("contract")), "advice": bool(resp.get("contract") or resp.get("note")),
           "implement": bool(resp.get("manifest") and resp.get("outputs"))}
    need = {"design": "a contract", "advice": "a contract or a note linking the written answer",
            "implement": "the helper's manifest and outputs"}
    if rk in has and not has[rk]:
        print(f"WARNING: {hid} asked for {rk} ({need[rk]}); the response is {pk} and names none: check that it "
              f"answers what you asked before you rely on it, or ask the helper (consumed anyway)", file=sys.stderr)
    other = sorted({str(r.get("role")) for r in (resp.get("skills_read") or [])
                    if isinstance(r, dict) and r.get("role") and r.get("role") != reader})
    if other:
        print(f"WARNING: the response carries skill reads for {', '.join(other)}, not {reader or 'the addressed role'}: "
              f"not added. Ask the helper to record them with --role {reader or '<its class>'} and answer again; never "
              f"record them yourself", file=sys.stderr)
    carried = [r for r in (resp.get("skills_read") or []) if isinstance(r, dict) and r.get("name")
               and r.get("sha256") and r.get("role") and r.get("role") == reader]
    if carried:
        sr = _skills_read_for_update(study_root)
        have = {(r.get("name"), r.get("role"), r.get("sha256")) for r in sr["read"] if isinstance(r, dict)}
        new = [dict(r, via=hid) for r in carried if (r["name"], r["role"], r["sha256"]) not in have]
        if new:
            sr["read"].extend(new)
            _write_json_atomic(Path(study_root) / SKILLS_READ_FILE, sr)
    d["status"], d["consumed_at"], d["consumed_by"] = "consumed", _utcnow(), str(by)
    return _write_json_atomic(req, d)


# ----------------------------------------------------------------------------- §3 verdict files
def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _limitation_problems(lims):
    """A PASS_WITH_LIMITATIONS verdict names each limitation: {id, limitation, evidence, effect_on_claim}."""
    if not isinstance(lims, list) or not lims:
        return ["verdict PASS_WITH_LIMITATIONS with no limitations[] — name each one (id, limitation, evidence), or PASS"]
    bad = [i for i, x in enumerate(lims) if not isinstance(x, dict)
           or not all(str(x.get(k, "")).strip() for k in ("id", "limitation", "evidence", "effect_on_claim"))]
    ids = [str(x.get("id")) for x in lims if isinstance(x, dict)]
    out = [f"limitations {bad} need id, limitation, evidence and effect_on_claim"] if bad else []
    if len(set(ids)) != len(ids):
        out.append("limitation ids must be unique (the report cites them)")
    odd = [i for i in ids if not re.fullmatch(r"[A-Za-z]+[0-9]+", i)]
    if odd:
        out.append(f"limitation ids must look like L1, L2 (letters then digits) so the report cites them unambiguously: {odd}")
    return out


DESIGN_REVIEW_FILE = "design_review.json"


def design_review_problems(study_root, *, contract_path=None):
    """Does verdicts/design_review.json cover the campaign that ran? -> (status, detail): PASS | FAIL | WARN (absent).

    The design review is the judge's check of plan + contract against the original issue BEFORE the campaign spends.
    It counts when it is a sub-agent's PASS on the CURRENT contract (a contract changed after the review ran an
    unreviewed design); REVISE means its findings were never closed."""
    root = Path(study_root)
    d = _json_or_none(root / "verdicts" / DESIGN_REVIEW_FILE)
    if d is None:
        return "WARN", "no verdicts/design_review.json — the campaign design was not reviewed against the issue before it ran"
    if not isinstance(d, dict):
        return "FAIL", "verdicts/design_review.json is not a JSON object"
    probs = []
    if d.get("stage") != "design":
        probs.append(f"stage is {d.get('stage')!r}, expected 'design'")
    if d.get("producer_kind") not in ("subagent", "human"):
        probs.append(f"producer_kind {d.get('producer_kind')!r} — the judge sub-agent (or a human) writes the design review, never the lead")
    v = d.get("verdict")
    if v == "REVISE":
        probs.append(f"design review is REVISE with {len(d.get('findings') or [])} finding(s) never closed by a re-review")
    elif v != "PASS":
        probs.append(f"design review verdict {v!r} not in ('PASS', 'REVISE')")
    cp = Path(contract_path) if contract_path else root / "contracts" / "design.contract.json"
    if not cp.is_file():
        if probs:
            return "FAIL", "; ".join(probs)
        return "WARN", "a design review exists but there is no contracts/design.contract.json to tie it to — not checked"
    cur = sha256_file(cp)
    rev = (d.get("subject") or {}).get("contract_sha256")
    if rev != cur:
        probs.append(f"stale or untied: reviewed contract {str(rev)[:12]} != current contract {cur[:12]} — the campaign ran on a design nobody reviewed")
    if probs:
        return "FAIL", "; ".join(probs)
    return "PASS", f"design reviewed against the issue on the current contract ({len(d.get('findings') or [])} finding(s), all closed)"


def verdict_valid(path, manifest_path, role, *, require_checks=(), checks_path=None):
    """Does verdicts/<role>_verdict.json COUNT? -> {"valid", "problems", "verdict"}.

    §3 rules: role matches; producer_kind in {subagent, cosolver, human} and NOT cosolver for
    analyst/judge (self-certification); verdict in VERDICT_VALUES; FAIL carries blockers
    each with a fix_owner; subject.manifest_sha256 equals the CURRENT manifest's sha256 (a stale
    verdict is not a verdict); `require_checks` (e.g. JUDGE_CAMPAIGN_CHECKS) all in checks_run.
    """
    if role not in VERDICT_ROLES:
        raise CampaignError(f"role must be one of {VERDICT_ROLES} (got {role!r})")
    p = Path(path)
    if not p.is_file():
        return {"valid": False, "problems": [f"{p} is missing"], "verdict": None}
    try:
        d = json.loads(p.read_text())
    except Exception as e:
        return {"valid": False, "problems": [f"{p} is not valid JSON: {e}"], "verdict": None}
    problems = []
    if not isinstance(d, dict):
        return {"valid": False, "problems": [f"{p} is not a JSON object"], "verdict": None}
    if d.get("role") != role:
        problems.append(f"role is {d.get('role')!r}, expected {role!r}")
    if not str(d.get("producer", "")).strip():
        problems.append("producer is missing")
    pk = d.get("producer_kind")
    if pk not in PRODUCER_KINDS:
        problems.append(f"producer_kind {pk!r} not in {PRODUCER_KINDS}")
    elif pk == "cosolver" and role in ("analyst", "judge"):
        problems.append(f"producer_kind=cosolver for role {role!r} — a lead-written review is "
                        "self-certification; the {role} sub-agent must write its own verdict (§3)".replace("{role}", role))
    v = d.get("verdict")
    if v not in VERDICT_VALUES:
        problems.append(f"verdict {v!r} not in {VERDICT_VALUES}")
    elif v == "PASS_WITH_LIMITATIONS":
        problems.extend(_limitation_problems(d.get("limitations")))
    elif v == "FAIL":
        bl = d.get("blockers") or []
        if not isinstance(bl, list) or not bl:
            problems.append("verdict FAIL with no blockers")
        else:
            bad = [i for i, b in enumerate(bl) if not isinstance(b, dict) or not str(b.get("fix_owner", "")).strip()]
            if bad:
                problems.append(f"blockers {bad} lack a fix_owner")
    sha = (d.get("subject") or {}).get("manifest_sha256")
    if not Path(manifest_path).is_file():
        problems.append(f"manifest {manifest_path} not found — staleness cannot be tested")
    else:
        cur = sha256_file(manifest_path)
        if sha != cur:
            problems.append(f"stale: subject.manifest_sha256 {str(sha)[:12]} != current manifest {cur[:12]} — "
                            f"a stale verdict is not a verdict; re-run the {role}")
    missing = [c for c in require_checks if c not in (d.get("checks_run") or [])]
    if missing:
        problems.append(f"checks_run lacks {missing}")
    if checks_path is not None and Path(checks_path).is_file():
        try:
            cdoc = json.loads(Path(checks_path).read_text())
        except Exception as e:
            problems.append(f"{checks_path} is not valid JSON: {e}"); cdoc = None
        if cdoc is not None:
            problems.extend(verdict_evidence_problems(d, cdoc))
    problems = list(dict.fromkeys(problems))         # the limitation rule is shared with verdict_evidence_problems
    return {"valid": not problems, "problems": problems, "verdict": d}


# ----------------------------------------------------------------------------- §4c sensitivity (is each parameter real?)
def sensitivity_report(rows, parameters, *, fidelity=None):
    """Per parameter: it VARIED across usable rows -- did the objective move at all?

    Works on any design (screen, LHS, grid, an optimizer generation); it only needs rows where the parameter
    took more than one value. Returns {param: {n_distinct, obj_spread, rel_spread, moves}}.

    A parameter that varied while the objective did not move is one of three things, none of them a finding:
    it is degenerate with another parameter, the solver never reads it (a misnamed dictionary key is silently
    ADDED to an OpenFOAM dict and then does nothing), or it is dead inside the model. Spending a budget to
    optimise it produces an arbitrary number that a re-run will not reproduce.
    """
    use = [r for r in rows if r.get("status") == "ok" and _is_finite(r.get("objective"))
           and isinstance(r.get("params"), dict) and (fidelity is None or r.get("fidelity") == fidelity)]
    objs = [float(r["objective"]) for r in use]
    span = (max(objs) - min(objs)) if len(objs) > 1 else 0.0
    scale = max(abs(o) for o in objs) if objs else 0.0
    out = {}
    for name in (parameters or {}):
        vals = {}
        for r, o in zip(use, objs):
            if name in r["params"]:
                vals.setdefault(repr(r["params"][name]), []).append(o)
        n_distinct = len(vals)
        if n_distinct < 2:
            out[name] = {"n_distinct": n_distinct, "obj_spread": None, "rel_spread": None, "moves": None,
                         "detail": "did not vary across usable rows -- cannot tell"}
            continue
        flat = [o for v in vals.values() for o in v]
        spread = max(flat) - min(flat)
        rel = spread / scale if scale > 0 else 0.0
        out[name] = {"n_distinct": n_distinct, "obj_spread": spread, "rel_spread": rel,
                     "moves": rel > 1e-9, "detail": None}
    out["_overall"] = {"n_rows": len(use), "obj_span": span, "obj_scale": scale}
    return out


def check_sensitivity(rows, parameters, *, fidelity=None, min_rel_spread=1e-9):
    """RAISE when a parameter varied and the objective did not move. Returns the report when every parameter
    that varied moved the objective (parameters that never varied are reported, not refused -- a one-at-a-time
    screen legitimately holds most of them fixed)."""
    rep = sensitivity_report(rows, parameters, fidelity=fidelity)
    dead = [k for k, v in rep.items() if not k.startswith("_") and v.get("moves") is False
            and (v.get("rel_spread") or 0.0) <= min_rel_spread]
    if dead:
        raise CampaignError(
            f"{len(dead)} parameter(s) varied without moving the objective at all: {dead}. That is an ERROR, "
            f"not a finding -- the parameter is degenerate with another, is not read by the solver (a misnamed "
            f"dict key is silently added and then ignored), or is dead inside the model. Fix it before spending "
            f"budget; an optimum reported for a parameter with no effect is arbitrary.")
    return rep


# ----------------------------------------------------------------------------- §3c lockbox.json (held-out test set discipline)
LOCKBOX_FILE = "lockbox.json"


def lockbox_read(study_root):
    p = Path(study_root) / LOCKBOX_FILE
    return json.loads(p.read_text()) if p.is_file() else None


def lockbox_init(study_root, max_contacts, test_cases=(), allowed_phases=("baseline_check", "final")):
    """Create lockbox.json once: the study's test-contact budget, the test case names, the phases allowed to touch them."""
    p = Path(study_root) / LOCKBOX_FILE
    if p.is_file():
        raise CampaignError(f"{p} exists — the lockbox is created once and only appended to")
    if not isinstance(max_contacts, int) or isinstance(max_contacts, bool) or max_contacts < 1:
        raise CampaignError("max_contacts must be a positive int")
    doc = {"schema": SCHEMA_VERSION, "max_contacts": max_contacts, "test_cases": sorted(set(map(str, test_cases))),
           "allowed_phases": list(allowed_phases), "contacts": []}
    return _write_json_atomic(p, doc)


def lockbox_record(study_root, purpose, cases, by, phase):
    """Append ONE test-set contact. Refuses (raises) when the budget would be exceeded or the phase is not allowed:
    the lead must stop, not record and continue. Returns the updated document."""
    doc = lockbox_read(study_root)
    if not isinstance(doc, dict):
        raise CampaignError(f"no {LOCKBOX_FILE} in {study_root} — lockbox_init first")
    if phase not in (doc.get("allowed_phases") or []):
        raise CampaignError(f"phase {phase!r} may not touch the test set (allowed: {doc.get('allowed_phases')})")
    if len(doc.get("contacts") or []) >= int(doc.get("max_contacts", 0)):
        raise CampaignError(f"lockbox budget exhausted: {len(doc['contacts'])} of {doc['max_contacts']} contacts used — no further test-set contact")
    if not str(purpose).strip() or not str(by).strip():
        raise CampaignError("purpose and by are required")
    doc.setdefault("contacts", []).append({"when": _utcnow(), "purpose": str(purpose), "by": str(by), "phase": phase,
                                           "cases": sorted(set(map(str, cases)))})
    _write_json_atomic(Path(study_root) / LOCKBOX_FILE, doc)
    return doc


def lockbox_extend(study_root, *, link, by):
    """Record the person's go-ahead for ONE more look at the held-out cases than the budget allows: max_contacts rises
    by one and `extensions` keeps the link, who recorded it and the budget before and after. lockbox_record then
    records the look as usual. The only way to raise the budget: editing lockbox.json by hand leaves no go-ahead on
    record. Returns the updated document."""
    doc = lockbox_read(study_root)
    if not isinstance(doc, dict):
        raise CampaignError(f"no {LOCKBOX_FILE} in {study_root} — lockbox_init first")
    if not re.match(r"https?://\S+$", str(link or "").strip()):
        raise CampaignError("the link must be the URL of the person's comment allowing one more look at the held-out cases")
    if not str(by or "").strip():
        raise CampaignError("by is required")
    old = int(doc.get("max_contacts", 0))
    doc["max_contacts"] = old + 1
    doc.setdefault("extensions", []).append({"when": _utcnow(), "link": str(link).strip(), "by": str(by),
                                             "max_contacts_before": old, "max_contacts_after": old + 1})
    _write_json_atomic(Path(study_root) / LOCKBOX_FILE, doc)
    return doc


def _lockbox_hit(test_case, case_dir, eval_id, study_root=None):
    """A held-out case name matches a row only as a whole token (between characters that are not letters or digits),
    in its eval id or its case directory taken relative to the study root: `Re1800` is not `Re180`, and a study folder
    named after a case is not a hit."""
    cd = str(case_dir or "")
    if study_root is not None and cd and os.path.isabs(cd):
        rel = os.path.relpath(cd, os.path.abspath(str(study_root)))
        if not rel.startswith(".."):
            cd = rel
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(str(test_case)) + r"(?![A-Za-z0-9])", f"{cd} {eval_id or ''}") is not None


def lockbox_violations(doc, db_rows, study_root=None):
    """DB rows that touched a test case outside the allowed phases: [{eval_id, phase, case_dir, test_case}]. Names match
    as whole tokens (_lockbox_hit); pass `study_root` so the study's own folder never matches."""
    if not isinstance(doc, dict):
        return []
    tests = [str(t) for t in (doc.get("test_cases") or [])]
    allowed = set(doc.get("allowed_phases") or [])
    out = []
    for r in db_rows:
        for t in tests:
            if t and r.get("phase") not in allowed and _lockbox_hit(t, r.get("case_dir"), r.get("eval_id"), study_root):
                out.append({"eval_id": r.get("eval_id"), "phase": r.get("phase"), "case_dir": r.get("case_dir"), "test_case": t})
    return out


def lockbox_acknowledge(study_root, eval_ids, *, link, by):
    """Record the user's decision to accept rows that touched a held-out case (`link`: their comment). Mid-run those rows
    then stop halting the driver (HEALTHLOCKBOX WARN); they stay violations at the end (gate CAMPLOCKBOX, judge_checks),
    so the report discloses them. Returns the updated document."""
    doc = lockbox_read(study_root)
    if not isinstance(doc, dict):
        raise CampaignError(f"no {LOCKBOX_FILE} in {study_root}")
    ids = sorted({str(e).strip() for e in (eval_ids or []) if str(e).strip()})
    if not ids:
        raise CampaignError("name the eval_id(s) the user accepted")
    if not re.match(r"https?://\S+$", str(link or "").strip()):
        raise CampaignError("the link must be the URL of the user's comment accepting these rows")
    if not str(by or "").strip():
        raise CampaignError("by is required")
    doc.setdefault("acknowledged", []).append({"when": _utcnow(), "eval_ids": ids, "link": str(link).strip(), "by": str(by)})
    _write_json_atomic(Path(study_root) / LOCKBOX_FILE, doc)
    return doc


APPROVALS_FILE = "approvals.json"


def record_approval(study_root, approval_id, *, by, link=None, skipped=None):
    """Record the go-ahead for an approval point the task named (the manifest's plan.team.approvals[].id): `link` to the
    owner's go-ahead comment, or `skipped` with why the guarded step never ran. Kept in approvals.json, outside the
    manifest, so recording one never makes the analyst's or judge's verdicts stale. Append-only; the deliverable gate
    (TEAMAPPROVAL) checks every approval before posting."""
    aid = str(approval_id or "").strip()
    if not aid:
        raise CampaignError("an approval id is required (plan.team.approvals[].id, e.g. A1)")
    if (link is None) == (skipped is None):
        raise CampaignError("give exactly one of --link <the owner's go-ahead comment> or --skipped <why the guarded step "
                            "never ran>")
    if link is not None and not re.match(r"https?://\S+$", str(link).strip()):
        raise CampaignError("--link must be the URL of the owner's go-ahead comment")
    if skipped is not None and not str(skipped).strip():
        raise CampaignError("--skipped needs the reason")
    if not str(by or "").strip():
        raise CampaignError("by is required")
    man = _json_or_none(Path(study_root) / "run_manifest.json")
    plan = man.get("plan") if isinstance(man, dict) and isinstance(man.get("plan"), dict) else {}
    team = plan.get("team") if isinstance(plan.get("team"), dict) else {}
    apps = team.get("approvals")
    if isinstance(apps, list) and apps:
        known = [str(a.get("id")) for a in apps if isinstance(a, dict) and a.get("id")]
        if aid not in known:
            raise CampaignError(f"approval {aid!r} is not in the manifest's plan.team.approvals (ids: {known})")
    p = Path(study_root) / APPROVALS_FILE
    doc = _json_or_none(p)
    if doc == "INVALID":
        raise CampaignError(f"{p} is not valid JSON")
    doc = doc if isinstance(doc, dict) else {"schema": SCHEMA_VERSION, "approvals": []}
    if any(isinstance(a, dict) and str(a.get("id")) == aid for a in doc.get("approvals") or []):
        raise CampaignError(f"approval {aid!r} is already recorded in {p}: a record is not rewritten")
    entry = {"id": aid, "by": str(by), "recorded_at": _utcnow()}
    entry.update({"link": str(link).strip()} if link is not None else {"skipped": str(skipped).strip()})
    doc.setdefault("approvals", []).append(entry)
    return _write_json_atomic(p, doc)


# ----------------------------------------------------------------------------- campaign health while it runs
HEALTH_ROWS = ("HEALTHRECORDS", "HEALTHANCHOR", "HEALTHLOCKBOX", "HEALTHFAILURES", "HEALTHBOUNDS", "HEALTHFIDELITY",
               "HEALTHGUARDRAIL", "HEALTHRESPONSE")
_AUTO_BOUNDS_DECISIONS = ("reported_not_widened", "none_needed")   # what record_phase_from_db writes by itself
_HEALTH_NOISE = 1e-3   # a relative difference below 0.1 % between two confirmed points is treated as noise


def _health_phase_name(r):
    ph, g = r.get("phase"), r.get("generation")
    if ph == "optimize" and isinstance(g, int) and not isinstance(g, bool):
        return f"optimize_gen{g:02d}"
    return None if ph == "anchor" else ph


def _health_same_params(a, b):
    if not isinstance(a, dict) or not isinstance(b, dict) or set(a) != set(b):
        return False
    for k in a:
        x, y = a[k], b[k]
        if _is_finite(x) and _is_finite(y):
            if abs(float(x) - float(y)) > 1e-9 * max(1.0, abs(float(x)), abs(float(y))):
                return False
        elif x != y:
            return False
    return True


def campaign_health(study_root, contract=None):
    """The running campaign's health: what no stop rule watches, read from the records alone.

    Reads results_db.jsonl, phases/, lockbox.json and the design contract (`contract` as a mapping or a path; by default
    contracts/design.contract.json, else the manifest's plan.campaign). Stop rules decide when the search is done; these
    rows say whether it is still sound. Returns {"rows": [{"id", "status": "PASS"|"WARN"|"FAIL"|"N/A", "detail"}],
    "fail": [ids], "warn": [ids], "halt": bool, "checked_at"}, one row per HEALTH_ROWS id in that order. A FAIL means
    more evaluations would only spend the budget (`tuning_lib.drive` ends its stretch on one); a WARN is for the
    study's owner to act on through the contract's protocols and the usual rules for asking. Rows:
      HEALTHRECORDS  FAIL: a DB row unreadable, or wrong in a scientific key (the provenance keys are bookkeeping).
                     WARN: a phase file missing or without rows, or a declared screen absent from the DB while the
                     search runs (the end-of-campaign gate FAILs a gap)
      HEALTHANCHOR   FAIL: the anchor failed, or screen or search rows exist with no anchor at all. WARN: an anchor
                     row with no recorded verdict
      HEALTHLOCKBOX  FAIL: a DB row touched a held-out case outside the allowed phases, or contacts exceed the budget.
                     WARN: such rows the user accepted (lockbox_acknowledge: the report discloses them)
      HEALTHFAILURES WARN: half or more of the latest generation failed or was infeasible, or that rate reached 20 %
                     and more than twice the earlier rate (above all while the incumbent improves)
      HEALTHBOUNDS   WARN: the incumbent sits within near_bound_frac of a bound with no decision beyond the library's
                     automatic record (the end gate accepts that record; mid-run is the moment to decide)
      HEALTHFIDELITY WARN: among the points confirmed at the target fidelity, the search fidelity's best is beaten there
                     by another confirmed point (beyond 0.1 %): the fidelities disagree near the optimum
      HEALTHGUARDRAIL WARN: the latest point checked on the guardrail cases is worse there than the nominal parameters
                     (beyond validation.guardrail_tol_frac): it cannot be the deliverable unless the owner accepts it
      HEALTHRESPONSE FAIL: at a fidelity, every feasible evaluation of 2+ different parameter sets returned exactly the
                     same objective while those sets give different objectives at another fidelity, or 6+ sets all
                     tie: the case does not read the parameters (e.g. coefficients hard-coded in it). The detail names
                     the exit: fix the case, then `tuning_lib.py confirm ... --rerun`, whose rows supersede the old
                     ones there. WARN: 2-5 sets tie with no such evidence (rounding or a discrete objective can tie
                     them). Each fidelity is judged on its own; held-out, role-check (validation) and superseded rows
                     are left out; ties among some points are fine (a parameter can be non-identifiable). N/A below
                     two different points
    It never raises on a bad record: a record it cannot read is itself a row."""
    root = Path(study_root)
    out = []

    def add(rid, status, detail):
        out.append({"id": rid, "status": status, "detail": str(detail)})

    man = _json_or_none(root / "run_manifest.json")
    man = man if isinstance(man, dict) else {}
    c = contract
    if c is None or isinstance(c, (str, Path)):
        c = _json_or_none(Path(c) if c is not None else root / "contracts" / "design.contract.json")
        if c is None and contract is None:      # no contract file: the plan's copy of it
            c = (man.get("plan") or {}).get("campaign") if isinstance(man.get("plan"), dict) else None
    c = c if isinstance(c, dict) else {}
    opt = c.get("optimizer") if isinstance(c.get("optimizer"), dict) else {}
    sf, tf = opt.get("screen_fidelity"), opt.get("target_fidelity")
    dbp = root / "results_db.jsonl"
    rows, bad = [], []
    if dbp.is_file():
        try:
            lines = [ln for ln in dbp.read_text().splitlines() if ln.strip()]
        except (OSError, ValueError) as e:
            lines, bad = [], [f"unreadable: {e}"]
        for i, ln in enumerate(lines, 1):
            try:
                r = json.loads(ln)
                if isinstance(r, dict):           # provenance is bookkeeping (db_append fills it): never a halt
                    r = dict(r)
                    for k, v in _DB_PROVENANCE_DEFAULTS.items():
                        if r.get(k) is None:
                            r[k] = v
                    if not r.get("ts"):
                        r["ts"] = "unknown"
                rows.append(validate_db_row(r))
            except (ValueError, CampaignError) as e:
                bad.append(f"line {i}: {e}")

    # HEALTHRECORDS
    if bad:
        add("HEALTHRECORDS", "FAIL", f"results_db.jsonl has {len(bad)} unreadable or non-§4 row(s): {bad[:2]} — the "
                                     "incumbent cannot be trusted until it is repaired, and the DB is append-only, so a "
                                     "repair is the user's decision: ask")
    elif not rows:
        add("HEALTHRECORDS", "N/A", "no evaluations in results_db.jsonl yet")
    else:
        need = sorted({n for n in (_health_phase_name(r) for r in rows) if n})
        missing = [n for n in need if not phase_result_path(root, n).is_file()]
        orphan = []
        for pp in sorted((root / "phases").glob("*_result.json")):
            n = pp.name[:-len("_result.json")]
            m = re.fullmatch(r"optimize_gen(\d+)", n)
            if m:
                has = any(r.get("phase") == "optimize" and r.get("generation") == int(m.group(1)) for r in rows)
            elif n in ("screen", "confirm", "confirm_periodic", "aposteriori"):
                has = any(r.get("phase") == n for r in rows)
            else:
                continue
            if not has:
                orphan.append(n)
        prob = []
        if missing:
            prob.append(f"phase file(s) missing for executed phase(s) {missing[:4]} (campaign_lib.py record-phase "
                        "writes one from the DB)")
        if orphan:
            prob.append(f"phase file(s) with no DB rows: {orphan[:4]}")
        if c.get("screen") and any(r.get("phase") == "optimize" for r in rows) \
                and not any(r.get("phase") == "screen" for r in rows):
            prob.append("the contract declares a screen but the search runs with no phase='screen' rows in the DB "
                        "(#208: the screen never entered the results)")
        add("HEALTHRECORDS", "WARN" if prob else "PASS",
            "; ".join(prob) + " — write the record now; the end-of-campaign gate FAILs a gap" if prob
            else f"{len(rows)} rows; every executed phase has its file: {need}")

    # HEALTHANCHOR
    anc = c.get("anchor") if isinstance(c.get("anchor"), dict) else None
    searched = [r for r in rows if r.get("phase") in ("screen", "optimize")]
    if not anc:
        add("HEALTHANCHOR", "N/A", "the contract declares no anchor")
    else:
        ad = _json_or_none(phase_result_path(root, "anchor"))
        ap, src = (ad.get("anchor_pass") if isinstance(ad, dict) else None), "phases/anchor_result.json"
        if ap is None:                         # a study that recorded it only in the manifest
            cr = man.get("campaign_result") if isinstance(man.get("campaign_result"), dict) else {}
            ar = cr.get("anchor_result") if isinstance(cr.get("anchor_result"), dict) else {}
            ap, src = ar.get("anchor_pass"), "campaign_result.anchor_result"
        if ap is True:
            add("HEALTHANCHOR", "PASS", f"anchor passed ({src})")
        elif ap is False:
            add("HEALTHANCHOR", "FAIL", f"the anchor FAILED ({src}): the evaluator does not reproduce the known answer, "
                                    "so every later number is suspect — fix the evaluator, then anchor-check")
        elif any(r.get("phase") == "anchor" for r in rows):
            add("HEALTHANCHOR", "WARN", "an anchor row is in the DB but no phases/anchor_result.json judges it against the "
                                    "contract's expected value: tuning_lib.py anchor-check records the verdict")
        elif searched:
            add("HEALTHANCHOR", "FAIL", f"{len(searched)} screen or search row(s) but no recorded anchor result: the "
                                    "evaluator was never shown to reproduce a known answer (tuning_lib.py anchor-check)")
        else:
            add("HEALTHANCHOR", "N/A", "anchor not run yet (it runs before the screen)")

    # HEALTHLOCKBOX
    lbp = root / LOCKBOX_FILE
    if not lbp.is_file():
        add("HEALTHLOCKBOX", "N/A", "no lockbox.json: no held-out cases declared")
    else:
        lb = _json_or_none(lbp)
        if not isinstance(lb, dict):
            add("HEALTHLOCKBOX", "FAIL", "lockbox.json is not a JSON object")
        else:
            viol = lockbox_violations(lb, rows, study_root=root)
            acc = {}
            for a in lb.get("acknowledged") or []:
                if isinstance(a, dict):
                    for e in a.get("eval_ids") or []:
                        acc[str(e)] = a.get("link")
            new = [v for v in viol if str(v["eval_id"]) not in acc]
            n, mx = len(lb.get("contacts") or []), lb.get("max_contacts")
            prob = []
            if _is_num(mx) and n > mx:
                prob.append(f"{n} held-out contacts recorded, budget {mx}")
            if new:
                prob.append(f"{len(new)} DB row(s) touched a held-out case outside {sorted(lb.get('allowed_phases') or [])}: "
                            f"{[v['eval_id'] for v in new[:3]]}")
            if prob:
                add("HEALTHLOCKBOX", "FAIL", "; ".join(prob) + " — parameters chosen with any sight of the held-out cases are "
                    "not a result: stop and ask the user; if they accept the rows, record their decision with "
                    "campaign_lib.py lockbox-acknowledge")
            elif viol:
                add("HEALTHLOCKBOX", "WARN", f"{len(viol)} row(s) on held-out cases, accepted by the user "
                    f"({sorted({str(acc[str(v['eval_id'])]) for v in viol})[:2]}): disclose them in the report")
            else:
                add("HEALTHLOCKBOX", "PASS", f"{n} of {mx} held-out contacts; no row touched a held-out case outside the "
                                         "allowed phases")

    # HEALTHFAILURES
    def _nfail(rs):
        return sum(1 for r in rs if r.get("feasible") is not True)
    gens = sorted({r["generation"] for r in rows if r.get("phase") == "optimize"
                   and isinstance(r.get("generation"), int) and not isinstance(r.get("generation"), bool)})
    if not gens:
        scr = [r for r in rows if r.get("phase") == "screen"]
        if not scr:
            add("HEALTHFAILURES", "N/A", "no screen or search rows yet")
        else:
            k = _nfail(scr)
            add("HEALTHFAILURES", "WARN" if k / len(scr) >= 0.2 else "PASS",
                f"screen: {k} of {len(scr)} evaluations failed or infeasible" + (" — find out why before the search "
                "starts: a search over a region the evaluator cannot handle learns its failures" if k / len(scr) >= 0.2
                else ""))
    else:
        last = gens[-1]
        cur = [r for r in rows if r.get("phase") == "optimize" and r.get("generation") == last]
        prev = [r for r in rows if r.get("phase") == "screen"
                or (r.get("phase") == "optimize" and r.get("generation") in gens[:-1])]
        k = _nfail(cur)
        f_cur, f_prev = k / len(cur), (_nfail(prev) / len(prev) if prev else 0.0)
        inc_b, inc_n = incumbent(prev, sf), incumbent(rows, sf)
        improved = inc_n is not None and (inc_b is None or inc_n["objective"] < inc_b["objective"])
        bad_rate = f_cur >= 0.5 or (f_cur >= 0.2 and f_cur > 2 * f_prev)
        msg = f"generation {last}: {k} of {len(cur)} evaluations failed or infeasible (earlier {100 * f_prev:.0f}%)"
        if bad_rate and improved:
            add("HEALTHFAILURES", "WARN", msg + f" while the incumbent improved to {inc_n['objective']:.6g} — the failures "
                "may sit exactly where the search is heading: read the failed cases' logs before the next stretch")
        elif bad_rate:
            add("HEALTHFAILURES", "WARN", msg + " — read the failed cases' logs before the next stretch")
        else:
            add("HEALTHFAILURES", "PASS", msg)

    # HEALTHBOUNDS
    params = c.get("parameters") if isinstance(c.get("parameters"), dict) else {}
    bp = c.get("bounds_protocol") if isinstance(c.get("bounds_protocol"), dict) else {}
    nbf = bp.get("near_bound_frac")
    if not rows or not params or not (_is_finite(nbf) and 0 <= nbf < 0.5):
        add("HEALTHBOUNDS", "N/A", "no rows yet, or no parameter bounds and bounds_protocol.near_bound_frac in the contract")
    else:
        try:
            hits = []
            for fid in [f for f in dict.fromkeys((sf, tf)) if f] or [None]:
                inc = incumbent(rows, fid)
                near = bound_report([inc], params, nbf) if inc is not None else []
                if near:
                    hits.append(f"{inc['eval_id']} at {fid}: {near[0]['near']}")
        except CampaignError as e:
            add("HEALTHBOUNDS", "WARN", f"bounds not checked: {e}")
        else:
            decided = []
            for pp in sorted((root / "phases").glob("*_result.json")):
                pd = _json_or_none(pp)
                bd = pd.get("bounds_decision") if isinstance(pd, dict) else None
                if bd is not None and not (isinstance(bd, dict) and bd.get("decision") in _AUTO_BOUNDS_DECISIONS):
                    decided.append(pp.name)
            if not hits:
                add("HEALTHBOUNDS", "PASS", f"incumbent(s) interior: no parameter within {nbf:g} of a bound")
            elif decided:
                add("HEALTHBOUNDS", "PASS", f"incumbent near a bound ({hits[:2]}) with a recorded bounds decision in {decided[:2]}")
            else:
                add("HEALTHBOUNDS", "WARN", f"incumbent near a bound: {hits[:2]} — the optimum may lie outside the box. The "
                    f"contract's bounds_protocol: {bp.get('action')!r}. Decide now, not after the budget is spent: a widening "
                    "is a recorded bounds_decision, and bounds the task fixed change only with its owner's approval (the "
                    "end gate accepts the library's report-not-widen record)")

    # HEALTHFIDELITY
    if not (sf and tf and sf != tf):
        add("HEALTHFIDELITY", "N/A", "a single-fidelity search: nothing to compare")
    else:
        pts = []                               # one per confirmed point: (eval_id at sf, sf value, tf value, params)
        for r in rows:
            if r.get("fidelity") != tf or r.get("phase") not in ("confirm_periodic", "confirm") \
                    or not _is_finite(r.get("objective")):
                continue
            twin = next((s for s in rows if s.get("fidelity") == sf and _is_finite(s.get("objective"))
                         and _health_same_params(s.get("params"), r.get("params"))), None)
            if twin is not None:
                pts = [p for p in pts if not _health_same_params(p[3], r.get("params"))]   # a re-confirmation: the latest
                pts.append((twin["eval_id"], float(twin["objective"]), float(r["objective"]), r.get("params")))
        if len(pts) < 2:
            add("HEALTHFIDELITY", "N/A", f"{len(pts)} point(s) confirmed at {tf} so far; the check needs two")
        else:
            bs = min(pts, key=lambda p: p[1])
            bt = min(pts, key=lambda p: p[2])
            if bt is not bs and bt[2] < bs[2] - _HEALTH_NOISE * abs(bs[2]):
                add("HEALTHFIDELITY", "WARN", f"{bs[0]}, the best of the confirmed points at {sf} ({bs[1]:.6g}), is beaten at "
                    f"{tf} by {bt[0]} ({bt[2]:.6g} < {bs[2]:.6g}): the fidelities disagree near the optimum, so the search "
                    f"may be improving the cheap fidelity's error rather than the answer — settle it (e.g. confirm more "
                    f"candidates at {tf}) before the next stretch")
            else:
                add("HEALTHFIDELITY", "PASS", f"of {len(pts)} points confirmed at {tf}, the best at {sf} ({bs[0]}) is also "
                                           "the best there")
    # HEALTHGUARDRAIL
    vcfg = c.get("validation") if isinstance(c.get("validation"), dict) else {}
    gtol = vcfg.get("guardrail_tol_frac") or 0.0
    gtol = float(gtol) if _is_finite(gtol) else 0.0
    _gtf = (c.get("optimizer") or {}).get("target_fidelity")
    _gnom = nominal_params(c)
    gl = [r for r in rows if (r.get("fidelity") == role_fidelity(_gtf, "guardrail") if _gtf
                              else str(r.get("fidelity", "")).endswith("@guardrail"))
          and r.get("feasible") is True and _is_finite(r.get("objective"))]
    gref = next((r for r in reversed(gl) if _is_nominal(r, _gnom)), None)
    gpts = [r for r in gl if not _is_nominal(r, _gnom)]
    if "guardrail" not in check_roles(c):
        add("HEALTHGUARDRAIL", "N/A", "the contract names no guardrail role")
    elif not gl:
        add("HEALTHGUARDRAIL", "N/A", "no guardrail cases checked")
    elif gref is None:
        add("HEALTHGUARDRAIL", "WARN", "guardrail rows but no reference: no row with the contract's nominal parameters "
            "on the guardrail cases (role-check runs it first)" + ("" if _gnom else "; the contract names no nominal "
                                                                   "parameters"))
    elif not gpts:
        add("HEALTHGUARDRAIL", "N/A", "only the nominal reference checked so far")
    else:
        last, ref = gpts[-1], float(gref["objective"])
        lim = ref + gtol * abs(ref)
        if float(last["objective"]) > lim:
            add("HEALTHGUARDRAIL", "WARN", f"{last['eval_id']}: guardrail score {float(last['objective']):.6g} is worse than "
                f"the nominal parameters' {ref:.6g} (tolerance {gtol:g}): the latest checked point regresses where it must "
                "not, so it cannot be the deliverable unless the owner accepts it")
        else:
            add("HEALTHGUARDRAIL", "PASS", f"the latest checked point keeps the guardrail cases ({float(last['objective']):.6g} "
                                         f"<= {lim:.6g})")
    # HEALTHRESPONSE
    # One pass: fidelity -> {canonical parameter set: [objectives]} (numbers to 9 significant digits), so the check stays
    # linear in the rows; held-out, role-check and superseded rows are left out.
    gone = superseded_ids(rows)
    by_fid, phases_at = {}, {}
    for r in rows:
        if r.get("feasible") is True and _is_finite(r.get("objective")) and r.get("phase") not in LOCKBOX_PHASES \
                and r.get("phase") != CHECK_PHASE and isinstance(r.get("params"), dict) and r.get("params") \
                and r.get("eval_id") not in gone:
            fk = str(r.get("fidelity"))
            pk = tuple(sorted((str(k), f"{float(v):.9g}" if _is_finite(v) else repr(v)) for k, v in r["params"].items()))
            by_fid.setdefault(fk, {}).setdefault(pk, []).append(float(r["objective"]))
            phases_at.setdefault(fk, []).append(str(r.get("phase")))
    judged, fails, warns = [], [], []
    for fid in sorted(by_fid):
        sets = by_fid[fid]
        if len(sets) < 2:
            continue
        objs = {o for v in sets.values() for o in v}
        judged.append(f"{fid} ({len(sets)} parameter sets, {len(objs)} distinct objectives)")
        if len(objs) != 1:
            continue
        n, v = len(sets), next(iter(objs))
        evidence = None                   # the same sets at another fidelity, giving different objectives there
        for g in sorted(by_fid):
            shared = [by_fid[g][k][-1] for k in sets if g != fid and k in by_fid[g]]
            if len(shared) >= 2 and len(set(shared)) >= 2:
                evidence = (g, len(shared), len(set(shared)))
                break
        head = f"the evaluator returns the same objective for {n} different parameter sets at fidelity {fid}"
        if evidence or n >= 6:
            ph = [x for x in phases_at[fid] if x in ("confirm", "final_check")]
            ph = max(set(ph), key=ph.count) if ph else "confirm"
            fails.append(head + (f", while {evidence[1]} of those sets give {evidence[2]} different objectives at "
                                 f"{evidence[0]}" if evidence else "")
                         + f": the case is not reading the parameters (e.g. coefficients hard-coded in the case); objective "
                           f"{v:.6g} at every point — the rows at {fid} are not results. Exit: fix the case, then "
                           f"`tuning_lib.py confirm <study_root> --contract <c> --evaluator <e> --phase {ph} --fidelity "
                           f"{fid} --top-k {n} --rerun`: its new rows supersede every earlier row at {fid} (no longer "
                           f"done, the incumbent or judged here), then drive again")
        else:
            warns.append(head + f": the case may not be reading the parameters (e.g. coefficients hard-coded in the case), "
                                f"or the objective is rounded or discrete; objective {v:.6g} at every point — check that "
                                f"the case reads the parameters before more evaluations")
    if fails:
        add("HEALTHRESPONSE", "FAIL", "; ".join(fails) + ("; also " + "; ".join(warns) if warns else ""))
    elif warns:
        add("HEALTHRESPONSE", "WARN", "; ".join(warns))
    elif judged:
        add("HEALTHRESPONSE", "PASS", "the objective changes with the parameters at " + ", ".join(judged))
    else:
        add("HEALTHRESPONSE", "N/A", "fewer than two different parameter sets with a feasible evaluation at any fidelity")
    fail = [r["id"] for r in out if r["status"] == "FAIL"]
    warn = [r["id"] for r in out if r["status"] == "WARN"]
    return {"rows": out, "fail": fail, "warn": warn, "halt": bool(fail), "checked_at": _utcnow()}


# ----------------------------------------------------------------------------- imported pieces and the Pareto front
IMPORT_KINDS = ("study", "stage", "published", "provided")
_DB_PHASE_NAMES = ("anchor", "screen", "local", "confirm", "confirm_periodic", "final_check", "final", "validation",
                   "aposteriori")


def _root_path(root, p):
    """A path handed to the library: relative to the study root when it exists there, else as given (the current
    directory). Returns (the resolved path, the path to record: relative to the root when inside it, else absolute)."""
    q = Path(str(p))
    if not q.is_absolute() and (Path(root) / q).exists():
        q = Path(root) / q
    q = q.resolve()
    try:
        return q, str(q.relative_to(Path(root).resolve()))
    except ValueError:
        return q, str(q)


def import_piece(study_root, phase, *, source, kind, by, files=(), params=None, values=None, summary=None):
    """Bring a result someone else already produced into this study as a recorded phase, instead of re-running it: an
    earlier stage of this study or another study (`stage`, `study`), a published model or parameter set (`published`),
    or a file the task provides (`provided`). Writes phases/<phase>_result.json (producer `import`) with the source,
    each file's sha256 (paths taken from the study root first; recorded relative to it when inside it, else absolute),
    the imported parameters and values, and `verified: null`. `values` are the import's numbers that must hold here:
    give only those this study measures the same way (verify_import compares every one). An import is trusted only
    after one check in THIS study reproduces it (verify_import); until then the gates warn. A held-out phase, a name
    the library writes from results-DB rows or one this study's DB already uses is refused, and an existing record is
    never rewritten (write_phase_result refuses to overwrite an import)."""
    root = Path(study_root)
    used = {r.get("phase") for r in read_db(root / "results_db.jsonl")}
    if not isinstance(phase, str) or not _PHASE_NAME.fullmatch(phase) or phase in _DB_PHASE_NAMES \
            or phase in LOCKBOX_PHASES or phase in used or re.fullmatch(r"optimize_gen\d+", phase):
        raise CampaignError(f"phase {phase!r}: an import needs its own name (not a held-out phase {LOCKBOX_PHASES}, not "
                            f"one written from results-DB rows {_DB_PHASE_NAMES} or optimize_genNN, not a phase this "
                            "study's DB uses)")
    if kind not in IMPORT_KINDS:
        raise CampaignError(f"kind must be one of {IMPORT_KINDS}")
    if not str(source or "").strip() or not str(by or "").strip():
        raise CampaignError("an import needs its source (a path, a DOI or a URL) and who imported it")
    if phase_result_path(study_root, phase).is_file():
        raise CampaignError(f"{phase_result_path(study_root, phase)} exists — an import is a record; use a new name")
    fl = []
    for f in files or ():
        p, shown = _root_path(root, f)
        if not p.is_file():
            raise CampaignError(f"imported file not found: {f} (a relative path is taken from the study root first)")
        fl.append({"path": shown, "sha256": sha256_file(p)})
    if params is not None and not (isinstance(params, dict) and params):
        raise CampaignError("params must be a non-empty mapping when given")
    if values is not None and not (isinstance(values, dict) and values and all(_is_finite(v) for v in values.values())):
        raise CampaignError("values must be a non-empty mapping {name: number} when given: the numbers that must hold here")
    return write_phase_result(study_root, phase, {
        "producer": "import", "by": str(by),
        "imported": {"kind": kind, "source": str(source), "files": fl, "params": dict(params) if params else None,
                     "values": dict(values) if values else None, "summary": summary},
        "verified": None})


TRACE_FILES = ("results_db.jsonl", "opt_trace.jsonl", "trace.jsonl")


def verify_import(study_root, phase, *, by, eval_id=None, reproduced=None, run_log=None, tol_frac=0.01, abs_tol=0.0,
                  trace=None):
    """Record the check that an imported piece holds in THIS study, refusing one that does not match. Either the eval_id
    of a row that re-evaluated the imported parameters here (in `trace`, else results_db.jsonl, opt_trace.jsonl or
    trace.jsonl): its parameters include the imported ones with their values (a stage that adds parameters still
    matches), and every imported value is compared, `objective` with the row's objective and any other with the row's
    `objectives[name]` (a value the row does not show is refused: reproduce it instead); or values reproduced here with
    the run log that produced them (taken from the study root first, hashed into the record), covering every value
    the import carries. A value matches within tol_frac of its size, or within abs_tol (for values near zero)."""
    root = Path(study_root)
    p = phase_result_path(study_root, phase)
    doc = _json_or_none(p)
    if not isinstance(doc, dict) or doc.get("producer") != "import":
        raise CampaignError(f"{p} is not an imported piece (import_piece writes one)")
    imp = doc.get("imported") or {}
    vals = {k: v for k, v in (imp.get("values") or {}).items() if _is_finite(v)}
    tol, atol = float(tol_frac), float(abs_tol or 0.0)

    def close(a, b):
        return abs(float(a) - float(b)) <= max(tol * abs(float(b)), atol)
    if eval_id:
        ipar = imp.get("params")
        if not ipar:
            raise CampaignError("the import carries no params, so no row can show it re-evaluated the imported piece: "
                                "verify it with reproduced values and their run log")
        srcs = [trace] if trace else list(TRACE_FILES)
        row, src = None, None
        for s_ in srcs:
            if trace:                      # an explicit file, taken from the study root first; it must be in this study
                pth, shown = _root_path(root, s_)
                if Path(shown).is_absolute():
                    raise CampaignError(f"--trace {s_} is outside the study: the check must be a row of THIS study")
            else:                          # the study's own files only, never one in the current directory
                pth, shown = root / s_, s_
            row = next((r for r in reversed(read_db(pth)) if r.get("eval_id") == eval_id), None)
            if row is not None:
                src = shown
                break
        if row is None:
            raise CampaignError(f"no row {eval_id!r} in {srcs}: re-evaluate the imported parameters here first")
        rp = row.get("params") if isinstance(row.get("params"), dict) else {}
        if not all(k in rp and _health_same_params({k: rp[k]}, {k: v}) for k, v in ipar.items()):
            raise CampaignError(f"row {eval_id!r} evaluated other values of the imported parameters {sorted(ipar)}")
        if row.get("feasible") is not True:
            raise CampaignError(f"row {eval_id!r} is not feasible: the imported piece did not hold here")
        got = {k: (row.get("objective") if k == "objective" else (row.get("objectives") or {}).get(k)) for k in vals}
        blind = sorted(k for k, g in got.items() if not _is_finite(g))
        if blind:
            raise CampaignError(f"row {eval_id!r} does not show the imported value(s) {blind} (a scorer's `objectives` "
                                "would): verify them with reproduced values and their run log")
        bad = {k: (got[k], vals[k]) for k in vals if not close(got[k], vals[k])}
        if bad:
            raise CampaignError(f"row {eval_id!r} differs from the import beyond {tol:g}: {bad} (here, imported) — the "
                                "piece does not hold here as imported; find out why before using it")
        check = {"eval_id": eval_id, "source": src, "objective": row.get("objective"), "fidelity": row.get("fidelity"),
                 "imported_objective": vals.get("objective"), "compared": {k: [got[k], vals[k]] for k in vals},
                 "tol_frac": tol, "abs_tol": atol}
    elif isinstance(reproduced, dict) and reproduced:
        rl, rl_shown = _root_path(root, run_log) if str(run_log or "").strip() else (None, None)
        if rl is None or not rl.is_file():
            raise CampaignError(f"reproduced values need the run log that produced them, a file (got {run_log!r})")
        if not vals:
            raise CampaignError("the import carries no numeric values to reproduce: verify it with the eval_id of a row "
                                "that re-evaluated its parameters")
        missing = sorted(k for k in vals if not _is_finite(reproduced.get(k)))
        if missing:
            raise CampaignError(f"reproduce every value the import carries: {missing} missing (import only the values "
                                "this study measures the same way)")
        bad = {k: (reproduced[k], vals[k]) for k in vals if not close(reproduced[k], vals[k])}
        if bad:
            raise CampaignError(f"reproduced values differ from the imported ones beyond {tol:g}: {bad} — the piece does "
                                "not hold here; find out why before using it")
        check = {"reproduced": {k: reproduced[k] for k in vals}, "run_log": rl_shown, "run_log_sha256": sha256_file(rl),
                 "tol_frac": tol, "abs_tol": atol}
    else:
        raise CampaignError("give eval_id (a row that re-evaluated the imported parameters here) or reproduced values "
                            "with their run_log")
    doc["verified"] = dict(check, by=str(by), at=_utcnow())
    _write_json_atomic(p, doc)
    return doc


def pareto_front(rows, objectives, senses=None, fidelity=None):
    """The non-dominated feasible rows over named objectives: each row's `objectives` mapping, which the scorer writes
    beside the scalar `objective` (rows from several studies or stages may be pooled). Held-out and role-check rows
    (LOCKBOX_PHASES, CHECK_PHASE) never enter; the rows must be at one fidelity (`fidelity` picks it, and is needed when
    they are not); a point evaluated more than once counts by its latest row, so a failed re-check takes it off the
    front. `senses`: {name: "min"|"max"} over the named objectives, default min. A front built from scalarized
    campaigns (one per weight or bound) is only as dense as the scalarizations that ran: say how many. Returns the
    front's rows (one per parameter set), sorted on the first objective."""
    names = list(objectives or [])
    if len(names) < 2:
        raise CampaignError("a Pareto front needs at least two named objectives")
    bad = {n: s for n, s in (senses or {}).items() if s not in ("min", "max")}
    if bad:
        raise CampaignError(f"senses must be 'min' or 'max': {bad}")
    unknown = sorted(set(senses or {}) - set(names))
    if unknown:
        raise CampaignError(f"senses name {unknown}, which are not among the objectives {names}")
    sg = {n: (-1.0 if (senses or {}).get(n, "min") == "max" else 1.0) for n in names}
    cand = [r for r in rows if isinstance(r, dict) and r.get("phase") not in LOCKBOX_PHASES
            and r.get("phase") != CHECK_PHASE and (fidelity is None or r.get("fidelity") == fidelity)]
    latest = []
    for r in reversed(cand):                   # a point's latest row at a fidelity counts, a failed one (no objectives) too
        if not any(r.get("fidelity") == x.get("fidelity") and _health_same_params(r.get("params"), x.get("params"))
                   for x in latest):
            latest.append(r)
    use = [r for r in latest if r.get("feasible") is True and isinstance(r.get("objectives"), dict)
           and all(_is_finite(r["objectives"].get(n)) for n in names)]
    fids = sorted({str(r.get("fidelity")) for r in use})
    if len(fids) > 1:
        raise CampaignError(f"the rows are at several fidelities {fids}: a cheap fidelity's number must not stand in for "
                            "an expensive one's — give fidelity=")
    pts = [(r, [sg[n] * float(r["objectives"][n]) for n in names]) for r in use]
    front = [r for r, v in pts if not any(all(a <= b for a, b in zip(w, v)) and any(a < b for a, b in zip(w, v))
                                          for _, w in pts)]
    return sorted(front, key=lambda r: sg[names[0]] * float(r["objectives"][names[0]]))


# ----------------------------------------------------------------------------- §5 job scripts from SITE FACTS
# The directives, the env block and the launcher are a FUNCTION of what the site tool reported -- not a
# judgement. Assembling them by hand is where three recurring failures come from: a directive the site does
# not accept (the job is rejected), a missing MPI shim line (the solver falls back to the serial Pstream and
# FATALs), and a rank count that disagrees between the launcher and the decomposition. So: pass the site
# facts through VERBATIM, emit only the keys that are present, and let the function keep the ranks consistent.
_SBATCH_KEYS = (("account", "--account"), ("partition", "--partition"),
                ("constraint", "--constraint"), ("qos", "--qos"), ("reservation", "--reservation"))


def sbatch_directives(site, *, job_name, ntasks, time_limit, nodes=1, array=None, cpus_per_task=None,
                      output=None, extra=()):
    """#SBATCH lines from a site-facts mapping (as returned by the site/user-info tool).

    A key ABSENT from `site` emits no directive. That is the whole point: a site that has no notion of
    `constraint` or `qos` REJECTS the job if one is sent, and a default carried over from another centre is
    exactly how that happens. Never pass a value the tool did not return.
    """
    if not isinstance(site, dict):
        raise CampaignError("sbatch_directives: `site` must be the mapping the site tool returned")
    if not isinstance(ntasks, int) or isinstance(ntasks, bool) or ntasks < 1:
        raise CampaignError("sbatch_directives: ntasks must be a positive int")
    if not str(time_limit).strip():
        raise CampaignError("sbatch_directives: time_limit is required -- take it from a MEASURED cost, not a guess")
    out = [f"#SBATCH --job-name={job_name}", f"#SBATCH --nodes={int(nodes)}",
           f"#SBATCH --ntasks={ntasks}", f"#SBATCH --time={time_limit}"]
    if array is not None:
        out.append(f"#SBATCH --array={array}")
    if cpus_per_task:
        out.append(f"#SBATCH --cpus-per-task={int(cpus_per_task)}")
    out.append(f"#SBATCH --output={output or ('%x_%A_%a.out' if array is not None else '%x_%j.out')}")
    for key, flag in _SBATCH_KEYS:
        v = site.get(key)
        if v is not None and str(v).strip() != "":
            out.append(f"#SBATCH {flag}={v}")
    out.extend(str(e) for e in extra)
    return out


def site_env_lines(site):
    """The site's environment block, VERBATIM from the site facts. [] when the site needs none.

    Some sites auto-source the solver in the login shell and need nothing; others need module loads, a
    source line and an MPI shim on LD_LIBRARY_PATH. Copying one site's block to another breaks both.
    """
    if not isinstance(site, dict):
        raise CampaignError("site_env_lines: `site` must be the mapping the site tool returned")
    env = site.get("env_lines")
    if env is None:
        return []
    if "must_verify" in str(env):
        raise CampaignError("site_env_lines: the site's env_lines are `must_verify` -- verify them (HPC_SITES.md rule 4) "
                            "before writing a script; never write a guess into one")
    if isinstance(env, str):
        return [l for l in env.splitlines() if l.strip()]
    if isinstance(env, (list, tuple)):
        return [str(l) for l in env if str(l).strip()]
    raise CampaignError("site_env_lines: env_lines must be a string or a list of lines")


def launcher_cmd(site, *, ntasks, solver, parallel=True):
    """The site's MPI launcher, filled in. `site['launcher']` is a template using {n} and {solver}."""
    tmpl = str(site.get("launcher") or "").strip()
    if not tmpl:
        raise CampaignError(
            "launcher_cmd: the site facts carry no `launcher` -- ask the site tool rather than assuming "
            "`srun` or `mpirun`; they are not interchangeable and the wrong one fails at run time")
    if "must_verify" in tmpl:
        raise CampaignError("launcher_cmd: the site's launcher is `must_verify` -- verify it with one tiny dry-run "
                            "(HPC_SITES.md rule 4) before writing a script")
    cmd = tmpl.replace("{n}", str(ntasks)).replace("{solver}", solver)
    if parallel and "-parallel" not in cmd:
        cmd += " -parallel"
    return cmd


def write_run_script(path, case_dir, *, site, job_name, ntasks, time_limit, solver="simpleFoam",
                     decompose=True, nodes=1, post_cmd=None, extra_directives=(), cpus_per_task=None):
    """ONE case, ONE script, assembled from the site facts. Returns the script path.

    Keeps the rank count consistent in the three places it must agree -- the directive, the launcher, and
    `numberOfSubdomains` -- and refuses when the case's decomposeParDict disagrees, because that mismatch
    aborts MPI at run time with an error that points at the dict rather than at the plan.
    """
    cdir = Path(case_dir)
    dp = cdir / "system" / "decomposeParDict"
    if decompose and dp.is_file():
        m = re.search(r"numberOfSubdomains\s+(\d+)", dp.read_text(errors="replace"))
        if m and int(m.group(1)) != ntasks:
            raise CampaignError(
                f"decomposeParDict says numberOfSubdomains {m.group(1)} but the script would request "
                f"{ntasks} task(s). One number, three places (directive, launcher, dict) -- fix the dict or "
                f"the request before submitting; a mismatch aborts MPI at run time.")
    # Cores per rank: the active site's `cpus_per_task` (one physical core per rank where a core has two hardware
    # threads), unless the caller gives one; none at all writes no -c line, as before.
    if not isinstance(site, dict):
        raise CampaignError("write_run_script: `site` must be the mapping of site facts (plan.environment)")
    cpt = cpus_per_task if cpus_per_task is not None else site.get("cpus_per_task")
    if cpt is not None and (isinstance(cpt, bool) or not isinstance(cpt, int) or cpt < 1):
        raise CampaignError(f"write_run_script: cpus_per_task {cpt!r} is not a positive int -- take it from the active "
                            "site's row once it is verified (HPC_SITES.md rule 4)")
    lines = ["#!/usr/bin/env bash"]
    lines += sbatch_directives(site, job_name=job_name, ntasks=ntasks, time_limit=time_limit, nodes=nodes,
                               cpus_per_task=cpt, extra=extra_directives)
    lines += ["set -uo pipefail", *site_env_lines(site), f'cd "{cdir.resolve()}" || exit 2']
    if decompose:
        lines += ["if [ ! -d processor0 ]; then decomposePar > log.decomposePar 2>&1 || exit 3; fi"]
    lines += [f"{launcher_cmd(site, ntasks=ntasks, solver=solver)} > log.{solver} 2>&1", "rc=$?"]
    if post_cmd:
        lines.append(f"{post_cmd} || true")
    lines.append("exit $rc")
    q = Path(path)
    q.parent.mkdir(parents=True, exist_ok=True)
    q.write_text("\n".join(lines) + "\n")
    os.chmod(q, 0o755)
    return str(q)


# ----------------------------------------------------------------------------- §5b environment_resolved (probe + record)
# The COMPARISON of declared against resolved belongs to the gate (row ENVRESOLVED) and lives there only --
# one rule, one home. This function is the other half: it PROBES what is actually available and writes the
# record. It deliberately does NOT install anything: installing is a state change with a blast radius
# (a cluster venv is shared, `--user` is shared by every job that account runs), so it stays an explicit act
# by whoever is accountable for the machine.
def resolve_environment(study_root, contract, *, probe_fn=None):
    """Probe against `plan.environment` and write `environment_resolved.json`. Returns the record.

    `contract` is the plan's environment block: {interpreter: {...}, packages: [{package, version}, ...]}.
    Each package lands in exactly one bucket -- provided_by_site (importable as-is), or unavailable (with the
    reason). `installed` stays empty here and is appended by whoever installs, so the record always says who
    did what. The record goes in `study_root`, which must be the manifest's folder: the gate reads it there.
    `probe_fn(name) -> version|None` is injectable for testing.
    """
    if not isinstance(contract, dict):
        raise CampaignError("resolve_environment: `contract` must be the plan.environment mapping")
    if contract.get("required") and not contract.get("packages"):
        raise CampaignError("resolve_environment: plan.environment lists `required`, which nothing reads: name the "
                            "packages under `packages` (skill environment §DECLARE), or none of them is probed or checked")
    if contract.get("packages") is not None and not isinstance(contract.get("packages"), list):
        raise CampaignError("resolve_environment: plan.environment.packages must be a list of {package, version} "
                            f"(got {type(contract.get('packages')).__name__})")

    def _default_probe(name):
        import importlib
        try:
            m = importlib.import_module(name)
        except Exception:  # noqa: BLE001 - any import failure means "not available here"
            return None
        return str(getattr(m, "__version__", "") or "present")

    probe = probe_fn or _default_probe
    import platform
    rec = {"schema": SCHEMA_VERSION, "when": _utcnow(),
           "interpreter": {"version": platform.python_version(), "path": sys.executable,
                           "module": (contract.get("interpreter") or {}).get("module")},
           "provided_by_site": [], "installed": [], "unavailable": []}
    for spec in (contract.get("packages") or []):
        if not isinstance(spec, dict) or not spec.get("package"):
            raise CampaignError(f"resolve_environment: each entry under `packages` is {{package, version}}; got {spec!r}")
        name = str(spec["package"])
        got = probe(name)
        if got is None:
            rec["unavailable"].append({"package": name, "reason": "not importable in this environment",
                                       "action": "ask"})
        else:
            rec["provided_by_site"].append({"package": name, "version": got, "via": "already importable"})
    _write_json_atomic(Path(study_root) / "environment_resolved.json", rec)
    return rec


# ----------------------------------------------------------------------------- §3d skills_read.json (what was OPENED)
# A skill is only in an agent's context if it was TRIGGERED (its keyword appeared in the message) or if the
# agent READ the file. Triggering depends on the words the lead happened to use, so "did it have the
# procedure?" is unanswerable from the outside -- and a prompt asserting a skill is "always in your context"
# is a sentence the agent acts on that can be false. A read, by contrast, is a fact: record it.
SKILLS_READ_FILE = "skills_read.json"


def record_skill_read(study_root, skill_path, *, role, note=None):
    """Append one READ to skills_read.json: {name, role, path, sha256, when}. Idempotent per (name, role, sha256).

    WHERE to run it: in the agent's sandbox, where the listed SKILL.md path exists, against the study directory in the
    repo checkout; then upload skills_read.json to the cluster STUDY_ROOT, where the gate reads it next to the manifest.
    `role` is the reader (cfd_worker, cfd_architect, ...): without it a planner's read satisfied an executor's
    requirement. What this records is that the reader OPENED the file at that content hash -- compliance, not
    comprehension; the gate can check the first, never the second.
    """
    if not isinstance(role, str) or not role.strip():
        raise CampaignError("record_skill_read: `role` is required (the reader, e.g. cfd_worker) -- an unattributed "
                            "read lets one agent's read satisfy another agent's requirement")
    sp = Path(skill_path)
    if not sp.is_file():
        raise CampaignError(f"record_skill_read: {sp} is not a file — record what you actually opened")
    digest = sha256_file(sp)
    # A skill's NAME is its directory (skills/<pack>/<name>/SKILL.md). Resolve first, so a relative path still
    # yields the real directory -- a read recorded with an empty name can never match a declared requirement,
    # which would make SKILLREAD fail for every study.
    rp = sp.resolve()
    name = rp.parent.name if rp.name.upper().startswith("SKILL") else rp.stem
    if not name:
        raise CampaignError(f"record_skill_read: cannot derive a skill name from {sp} — pass the SKILL.md "
                            f"inside its own directory, so the name is the directory")
    with _locked_file(Path(study_root) / SKILLS_READ_FILE):   # workers of one wave share the checkout
        doc = _skills_read_for_update(study_root)
        for r in doc["read"]:
            if (isinstance(r, dict) and r.get("name") == name and r.get("sha256") == digest
                    and r.get("role") == role.strip()
                    and not r.get("via")):     # a row relayed in by handoff-consumed is not this reader's own record
                return doc
        entry = {"name": name, "role": role.strip(), "path": str(sp), "sha256": digest, "when": _utcnow()}
        if note:
            entry["note"] = str(note)
        doc["read"].append(entry)
        _write_json_atomic(Path(study_root) / SKILLS_READ_FILE, doc)
    return doc


KNOWN_READER_ROLES = ("cfd_scientist_agent", "cfd_architect", "cfd_worker", "cfd_analyst", "cfd_judge", "literature_agent",
                      "parameter_tuning_agent", "machine_learning_agent", "data_analysis_agent")


def record_skill_reads(study_root, skill_paths, *, role, note=None):
    """Record several reads in one call (one call and one upload per phase, not per skill). Same rules as
    record_skill_read; every path must exist, and nothing is written unless all of them do."""
    paths = [Path(x) for x in (skill_paths or [])]
    missing = [str(x) for x in paths if not x.is_file()]
    if not paths or missing:
        raise CampaignError(f"record_skill_reads: no paths given, or not files: {missing} — record what you actually opened")
    doc = None
    for x in paths:
        doc = record_skill_read(study_root, x, role=role, note=note)
    return doc


def _skills_read_for_update(study_root):
    """The study's skills_read.json for a writer: a fresh record when absent; REFUSED when present but unreadable
    (a merge-conflicted or truncated file), because rebuilding it would silently drop the reads already in it."""
    q = Path(study_root) / SKILLS_READ_FILE
    if not q.is_file():
        return {"schema": SCHEMA_VERSION, "read": []}
    try:
        doc = json.loads(q.read_text())
    except Exception as e:  # noqa: BLE001
        raise CampaignError(f"{q} is not valid JSON ({e}) — repair it (resolve any merge conflict) before recording reads")
    if not isinstance(doc, dict) or not isinstance(doc.get("read", []), list):
        raise CampaignError(f"{q} must be an object with a `read` list — repair it before recording reads")
    doc.setdefault("read", [])
    return doc


def read_skills_read(study_root):
    q = Path(study_root) / SKILLS_READ_FILE
    if not q.is_file():
        return None
    try:
        return json.loads(q.read_text())
    except Exception:  # noqa: BLE001
        return None


def skills_read_problems(required, doc):
    """Declared-but-never-opened skills. `required` is plan.skills_required: `name` (any reader satisfies it) or
    `role:name` (only that reader does). Returns the unmet entries, as written."""
    reads = [(str(r.get("role", "")), str(r.get("name"))) for r in ((doc or {}).get("read") or []) if isinstance(r, dict)]
    unmet = []
    for req in [str(x) for x in (required or [])]:
        role, _, name = req.rpartition(":")
        ok = any(n == name and (not role or rr == role) for rr, n in reads)
        if not ok:
            unmet.append(req)
    return unmet


# ----------------------------------------------------------------------------- §4b generation driver (the loop is code)
# One generation = stage candidates, run them as ONE Slurm job array, harvest scores, append DB rows, tell the
# optimizer, clean the run directories, checkpoint. The optimizer (ask/tell) lives in tuning_lib; this loop is
# optimizer-agnostic and resumable: a checkpoint is written after submit and after harvest, so a job that dies at a
# wall limit (September: 5 generations, then nothing) resumes from the pending array instead of starting over.
CHECKPOINT_FILE = "optimizer/loop_checkpoint.json"
_CD_KEYS = ("startFrom", "startTime", "endTime", "writeInterval", "purgeWrite", "stopAt")


def set_controldict(path, **entries):
    """Set/insert simple scalar controlDict entries (startFrom, startTime, endTime, writeInterval, purgeWrite)."""
    p = Path(path)
    txt = p.read_text()
    for k, v in entries.items():
        if k not in _CD_KEYS:
            raise CampaignError(f"set_controldict: {k!r} not in {_CD_KEYS}")
        pat = re.compile(r"^(\s*)" + re.escape(k) + r"\s+[^;]+;", re.M)
        if pat.search(txt):
            txt = pat.sub(lambda m: f"{m.group(1)}{k} {v};", txt, count=1)
        else:
            txt = txt.rstrip("\n") + f"\n{k} {v};\n"
    p.write_text(txt)
    return str(p)


def warm_start_case(base_case, converged_time, dst, sweeps, *, apply_fn=None, proxy_validation=None):
    """Copy a validated case and its converged solution, then run `sweeps` more iterations from it.

    base_case/{0,constant,system,caseDef,fieldDef} and base_case/<converged_time>/ are copied; controlDict gets
    startFrom latestTime, endTime = converged_time + sweeps, writeInterval = sweeps, purgeWrite 1. `apply_fn(dst)` (if
    given) writes the candidate's parameters into the copy. Validity of the warm-start proxy is a per-model question:
    September validated 2500 sweeps against full convergence for one model direction (Spearman 1.0); re-validate for
    a new model before trusting it.
    """
    import shutil
    # The warm start is a FIDELITY PROXY: `sweeps` iterations from a converged state stand in for full
    # convergence. Whether it preserves the RANKING of candidates is a per-model question -- a proxy validated
    # for one model direction can reorder candidates for another, and the objective looks healthy throughout.
    # So the proxy must carry its own validation: {"model": ..., "n_pairs": >=3, "rank_correlation": >=0.9}.
    # Pass proxy_validation=False only for a non-ranking use (a single probe), and say so in the manifest.
    if proxy_validation is None:
        raise CampaignError(
            "warm_start_case needs `proxy_validation={'model':..., 'n_pairs':N, 'rank_correlation':r}` — running "
            "`sweeps` from a converged state is a proxy for convergence, and whether it preserves the RANKING is "
            "per-model. Validate it (run N candidates both ways, report the rank correlation) or pass "
            "proxy_validation=False for a non-ranking probe and record that choice.")
    if proxy_validation is not False:
        if not isinstance(proxy_validation, dict):
            raise CampaignError("proxy_validation must be a dict or False")
        _np = proxy_validation.get("n_pairs"); _rc = proxy_validation.get("rank_correlation")
        _bad = []
        if not str(proxy_validation.get("model", "")).strip(): _bad.append("no `model` — a validation is for ONE model")
        if not (isinstance(_np, int) and not isinstance(_np, bool) and _np >= 3): _bad.append("n_pairs must be an int >= 3")
        if not (_is_finite(_rc) and float(_rc) >= 0.9): _bad.append("rank_correlation must be >= 0.9 (the proxy must preserve the ORDER, not the value)")
        if _bad:
            raise CampaignError("proxy_validation is not usable: " + "; ".join(_bad))
    base, dst = Path(base_case), Path(dst)
    if dst.exists():
        raise CampaignError(f"{dst} exists — stage into a fresh directory")
    if not (base / str(converged_time)).is_dir():
        raise CampaignError(f"{base}/{converged_time} missing — no converged state to warm-start from")
    dst.mkdir(parents=True)
    for sub in ("0", "constant", "system", "caseDef", "fieldDef", str(converged_time)):
        src = base / sub
        if src.is_dir():
            shutil.copytree(src, dst / sub, symlinks=False)
        elif src.is_file():
            shutil.copy2(src, dst / sub)
    t0 = float(converged_time)
    end = int(t0 + sweeps) if float(t0 + sweeps).is_integer() else t0 + sweeps
    set_controldict(dst / "system" / "controlDict", startFrom="latestTime", endTime=end, writeInterval=sweeps, purgeWrite=1)
    if apply_fn is not None:
        apply_fn(dst)
    return str(dst)


def write_array_script(path, case_dirs, run_cmd, *, job_name, account=None, partition=None, time_limit="02:00:00",
                       cpus_per_task=1, env_lines=(), post_cmd=None, cleanup=True, keep=("log.simpleFoam", "score.json"),
                       score_file="score.json", ntasks=1, nodes=None):
    """Write ONE Slurm job-array script running `run_cmd` in each case dir (array index = position), then `post_cmd`
    (e.g. the scorer writing score.json), then an optional cleanup that deletes time and processor directories but
    keeps `keep` (the file-count quota is the silent killer of long campaigns). Returns the script path."""
    if not case_dirs:
        raise CampaignError("write_array_script: no case dirs")
    lines = ["#!/usr/bin/env bash", f"#SBATCH --job-name={job_name}", f"#SBATCH --array=0-{len(case_dirs) - 1}",
             f"#SBATCH --time={time_limit}", f"#SBATCH --ntasks={int(ntasks)}", f"#SBATCH --cpus-per-task={int(cpus_per_task)}",
             "#SBATCH --output=%x_%A_%a.out"]
    if nodes:
        lines.append(f"#SBATCH --nodes={int(nodes)}")   # an MPI case run with `mpirun -np N` needs ntasks=N per element
    if account:
        lines.append(f"#SBATCH --account={account}")
    if partition:
        lines.append(f"#SBATCH --partition={partition}")
    lines += ["set -uo pipefail", *env_lines, "CASES=(" + " ".join(f'"{Path(c).resolve()}"' for c in case_dirs) + ")",
              'cd "${CASES[$SLURM_ARRAY_TASK_ID]}" || exit 2', f"{run_cmd}", "rc=$?"]
    if post_cmd:
        lines.append(f"{post_cmd} || true")
    if cleanup:
        keep_expr = " ".join(f"! -name '{k}'" for k in keep)
        _rm = ["  # cleanup: drop time/processor dirs, keep logs + score (file-count quota)",
               "  for d in [0-9]* processor*; do [ -d \"$d\" ] && [ \"$d\" != \"0\" ] && rm -rf -- \"$d\"; done",
               f"  find . -maxdepth 1 -type f {keep_expr} ! -name 'log.*' ! -name '*.json' -delete 2>/dev/null || true"]
        if post_cmd:
            # A scorer was declared, so cleanup is CONDITIONAL on it having produced a score. `post_cmd` is run
            # with `|| true` (a scorer bug must not fail the solve), which on its own would let an unscored case
            # be deleted and become unrecoverable: the fields are the only way to re-score it. An unscored case
            # therefore KEEPS its fields and the task exits non-zero, so the failure is visible in sacct instead
            # of looking like a COMPLETED task whose evaluation merely failed.
            lines += [f"if python3 -c '{_SCORE_GUARD_PY}' \"{score_file}\" objective 2>/dev/null; then"] + _rm + [
                "else",
                f'  echo "NO SCORE ({score_file} missing, empty, malformed or without an objective key) — keeping time '
                f'directories so this case can be re-scored; not a failed evaluation" >&2',
                "  rc=3",
                "fi"]
        else:
            lines += [ln[2:] for ln in _rm]        # no scorer declared -> nothing to wait for
    lines.append("exit $rc")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")
    os.chmod(p, 0o755)
    return str(p)


def _submit_env(environ=None):
    """The environment for sbatch. Inside a batch job (a campaign driver job submitting its generations) the parent
    job's SLURM_* variables leak into the child and can conflict with its directives (memory, task counts); drop
    them, keeping SLURM_CONF. Outside a job the environment is passed unchanged."""
    env = dict(os.environ if environ is None else environ)
    if "SLURM_JOB_ID" not in env:
        return env
    return {k: v for k, v in env.items() if not k.startswith("SLURM_") or k == "SLURM_CONF"}


def submit_array(script, submit_fn=None):
    """sbatch --parsable <script> -> job id (string). `submit_fn(script)` injects a fake for tests."""
    if submit_fn is not None:
        return str(submit_fn(script))
    import shutil
    import subprocess
    if shutil.which("sbatch") is None:   # a sandbox or a workstation: say so, never a traceback
        raise CampaignError(f"sbatch is not on this host's PATH, so {script} cannot be submitted: run the batch where Slurm "
                            "is, or run it here with `tuning_lib.py <command> --local`")
    out = subprocess.run(["sbatch", "--parsable", str(script)], capture_output=True, text=True, timeout=120,
                         env=_submit_env())
    if out.returncode != 0:
        raise CampaignError(f"sbatch failed: {out.stderr.strip()[-300:]}")
    return out.stdout.strip().split(";")[0]


_TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL", "PREEMPTED", "BOOT_FAIL", "DEADLINE"}


def array_states(job_id, poll_fn=None, peek=False):
    """{task_index: STATE} for an array job via sacct; `poll_fn(job_id)` injects a fake, or the local executor
    (`tuning_lib.py --local`), whose poll runs the batch's pending tasks. `peek` asks only for the states (an in-flight
    check): `poll_fn.peek` when it has one. A local job, or no sacct on this host, without a poll_fn is refused."""
    if poll_fn is not None:
        return dict((getattr(poll_fn, "peek", poll_fn) if peek else poll_fn)(job_id))
    import shutil
    import subprocess
    if str(job_id).startswith("local"):
        raise CampaignError(f"job {job_id} is a batch `--local` ran on this host, not a Slurm job: resume it with --local")
    if shutil.which("sacct") is None:
        raise CampaignError(f"sacct is not on this host's PATH, so job {job_id} cannot be followed: resume it where Slurm "
                            "is, or, for a batch --local ran, with --local")
    out = subprocess.run(["sacct", "-j", str(job_id), "-n", "-X", "-P", "-o", "JobID,State"], capture_output=True, text=True, timeout=60).stdout
    states = {}
    for ln in out.splitlines():
        jid, _, st = ln.partition("|")
        m = re.fullmatch(r"\d+_(\d+)", jid.strip())
        if m:
            states[int(m.group(1))] = st.strip().split()[0]
    return states


def wait_array(job_id, n_tasks, *, poll_fn=None, interval_s=60, deadline_s=None, sleep_fn=None):
    """Block until every array task is terminal (or `deadline_s` passes). Returns {"done": bool, "states": {...}}."""
    import time
    sleep = sleep_fn or time.sleep
    t0 = time.time()
    while True:
        st = array_states(job_id, poll_fn)
        if len(st) >= n_tasks and all(s in _TERMINAL for s in st.values()):
            return {"done": True, "states": st}
        if deadline_s is not None and time.time() - t0 >= deadline_s:
            return {"done": False, "states": st}
        sleep(interval_s)


def score_status(path, key="objective"):
    """THE classification of a score file, shared by harvest_scores and the job script's cleanup guard.

    ok      a JSON object whose `key` is a finite number
    failed  a JSON object whose `key` is present but null / NaN / not a number: the scorer RAN and found nothing usable
    error   absent, empty, not JSON, not an object, or no `key` at all: the scorer did not report (infrastructure)
    Returns (status, value, doc, detail). Cleanup in the array script is allowed exactly when status != "error".
    """
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return "error", None, None, f"{p.name} absent or empty — the scorer did not run to completion"
    try:
        d = json.loads(p.read_text())
    except Exception as e:  # noqa: BLE001
        return "error", None, None, f"{p.name} is not valid JSON: {e}"
    if not isinstance(d, dict):
        return "error", None, None, f"{p.name} is JSON but not an object ({type(d).__name__})"
    if key not in d:
        return "error", None, d, f"{p.name} has no `{key}` key — the scorer did not report (keys: {sorted(d)[:6]})"
    v = d.get(key)
    if _is_finite(v):
        return "ok", float(v), d, ""
    return "failed", None, d, f"`{key}` is {v!r}"


# The job script's cleanup guard: exit 0 exactly when score_status(...) != "error". Kept beside score_status and
# checked against it by the selftest on every kind of score file, so the shell and the harvest cannot disagree again
# (the guard used to test only "non-empty", so a malformed score deleted the evidence that harvest then called an
# infrastructure error). No single quotes inside: it is passed to `python3 -c '...'`. No python3 on the node means
# the guard fails, and a failing guard KEEPS the fields: the safe direction.
_SCORE_GUARD_PY = ("import json,sys\n"
                   "try: d=json.load(open(sys.argv[1]))\n"
                   "except Exception: sys.exit(1)\n"
                   "sys.exit(0 if isinstance(d,dict) and sys.argv[2] in d else 1)")


def harvest_scores(case_dirs, *, score_file="score.json", key="objective"):
    """Per-case {objective, feasible, status} from <case>/score.json.

    THREE outcomes, not two — conflating the last with the middle is how a one-line dependency fault gets
    reported as physics:
      ok      the scorer ran and returned a finite objective
      failed  the scorer RAN and reported no usable value (null/NaN) — a genuine failed evaluation
      error   the scorer produced NO parseable output (file absent, empty, or malformed) — INFRASTRUCTURE,
              not a data point. `run_generation` refuses to record an `error` row.
    """
    out = []
    for c in case_dirs:
        status, v, d, detail = score_status(Path(c) / score_file, key)
        row = {"case_dir": str(c), "objective": v, "feasible": False, "status": status,
               "wall_s": (d or {}).get("wall_s") if isinstance(d, dict) else None}
        if status == "ok":
            row["feasible"] = bool(d.get("feasible", True))
            if isinstance(d.get("objectives"), dict):     # several named objectives beside the scalar one
                row["objectives"] = d["objectives"]
        if detail:
            row["detail"] = detail
        out.append(row)
    return out


class _sigterm_deferred:
    """Block SIGTERM for a few lines (POSIX, main thread only: Python runs handlers there); a signal that arrives
    meanwhile is delivered on exit. The previous signal mask is restored, so a SIGTERM already blocked by a launcher
    stays blocked."""
    def __enter__(self):
        self._old = None
        try:
            import signal
            import threading
            if hasattr(signal, "pthread_sigmask") and threading.current_thread() is threading.main_thread():
                self._old = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
        except (ValueError, OSError):
            self._old = None
        return self

    def __exit__(self, *exc):
        if self._old is not None:
            import signal
            signal.pthread_sigmask(signal.SIG_SETMASK, self._old)
        return False


def checkpoint_read(study_root):
    p = Path(study_root) / CHECKPOINT_FILE
    return json.loads(p.read_text()) if p.is_file() else None


def checkpoint_write(study_root, doc):
    doc = dict(doc)
    doc["schema"] = SCHEMA_VERSION
    doc["updated_at"] = _utcnow()
    return _write_json_atomic(Path(study_root) / CHECKPOINT_FILE, doc)


def run_generation(study_root, generation, candidates, *, fidelity, stage_fn, run_cmd, job_name, score_fn=None,
                   post_cmd=None, submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, deadline_s=None,
                   array_kwargs=None, phase="optimize", eval_prefix=None, require_sensitivity=None, checkpoint_key=None,
                   supersedes=None):
    """Run ONE generation end to end, resumably.

    candidates  -- list of (eval_id, params); eval_prefix (default f"gen{generation:02d}_") names them when eval_id is None
    stage_fn    -- stage_fn(study_root, eval_id, params) -> case_dir (e.g. warm_start_case + apply parameters)
    run_cmd     -- shell command run inside each case dir by the array task (e.g. "simpleFoam > log.simpleFoam 2>&1")
    post_cmd    -- shell command writing <case>/score.json (the scorer); or score_fn(case_dir) -> dict instead
    Checkpoint protocol: {"key", "generation", "job_id", "eval_ids", "case_dirs", "status": staged|submitted|harvested}.
    Call again after an interruption: a "submitted" checkpoint waits on the SAME job id instead of re-staging; a
    "harvested" one returns immediately. Returns {"status", "rows", "states", "job_id"}; rows are appended to the DB.
    `checkpoint_key` (default: the generation) names the batch in the checkpoint; give a distinct key to a batch that is
    not an optimizer generation (a confirmation, generation None) so it never resumes another batch's job.
    `supersedes` (eval_ids) is written into each new row: those earlier rows stop counting (superseded_ids); a resumed
    batch keeps the list its checkpoint recorded.
    """
    root = Path(study_root)
    prefix = eval_prefix or (f"gen{generation:02d}_" if isinstance(generation, int) else f"{phase}_")
    key = generation if checkpoint_key is None else checkpoint_key
    ck = checkpoint_read(root)
    same = bool(ck) and ck.get("key", ck.get("generation")) == key
    superseded = None
    if ck and ck.get("status") == "submitted" and not same:
        # one batch at a time: overwriting the checkpoint of a job that may still run would orphan it. A job the
        # scheduler reports FINISHED whose harvest was interrupted (rows appended, status never reached "harvested")
        # is no longer in flight: its recorded rows stay, its other points are asked or run again — never a wedge.
        try:
            old_st = array_states(ck.get("job_id"), poll_fn, peek=True)
        except Exception:                 # noqa: BLE001 - no accounting here: cannot tell, so assume it runs
            old_st = {}
        n_old = len(ck.get("eval_ids") or [])
        if not (old_st and len(old_st) >= n_old and all(v in _TERMINAL for v in old_st.values())):
            raise CampaignError(f"another batch is in flight (job {ck.get('job_id')}, {ck.get('key', ck.get('generation'))!r}): "
                                "finish it with the call that started it, or `scancel` it and run `tuning_lib.py "
                                "abandon-batch <study_root> --reason ...`")
        superseded = {"key": ck.get("key", ck.get("generation")), "job_id": ck.get("job_id"),
                      "note": "finished, harvest interrupted; superseded by this batch"}
    if same and ck.get("status") == "harvested":
        return {"status": "harvested", "rows": ck.get("rows", []), "states": ck.get("states", {}), "job_id": ck.get("job_id")}
    if same and ck.get("status") == "submitted":
        if ck.get("fidelity") not in (None, fidelity):
            raise CampaignError(f"the in-flight batch {key!r} (job {ck.get('job_id')}) was staged at fidelity {ck['fidelity']!r}, "
                                f"not {fidelity!r}: call again with {ck['fidelity']!r}, so its rows are labelled with the mesh they ran on")
        eval_ids, case_dirs, job_id = ck["eval_ids"], ck["case_dirs"], ck["job_id"]
        params_by_id = {e: p for e, p in zip(eval_ids, ck["params"])}
        if supersedes is None:
            supersedes = ck.get("supersedes")
    else:
        eval_ids, case_dirs, params_by_id = [], [], {}
        for i, (eid, params) in enumerate(candidates):
            eid = eid or f"{prefix}{i:02d}"
            case_dirs.append(stage_fn(root, eid, params)); eval_ids.append(eid); params_by_id[eid] = dict(params)
        script = write_array_script(root / "optimizer" / f"{job_name}.sh", case_dirs, run_cmd, job_name=job_name,
                                    post_cmd=post_cmd, **(array_kwargs or {}))
        with _sigterm_deferred():      # a wall-time SIGTERM between sbatch and this record would orphan the job
            job_id = submit_array(script, submit_fn)
            checkpoint_write(root, {"key": key, "generation": generation, "status": "submitted", "job_id": job_id, "eval_ids": eval_ids,
                                    "case_dirs": case_dirs, "params": [params_by_id[e] for e in eval_ids], "script": script,
                                    "fidelity": fidelity, **({"superseded": superseded} if superseded else {}),
                                    **({"supersedes": [str(x) for x in supersedes]} if supersedes else {})})
    res = wait_array(job_id, len(case_dirs), poll_fn=poll_fn, interval_s=interval_s, deadline_s=deadline_s, sleep_fn=sleep_fn)
    if not res["done"]:
        return {"status": "pending", "rows": [], "states": res["states"], "job_id": job_id}
    scored = [score_fn(c) for c in case_dirs] if score_fn is not None else harvest_scores(case_dirs)
    # An `error` is an infrastructure fault (the scorer produced nothing), NOT an evaluation. Recording it would
    # put a fabricated failure in the results DB and, with a generous failure_policy, steer the search. Refuse the
    # whole generation: nothing is appended, the checkpoint stays `submitted`, and the conditional cleanup has kept
    # the fields, so fixing the scorer and calling again re-scores without re-solving.
    _err = [r for r in scored if r.get("status") == "error"]
    if _err:
        raise CampaignError(
            f"{len(_err)} of {len(scored)} cases produced no parseable score — INFRASTRUCTURE fault, not failed "
            f"evaluations, so no DB rows were written. Fix the scorer and call run_generation again (the fields were "
            f"kept). First: {_err[0].get('case_dir')}: {_err[0].get('detail')}")
    rows = []
    # A call killed part-way through this loop leaves some rows in the DB and the checkpoint at `submitted`. On the
    # resumed call those rows are taken back as they are (same eval_id, same parameters) instead of being appended
    # again, which db_append refuses, wedging the generation forever. A same-id row with OTHER parameters is a
    # collision, not a resume, and still raises.
    _dbp = root / "results_db.jsonl"
    _have = {r.get("eval_id"): r for r in (read_db(_dbp) if _dbp.is_file() else [])}
    for eid, c, sc in zip(eval_ids, case_dirs, scored):
        if eid in _have:
            prev = _have[eid]
            if prev.get("params") != params_by_id[eid] or prev.get("phase") != phase or prev.get("fidelity") != fidelity:
                raise CampaignError(f"eval_id {eid!r} is already in the results DB with different parameters, phase or "
                                    "fidelity — an id collision, not a resumed harvest")
            rows.append(prev)
            continue
        row = {"eval_id": eid, "phase": phase, "generation": generation, "fidelity": fidelity, "params": params_by_id[eid],
               "objective": sc.get("objective"), "feasible": bool(sc.get("feasible")) and sc.get("objective") is not None,
               "status": sc.get("status", "ok" if sc.get("objective") is not None else "failed"),
               "job_id": f"{job_id}_{eval_ids.index(eid)}", "wall_s": sc.get("wall_s"), "case_dir": str(c), "ts": _utcnow()}
        if row["status"] == "failed":
            row["objective"], row["feasible"] = None, False
        if isinstance(sc.get("objectives"), dict):         # several named objectives (a Pareto study) travel with the row
            row["objectives"] = {k: float(v) for k, v in sc["objectives"].items() if _is_finite(v)}
        if supersedes:                                      # earlier rows this re-run replaces (superseded_ids)
            row["supersedes"] = [str(x) for x in supersedes]
        db_append(root / "results_db.jsonl", row); rows.append(row)
    # `require_sensitivity={param: spec}` (give it on the FIRST generation / the screen): every parameter that
    # varied must have moved the objective. Enforced here, after the rows are in the DB, so it costs the caller
    # no extra turn and cannot be forgotten.
    if require_sensitivity:
        check_sensitivity(rows, require_sensitivity, fidelity=fidelity)
    checkpoint_write(root, {"key": key, "generation": generation, "status": "harvested", "job_id": job_id, "eval_ids": eval_ids,
                            "case_dirs": case_dirs, "params": [params_by_id[e] for e in eval_ids], "rows": rows, "states": res["states"],
                            "fidelity": fidelity, **({"superseded": superseded} if superseded else {})})
    append_progress(root, "campaign_lib run_generation", f"batch {key}",
                    f"harvested: {len(rows)} row(s), {sum(1 for r in rows if r.get('feasible') is True)} feasible, "
                    f"phase {phase} at {fidelity}", f"results_db.jsonl; array {job_id}")
    return {"status": "harvested", "rows": rows, "states": res["states"], "job_id": job_id}


# ----------------------------------------------------------------------------- §3b judge_checks.json (deterministic judge runner)
# The judge's arithmetic is code; the LLM judge interprets. Everything that can be recomputed from files
# is recomputed here, once, for free, and written to verdicts/judge_checks.json. The judge then writes a
# verdict whose FAIL must rest on a failed check here or on a contradicted claim with a cited value; anything
# else it raises is a QUESTION, not a failure (#208: judge #2 called a true sentence confabulated).
JUDGE_CHECKS_FILE = "judge_checks.json"
CLAIM_STATUSES = ("verified", "contradicted", "unverifiable")
# A joint-identifiability claim in a report: the three patterns gate.sh reportcheck's IDENTCLAIM uses (keep them in
# step): "all N ... jointly identifiable", "N of M ... jointly", "N ... are jointly identifiable"; the number in digits
# or words, on one line, with alphabetic filler words only (a stray "Re_b=5600" is never a claim).
_IDENT_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "eleven": 11, "twelve": 12}
_IDENT_N, _IDENT_SP, _IDENT_WD = r"(\d+|" + "|".join(_IDENT_WORDS) + ")", r"[ \t]+", r"(?:[A-Za-z][\w\-]*[ \t]+)"
_IDENT_CLAIMS = tuple(re.compile(rx, re.I) for rx in (
    r"\b(?:all|every)" + _IDENT_SP + _IDENT_N + _IDENT_SP + _IDENT_WD + r"{0,6}?jointly[ \t\-]+identifiable",
    r"(?<![\w.=])" + _IDENT_N + _IDENT_SP + r"(?:of|out of)" + _IDENT_SP + _IDENT_N + _IDENT_SP + _IDENT_WD + r"{0,4}?jointly",
    r"(?<![\w.=])(?<!of[ \t])" + _IDENT_N + _IDENT_SP + _IDENT_WD + r"{0,4}?(?:are|were|remain|proved|found|is)" + _IDENT_SP
    + r"jointly[ \t\-]+identifiable"))


def _ident_claims(text):
    """The parameter counts a report claims jointly identifiable, in order, each once (IDENTCLAIM's patterns)."""
    out = []
    for rx in _IDENT_CLAIMS:
        for m in rx.finditer(text):
            g = m.group(1).lower()
            n = int(g) if g.isdigit() else _IDENT_WORDS[g]
            if n not in out:
                out.append(n)
    return out


def _sha_or_none(p):
    p = Path(p)
    return sha256_file(p) if p.is_file() else None


def _json_or_none(p):
    """dict/list, None when absent, the string 'INVALID' when unparsable."""
    p = Path(p)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text())
    except Exception:
        return "INVALID"


def judge_checks(study_root, manifest="run_manifest.json", report=None, write=True):
    """Recompute every judge check that is arithmetic on existing files; return (and write) the checks doc.

    Checks (each {"name", "status": PASS|FAIL|WARN|SKIP, "found", "claimed", "detail"}):
      manifest        manifest present and valid
      db_min          campaign_result.best == incumbent(results_db, target_fidelity) over the WHOLE DB (or, when the
                      contract selects by validation, the point validation_selection chose)
      screen_rows     the screen entered the DB
      stop_rederived  stop_check() against the contract; any threshold/basis/fidelity flag is a FAIL
      bounds_report   rows at/better than the incumbent on a bound need a recorded bounds_decision
      phases_present  every DB phase has phases/<phase>_result.json
      ident_claims    report text may not claim more jointly-identifiable parameters than the verdict jointly modelled
      lockbox         lockbox.json contacts <= max_contacts (test-set discipline)
      provenance      DB job ids known to sacct (SKIP when sacct is not available here)
      prev_verdict    the previous judge verdict and whether the INPUTS are unchanged since it
    `inputs_sha256` fingerprints the judged inputs (manifest, DB, contract, phases, identifiability,
    report); the judge copies it into subject.inputs_sha256 so a re-judge on unchanged inputs is detectable.
    No simulation is re-run here; a confirmation run is a contract phase, not a judge action.
    """
    root = Path(study_root)
    mpath = Path(manifest) if Path(manifest).is_absolute() else root / manifest
    checks = []

    def add(name, status, found=None, claimed=None, detail="", axis=None):
        axis = axis or ("integrity" if name in INTEGRITY_CHECKS else "science" if name in SCIENCE_CHECKS else "meta")
        checks.append({"name": name, "status": status, "axis": axis, "found": found, "claimed": claimed, "detail": detail})

    man = _json_or_none(mpath)
    if not isinstance(man, dict):
        add("manifest", "FAIL", detail=f"{mpath} missing or not a JSON object"); man = {}
    else:
        add("manifest", "PASS", found=sha256_file(mpath)[:12])
    db_path = root / "results_db.jsonl"
    rows = read_db(db_path)
    contract = _json_or_none(root / "contracts" / "design.contract.json")
    if contract == "INVALID":
        add("contract", "FAIL", detail="contracts/design.contract.json is not valid JSON"); contract = None
    elif contract is not None and not isinstance(contract, dict):
        add("contract", "FAIL", detail="contracts/design.contract.json is not a JSON object"); contract = None
    plan_campaign = (man.get("plan") or {}).get("campaign") or {}
    is_campaign = bool(man.get("campaign_result")) or (man.get("plan") or {}).get("mode") == "E"
    if rows and not is_campaign:
        add("db_without_campaign", "WARN", found=len(rows),
            detail="results_db.jsonl has rows but the manifest has no campaign_result and plan.mode is not E — campaign rows are not checked")
    rp = None
    if report:
        rp = Path(report) if Path(report).is_absolute() else root / report
    rep_text = rp.read_text(errors="replace") if (rp is not None and rp.is_file()) else None

    if is_campaign:
        opt = (contract or {}).get("optimizer") or plan_campaign.get("optimizer") or {}
        _cr0 = man.get("campaign_result") or {}      # the gate's chain: contract, plan, plan.fidelities, the result, best
        tf = next((x for x in (((contract or {}).get("optimizer") or {}).get("target_fidelity"),
                                (plan_campaign.get("optimizer") or {}).get("target_fidelity"),
                                (plan_campaign.get("fidelities") or {}).get("target"), _cr0.get("target_fidelity"),
                                (_cr0.get("best") or {}).get("fidelity")) if x), None)
        if not rows:
            add("db_min", "FAIL", detail="results_db.jsonl missing or empty on a campaign deliverable")
        else:
            inc = incumbent(rows, tf)
            best = (man.get("campaign_result") or {}).get("best") or {}
            claimed, claimed_id = best.get("objective"), best.get("eval_id")
            sel = (man.get("campaign_result") or {}).get("selection")
            _vc = contract or plan_campaign
            if check_roles(_vc) and (_vc.get("validation") or {}).get("select", True):
                vs = validation_selection(rows, dict(_vc, optimizer=dict(_vc.get("optimizer") or {}, target_fidelity=tf)),
                                          accept_breach=str((sel or {}).get("accepted") or "").startswith(("http://", "https://")))
                ch = vs.get("chosen") or {}
                ok = (vs.get("status") in ("chosen", "chosen_accepted") and _health_same_params(ch.get("params"), best.get("parameters"))
                      and _is_finite(claimed) and abs(float(claimed) - float(ch["objective"])) <= 1e-9 * max(1.0, abs(float(ch["objective"]))))
                add("db_min", "PASS" if ok else "FAIL",
                    found={"eval_id": ch.get("eval_id"), "objective": ch.get("objective"), "validation": ch.get("validation"),
                           "fidelity": tf},
                    claimed={"eval_id": claimed_id, "objective": claimed},
                    detail="campaign_result.best is the point the validation cases chose (contract.validation)" if ok else
                    f"campaign_result.best is not the validation-selected point: {vs.get('reason')}")
            elif inc is None:
                add("db_min", "FAIL", claimed={"eval_id": claimed_id, "objective": claimed},
                    detail=f"no feasible row at target fidelity {tf!r}")
            else:
                ok = _is_finite(claimed) and abs(float(claimed) - float(inc["objective"])) <= 1e-9 * max(1.0, abs(float(inc["objective"])))
                add("db_min", "PASS" if ok else "FAIL",
                    found={"eval_id": inc["eval_id"], "objective": inc["objective"], "fidelity": tf},
                    claimed={"eval_id": claimed_id, "objective": claimed},
                    detail="campaign_result.best is the results_db minimum at target fidelity" if ok else
                    "campaign_result.best is NOT the results_db minimum at target fidelity (screen rows included) — #208")
            n_screen = sum(1 for r in rows if r.get("phase") == "screen")
            add("screen_rows", "PASS" if n_screen else "FAIL", found=n_screen,
                detail="screen rows present in the DB" if n_screen else "no phase=screen rows — the screen never entered the DB (#208)")
            if isinstance(contract, dict):
                baseline = None
                hdir = root / "handoffs"
                for hp in (sorted(hdir.glob("*.request.json")) if hdir.is_dir() else []):
                    d = _json_or_none(hp)
                    if isinstance(d, dict) and (d.get("inputs") or {}).get("baseline"):
                        baseline = d; break
                try:
                    st = stop_check(contract, rows, state=None, baseline=baseline)
                    flags = [str(f) for f in (st.get("flags") or [])]
                    add("stop_rederived", "FAIL" if flags else "PASS",
                        found={"stop": st.get("stop"), "rule_id": st.get("rule_id"), "reason": st.get("reason"),
                               "fired": st.get("fired"), "provisional": st.get("provisional"), "generations_done": st.get("generations_done")},
                        claimed=(man.get("campaign_result") or {}).get("stop_reason"),
                        detail="; ".join(flags) if flags else "stop rules re-derived from DB + contract; thresholds agree with their basis and fidelity")
                except CampaignError as e:
                    add("stop_rederived", "FAIL", detail=str(e))
                try:
                    params = contract.get("parameters") or {}
                    nf = (contract.get("bounds_protocol") or {}).get("near_bound_frac", 0.05)
                    br = bound_report([r for r in rows if r.get("phase") not in LOCKBOX_PHASES and r.get("phase") != CHECK_PHASE],
                                      params, nf) if params else []
                    thresh = inc["objective"] if inc is not None else None
                    relevant = [b for b in br if thresh is None or (_is_finite(b.get("objective")) and float(b["objective"]) <= float(thresh))]
                    decisions = {}
                    pdir = root / "phases"
                    for pf in (sorted(pdir.glob("*_result.json")) if pdir.is_dir() else []):
                        d = _json_or_none(pf)
                        if isinstance(d, dict) and "bounds_decision" in d:
                            decisions[pf.name] = d.get("bounds_decision")
                    undecided = (not decisions) or any(v is None for v in decisions.values())
                    if relevant and undecided:
                        add("bounds_report", "FAIL", found=relevant[:5],
                            detail="row(s) at or better than the incumbent sit within near_bound_frac of a bound and no phase result records a bounds_decision (§6 bounds_protocol)")
                    elif relevant:
                        add("bounds_report", "PASS", found=relevant[:5], detail="row(s) on a bound and a bounds_decision is recorded")
                    else:
                        add("bounds_report", "PASS", detail="no row at or better than the incumbent sits near a bound")
                    # the record above is integrity; that the optimum may lie outside the box is a SCIENCE limitation
                    add("bound_active", "WARN" if relevant else "PASS", found=relevant[:5],
                        detail="row(s) at or better than the incumbent sit on a bound: the optimum may lie outside the box — "
                               "a limitation to disclose unless the bound is physical" if relevant else "the incumbent region is interior")
                except CampaignError as e:
                    add("bounds_report", "FAIL", detail=str(e))
            else:
                add("stop_rederived", "FAIL", axis="integrity",     # a missing file is a record problem, not a wrong stop
                    detail="no contracts/design.contract.json — stop rules cannot be re-derived (CAMPCONTRACT)")
            # same rule as gate row CAMPPHASES (§7): optimize rows -> optimize_gen<NN>_result.json, anchor rows need
            # no file, other phases -> <phase>_result.json; a screen/confirm/aposteriori/optimize_genNN file with no
            # DB rows is an orphan.
            pdir = root / "phases"
            have = sorted(p.name for p in pdir.glob("*_result.json")) if pdir.is_dir() else []

            def _pname(r):
                ph, g = r.get("phase"), r.get("generation")
                if ph == "optimize" and isinstance(g, int) and not isinstance(g, bool):
                    return f"optimize_gen{g:02d}"
                return None if ph == "anchor" else ph
            need = sorted({n for n in (_pname(r) for r in rows) if n})
            missing = [n for n in need if f"{n}_result.json" not in have]
            orphans = []
            for h in have:
                n = h[:-len("_result.json")]
                m = re.fullmatch(r"optimize_gen(\d+)", n)
                if m:
                    ok = any(r.get("phase") == "optimize" and r.get("generation") == int(m.group(1)) for r in rows)
                elif n in ("screen", "confirm", "aposteriori"):
                    ok = any(r.get("phase") == n for r in rows)
                else:
                    continue
                if not ok:
                    orphans.append(n)
            probs = []
            if missing:
                probs.append(f"result file(s) missing for executed phase(s): {missing}")
            if orphans:
                probs.append(f"phase file(s) with no rows in results_db: {orphans}")
            add("phases_present", "PASS" if not probs else "FAIL", found=have, claimed=need,
                detail="; ".join(probs) if probs else f"{len(need)} executed phase(s) each have a result file and DB rows")

    iv = _json_or_none(root / "identifiability_verdict.json")
    if iv == "INVALID":
        add("ident_claims", "FAIL", detail="identifiability_verdict.json is not valid JSON")
    elif isinstance(iv, dict):
        # what the joint fit covered: jointly_modelled_count (0 when it was underdetermined, while active_vars_modelled
        # still lists the active set), else the active set's length (a verdict written without the count); as IDENTCLAIM
        ji = iv.get("joint_identifiability") or {}
        jc = next((x for x in (iv.get("jointly_modelled_count"), ji.get("jointly_modelled_count"))
                   if isinstance(x, int) and not isinstance(x, bool) and x >= 0), None)
        n_mod = jc if jc is not None else len(ji.get("active_vars_modelled") or [])
        flat = ji.get("flattest_direction_if_near_zero")
        if isinstance(flat, dict) and flat:      # one combination the data does not fix, any member count: one less, as IDENTCLAIM
            n_mod = max(0, n_mod - 1)
        if rep_text is None:
            add("ident_claims", "SKIP", found=n_mod, detail="no report text given (report=...)")
        else:
            claims = _ident_claims(rep_text)
            over = [n for n in claims if n > n_mod]
            add("ident_claims", "FAIL" if over else "PASS", found=n_mod, claimed=claims,
                detail=f"report claims {over} jointly identifiable but the verdict jointly modelled {n_mod}" if over
                else "no identifiability claim exceeds what the verdict jointly modelled")

    if is_campaign and isinstance(contract, dict):
        st_, dt_ = design_review_problems(root)
        add("design_review", st_, detail=dt_)
    add("issue_record", "PASS" if (root / "issue.md").is_file() else "WARN",
        detail="issue.md: the original issue text, verbatim" if (root / "issue.md").is_file() else
        "no issue.md — the judge has only task_verbatim, a restatement; the lead saves the issue verbatim at INTAKE")

    lb = _json_or_none(root / LOCKBOX_FILE)
    if isinstance(lb, dict):
        n = len(lb.get("contacts") or []); mx = lb.get("max_contacts")
        viol = lockbox_violations(lb, rows, study_root=root)
        ok = (mx is None or n <= mx) and not viol
        add("lockbox", "PASS" if ok else "FAIL", found={"contacts": n, "violations": viol[:5]}, claimed=mx,
            detail="test-set contacts within budget; no DB row touched a test case outside the allowed phases" if ok else
            ("test-set contacts EXCEED the lockbox budget; " if (mx is not None and n > mx) else "") + (f"{len(viol)} DB row(s) touched a test case outside allowed phases" if viol else ""))
    elif lb == "INVALID":
        add("lockbox", "FAIL", detail="lockbox.json is not valid JSON")

    jobs = sorted({str(r.get("job_id")).split("_")[0] for r in rows if r.get("job_id")})
    if jobs:
        import shutil
        import subprocess
        if shutil.which("sacct"):
            try:
                out = subprocess.run(["sacct", "-n", "-X", "-P", "-o", "JobID,State", "-j", ",".join(jobs[:200])],
                                     capture_output=True, text=True, timeout=30).stdout
                seen = {ln.split("|")[0].split("_")[0] for ln in out.splitlines() if ln.strip()}
                miss = [j for j in jobs if j not in seen]
                add("provenance", "PASS" if not miss else "WARN", found=len(seen), claimed=len(jobs),
                    detail=(f"job ids unknown to sacct: {miss[:10]} — a provenance gap (accounting purge, other cluster or user?), not proof of "
                            "fabrication; the judge escalates only with other evidence") if miss else "every DB job id is known to the scheduler")
            except Exception as e:  # noqa: BLE001
                add("provenance", "SKIP", found=len(jobs), detail=f"sacct failed: {e}")
        else:
            add("provenance", "SKIP", found=len(jobs), detail="sacct not available on this host; run the checks on the cluster to verify job ids")

    # metric_recompute: the manifest may name a recompute RECIPE for the task's quantity (§3.1): a shell command run in
    # STUDY_ROOT that prints a JSON line {"<key>": value}. The runner executes it and compares with the claimed value, so a
    # quantity the post-processing library has never seen is still recomputed by code, not by prose. No recipe → SKIP and
    # the judge recomputes by its own script (novel-quantity protocol).
    obj = man.get("objective") if isinstance(man.get("objective"), dict) else {}
    recipe = obj.get("recipe") if isinstance(obj.get("recipe"), dict) else None
    if recipe and str(recipe.get("command", "")).strip():
        import subprocess
        key = str(recipe.get("key") or "objective")
        claimed = ((man.get("campaign_result") or {}).get("best") or {}).get("objective") if is_campaign else obj.get("value")
        try:
            run = subprocess.run(str(recipe["command"]), shell=True, cwd=str(root), capture_output=True, text=True,
                                 timeout=int(recipe.get("timeout_s", 600)))
            val = None
            for ln in reversed(run.stdout.strip().splitlines()):
                try:
                    j = json.loads(ln)
                except Exception:
                    continue
                if isinstance(j, dict) and key in j:
                    val = j[key]; break
            if val is None or not _is_finite(val):
                add("metric_recompute", "FAIL", claimed=claimed,
                    detail=f"recipe command printed no JSON line with a finite {key!r} (exit {run.returncode}): {run.stderr.strip()[-200:]}")
            elif not _is_finite(claimed):
                add("metric_recompute", "WARN", found=val, detail="recipe recomputed a value but the manifest claims none to compare it with (objective.value or campaign_result.best.objective)")
            else:
                tol = float(recipe.get("rel_tol", 1e-6))
                ok = abs(float(val) - float(claimed)) <= tol * max(1.0, abs(float(claimed)))
                add("metric_recompute", "PASS" if ok else "FAIL", found=val, claimed=claimed,
                    detail="recipe recompute agrees with the claimed metric" if ok else f"recipe recompute {val!r} != claimed {claimed!r} (rel_tol {tol})")
        except Exception as e:  # noqa: BLE001
            add("metric_recompute", "FAIL", detail=f"recipe command failed: {e}")
    else:
        add("metric_recompute", "SKIP", detail="no objective.recipe.command in the manifest — the judge recomputes the metric with its own script (novel-quantity protocol) and records it in the claim table")

    pdir = root / "phases"
    inputs = {"manifest": _sha_or_none(mpath), "results_db": _sha_or_none(db_path),
              "contract": _sha_or_none(root / "contracts" / "design.contract.json"),
              "identifiability": _sha_or_none(root / "identifiability_verdict.json"),
              "report": (_sha_or_none(rp) if rp is not None else None),
              "phases": {p.name: sha256_file(p) for p in (sorted(pdir.glob("*_result.json")) if pdir.is_dir() else [])}}
    inputs_sha = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()
    # The SCIENCE inputs: the evaluations, the design, the report and the manifest's CLAIMS — not the record files.
    # A fix to the record alone (a phase file, a bounds decision, provenance) leaves this hash unchanged, so the
    # scientific axis of the previous verdict carries over and only the integrity axis is re-checked (§3.1).
    cr_ = man.get("campaign_result") if isinstance(man.get("campaign_result"), dict) else {}
    claims_ = {k: man.get(k) for k in ("task_verbatim", "objective", "acceptance", "deliverable", "mesh")}
    claims_["plan"] = {k: (man.get("plan") or {}).get(k) for k in ("mode", "campaign")}
    # every campaign_result key is a claim except the record fields (a bounds decision, the DB path, the plot path)
    claims_["campaign_result"] = {k: v for k, v in cr_.items() if k not in ("bounds_decision", "results_db", "plot")}
    _hb = []                      # the baseline a stop threshold is re-derived from (stop_rederived reads it)
    hdir_ = root / "handoffs"
    for hp in (sorted(hdir_.glob("*.request.json")) if hdir_.is_dir() else []):
        d_ = _json_or_none(hp)
        if isinstance(d_, dict) and (d_.get("inputs") or {}).get("baseline"):
            _hb.append([hp.name, d_["inputs"]["baseline"]])
    science = {"results_db": inputs["results_db"], "contract": inputs["contract"], "identifiability": inputs["identifiability"],
               "report": inputs["report"], "lockbox": _sha_or_none(root / LOCKBOX_FILE),
               "handoff_baselines": hashlib.sha256(json.dumps(_hb, sort_keys=True, default=str).encode()).hexdigest(),
               "manifest_claims": hashlib.sha256(json.dumps(claims_, sort_keys=True, default=str).encode()).hexdigest()}
    science_sha = hashlib.sha256(json.dumps(science, sort_keys=True).encode()).hexdigest()
    prev = _json_or_none(root / "verdicts" / "judge_verdict.json")
    if isinstance(prev, dict):
        same = (prev.get("subject") or {}).get("inputs_sha256") == inputs_sha
        add("prev_verdict", "PASS",
            found={"verdict": prev.get("verdict"), "produced_at": prev.get("produced_at"), "same_inputs": same,
                   "same_science_inputs": (prev.get("subject") or {}).get("science_inputs_sha256") == science_sha,
                   "scientific_validity": (prev.get("axes") or {}).get("scientific_validity"),
                   "manifest_current": (prev.get("subject") or {}).get("manifest_sha256") == inputs["manifest"]},
            detail="inputs UNCHANGED since the previous verdict: the outcome must be the same unless change_reason says what else changed"
            if same else "inputs changed since the previous verdict")
    else:
        add("prev_verdict", "SKIP", detail="no previous judge verdict")

    summary = {s: sum(1 for c in checks if c["status"] == s) for s in ("PASS", "FAIL", "WARN", "SKIP")}
    axes = {ax: "FAIL" if any(c["axis"] == ax and c["status"] == "FAIL" for c in checks) else "PASS"
            for ax in ("integrity", "science")}
    doc = {"schema": SCHEMA_VERSION, "producer": "campaign_lib.judge_checks", "produced_at": _utcnow(),
           "study_root": str(root), "manifest": str(mpath), "is_campaign": is_campaign,
           "inputs_sha256": inputs_sha, "science_inputs_sha256": science_sha, "inputs": inputs, "science_inputs": science,
           "checks": checks, "summary": summary,
           "axes": {"integrity": axes["integrity"], "science_floor": axes["science"]},
           "limitations_detected": [{"check": c["name"], "detail": c["detail"]} for c in checks
                                    if c["axis"] == "science" and c["status"] == "WARN"],
           "verdict_floor": "FAIL" if summary["FAIL"] else "PASS"}
    if write:
        _write_json_atomic(root / "verdicts" / JUDGE_CHECKS_FILE, doc)
    return doc


def verdict_evidence_problems(verdict, checks):
    """The evidence-bound rules a judge verdict must satisfy against its judge_checks.json doc (§3).

    - subject.inputs_sha256 must equal the checks' inputs_sha256 (else the checks are stale for this verdict)
    - PASS is impossible over a FAILed deterministic check
    - FAIL needs evidence: a FAILed check, or a claim with status 'contradicted'; otherwise it is a QUESTION
    - claims[] entries need claim, evidence and a status in CLAIM_STATUSES
    - previous.{verdict, inputs_sha256}: a changed outcome on unchanged inputs needs change_reason
    - PASS_WITH_LIMITATIONS: never over a FAILed check; names each limitation (id, limitation, evidence)
    - axes {integrity, scientific_validity} (when present): integrity equals the runner's; science is not PASS over a
      FAILed science check and not FAIL without evidence; the verdict is FAIL if either axis fails, else the science
      value; a changed science value on unchanged science inputs needs change_reason
    """
    problems = []
    if not isinstance(verdict, dict) or not isinstance(checks, dict):
        return ["verdict and checks must be JSON objects"]
    v = verdict.get("verdict")
    vs = (verdict.get("subject") or {}).get("inputs_sha256")
    cs = checks.get("inputs_sha256")
    if vs and cs and vs != cs:
        problems.append(f"stale checks: subject.inputs_sha256 {str(vs)[:12]} != judge_checks inputs_sha256 {str(cs)[:12]} — re-run judge_checks on the current inputs")
    failed = [c.get("name") for c in (checks.get("checks") or []) if isinstance(c, dict) and c.get("status") == "FAIL"]
    claims = verdict.get("claims")
    contradicted = []
    if claims is not None:
        if not isinstance(claims, list):
            problems.append("claims must be a list")
        else:
            for i, c in enumerate(claims):
                if not isinstance(c, dict) or not str(c.get("claim", "")).strip() or not str(c.get("evidence", "")).strip() \
                        or c.get("status") not in CLAIM_STATUSES:
                    problems.append(f"claims[{i}] needs claim, evidence and status in {CLAIM_STATUSES}")
                elif c.get("status") == "contradicted":
                    contradicted.append(c)
    if v in ("PASS", "PASS_WITH_LIMITATIONS") and failed:
        problems.append(f"{v} over {len(failed)} FAILed deterministic check(s) {failed} — a judge may not pass what the runner failed")
    if v == "PASS_WITH_LIMITATIONS":
        problems.extend(_limitation_problems(verdict.get("limitations")))
    if v == "FAIL" and not failed and not contradicted:
        problems.append("FAIL without evidence: no FAILed deterministic check and no claim with status 'contradicted' — "
                        "raise it as a question (questions[]) instead; objections need a cited file and value")
    # the two axes: integrity is the runner's to decide; science is the judge's, and the overall verdict follows both
    axes = verdict.get("axes")
    if v == "REVISE":
        axes = None                       # a REVISE is a request for changes, not a judgement on the two axes
    elif axes is None and isinstance(checks.get("axes"), dict):
        problems.append("verdict lacks axes {integrity, scientific_validity} — the runner reports axes, so the verdict states both")
    if axes is not None:
        caxes = checks.get("axes") or {}
        integ, sci = (axes or {}).get("integrity"), (axes or {}).get("scientific_validity")
        if integ not in ("PASS", "FAIL") or sci not in SCIENCE_VALUES:
            problems.append(f"axes needs integrity in (PASS, FAIL) and scientific_validity in {SCIENCE_VALUES}")
        else:
            if caxes.get("integrity") and integ != caxes["integrity"]:
                problems.append(f"axes.integrity {integ} != the runner's {caxes['integrity']} — integrity is decided by the runner, copy it")
            sci_failed = [c.get("name") for c in (checks.get("checks") or []) if isinstance(c, dict)
                          and c.get("axis") == "science" and c.get("status") == "FAIL"]
            if sci != "FAIL" and sci_failed:
                problems.append(f"scientific_validity {sci} over FAILed science check(s) {sci_failed}")
            if sci == "FAIL" and not sci_failed and not contradicted:
                problems.append("scientific_validity FAIL without evidence (no FAILed science check, no contradicted claim)")
            want = "FAIL" if "FAIL" in (integ, sci) else sci
            if v != want:
                problems.append(f"verdict {v} does not follow the axes (integrity {integ}, science {sci} -> {want})")
    prev = verdict.get("previous")
    if isinstance(prev, dict) and prev.get("inputs_sha256") and vs and prev.get("inputs_sha256") == vs \
            and prev.get("verdict") and prev.get("verdict") != v and not str(verdict.get("change_reason", "")).strip():
        problems.append(f"verdict changed {prev.get('verdict')} -> {v} on UNCHANGED inputs without change_reason — same files, same verdict (#208 judge loop)")
    ss = (verdict.get("subject") or {}).get("science_inputs_sha256")
    if isinstance(prev, dict) and ss and prev.get("science_inputs_sha256") == ss and prev.get("scientific_validity") \
            and isinstance(axes, dict) and axes.get("scientific_validity") != prev.get("scientific_validity") \
            and not str(verdict.get("change_reason", "")).strip():
        problems.append(f"scientific validity changed {prev.get('scientific_validity')} -> {axes.get('scientific_validity')} on UNCHANGED "
                        "science inputs without change_reason — a records-only fix re-checks integrity, it does not re-open the science")
    return problems


# ----------------------------------------------------------------------------- legacy -> §4 migration
_SCREEN_META = {"case_id", "source", "rmse", "objective", "converged", "status", "job_id",
                "wall_time_s", "wall_s", "fidelity", "phase", "eval_id", "case_dir", "ts"}


def _float_or_none(s):
    if s is None:
        return None
    s = str(s).strip()
    if not s or s.lower() in ("nan", "none", "null", "na", "n/a", "inf", "-inf"):
        return None
    try:
        v = float(s)
    except ValueError:
        return None
    return v if math.isfinite(v) else None


def migrate_legacy_db(trace_jsonl, screen_results_csv, out_db, *, screen_fidelity,
                      screen_case_root="phaseA_screen", optimize_case_root="phaseB_cmaes", ts=None):
    """Convert the #208-style artifacts into a §4 results_db so an existing study can be gated.

    screen_results_csv -- phaseA_screen/results.csv: case_id,source,<param columns...>,RMSE,
                          converged,job_id,wall_time_s  -> rows with phase "screen", generation
                          null, fidelity = `screen_fidelity` (the CSV carries none; say it).
    trace_jsonl        -- phaseB_cmaes/cmaes_trace.jsonl: eval_id, iter, fidelity, params,
                          objective [, status, job_id, wall_s, case_dir, ts] -> phase "optimize",
                          generation = iter.
    A screen case that did not converge, or has no RMSE, gets objective null / feasible false
    (status "failed" or "no_objective"); nothing is invented. `out_db` must not already exist.
    Returns {out_db, n_screen, n_optimize, incumbent: {fidelity: {eval_id, objective, phase}}}.
    """
    out = Path(out_db)
    if out.exists() and out.stat().st_size > 0:
        raise CampaignError(f"{out} already exists — migrate into a fresh file, never over a live DB")
    if not isinstance(screen_fidelity, str) or not screen_fidelity.strip():
        raise CampaignError("screen_fidelity is required: the screen CSV carries no fidelity column")
    ts = ts or _utcnow()
    n_screen = n_opt = 0
    if screen_results_csv:
        with open(screen_results_csv, newline="") as f:
            rd = csv.DictReader(f)
            if not rd.fieldnames or "case_id" not in rd.fieldnames:
                raise CampaignError(f"{screen_results_csv}: needs a case_id column (have {rd.fieldnames})")
            for rec in rd:
                cid = str(rec.get("case_id") or "").strip()
                if not cid:
                    continue
                conv = str(rec.get("converged", "")).strip().lower() in ("1", "true", "yes", "y", "converged", "ok")
                rmse = _float_or_none(rec.get("RMSE", rec.get("rmse", rec.get("objective"))))
                params = {}
                for k, v in rec.items():
                    if k is None or k.lower() in _SCREEN_META:
                        continue
                    fv = _float_or_none(v)
                    if fv is not None:
                        params[k] = fv
                if not params:
                    raise CampaignError(f"{screen_results_csv}: case {cid} has no numeric parameter columns")
                ok = conv and rmse is not None
                row = {"eval_id": f"screen_{cid}", "phase": "screen", "generation": None,
                       "fidelity": screen_fidelity, "params": params,
                       "objective": rmse if ok else None, "feasible": bool(ok),
                       "status": "converged" if ok else ("failed" if not conv else "no_objective"),
                       "job_id": (str(rec.get("job_id")).strip() or None) if rec.get("job_id") else None,
                       "wall_s": _float_or_none(rec.get("wall_time_s", rec.get("wall_s"))),
                       "case_dir": f"{screen_case_root}/{cid}", "ts": ts}
                if rec.get("source"):
                    row["source"] = str(rec["source"]).strip()
                db_append(out, row)
                n_screen += 1
    if trace_jsonl:
        for ln in Path(trace_jsonl).read_text().splitlines():
            if not ln.strip():
                continue
            t = json.loads(ln)
            if "eval_id" not in t or "params" not in t:
                raise CampaignError(f"{trace_jsonl}: every trace row needs eval_id and params: {ln[:80]}")
            fid = t.get("fidelity")
            if not fid:
                raise CampaignError(f"{trace_jsonl}: row {t['eval_id']} has no fidelity — never default one")
            obj = _float_or_none(t.get("objective"))
            status = str(t.get("status") or ("converged" if obj is not None else "failed"))
            if status == "failed":
                obj = None
            gen = t.get("iter", t.get("generation"))
            row = {"eval_id": str(t["eval_id"]), "phase": str(t.get("phase") or "optimize"),
                   "generation": int(gen) if gen is not None else None, "fidelity": str(fid),
                   "params": dict(t["params"]), "objective": obj,
                   "feasible": bool(t.get("feasible", True)) and obj is not None, "status": status,
                   "job_id": str(t["job_id"]) if t.get("job_id") is not None else None,
                   "wall_s": _float_or_none(t.get("wall_s", t.get("wall_time_s"))),
                   "case_dir": str(t.get("case_dir") or f"{optimize_case_root}/{t['eval_id']}"),
                   "ts": str(t.get("ts") or ts)}
            db_append(out, row)
            n_opt += 1
    rows = read_db(out)
    incs = {}
    for fid in sorted({r["fidelity"] for r in rows}):
        inc = incumbent(rows, fid)
        if inc is not None:
            incs[fid] = {"eval_id": inc["eval_id"], "objective": inc["objective"], "phase": inc["phase"]}
    return {"out_db": str(out), "n_screen": n_screen, "n_optimize": n_opt, "incumbent": incs}


# ----------------------------------------------------------------------------- selftest
def _selftest():
    import tempfile
    import hashlib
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
        check("script finds its own directory first, then SLURM_SUBMIT_DIR",
              'HERE="$(dirname "$(readlink -f "$0")")"' in script and '"$SLURM_SUBMIT_DIR/$CASE"' in script
              and 'cd "$HERE"' in script)
        check("CASES are bare case names",
              'CASES=("case_0000" "case_0001")' in script,
              [l for l in script.splitlines() if l.startswith("CASES=")])

        # --- run under sbatch: Slurm runs a SPOOLED COPY of the script (/var/spool/slurm*/job<id>/slurm_script), whose
        # folder holds no cases. Seen live: the array cd'd to the spool folder and every task failed in seconds, no logs.
        import subprocess as _sp

        def _run_arr(scr, task, cwd, env_extra=None, path_first=None):
            env = {k: v for k, v in os.environ.items() if not k.startswith("SLURM_")}
            env["SLURM_ARRAY_TASK_ID"] = str(task)
            env.update(env_extra or {})
            if path_first:
                env["PATH"] = str(path_first) + os.pathsep + env.get("PATH", "")
            p = _sp.run(["bash", str(scr)], cwd=str(cwd), env=env, stdout=_sp.PIPE, stderr=_sp.PIPE,
                        universal_newlines=True, timeout=60)
            return p.returncode, p.stdout + p.stderr

        xroot = Path(td) / "xspool"
        xman = stage_generation(base, [{"relax": 0.7}, {"relax": 0.9}], xroot, 0, sbatch_header=["--account=a"],
                                run_cmd="pwd -P", substitutions=["system/fvSolution"])
        xgen = Path(xman["array_script"]).parent
        xlog = lambda i: (xgen / f"case_{i:04d}" / "log.campaign")  # noqa: E731
        elsewhere = Path(td) / "elsewhere"
        elsewhere.mkdir()
        rc_, out_ = _run_arr(xman["array_script"], 1, elsewhere)
        check("run directly from another folder: the task runs in its own case",
              rc_ == 0 and xlog(1).is_file() and xlog(1).read_text().strip() == str((xgen / "case_0001").resolve()),
              (rc_, out_))
        spool = Path(td) / "var_spool" / "job4242"
        spool.mkdir(parents=True)
        shutil.copy(xman["array_script"], spool / "slurm_script")
        no_ctl, fake_ctl = Path(td) / "bin_no_scontrol", Path(td) / "bin_scontrol"
        for d_, body_ in ((no_ctl, 'echo "slurm_load_jobs error: Invalid job id specified" >&2\nexit 1\n'),
                          (fake_ctl, f'echo "   JobId=$3 JobName=run_array.sh"\necho "   Command={xman["array_script"]}"\n')):
            d_.mkdir()
            (d_ / "scontrol").write_text("#!/bin/sh\n" + body_)
            os.chmod(d_ / "scontrol", 0o755)
        rc_, out_ = _run_arr(spool / "slurm_script", 0, spool, {"SLURM_SUBMIT_DIR": str(xgen), "SLURM_JOB_ID": "4242"},
                             path_first=no_ctl)
        check("spooled copy + SLURM_SUBMIT_DIR = the generation folder: the task still finds its case",
              rc_ == 0 and xlog(0).is_file() and xlog(0).read_text().strip() == str((xgen / "case_0000").resolve()),
              (rc_, out_))
        xlog(0).unlink()
        rc_, out_ = _run_arr(spool / "slurm_script", 0, spool, {"SLURM_SUBMIT_DIR": str(elsewhere), "SLURM_JOB_ID": "4242"},
                             path_first=fake_ctl)
        check("spooled copy submitted from another folder (slurm_submit from home): found beside scontrol's Command",
              rc_ == 0 and xlog(0).is_file() and xlog(0).read_text().strip() == str((xgen / "case_0000").resolve()),
              (rc_, out_))
        xlog(0).unlink()
        rc_, out_ = _run_arr(spool / "slurm_script", 0, spool, {"SLURM_SUBMIT_DIR": str(elsewhere), "SLURM_JOB_ID": "4242"},
                             path_first=no_ctl)
        check("no folder holds the case (scontrol fails too): exit 2, says where it looked, and runs nothing",
              rc_ == 2 and "not found" in out_ and "sbatch run_array.sh" in out_ and not xlog(0).exists()
              and not (spool / "log.campaign").exists(), (rc_, out_))
        # the WRONG generation: gen1's script submitted from inside gen0 (same case names) must never run gen0's cases
        xman1 = stage_generation(base, [{"relax": 0.7}, {"relax": 0.9}], xroot, 1, sbatch_header=["--account=a"],
                                 run_cmd="pwd -P", substitutions=["system/fvSolution"])
        xgen1 = Path(xman1["array_script"]).parent
        spool1 = Path(td) / "var_spool" / "job4244"
        spool1.mkdir(parents=True)
        shutil.copy(xman1["array_script"], spool1 / "slurm_script")
        rc_, out_ = _run_arr(spool1 / "slurm_script", 0, spool1, {"SLURM_SUBMIT_DIR": str(xgen), "SLURM_JOB_ID": "4244"},
                             path_first=no_ctl)
        check("gen1's spooled script submitted from inside gen0 (no scontrol): refused, gen0's case not run (two "
              "stagings are never byte-identical)",
              rc_ == 2 and "not found" in out_ and not xlog(0).exists()
              and Path(xman["array_script"]).read_bytes() != Path(xman1["array_script"]).read_bytes(), (rc_, out_))
        fake_ctl1 = Path(td) / "bin_scontrol1"
        fake_ctl1.mkdir()
        (fake_ctl1 / "scontrol").write_text(f'#!/bin/sh\necho "   Command={xman1["array_script"]}"\n')
        os.chmod(fake_ctl1 / "scontrol", 0o755)
        rc_, out_ = _run_arr(spool1 / "slurm_script", 0, spool1, {"SLURM_SUBMIT_DIR": str(xgen), "SLURM_JOB_ID": "4244"},
                             path_first=fake_ctl1)
        _l1 = xgen1 / "case_0000" / "log.campaign"
        check("... with scontrol, Command= (tried before SLURM_SUBMIT_DIR) runs gen1's own case, still not gen0's",
              rc_ == 0 and _l1.is_file() and _l1.read_text().strip() == str((xgen1 / "case_0000").resolve())
              and not xlog(0).exists(), (rc_, out_))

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
            bad_suite(lambda s: s[0].__setitem__("role", "dev")), ["xr"])))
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
        xsman = stage_suite_generation(suite, psets, Path(td) / "xspool_suite", 0, sbatch_header=["--account=a"],
                                       run_cmd="pwd -P", substitutions=["system/fvSolution"], roles=("train",))
        xsgen = Path(xsman["array_script"]).parent
        sspool = Path(td) / "var_spool" / "job4343"
        sspool.mkdir(parents=True)
        shutil.copy(xsman["array_script"], sspool / "slurm_script")
        rc_, out_ = _run_arr(sspool / "slurm_script", 3, sspool, {"SLURM_SUBMIT_DIR": str(xsgen)})
        _sl = xsgen / "p0001" / "bfs" / "log.campaign"
        check("suite: a spooled copy + SLURM_SUBMIT_DIR runs task 3 in p0001/bfs",
              rc_ == 0 and _sl.is_file() and _sl.read_text().strip() == str((xsgen / "p0001" / "bfs").resolve()), (rc_, out_))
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

    # ============================ STUDY RECORD (docs/shared-source-of-truth/STUDY_RECORD_SPEC.md) ============================
    P7 = {"Cb1": 0.1355, "Cb2": 0.622, "Cv1": 7.1, "sigmaNut": 0.6667, "Cw2": 0.3, "Cw3": 2.0, "Cs": 0.3}

    def mkrow(eid, obj, *, phase="optimize", gen=0, fid="coarse", params=None, status=None, feasible=None):
        failed = obj is None
        return {"eval_id": eid, "phase": phase, "generation": gen, "fidelity": fid,
                "params": dict(params or P7), "objective": obj,
                "feasible": (not failed) if feasible is None else feasible,
                "status": status or ("failed" if failed else "converged"),
                "job_id": "1_0", "wall_s": 64, "case_dir": f"x/{eid}", "ts": "2026-10-03T00:00:00Z"}

    # --- §4 row schema + db_append refusals
    with tempfile.TemporaryDirectory() as td:
        db = Path(td) / "results_db.jsonl"
        db_append(db, mkrow("a", 1.0))
        check("db_append writes a valid row", len(read_db(db)) == 1)
        check("duplicate eval_id refused", raises(lambda: db_append(db, mkrow("a", 2.0))))
        check("failed row with an objective refused",
              raises(lambda: db_append(db, mkrow("b", 2.0, status="failed", feasible=False))))
        check("feasible row without an objective refused",
              raises(lambda: db_append(db, mkrow("c", None, feasible=True, status="converged"))))
        check("honest failed row accepted", db_append(db, mkrow("d", None)) and len(read_db(db)) == 2)
        bad = mkrow("e", 1.0); del bad["fidelity"]
        check("missing schema key refused", raises(lambda: db_append(db, bad)))
        check("NaN objective refused", raises(lambda: db_append(db, mkrow("f", float("nan")))))
        check("db never rewritten (first row intact)", read_db(db)[0]["eval_id"] == "a")
        # provenance keys are bookkeeping: filled, not refused (tuning_lib appends rows without them)
        lean = {k: v for k, v in mkrow("lean", 1.5).items() if k not in ("job_id", "wall_s", "case_dir", "ts")}
        db_append(db, lean)
        got = [r for r in read_db(db) if r["eval_id"] == "lean"][0]
        check("absent provenance keys filled (job_id/wall_s null, case_dir '', ts now)",
              got["job_id"] is None and got["wall_s"] is None and got["case_dir"] == "" and got["ts"].endswith("Z")
              and validate_db_row(got), got)
        lean_sci = {k: v for k, v in mkrow("lean2", 1.5).items() if k != "status"}
        check("absent SCIENTIFIC key still refused", raises(lambda: db_append(db, lean_sci)))

    # --- incumbent: a SCREEN row beating the optimizer incumbent IS the incumbent (the #208 defect)
    screen_pt = dict(P7, Cb1=0.1731, Cb2=0.8915, Cs=0.554)
    rows208 = [mkrow("screen_morris_06", 0.0021303, phase="screen", gen=None, params=screen_pt),
               mkrow("screen_morris_07", 0.0036120, phase="screen", gen=None),
               mkrow("gen00_03", 0.0025001, gen=0),
               mkrow("gen01_02", 0.0024179, gen=1),
               mkrow("gen01_05", None, gen=1),
               mkrow("gen01_06", None, gen=1),
               mkrow("confirm_00", 0.0024314, phase="confirm", gen=None, fid="fine")]
    inc = incumbent(rows208, "coarse")
    check("incumbent is the DB minimum, not the optimizer's best",
          inc["eval_id"] == "screen_morris_06", inc and inc["eval_id"])
    check("incumbent is per fidelity", incumbent(rows208, "fine")["eval_id"] == "confirm_00")
    check("incumbent None when no feasible row", incumbent(rows208, "ultra") is None)
    check("fidelity=None ranks across fidelities", incumbent(rows208, None)["eval_id"] == "screen_morris_06")
    check("x0 comes from the DB incumbent", x0_from_db(rows208, "coarse") == screen_pt)
    check("x0 raises with no feasible row", raises(lambda: x0_from_db(rows208, "ultra")))
    check("failed rows never win", incumbent([mkrow("z", None)], "coarse") is None)
    dr = db_range(rows208, "coarse")
    check("db_range min/max/eval_id", dr["min"] == 0.0021303 and dr["min_eval_id"] == "screen_morris_06"
          and dr["max"] == 0.0036120 and dr["n"] == 4, dr)

    # --- stop rules: the mislabelled-fidelity threshold MUST be flagged
    baseline = {"objective_coarse": 0.002736, "objective_fine": 0.002769}
    contract = {"optimizer": {"target_fidelity": "fine", "screen_fidelity": "coarse"},
                "stop_rules": [
                    {"id": "STOP-A", "type": "target_met", "fidelity": "coarse",
                     "basis": "0.9 * baseline.objective_coarse", "threshold": 0.00249},   # 0.9*fine, labelled coarse
                    {"id": "STOP-B", "type": "budget", "max_generations": 15},
                    {"id": "STOP-C", "type": "stall", "window": 4, "min_rel_improvement": 0.01, "max_restarts": 2},
                    {"id": "STOP-D", "type": "feasibility_collapse", "min_feasible_fraction": 0.5}]}
    check("eval_basis arithmetic", abs(eval_basis("0.9 * baseline.objective_coarse", baseline) - 0.0024624) < 1e-12)
    # Python < 3.8 parses each literal below as ast.Num (inside UnaryOp and parentheses): accepted there too
    check("eval_basis numeric literals, unary minus and parentheses (ast.Num on Python < 3.8)",
          abs(eval_basis("-(0.5) + 2 * (1 + 0.25) - +1", baseline) - 1.0) < 1e-12)
    check("eval_basis refuses unknown name", raises(lambda: eval_basis("baseline.nope * 2", baseline)))
    check("eval_basis refuses code", raises(lambda: eval_basis("__import__('os').getpid()", baseline)))
    sc = stop_check(contract, rows208,
                    state={"generation": 1, "restarts_used": 0, "incumbent_obj": 0.0024179,
                           "history": [{"generation": 0, "best": 0.0025001}, {"generation": 1, "best": 0.0024179}]},
                    baseline={"id": "h-001", "inputs": {"baseline": baseline}})     # the handoff request form
    check("mislabelled threshold flagged (>1% off its basis)",
          any("STOP-A" in f and "1.1%" in f for f in sc["flags"]), sc["flags"])
    check("recomputed threshold is the one compared",
          abs(sc["evaluated"]["STOP-A"]["threshold_used"] - 0.0024624) < 1e-12, sc["evaluated"]["STOP-A"])
    check("target met at coarse by the screen incumbent", "STOP-A" in sc["fired"], sc)
    check("coarse hit is PROVISIONAL (target fidelity is fine)", sc["provisional"] is True)
    check("budget not hit at gen 1 of 15", "STOP-B" not in sc["fired"])
    check("stall needs > window generations", sc["evaluated"]["STOP-C"]["fired"] is False)
    check("feasibility 1/3 in gen 1 is a collapse", "STOP-D" in sc["fired"], sc["evaluated"]["STOP-D"])
    check("optimizer incumbent_obj worse than the DB min is flagged",
          any("incumbent_obj" in f and "screen_morris_06" in f for f in sc["flags"]), sc["flags"])
    check("tuning_lib result shape", sc["stop"] is True and sc["action"] == "stop" and sc["rule_id"] == "STOP-A"
          and isinstance(sc["checked"], list) and len(sc["checked"]) == 4 and sc["generations_done"] == 2
          and sc["incumbent"]["eval_id"] == "screen_morris_06", {k: sc[k] for k in ("stop", "action", "rule_id")})
    check("feasibility exactly AT the fraction is not a collapse",
          stop_check(contract, [mkrow("p", 1.0, gen=3), mkrow("q", None, gen=3)], state={"generation": 3},
                     baseline=baseline)["evaluated"]["STOP-D"]["fired"] is False)
    # same rule, CORRECT threshold: no flag, not provisional on a budget stop at target fidelity
    good = json.loads(json.dumps(contract)); good["stop_rules"][0]["threshold"] = 0.0024624
    fifteen = [mkrow(f"g{g:02d}", 0.0030, gen=g) for g in range(15)]
    sc2 = stop_check(good, fifteen, state={"generation": 15, "history": [{"best": 0.003}] * 15}, baseline=baseline)
    check("correct threshold raises no flag", sc2["flags"] == [], sc2["flags"])
    check("budget fires when DISTINCT optimize generations in the DB >= max_generations", sc2["fired"] == ["STOP-B"], sc2["fired"])
    check("budget stop is not provisional", sc2["provisional"] is False)
    check("budget counts the DB, not state.generation (14 gens + next-index 15 -> not yet)",
          "STOP-B" not in stop_check(good, fifteen[:14], state={"generation": 14, "history": [{"best": 0.003}] * 14},
                                     baseline=baseline)["fired"])
    check("current generation is the latest in the DB", sc2["generation"] == 14, sc2["generation"])
    eight = [mkrow("screen_y", 0.0030, phase="screen", gen=None)] + [mkrow(f"r{g}", 0.00299, gen=g) for g in range(8)]
    restarted = stop_check(good, eight, state={"generation": 8, "restarts_used": 1, "restarts": [{"at_generation": 6}]},
                           baseline=baseline)
    check("stall is judged on generations SINCE the last restart", restarted["evaluated"]["STOP-C"]["generations_since_restart"] == 2
          and restarted["evaluated"]["STOP-C"]["fired"] is False and restarted["action"] == "continue", restarted["evaluated"]["STOP-C"])
    check("same DB without the restart record IS a stall", stop_check(good, eight, state={"generation": 8, "restarts_used": 1},
                                                                       baseline=baseline)["action"] == "restart")
    # stall: 1% rule over a window of 4 generations, judged on DB incumbents; restarts gate the firing
    scr = mkrow("screen_x", 0.0030, phase="screen", gen=None)                      # the incumbent BEFORE the window
    flat_rows = [scr] + [mkrow(f"f{g}", 0.00299, gen=g) for g in range(4)]         # 0.33% better: a stall
    sc3 = stop_check(good, flat_rows, state={"generation": 4, "restarts_used": 0}, baseline=baseline)
    check("stall detected but restarts remain -> advise, not fire",
          sc3["evaluated"]["STOP-C"].get("stalled") is True and "STOP-C" not in sc3["fired"]
          and "restart" in sc3["evaluated"]["STOP-C"].get("advice", "")
          and sc3["action"] == "restart" and sc3["stop"] is False and sc3["rule_id"] == "STOP-C", sc3["evaluated"]["STOP-C"])
    sc4 = stop_check(good, flat_rows, state={"generation": 4, "restarts_used": 2}, baseline=baseline)
    check("stall fires once max_restarts are used", "STOP-C" in sc4["fired"], sc4["fired"])
    check("stall needs >= window generations", stop_check(good, flat_rows[:4], state={"generation": 3},
                                                          baseline=baseline)["evaluated"]["STOP-C"].get("stalled") is None)
    improving = [scr] + [mkrow(f"i{g}", 0.0030 - 0.0001 * (g + 1), gen=g) for g in range(4)]
    sc5 = stop_check(good, improving, state={"generation": 4}, baseline=baseline)
    check("an improving campaign does not stall", sc5["evaluated"]["STOP-C"].get("stalled") is False
          and sc5["action"] == "continue", sc5["evaluated"]["STOP-C"])
    flat_hist = [{"best": 0.0030}] + [{"best": 0.00299}] * 5
    check("without optimize rows the optimizer's history decides the stall",
          "STOP-C" in stop_check(good, [], state={"history": flat_hist, "restarts_used": 2}, baseline=baseline)["fired"])
    near = json.loads(json.dumps(good)); near["stop_rules"][0]["threshold"] = 0.002470       # 0.3% off its basis
    sc7 = stop_check(near, rows208, baseline=baseline)
    check("a threshold within 1% of its basis stands as stated (no flag)",
          sc7["flags"] == [] and sc7["evaluated"]["STOP-A"]["threshold_used"] == 0.002470, sc7["evaluated"]["STOP-A"])
    sc6 = stop_check(good, rows208, baseline=baseline)       # no state: generation/history inferred from the DB
    check("state=None infers the generation from optimize rows", sc6["generation"] == 1, sc6["generation"])
    nofid = json.loads(json.dumps(good)); del nofid["stop_rules"][0]["fidelity"]
    check("target_met without fidelity refused", raises(lambda: stop_check(nofid, rows208, baseline=baseline)))
    check("unknown stop type refused", raises(lambda: stop_check(
        {"stop_rules": [{"id": "X", "type": "vibes"}]}, rows208)))
    check("no stop_rules refused", raises(lambda: stop_check({"stop_rules": []}, rows208)))
    check("threshold compared only at the rule's fidelity",
          "STOP-A" not in stop_check(good, [mkrow("fine_only", 0.0010, fid="fine", gen=0)],
                                     baseline=baseline)["fired"])
    check("basis without any baseline is refused, not defaulted", raises(lambda: stop_check(
        {"stop_rules": [{"id": "S", "type": "target_met", "fidelity": "coarse", "basis": "0.9 * baseline.objective_coarse"}]},
        rows208)))

    # --- bound report: 0.173 in [0.095, 0.175] is at 97.5% of the range -> near ub
    params7 = {"Cb1": {"bounds": [0.095, 0.175]}, "Cb2": {"bounds": [0.5, 0.9]}, "Cs": {"bounds": [0.10, 0.60]}}
    br = bound_report([mkrow("screen_morris_06", 0.0021303, params={"Cb1": 0.173, "Cb2": 0.70, "Cs": 0.30}),
                       mkrow("interior", 0.0025, params={"Cb1": 0.1355, "Cb2": 0.70, "Cs": 0.30}),
                       mkrow("lowCs", 0.0030, params={"Cb1": 0.1355, "Cb2": 0.70, "Cs": 0.11})],
                      params7, 0.08)
    check("point at 0.173 of [0.095,0.175] is near ub", br[0]["eval_id"] == "screen_morris_06"
          and br[0]["near"] == ["Cb1@ub"] and br[0]["objective"] == 0.0021303, br)
    check("interior point not reported", all(b["eval_id"] != "interior" for b in br))
    check("near lb reported as @lb", any(b["eval_id"] == "lowCs" and b["near"] == ["Cs@lb"] for b in br), br)
    m06 = mkrow("m06", 0.0021303, params={"Cb1": 0.1731, "Cb2": 0.8915, "Cs": 0.554})
    br3 = bound_report([m06], params7, 0.10)
    check("the #208 screen point sits on THREE upper bounds at 10%", br3 and br3[0]["near"] == ["Cb1@ub", "Cb2@ub", "Cs@ub"], br3)
    check("the fraction decides: at 8% Cs (9.2% from ub) drops out",
          bound_report([m06], params7, 0.08)[0]["near"] == ["Cb1@ub", "Cb2@ub"])
    check("report is best-first", [b["eval_id"] for b in br] == ["screen_morris_06", "lowCs"], br)
    check("fidelity filter", bound_report([m06, mkrow("f", 0.001, fid="fine", params={"Cb1": 0.174})], params7, 0.08,
                                          fidelity="fine") == [{"eval_id": "f", "objective": 0.001, "near": ["Cb1@ub"]}])
    check("top_k keeps the k best", len(bound_report([m06, dict(m06, eval_id="m07", objective=0.003)], params7, 0.08, top_k=1)) == 1)
    check("failed rows are not reported", bound_report([mkrow("x", None, params={"Cb1": 0.174})], params7, 0.08) == [])
    check("bare [lb,ub] bounds accepted", bound_report([mkrow("q", 1.0, params={"a": 0.99})], {"a": [0, 1]}, 0.05)[0]["near"] == ["a@ub"])
    check("near_frac must be declared sanely", raises(lambda: bound_report([], params7, 0.6)))
    check("inverted bounds refused", raises(lambda: bound_report([], {"a": [1, 0]}, 0.05)))

    # --- phase files, STATE.json, verdicts, migration
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        check("require_phase refuses when the previous phase file is absent",
              raises(lambda: require_phase(root, "screen")))
        try:
            require_phase(root, "screen")
        except CampaignError as e:
            check("refusal names the missing file", "phases/screen_result.json" in str(e).replace("\\", "/"), str(e))
        check("phase result needs a producer", raises(lambda: write_phase_result(root, "screen", {"n_cases": 3})))
        check("bad phase name refused", raises(lambda: write_phase_result(root, "screen result", {"producer": "w"})))
        pp = write_phase_result(root, "screen", {"producer": "cfd_worker", "n_cases": 31, "fidelity": "coarse"})
        check("phase file written where §7 says", pp.endswith("phases/screen_result.json"), pp)
        got = require_phase(root, "screen")
        check("phase file carries schema/phase/produced_at", got["schema"] == 1 and got["phase"] == "screen"
              and got["produced_at"] and got["n_cases"] == 31, got)
        check("phase mismatch in payload refused",
              raises(lambda: write_phase_result(root, "confirm", {"producer": "w", "phase": "screen"})))

        check("absent STATE.json reads as None (INTAKE)", read_state(root) is None)
        st = {"schema": 1, "study_id": "s", "issue": 208, "state": "OPTIMIZE", "generation": 2,
              "history": [{"state": "INTAKE"}, {"state": "PLAN"}]}
        write_state(root, st)
        check("STATE round-trips", read_state(root)["state"] == "OPTIMIZE")
        check("unknown state name refused", raises(lambda: write_state(root, dict(st, state="OPTIMISING"))))
        check("bad history state refused", raises(lambda: write_state(root, dict(st, history=[{"state": "nope"}]))))
        check("STATE needs study_id", raises(lambda: write_state(root, dict(st, study_id=""))))
        check("STATE needs schema 1", raises(lambda: write_state(root, dict(st, schema=2))))

        man = root / "run_manifest.json"; man.write_text('{"study": "x"}\n')
        sha = sha256_file(man)
        check("sha256_file is sha256", sha == hashlib.sha256(b'{"study": "x"}\n').hexdigest())
        vd = root / "verdicts"; vd.mkdir()

        def wv(name, **kw):
            d = {"schema": 1, "role": "judge", "producer": "cfd_judge", "producer_kind": "subagent",
                 "verdict": "PASS", "subject": {"manifest_sha256": sha},
                 "checks_run": ["db_min", "stop_rederived"]}
            d.update(kw); (vd / name).write_text(json.dumps(d)); return vd / name
        check("a fresh subagent verdict counts", verdict_valid(wv("judge_verdict.json"), man, "judge")["valid"])
        stale = verdict_valid(wv("judge_verdict.json", subject={"manifest_sha256": "0" * 64}), man, "judge")
        check("stale verdict (sha mismatch) rejected", not stale["valid"] and any("stale" in p for p in stale["problems"]), stale)
        cos = verdict_valid(wv("judge_verdict.json", producer_kind="cosolver", producer="CFDScientistAgent"), man, "judge")
        check("cosolver-produced judge verdict rejected", not cos["valid"] and any("cosolver" in p for p in cos["problems"]), cos)
        check("cosolver-produced PLAN verdict is allowed",
              verdict_valid(wv("plan_verdict.json", role="plan", producer_kind="cosolver"), man, "plan")["valid"])
        nb = verdict_valid(wv("judge_verdict.json", verdict="FAIL", blockers=[]), man, "judge")
        check("FAIL without blockers rejected", not nb["valid"])
        nf = verdict_valid(wv("judge_verdict.json", verdict="FAIL", blockers=[{"check": "X", "found": "y"}]), man, "judge")
        check("FAIL blocker without fix_owner rejected", not nf["valid"] and any("fix_owner" in p for p in nf["problems"]))
        check("FAIL with owned blockers counts", verdict_valid(
            wv("judge_verdict.json", verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}]), man, "judge")["valid"])
        chk = verdict_valid(wv("judge_verdict.json", checks_run=["refcheck"]), man, "judge", require_checks=JUDGE_CAMPAIGN_CHECKS)
        check("judge lacking db_min/stop_rederived rejected on a campaign", not chk["valid"], chk)
        check("wrong role rejected", not verdict_valid(wv("judge_verdict.json"), man, "analyst")["valid"])
        check("missing verdict file reported", not verdict_valid(vd / "analyst_verdict.json", man, "analyst")["valid"])
        check("unknown role raises", raises(lambda: verdict_valid(vd / "judge_verdict.json", man, "referee")))
        man.write_text('{"study": "x", "edited": true}\n')
        check("editing the manifest stales the verdict", not verdict_valid(wv("judge_verdict.json"), man, "judge")["valid"])

        # --- judge_checks: the deterministic runner + the evidence-bound verdict rules
        jr = root / "jstudy"; (jr / "contracts").mkdir(parents=True); (jr / "phases").mkdir(); (jr / "verdicts").mkdir()
        jct = {"parameters": {"Cb1": {"bounds": [0.1, 0.2]}}, "optimizer": {"screen_fidelity": "coarse", "target_fidelity": "coarse"},
               "stop_rules": [{"id": "STOP-A", "type": "target_met", "fidelity": "coarse", "threshold": 0.9, "basis": "0.9 * baseline.objective_coarse"}],
               "baseline": {"objective_coarse": 1.0}, "bounds_protocol": {"near_bound_frac": 0.05}}
        (jr / "contracts" / "design.contract.json").write_text(json.dumps(jct))
        jrows = [{"eval_id": "screen_a", "phase": "screen", "generation": None, "fidelity": "coarse", "params": {"Cb1": 0.15}, "objective": 0.8, "feasible": True, "status": "ok", "job_id": "1_1", "wall_s": 1.0, "case_dir": "s/a", "ts": "2026-10-06T00:00:00Z"},
                 {"eval_id": "gen00_0", "phase": "optimize", "generation": 0, "fidelity": "coarse", "params": {"Cb1": 0.196}, "objective": 0.85, "feasible": True, "status": "ok", "job_id": "2_0", "wall_s": 1.0, "case_dir": "o/0", "ts": "2026-10-06T00:01:00Z"}]
        (jr / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in jrows))
        (jr / "phases" / "screen_result.json").write_text(json.dumps({"phase": "screen", "producer": "cfd_worker", "bounds_decision": "kept"}))
        (jr / "phases" / "optimize_gen00_result.json").write_text(json.dumps({"phase": "optimize_gen00", "producer": "cfd_worker", "bounds_decision": "kept"}))
        jman = jr / "run_manifest.json"
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "gen00_0", "objective": 0.85}}}))
        jd = judge_checks(jr, report=None)
        st = {c["name"]: c["status"] for c in jd["checks"]}
        check("judge_checks: wrong incumbent -> db_min FAIL", st.get("db_min") == "FAIL" and jd["verdict_floor"] == "FAIL", st)
        check("judge_checks: stop re-derived PASS, bounds PASS (near-bound row is worse than incumbent), phases PASS",
              st.get("stop_rederived") == "PASS" and st.get("bounds_report") == "PASS" and st.get("phases_present") == "PASS", st)
        check("judge_checks file written", (jr / "verdicts" / JUDGE_CHECKS_FILE).is_file())
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "screen_a", "objective": 0.8}}}))
        jd2 = judge_checks(jr, report=None)
        check("judge_checks: correct incumbent -> floor PASS", jd2["verdict_floor"] == "PASS", jd2["summary"])
        check("inputs_sha256 changes with the manifest", jd["inputs_sha256"] != jd2["inputs_sha256"])
        jsha = sha256_file(jman)

        def jv(**kw):
            d = {"schema": 1, "role": "judge", "producer": "cfd_judge", "producer_kind": "subagent", "verdict": "PASS",
                 "subject": {"manifest_sha256": jsha, "inputs_sha256": jd2["inputs_sha256"]}, "checks_run": ["db_min", "stop_rederived"], "claims": [], "questions": []}
            d.update(kw)
            if "axes" not in kw and d["verdict"] in SCIENCE_VALUES:     # the judge always states both axes
                d["axes"] = {"integrity": "PASS", "scientific_validity": d["verdict"]}
            return d
        chk_path = jr / "verdicts" / JUDGE_CHECKS_FILE
        check("evidence rule: PASS with clean checks is valid", not verdict_evidence_problems(jv(), jd2))
        check("evidence rule: PASS over a FAILed check rejected", any("PASS over" in p for p in verdict_evidence_problems(jv(), jd)))
        nofe = verdict_evidence_problems(jv(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}]), jd2)
        check("evidence rule: FAIL without failed check or contradicted claim rejected", any("without evidence" in p for p in nofe), nofe)
        okfe = verdict_evidence_problems(jv(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}],
                                            claims=[{"claim": "RMSE 2.4e-3", "evidence": "results_db.jsonl: 2.1e-3", "status": "contradicted"}]), jd2)
        check("evidence rule: FAIL with a contradicted claim accepted", not okfe, okfe)
        stale = verdict_evidence_problems(jv(subject={"manifest_sha256": jsha, "inputs_sha256": "0" * 64}), jd2)
        check("evidence rule: stale inputs_sha256 rejected", any("stale checks" in p for p in stale), stale)
        flip = verdict_evidence_problems(jv(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}],
                                            claims=[{"claim": "c", "evidence": "e", "status": "contradicted"}],
                                            previous={"verdict": "PASS", "inputs_sha256": jd2["inputs_sha256"]}), jd2)
        check("idempotence: flipped verdict on unchanged inputs without change_reason rejected", any("UNCHANGED" in p for p in flip), flip)
        check("idempotence: flip with change_reason accepted", not verdict_evidence_problems(jv(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}],
              claims=[{"claim": "c", "evidence": "e", "status": "contradicted"}], previous={"verdict": "PASS", "inputs_sha256": jd2["inputs_sha256"]}, change_reason="report edited"), jd2))
        badc = verdict_evidence_problems(jv(claims=[{"claim": "x", "status": "maybe"}]), jd2)
        check("claims need claim, evidence, status", any("claims[0]" in p for p in badc), badc)
        (jr / "verdicts" / "judge_verdict.json").write_text(json.dumps(jv()))
        vv = verdict_valid(jr / "verdicts" / "judge_verdict.json", jman, "judge", require_checks=JUDGE_CAMPAIGN_CHECKS, checks_path=chk_path)
        check("verdict_valid enforces the checks file when given", vv["valid"], vv)
        (jr / "verdicts" / "judge_verdict.json").write_text(json.dumps(jv(subject={"manifest_sha256": jsha, "inputs_sha256": "1" * 64})))
        check("verdict_valid rejects stale checks via checks_path",
              not verdict_valid(jr / "verdicts" / "judge_verdict.json", jman, "judge", checks_path=chk_path)["valid"])
        jd3 = judge_checks(jr, report=None)
        pv = [c for c in jd3["checks"] if c["name"] == "prev_verdict"][0]
        check("prev_verdict reports the previous verdict and input equality", pv["status"] == "PASS" and pv["found"]["same_inputs"] is False, pv)
        # --- metric recipe hook: a command that prints a JSON line is run and compared with the claim
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "screen_a", "objective": 0.8}},
                                    "objective": {"recipe": {"command": "echo '{\"objective\": 0.8}'", "key": "objective"}}}))
        st4 = {c["name"]: c for c in judge_checks(jr, report=None)["checks"]}
        check("metric_recompute PASS when the recipe agrees", st4["metric_recompute"]["status"] == "PASS", st4["metric_recompute"])
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "screen_a", "objective": 0.8}},
                                    "objective": {"recipe": {"command": "echo '{\"objective\": 0.85}'"}}}))
        st5 = {c["name"]: c for c in judge_checks(jr, report=None)["checks"]}
        check("metric_recompute FAIL when the recipe disagrees", st5["metric_recompute"]["status"] == "FAIL", st5["metric_recompute"])
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "screen_a", "objective": 0.8}},
                                    "objective": {"recipe": {"command": "echo not-json"}}}))
        st6 = {c["name"]: c for c in judge_checks(jr, report=None)["checks"]}
        check("metric_recompute FAIL when the recipe prints no JSON", st6["metric_recompute"]["status"] == "FAIL", st6["metric_recompute"])
        jman.write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "screen_a", "objective": 0.8}}}))
        st7 = {c["name"]: c for c in judge_checks(jr, report=None)["checks"]}
        check("metric_recompute SKIP without a recipe", st7["metric_recompute"]["status"] == "SKIP")
        # --- the two verdict axes (§3.1): integrity = the record, decided by the runner; science = the result
        jdx = judge_checks(jr, report=None)
        ax = {c["name"]: c["axis"] for c in jdx["checks"]}
        check("judge_checks tags every row with its axis",
              ax.get("db_min") == "science" and ax.get("phases_present") == "integrity" and ax.get("bounds_report") == "integrity"
              and ax.get("bound_active") == "science" and ax.get("prev_verdict") == "meta", ax)
        check("axes: a clean record and a clean result", jdx["axes"] == {"integrity": "PASS", "science_floor": "PASS"}, jdx["axes"])
        stx = {c["name"]: c for c in jdx["checks"]}
        check("no design review and no issue.md are WARNs, not failures",
              stx["design_review"]["status"] == "WARN" and stx["issue_record"]["status"] == "WARN", (stx["design_review"], stx["issue_record"]))
        csha = sha256_file(jr / "contracts" / "design.contract.json")
        drp = jr / "verdicts" / DESIGN_REVIEW_FILE
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "PASS",
                                   "subject": {"contract_sha256": csha}, "findings": []}))
        check("a design review PASS on the current contract counts", design_review_problems(jr)[0] == "PASS")
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "human", "verdict": "PASS", "subject": {"contract_sha256": csha}}))
        check("a design review written by a human counts too", design_review_problems(jr)[0] == "PASS")
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "cosolver", "verdict": "PASS", "subject": {"contract_sha256": csha}}))
        check("a design review written by the lead does not", design_review_problems(jr)[0] == "FAIL")
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "REVISE", "subject": {}}))
        check("an unclosed REVISE FAILs even when no contract file can be found",
              design_review_problems(jr, contract_path=jr / "no_such_contract.json")[0] == "FAIL")
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "PASS",
                                   "subject": {"contract_sha256": csha}, "findings": []}))
        import signal as _sg
        _got = {"n": 0}
        _old = _sg.signal(_sg.SIGTERM, lambda *a: _got.__setitem__("n", _got["n"] + 1))
        try:
            with _sigterm_deferred():
                os.kill(os.getpid(), _sg.SIGTERM)
                _inside = _got["n"]
            check("SIGTERM is held off inside the submit+record window and delivered right after it",
                  _inside == 0 and _got["n"] == 1, (_inside, _got))
            _sg.pthread_sigmask(_sg.SIG_BLOCK, {_sg.SIGTERM})
            with _sigterm_deferred():
                pass
            check("a SIGTERM already blocked before the window stays blocked after it",
                  _sg.SIGTERM in _sg.pthread_sigmask(_sg.SIG_BLOCK, set()))
            _sg.pthread_sigmask(_sg.SIG_UNBLOCK, {_sg.SIGTERM})
        finally:
            _sg.signal(_sg.SIGTERM, _old)
        import subprocess as _sp
        _rc = _sp.run([sys.executable, str(Path(__file__).resolve()), "design-review-check", str(jr)], capture_output=True, text=True)
        check("CLI design-review-check exits 0 on a PASS and names it", _rc.returncode == 0 and "DESIGNREVIEW PASS" in _rc.stdout, _rc.stdout + _rc.stderr)
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "PASS", "subject": {"contract_sha256": "0" * 64}}))
        check("a design review of another contract is stale (the campaign ran an unreviewed design)", design_review_problems(jr)[0] == "FAIL")
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "REVISE",
                                   "subject": {"contract_sha256": csha}, "findings": [{"item": "bounds"}]}))
        jdr = judge_checks(jr, report=None)
        check("an unclosed design REVISE fails the INTEGRITY axis, not the science axis",
              jdr["axes"] == {"integrity": "FAIL", "science_floor": "PASS"} and jdr["verdict_floor"] == "FAIL", jdr["axes"])
        drp.write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "PASS",
                                   "subject": {"contract_sha256": csha}, "findings": []}))
        (jr / "issue.md").write_text("Calibrate the coefficients ...\n")
        jda = judge_checks(jr, report=None)
        (jr / "phases" / "screen_result.json").write_text(json.dumps({"phase": "screen", "producer": "cfd_worker", "bounds_decision": "kept; re-read"}))
        jdb = judge_checks(jr, report=None)
        check("a records-only edit changes inputs_sha256 but not science_inputs_sha256",
              jda["inputs_sha256"] != jdb["inputs_sha256"] and jda["science_inputs_sha256"] == jdb["science_inputs_sha256"])
        jman_claims = json.loads(jman.read_text())
        jman.write_text(json.dumps({**jman_claims, "campaign_result": {**jman_claims["campaign_result"], "bounds_decision": "kept"}}))
        check("a bounds_decision added to campaign_result is a record, not a claim: science inputs unchanged",
              judge_checks(jr, report=None)["science_inputs_sha256"] == jdb["science_inputs_sha256"])
        jman.write_text(json.dumps(jman_claims))
        check("restoring the manifest restores the inputs", judge_checks(jr, report=None)["inputs_sha256"] == jdb["inputs_sha256"])
        jsha_b = sha256_file(jman)

        def jw(**kw):
            d = jv(subject={"manifest_sha256": jsha_b, "inputs_sha256": jdb["inputs_sha256"], "science_inputs_sha256": jdb["science_inputs_sha256"]})
            d.update(kw); return d
        lim = [{"id": "L1", "limitation": "two coefficients end on their upper bounds", "evidence": "judge_checks bound_active",
                "effect_on_claim": "the optimum may lie outside the box"}]
        ok_pwl = verdict_evidence_problems(jw(verdict="PASS_WITH_LIMITATIONS", limitations=lim,
                                              axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"}), jdb)
        check("PASS_WITH_LIMITATIONS with named limitations and consistent axes is valid", not ok_pwl, ok_pwl)
        check("limitation ids that the posted report cannot cite unambiguously are rejected (as the gate does)",
              any("look like L1" in p for p in verdict_evidence_problems(jw(verdict="PASS_WITH_LIMITATIONS",
                  limitations=[dict(lim[0], id="L-1")], axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"}), jdb)))
        check("PASS_WITH_LIMITATIONS without limitations is rejected",
              any("no limitations" in p for p in verdict_evidence_problems(
                  jw(verdict="PASS_WITH_LIMITATIONS", axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"}), jdb)))
        check("PASS_WITH_LIMITATIONS over a FAILed check is rejected",
              any("PASS_WITH_LIMITATIONS over" in p for p in verdict_evidence_problems(jw(verdict="PASS_WITH_LIMITATIONS", limitations=lim), jd)))
        check("the verdict must follow the axes",
              any("does not follow the axes" in p for p in verdict_evidence_problems(
                  jw(verdict="PASS", axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"}), jdb)))
        check("axes.integrity is copied from the runner, never chosen",
              any("decided by the runner" in p for p in verdict_evidence_problems(
                  jw(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}], claims=[{"claim": "c", "evidence": "e", "status": "contradicted"}],
                     axes={"integrity": "FAIL", "scientific_validity": "PASS"}), jdb)))
        check("a science FAIL needs evidence",
              any("scientific_validity FAIL without evidence" in p for p in verdict_evidence_problems(
                  jw(verdict="FAIL", blockers=[{"check": "X", "fix_owner": "cfd_worker"}], axes={"integrity": "PASS", "scientific_validity": "FAIL"}), jdb)))
        prev_i = {"verdict": "FAIL", "inputs_sha256": jda["inputs_sha256"], "science_inputs_sha256": jdb["science_inputs_sha256"],
                  "scientific_validity": "PASS_WITH_LIMITATIONS"}
        carry_bad = verdict_evidence_problems(jw(verdict="PASS", axes={"integrity": "PASS", "scientific_validity": "PASS"}, previous=prev_i), jdb)
        check("a records-only fix may not re-open the science without change_reason", any("UNCHANGED science inputs" in p for p in carry_bad), carry_bad)
        carry_ok = verdict_evidence_problems(jw(verdict="PASS_WITH_LIMITATIONS", limitations=lim, previous=prev_i,
                                                axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"}), jdb)
        check("integrity FAIL -> records fixed -> the science axis carries over (incremental re-review)", not carry_ok, carry_ok)
        (jr / "verdicts" / "judge_verdict.json").write_text(json.dumps(jw(verdict="PASS_WITH_LIMITATIONS", limitations=lim,
                                                                         axes={"integrity": "PASS", "scientific_validity": "PASS_WITH_LIMITATIONS"})))
        vpl = verdict_valid(jr / "verdicts" / "judge_verdict.json", jman, "judge", require_checks=JUDGE_CAMPAIGN_CHECKS, checks_path=chk_path)
        check("verdict_valid counts a PASS_WITH_LIMITATIONS verdict", vpl["valid"], vpl)
        # the science hash covers what the science rows read: the lockbox and the handoff baseline
        sh0 = judge_checks(jr, report=None)["science_inputs_sha256"]
        lockbox_init(jr, 1, test_cases=["held_out_case"], allowed_phases=["final"])
        sh1 = judge_checks(jr, report=None)["science_inputs_sha256"]
        (jr / "handoffs").mkdir(exist_ok=True)
        (jr / "handoffs" / "h-001.request.json").write_text(json.dumps({"inputs": {"baseline": {"objective_coarse": 1.0}}}))
        sh2 = judge_checks(jr, report=None)["science_inputs_sha256"]
        check("science_inputs_sha256 changes with lockbox.json and with the handoff baseline", len({sh0, sh1, sh2}) == 3)
        (jr / LOCKBOX_FILE).unlink(); (jr / "handoffs" / "h-001.request.json").unlink()
        check("a final verdict without axes is refused once the runner reports axes",
              any("lacks axes" in p for p in verdict_evidence_problems({k: v for k, v in jv().items() if k != "axes"}, jdb)))
        check("a REVISE verdict carrying axes is not forced to follow them",
              not any("follow the axes" in p for p in verdict_evidence_problems(
                  jw(verdict="REVISE", axes={"integrity": "PASS", "scientific_validity": "PASS"}), jdb)))
        dup = verdict_valid(jr / "verdicts" / "judge_verdict.json", jman, "judge", checks_path=chk_path)
        check("verdict_valid lists each problem once", len(dup["problems"]) == len(set(dup["problems"])), dup["problems"])
        nc = root / "jstudy_nocontract"; nc.mkdir()
        (nc / "run_manifest.json").write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "x", "objective": 1.0}}}))
        (nc / "results_db.jsonl").write_text(json.dumps({**jrows[0], "eval_id": "x", "objective": 1.0}) + "\n")
        ncd = judge_checks(nc, report=None)
        ncr = [c for c in ncd["checks"] if c["name"] == "stop_rederived"][0]
        check("no contract file: stop_rederived FAILs on the INTEGRITY axis (a missing record, not a wrong stop)",
              ncr["status"] == "FAIL" and ncr["axis"] == "integrity" and ncd["axes"]["science_floor"] == "PASS", (ncr, ncd["axes"]))
        import shutil as _sh
        jr2 = root / "jstudy_bound"; _sh.copytree(jr, jr2)
        db_append(jr2 / "results_db.jsonl", {"eval_id": "gen00_1", "phase": "optimize", "generation": 0, "fidelity": "coarse",
                                             "params": {"Cb1": 0.199}, "objective": 0.7, "feasible": True, "status": "ok"})
        (jr2 / "run_manifest.json").write_text(json.dumps({"plan": {"mode": "E"}, "campaign_result": {"best": {"eval_id": "gen00_1", "objective": 0.7}}}))
        jdc = judge_checks(jr2, report=None)
        stc = {c["name"]: c["status"] for c in jdc["checks"]}
        check("an incumbent on a bound WITH a recorded decision: the record passes, the science axis lists a limitation",
              stc.get("bounds_report") == "PASS" and stc.get("bound_active") == "WARN"
              and any(x["check"] == "bound_active" for x in jdc["limitations_detected"]) and jdc["axes"]["integrity"] == "PASS", (stc, jdc["axes"]))
        # --- lockbox: init once, record within budget and allowed phase, refuse otherwise, detect violations
        lr = root / "lstudy"; lr.mkdir()
        lockbox_init(lr, 2, test_cases=["alpha_05_4071_2024", "AR_1_Ret_360"], allowed_phases=["baseline_check", "final"])
        check("lockbox init refuses a second init", raises(lambda: lockbox_init(lr, 2)))
        lockbox_record(lr, "baseline check", ["alpha_05_4071_2024"], "operator", "baseline_check")
        check("lockbox refuses a disallowed phase", raises(lambda: lockbox_record(lr, "peek", ["AR_1_Ret_360"], "lead", "optimize")))
        lockbox_record(lr, "final submission", ["alpha_05_4071_2024", "AR_1_Ret_360"], "lead", "final")
        check("lockbox refuses beyond the budget", raises(lambda: lockbox_record(lr, "again", ["AR_1_Ret_360"], "lead", "final")))
        check("lockbox_extend needs the link to the person's go-ahead",
              raises(lambda: lockbox_extend(lr, link="they said yes", by="lead")) and lockbox_read(lr)["max_contacts"] == 2)
        lockbox_extend(lr, link="https://github.com/o/r/issues/1#issuecomment-2", by="lead")
        lockbox_record(lr, "re-score after the approved change", ["AR_1_Ret_360"], "lead", "final")
        _lbx = lockbox_read(lr)
        check("lockbox_extend raises the budget by one, records the go-ahead, and the extra look is recorded within it",
              _lbx["max_contacts"] == 3 and len(_lbx["contacts"]) == 3 and _lbx["extensions"][0]["max_contacts_before"] == 2
              and _lbx["extensions"][0]["link"].endswith("issuecomment-2"), _lbx.get("extensions"))
        # --- array_states: a local batch is followed with --local only; an in-flight check peeks, never runs it
        check("array_states refuses a local job without the local executor (never sacct's traceback)",
              raises(lambda: array_states("local20261111000000000000")))
        _ran = []
        def _lpoll(j):
            _ran.append(j); return {0: "COMPLETED"}
        _lpoll.peek = lambda j: {0: "PENDING"}
        check("array_states(peek=True) reads a local poll's peek, and only a real poll runs the batch",
              array_states("local1", _lpoll, peek=True) == {0: "PENDING"} and not _ran
              and array_states("local1", _lpoll) == {0: "COMPLETED"} and _ran == ["local1"])
        ldoc = lockbox_read(lr)
        viol = lockbox_violations(ldoc, [{"eval_id": "gen03_02", "phase": "optimize", "case_dir": "runs/gen03/AR_1_Ret_360"},
                                         {"eval_id": "final_01", "phase": "final", "case_dir": "runs/final/AR_1_Ret_360"}])
        check("lockbox violation found for a test case in an optimize row only", len(viol) == 1 and viol[0]["eval_id"] == "gen03_02", viol)
        # --- resolve_environment: PROBE and RECORD; the comparison stays in the gate (one rule, one home)
        er2 = root / "estudy2"; er2.mkdir()
        _ctr = {"interpreter": {"module": "python/3.9.5"},
                "packages": [{"package": "there", "version": "1.0"}, {"package": "missing", "version": "2.0"}]}
        _rec = resolve_environment(er2, _ctr, probe_fn=lambda n: "1.0.3" if n == "there" else None)
        check("resolve_environment buckets an importable package as provided_by_site",
              [x["package"] for x in _rec["provided_by_site"]] == ["there"], _rec["provided_by_site"])
        check("resolve_environment buckets a missing package as unavailable with an action",
              _rec["unavailable"] and _rec["unavailable"][0]["action"] == "ask", _rec["unavailable"])
        check("resolve_environment records the interpreter actually running, not the one asked for",
              _rec["interpreter"]["version"] and _rec["interpreter"]["module"] == "python/3.9.5", _rec["interpreter"])
        check("resolve_environment does NOT claim to have installed anything", _rec["installed"] == [])
        check("resolve_environment writes the record next to the study",
              (er2 / "environment_resolved.json").is_file())
        check("resolve_environment refuses a package entry with no name",
              raises(lambda: resolve_environment(er2, {"packages": [{"version": "1"}]})))
        check("resolve_environment refuses a non-mapping contract",
              raises(lambda: resolve_environment(er2, ["scipy"])))
        try:
            resolve_environment(er2, {"required": [{"package": "scipy"}]}); _rq = ""
        except CampaignError as e:
            _rq = str(e)
        check("resolve_environment refuses packages declared under `required`, which nothing reads", "under `packages`" in _rq, _rq)
        check("resolve_environment refuses packages given as a mapping, not a list of entries",
              raises(lambda: resolve_environment(er2, {"packages": {"SALib": "1.4.7"}})))
        # --- job scripts from SITE FACTS: only what the site reported, and the ranks agree everywhere
        site_min = {"account": "ACC", "partition": "shared", "launcher": "mpirun -np {n} {solver}"}
        site_full = {"account": "ACC", "partition": "regular", "constraint": "cpu", "qos": "debug",
                     "launcher": "srun -n {n} {solver}",
                     "env_lines": ["module load PrgEnv-gnu", "source /x/OpenFOAM-10/etc/bashrc"]}
        d_min = sbatch_directives(site_min, job_name="j", ntasks=4, time_limit="02:00:00")
        check("sbatch: a key ABSENT from the site facts emits NO directive (an unsupported one is rejected)",
              not any("constraint" in l or "qos" in l for l in d_min), d_min)
        check("sbatch: the keys that ARE present are emitted verbatim",
              "#SBATCH --account=ACC" in d_min and "#SBATCH --partition=shared" in d_min, d_min)
        d_full = sbatch_directives(site_full, job_name="j", ntasks=8, time_limit="01:00:00")
        check("sbatch: constraint and qos appear when the site reports them",
              "#SBATCH --constraint=cpu" in d_full and "#SBATCH --qos=debug" in d_full, d_full)
        check("sbatch: ntasks is carried into the directive", "#SBATCH --ntasks=8" in d_full)
        check("sbatch refuses a non-positive ntasks",
              raises(lambda: sbatch_directives(site_min, job_name="j", ntasks=0, time_limit="1:00")))
        check("sbatch refuses a missing time limit (take it from a MEASURED cost)",
              raises(lambda: sbatch_directives(site_min, job_name="j", ntasks=1, time_limit="  ")))
        check("sbatch array form uses the array output pattern",
              any("%A_%a" in l for l in sbatch_directives(site_min, job_name="j", ntasks=1,
                                                          time_limit="1:00", array="0-3")))
        check("site_env_lines: a site needing nothing yields no lines", site_env_lines(site_min) == [])
        check("site_env_lines: verbatim, in order", site_env_lines(site_full)[0] == "module load PrgEnv-gnu")
        check("launcher_cmd fills n and solver and adds -parallel",
              launcher_cmd(site_full, ntasks=8, solver="simpleFoam") == "srun -n 8 simpleFoam -parallel")
        check("launcher_cmd refuses to GUESS a launcher when the site did not report one",
              raises(lambda: launcher_cmd({"account": "A"}, ntasks=2, solver="simpleFoam")))
        check("a site fact still marked must_verify is refused, never written into a script",
              raises(lambda: site_env_lines({"env_lines": "must_verify"}))
              and raises(lambda: launcher_cmd({"launcher": "must_verify"}, ntasks=2, solver="simpleFoam")))
        rs = root / "rstudy" / "case"; (rs / "system").mkdir(parents=True)
        (rs / "system" / "decomposeParDict").write_text("numberOfSubdomains 8;\n")
        sp = write_run_script(root / "rstudy" / "run.sh", rs, site=site_full, job_name="r",
                              ntasks=8, time_limit="02:00:00")
        txt = Path(sp).read_text()
        check("write_run_script: one script, site env + decomposePar guard + launcher",
              "module load PrgEnv-gnu" in txt and "decomposePar" in txt
              and "srun -n 8 simpleFoam -parallel" in txt and "#SBATCH --ntasks=8" in txt, txt[:200])
        check("write_run_script REFUSES a rank count that disagrees with decomposeParDict",
              raises(lambda: write_run_script(root / "rstudy" / "bad.sh", rs, site=site_full, job_name="r",
                                              ntasks=4, time_limit="02:00:00")))
        sp2 = write_run_script(root / "rstudy" / "run2.sh", rs, site=dict(site_full, cpus_per_task=2), job_name="r",
                               ntasks=8, time_limit="02:00:00")
        check("write_run_script: the site's cpus_per_task gives each rank its cores (-c); none writes no -c line",
              "#SBATCH --cpus-per-task=2" in Path(sp2).read_text() and "--cpus-per-task" not in txt
              and raises(lambda: write_run_script(root / "rstudy" / "bad2.sh", rs, site=dict(site_full,
                         cpus_per_task="must_verify"), job_name="r", ntasks=8, time_limit="02:00:00")))
        # --- skills_read: a read is a fact; a trigger is a hope
        kr = root / "kstudy"; kr.mkdir()
        sk = kr / "SKILL.md"; sk.write_text("# a skill\nprocedure\n")
        check("record_skill_read refuses a path that is not a file",
              raises(lambda: record_skill_read(kr, kr / "nope" / "SKILL.md", role="cfd_worker")))
        check("record_skill_read refuses an unattributed read",
              raises(lambda: record_skill_read(kr, sk, role="")) and raises(lambda: record_skill_read(kr, sk, role=None)))
        # a relative bare path must still resolve to a real directory name, never "" -- in its OWN study root,
        # so it cannot perturb the ordered assertions below
        rr = root / "relstudy"; rr.mkdir(); (rr / "SKILL.md").write_text("x\n")
        _cwd = os.getcwd()
        try:
            os.chdir(rr)
            _rel = record_skill_read(rr, "SKILL.md", role="cfd_worker")
            check("record_skill_read derives the name from the RESOLVED directory, never empty",
                  _rel["read"][-1]["name"] == "relstudy", _rel["read"][-1])
        finally:
            os.chdir(_cwd)
        d1 = record_skill_read(kr, sk, role="cfd_architect", note="step 0")
        check("record_skill_read stores name, role, path, sha256 and a timestamp",
              len(d1["read"]) == 1 and d1["read"][0]["name"] == "kstudy" and d1["read"][0]["role"] == "cfd_architect"
              and len(d1["read"][0]["sha256"]) == 64 and d1["read"][0]["note"] == "step 0", d1["read"][0])
        check("recording the SAME content by the SAME reader twice is idempotent",
              len(record_skill_read(kr, sk, role="cfd_architect")["read"]) == 1)
        check("a role-prefixed requirement is NOT met by another reader (the attribution is the point)",
              skills_read_problems(["cfd_worker:kstudy"], read_skills_read(kr)) == ["cfd_worker:kstudy"])
        check("a bare requirement is met by any reader",
              skills_read_problems(["kstudy"], read_skills_read(kr)) == [])
        record_skill_read(kr, sk, role="cfd_worker")
        check("the same skill read by a second reader is a second record, and meets that reader's requirement",
              len(read_skills_read(kr)["read"]) == 2 and skills_read_problems(["cfd_worker:kstudy"], read_skills_read(kr)) == [])
        k2 = kr / "two"; k2.mkdir(); (k2 / "SKILL.md").write_text("# second\n")
        k3 = kr / "three"; k3.mkdir(); (k3 / "SKILL.md").write_text("# third\n")
        _before = len(read_skills_read(kr)["read"])
        check("record_skill_reads refuses the whole batch when one path is missing (nothing half-written)",
              raises(lambda: record_skill_reads(kr, [k2 / "SKILL.md", kr / "nope.md"], role="cfd_worker"))
              and len(read_skills_read(kr)["read"]) == _before)
        record_skill_reads(kr, [k2 / "SKILL.md", k3 / "SKILL.md"], role="cfd_worker")
        check("record_skill_reads records several skills in one call",
              skills_read_problems(["cfd_worker:two", "cfd_worker:three"], read_skills_read(kr)) == [])
        sk.write_text("# a skill\nprocedure CHANGED\n")
        check("a CHANGED skill is a new read (the hash is the point)",
              len(record_skill_read(kr, sk, role="cfd_worker")["read"]) == 5)
        check("skills_read_problems names a declared skill that was never opened",
              skills_read_problems(["kstudy", "cfd-case-setup"], read_skills_read(kr)) == ["cfd-case-setup"])
        check("skills_read_problems is empty when every declared skill was opened",
              skills_read_problems(["kstudy"], read_skills_read(kr)) == [])
        check("skills_read_problems treats a missing file as nothing read",
              skills_read_problems(["x"], read_skills_read(root / "no_such")) == ["x"])
        # --- cleanup guard == score_status, on every kind of score file (the shell and the harvest must agree)
        import subprocess
        gd = root / "guard"; gd.mkdir()
        kinds = {"absent": None, "empty": "", "malformed": "{not json", "list": "[1, 2]", "number": "3.5",
                 "no_key": json.dumps({"error": "ImportError: scipy"}), "null": json.dumps({"objective": None}),
                 "nan": '{"objective": NaN}', "finite": json.dumps({"objective": 1.25})}
        agree = []
        for k, body in kinds.items():
            f = gd / f"{k}.json"
            if body is not None:
                f.write_text(body)
            st = score_status(f)[0]
            shell_ok = subprocess.run(["python3", "-c", _SCORE_GUARD_PY, str(f), "objective"], capture_output=True).returncode == 0
            agree.append((k, st, shell_ok, (st != "error") == shell_ok))
        check("cleanup guard and score_status agree on absent/empty/malformed/list/number/no-key/null/NaN/finite",
              all(a for *_, a in agree), agree)
        check("score_status: no objective key is an infrastructure `error`, not a failed evaluation",
              score_status(gd / "no_key.json")[0] == "error" and score_status(gd / "null.json")[0] == "failed"
              and score_status(gd / "list.json")[0] == "error" and score_status(gd / "finite.json")[:2] == ("ok", 1.25))
        _scr = write_array_script(gd / "arr.sh", [str(gd)], "true", job_name="g", post_cmd="true")
        check("the generated array script tests the score with the shared guard, not file size",
              _SCORE_GUARD_PY.split("\n")[0] in Path(_scr).read_text() and '[ -s "score.json" ]' not in Path(_scr).read_text())
        # --- generation driver: resumable loop with fake Slurm
        gr = root / "gstudy"; (gr / "optimizer").mkdir(parents=True)
        base = gr / "base"; (base / "system").mkdir(parents=True); (base / "0").mkdir(); (base / "constant").mkdir(); (base / "20000").mkdir()
        (base / "system" / "controlDict").write_text("application simpleFoam;\nstartFrom startTime;\nstartTime 0;\nendTime 20000;\nwriteInterval 4000;\n")
        (base / "20000" / "U").write_text("converged\n")
        _pv = {"model": "kOmegaSST+beta", "n_pairs": 6, "rank_correlation": 1.0}
        def stage(sr, eid, params):
            d = warm_start_case(base, 20000, Path(sr) / "runs" / eid, 2500, proxy_validation=_pv)
            (Path(d) / "params.json").write_text(json.dumps(params)); return d
        cd = (gr / "runs" / "x").exists()
        d0 = stage(gr, "probe", {"c": 1})
        cdt = (Path(d0) / "system" / "controlDict").read_text()
        check("warm start: latestTime, endTime 22500, writeInterval 2500, purgeWrite 1",
              "startFrom latestTime;" in cdt and "endTime 22500;" in cdt and "writeInterval 2500;" in cdt and "purgeWrite 1;" in cdt and (Path(d0) / "20000" / "U").is_file(), cdt)
        check("warm start refuses an existing dir", raises(lambda: warm_start_case(base, 20000, d0, 2500, proxy_validation=_pv)))
        # --- the warm start is a FIDELITY PROXY and must carry its own per-model validation
        def raises_msg(fn, needle):
            """A PASS must have been able to FAIL for the REASON under test — `raises` alone lets an unrelated
            error impersonate the guard (it did, for this very case, until a mutation audit caught it)."""
            try:
                fn()
            except Exception as e:                      # noqa: BLE001
                return needle.lower() in str(e).lower()
            return False
        check("warm start refuses a proxy with NO validation, naming the proxy requirement",
              raises_msg(lambda: warm_start_case(base, 20000, gr / "runs" / "nv", 2500),
                         "needs `proxy_validation"))
        check("warm start refuses a validation with no model",
              raises(lambda: warm_start_case(base, 20000, gr / "runs" / "nm", 2500,
                                             proxy_validation={"n_pairs": 6, "rank_correlation": 1.0})))
        check("warm start refuses too few validation pairs",
              raises(lambda: warm_start_case(base, 20000, gr / "runs" / "fp", 2500,
                                             proxy_validation={"model": "m", "n_pairs": 2, "rank_correlation": 1.0})))
        check("warm start refuses a proxy that does not preserve the ORDER",
              raises(lambda: warm_start_case(base, 20000, gr / "runs" / "lo", 2500,
                                             proxy_validation={"model": "m", "n_pairs": 8, "rank_correlation": 0.4})))
        check("warm start allows an explicit non-ranking probe (False)",
              isinstance(warm_start_case(base, 20000, gr / "runs" / "pr", 2500, proxy_validation=False), str))
        # --- sensitivity: a parameter that varied without moving the objective is an ERROR, not a finding
        _sr = [{"status": "ok", "objective": 1.0, "params": {"a": 1, "dead": 7}, "fidelity": "f"},
               {"status": "ok", "objective": 2.0, "params": {"a": 2, "dead": 8}, "fidelity": "f"},
               {"status": "ok", "objective": 3.0, "params": {"a": 3, "dead": 9}, "fidelity": "f"}]
        _rp = sensitivity_report(_sr, {"a": {}, "dead": {}}, fidelity="f")
        check("sensitivity: a live parameter is reported as moving the objective", _rp["a"]["moves"] is True, _rp["a"])
        _dead = [dict(r, params={"a": r["params"]["a"], "dead": 7}) for r in _sr]
        _rp2 = sensitivity_report(_dead, {"a": {}, "dead": {}}, fidelity="f")
        check("sensitivity: a parameter that never varied is 'cannot tell', not dead",
              _rp2["dead"]["moves"] is None and "cannot tell" in _rp2["dead"]["detail"], _rp2["dead"])
        _flat = [{"status": "ok", "objective": 5.0, "params": {"a": i, "dead": i}, "fidelity": "f"} for i in (1, 2, 3)]
        check("check_sensitivity RAISES when a varied parameter moves nothing",
              raises(lambda: check_sensitivity(_flat, {"a": {}, "dead": {}}, fidelity="f")))
        check("check_sensitivity passes when every varied parameter moves the objective",
              isinstance(check_sensitivity(_sr, {"a": {}}, fidelity="f"), dict))
        check("check_sensitivity does NOT refuse a parameter that merely never varied "
              "(a one-at-a-time screen holds most of them fixed)",
              isinstance(check_sensitivity(_dead, {"a": {}, "dead": {}}, fidelity="f"), dict))
        check("sensitivity ignores failed rows", sensitivity_report(
              _sr + [{"status": "failed", "objective": None, "params": {"a": 99}, "fidelity": "f"}],
              {"a": {}}, fidelity="f")["_overall"]["n_rows"] == 3)
        polls = {"n": 0}
        def fake_submit(script):
            txt = Path(script).read_text(); assert "#SBATCH --array=0-2" in txt and "rm -rf" in txt; return "4242"
        def fake_poll(job_id):
            polls["n"] += 1
            return {0: "COMPLETED", 1: "COMPLETED", 2: "RUNNING"} if polls["n"] < 2 else {0: "COMPLETED", 1: "FAILED", 2: "COMPLETED"}
        def fake_score(case_dir):
            eid = Path(case_dir).name
            return {"objective": None, "feasible": False, "status": "failed"} if eid.endswith("01") else {"objective": 1.0 + int(eid[-1]), "feasible": True, "status": "ok", "wall_s": 3.0}
        cands = [(None, {"c": 0.1}), (None, {"c": 0.2}), (None, {"c": 0.3})]
        (gr / PROGRESS_FILE).write_text("")     # an existing progress.log is written even outside a study record
        r1 = run_generation(gr, 0, cands, fidelity="warm_start_2500", stage_fn=stage, run_cmd="simpleFoam > log.simpleFoam 2>&1",
                            job_name="gen00", score_fn=fake_score, submit_fn=fake_submit, poll_fn=fake_poll, sleep_fn=lambda s: None, deadline_s=0)
        check("driver returns pending when the array is still running (deadline hit)", r1["status"] == "pending" and r1["job_id"] == "4242", r1)
        ck = checkpoint_read(gr)
        check("checkpoint recorded the submitted array", ck["status"] == "submitted" and ck["job_id"] == "4242" and len(ck["eval_ids"]) == 3, ck)
        r2 = run_generation(gr, 0, cands, fidelity="warm_start_2500", stage_fn=stage, run_cmd="x", job_name="gen00", score_fn=fake_score,
                            submit_fn=lambda s: (_ for _ in ()).throw(AssertionError("must not resubmit")), poll_fn=fake_poll, sleep_fn=lambda s: None)
        check("resume waits on the same job and harvests", r2["status"] == "harvested" and len(r2["rows"]) == 3, r2["status"])
        rows_g = read_db(gr / "results_db.jsonl")
        check("driver appended 3 §4 rows, failed case honest", len(rows_g) == 3 and rows_g[1]["status"] == "failed" and rows_g[1]["objective"] is None and rows_g[1]["feasible"] is False
              and rows_g[0]["job_id"] == "4242_0" and rows_g[2]["objective"] == 3.0, rows_g)
        r3 = run_generation(gr, 0, cands, fidelity="warm_start_2500", stage_fn=stage, run_cmd="x", job_name="gen00", score_fn=fake_score,
                            submit_fn=lambda s: (_ for _ in ()).throw(AssertionError("must not resubmit")), poll_fn=fake_poll)
        check("a harvested generation is idempotent (no re-run, no duplicate rows)", r3["status"] == "harvested" and len(read_db(gr / "results_db.jsonl")) == 3)
        r4 = run_generation(gr, None, [(None, {"c": 0.15})], fidelity="fine", stage_fn=stage, run_cmd="x", job_name="conf_a",
                            score_fn=fake_score, submit_fn=lambda s: "5001", poll_fn=lambda j: {0: "COMPLETED"}, sleep_fn=lambda s: None,
                            phase="confirm_periodic", eval_prefix="confirm_a_", checkpoint_key="confirm_after_gen03")
        r5 = run_generation(gr, None, [(None, {"c": 0.25})], fidelity="fine", stage_fn=stage, run_cmd="x", job_name="conf_b",
                            score_fn=fake_score, submit_fn=lambda s: "5002", poll_fn=lambda j: {0: "COMPLETED"}, sleep_fn=lambda s: None,
                            phase="confirm_periodic", eval_prefix="confirm_b_", checkpoint_key="confirm_after_gen06")
        check("two batches with generation None but distinct checkpoint keys each run their own job (no false resume)",
              r4["job_id"] == "5001" and r5["job_id"] == "5002" and r5["rows"][0]["eval_id"] == "confirm_b_00"
              and r5["rows"][0]["generation"] is None and len(read_db(gr / "results_db.jsonl")) == 5, (r4, r5))
        _gpl = (gr / PROGRESS_FILE).read_text().splitlines()
        check("progress.log: one line per HARVESTED batch (none while pending, none for an idempotent re-call)",
              len(_gpl) == 3 and " | campaign_lib run_generation | - | batch 0 | harvested: 3 row(s), 2 feasible, phase "
              "optimize at warm_start_2500 | results_db.jsonl; array 4242" in _gpl[0]
              and "batch confirm_after_gen06" in _gpl[2] and "array 5002" in _gpl[2], _gpl)
        # a kill part-way through the harvest: some rows in the DB, checkpoint still `submitted` -> the resume finishes it
        pr = root / "pstudy"; (pr / "optimizer").mkdir(parents=True)
        pc = [(None, {"c": 0.1}), (None, {"c": 0.2}), (None, {"c": 0.3})]
        _real_append = db_append
        _n_app = {"n": 0}
        def _dying_append(path, row):
            if _n_app["n"] == 2:
                raise KeyboardInterrupt("killed mid-harvest")
            _n_app["n"] += 1; return _real_append(path, row)
        globals()["db_append"] = _dying_append
        try:
            run_generation(pr, 0, pc, fidelity="f", stage_fn=stage, run_cmd="x", job_name="p0", score_fn=fake_score,
                           submit_fn=lambda s: "6001", poll_fn=lambda j: {0: "COMPLETED", 1: "COMPLETED", 2: "COMPLETED"},
                           sleep_fn=lambda s: None)
        except KeyboardInterrupt:
            pass
        finally:
            globals()["db_append"] = _real_append
        check("a kill mid-harvest leaves 2 of 3 rows and a `submitted` checkpoint",
              len(read_db(pr / "results_db.jsonl")) == 2 and checkpoint_read(pr)["status"] == "submitted")
        pr2 = run_generation(pr, 0, pc, fidelity="f", stage_fn=stage, run_cmd="x", job_name="p0", score_fn=fake_score,
                             submit_fn=lambda s: (_ for _ in ()).throw(AssertionError("resubmitted")),
                             poll_fn=lambda j: {0: "COMPLETED", 1: "COMPLETED", 2: "COMPLETED"}, sleep_fn=lambda s: None)
        check("the resumed harvest takes back the rows already written and appends only the missing one (no wedge)",
              pr2["status"] == "harvested" and len(pr2["rows"]) == 3 and len(read_db(pr / "results_db.jsonl")) == 3)
        _env = _submit_env({"PATH": "/bin", "SLURM_JOB_ID": "77", "SLURM_MEM_PER_CPU": "2G", "SLURM_CONF": "/etc/slurm.conf"})
        check("sbatch from inside a job drops the parent's SLURM_* variables, keeps SLURM_CONF and the rest",
              _env == {"PATH": "/bin", "SLURM_CONF": "/etc/slurm.conf"}, _env)
        check("sbatch outside a job gets the environment unchanged",
              _submit_env({"PATH": "/bin", "SLURM_MEM_PER_CPU": "2G"}) == {"PATH": "/bin", "SLURM_MEM_PER_CPU": "2G"})
        # --- harvest_scores: THREE outcomes. "the scorer produced nothing" is INFRASTRUCTURE, not a data point.
        hs = harvest_scores([d0])
        check("harvest_scores: a MISSING score.json is an `error` (infrastructure), not a failed evaluation",
              hs[0]["status"] == "error" and hs[0]["objective"] is None and "absent" in (hs[0].get("detail") or ""), hs[0])
        (Path(d0) / "score.json").write_text("{not json")
        check("harvest_scores: MALFORMED score.json is an `error`", harvest_scores([d0])[0]["status"] == "error")
        (Path(d0) / "score.json").write_text(json.dumps({"objective": None, "wall_s": 2.0}))
        hsn = harvest_scores([d0])
        check("harvest_scores: the scorer RAN and reported null -> `failed` (a real failed evaluation)",
              hsn[0]["status"] == "failed" and hsn[0]["objective"] is None and hsn[0]["wall_s"] == 2.0, hsn[0])
        (Path(d0) / "score.json").write_text(json.dumps({"objective": 1.25, "feasible": True, "wall_s": 3.0}))
        hso = harvest_scores([d0])
        check("harvest_scores: a finite objective -> ok", hso[0]["status"] == "ok" and hso[0]["objective"] == 1.25, hso[0])
        (Path(d0) / "score.json").unlink()

        # --- run_generation REFUSES to record an infrastructure error as data
        er = root / "estudy"; (er / "optimizer").mkdir(parents=True)
        def stage_e(sr, eid, params):
            d = Path(sr) / "runs" / eid; d.mkdir(parents=True); return str(d)      # no score.json ever written
        check("run_generation raises rather than recording `error` rows as failed evaluations",
              raises(lambda: run_generation(er, 0, [(None, {"c": 1})], fidelity="f", stage_fn=stage_e, run_cmd="x",
                                            job_name="e0", submit_fn=lambda sc: "99", poll_fn=lambda j: {0: "COMPLETED"},
                                            sleep_fn=lambda s: None)))
        check("run_generation wrote NO db rows for an errored generation",
              not (er / "results_db.jsonl").is_file() or len(read_db(er / "results_db.jsonl")) == 0)

        # --- the generated array script must NOT delete the fields when there is no score
        sc_guard = write_array_script(root / "g1.sh", [str(d0)], "solver > log.solver 2>&1", job_name="g1",
                                      post_cmd="python3 score.py .")
        gtxt = Path(sc_guard).read_text()
        _rm_lines = [ln for ln in gtxt.splitlines() if "rm -rf" in ln]
        check("array script: cleanup is GUARDED by the shared score guard when a scorer is declared",
              "if python3 -c '" + _SCORE_GUARD_PY + "' \"score.json\" objective" in gtxt
              and all(ln.startswith("  ") for ln in _rm_lines), _rm_lines)
        check("array script: an unscored case keeps its fields and exits non-zero (visible in sacct)",
              "NO SCORE" in gtxt and "rc=3" in gtxt)
        sc_plain = write_array_script(root / "g2.sh", [str(d0)], "solver", job_name="g2")   # no post_cmd
        check("array script: with NO scorer declared the cleanup is unconditional (nothing to wait for)",
              "if [ -s" not in Path(sc_plain).read_text() and "rm -rf" in Path(sc_plain).read_text())
        # --- a DB without a campaign manifest is not judged as a campaign
        jman.write_text(json.dumps({"study": "suite-validation-only"}))
        st8 = {c["name"]: c for c in judge_checks(jr, report=None)["checks"]}
        check("rows without campaign_result/mode E -> no db_min, a WARN instead", "db_min" not in st8 and st8.get("db_without_campaign", {}).get("status") == "WARN", sorted(st8))

        # --- migrate the #208 artifacts: the screen row must become the coarse incumbent
        csvp = root / "results.csv"
        csvp.write_text("case_id,source,Cb1,Cb2,Cv1,sigmaNut,Cw2,Cw3,Cs,RMSE,converged,job_id,wall_time_s\n"
                        "morris_06,morris,0.1731,0.8915,9.58,0.769,0.241,1.598,0.554,0.0021303,True,21023831_6,64\n"
                        "morris_07,morris,0.1000,0.6000,7.10,0.667,0.300,2.000,0.300,,False,21023831_7,12\n"
                        "lhs_02,lhs,0.1400,0.7000,7.10,0.667,0.300,2.000,0.300,0.0029,True,21023831_30,61\n")
        tr = root / "cmaes_trace.jsonl"
        tr.write_text(json.dumps({"eval_id": "gen00_03", "iter": 0, "fidelity": "coarse", "params": P7, "objective": 0.0025001}) + "\n"
                      + json.dumps({"eval_id": "gen01_02", "iter": 1, "fidelity": "coarse", "params": P7, "objective": 0.0024179, "job_id": "21023999_2"}) + "\n"
                      + json.dumps({"eval_id": "gen01_04", "iter": 1, "fidelity": "coarse", "params": P7, "objective": None}) + "\n")
        mig = migrate_legacy_db(tr, csvp, root / "results_db.jsonl", screen_fidelity="coarse")
        mrows = read_db(root / "results_db.jsonl")
        check("migration row counts", mig["n_screen"] == 3 and mig["n_optimize"] == 3 and len(mrows) == 6, mig)
        check("migrated screen incumbent beats the optimizer", mig["incumbent"]["coarse"]["eval_id"] == "screen_morris_06", mig["incumbent"])
        m07 = [r for r in mrows if r["eval_id"] == "screen_morris_07"][0]
        check("unconverged screen case is an honest failed row",
              m07["objective"] is None and m07["feasible"] is False and m07["status"] == "failed", m07)
        g12 = [r for r in mrows if r["eval_id"] == "gen01_02"][0]
        check("trace row keeps iter as generation + job_id", g12["generation"] == 1 and g12["job_id"] == "21023999_2"
              and g12["phase"] == "optimize" and g12["case_dir"] == "phaseB_cmaes/gen01_02", g12)
        check("every migrated row passes the §4 schema", all(validate_db_row(r) for r in mrows))
        check("migration refuses to overwrite a live DB",
              raises(lambda: migrate_legacy_db(tr, csvp, root / "results_db.jsonl", screen_fidelity="coarse")))
        check("migration refuses a defaulted screen fidelity",
              raises(lambda: migrate_legacy_db(tr, csvp, root / "fresh.jsonl", screen_fidelity="")))
        nofid_tr = root / "nofid.jsonl"; nofid_tr.write_text(json.dumps({"eval_id": "q", "iter": 0, "params": P7, "objective": 1.0}) + "\n")
        check("trace row without fidelity refused",
              raises(lambda: migrate_legacy_db(nofid_tr, None, root / "fresh2.jsonl", screen_fidelity="coarse")))

    # ---- record writers stamped from the clock; phase records from the DB; the first stall window ----------
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)

        def _row(eid, phase, gen, obj, params, fid="coarse"):
            return {"eval_id": eid, "phase": phase, "generation": gen, "fidelity": fid, "params": params,
                    "objective": obj, "feasible": True, "status": "converged", "job_id": None, "wall_s": 1.0,
                    "case_dir": eid, "ts": "2026-01-01T00:00:00Z"}
        check("advance_state refuses to create STATE without a study_id", raises(lambda: advance_state(root, "PLAN", by="lead")))
        advance_state(root, "INTAKE", by="lead", study_id="s1")
        st = advance_state(root, "PLAN", by="lead", note="plan delegated", cost_usd=1.2)
        check("advance_state stamps entered_at from the clock and appends history",
              st["state"] == "PLAN" and len(st["history"]) == 2 and st["entered_at"] == st["history"][-1]["entered_at"]
              and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", st["entered_at"]) is not None
              and st["history"][-1]["cost_usd"] == 1.2, st)
        check("advance_state refuses an unknown state", raises(lambda: advance_state(root, "NOPE", by="lead")))
        _st = json.loads((Path(root) / "STATE.json").read_text())
        _st["entered_at"] = "2026-01-01T00:00:00Z"
        write_state(root, _st)
        st2 = advance_state(root, "PLAN", by="lead", next_step="delegate the plan check")
        st3 = advance_state(root, "PLAN", by="lead", note="plan check delegated")
        check("the same state again keeps entered_at; it adds a history entry only with a note (the lead writes next "
              "every turn)", st2["entered_at"] == "2026-01-01T00:00:00Z" and len(st2["history"]) == 2
              and st2["next"] == "delegate the plan check" and st3["entered_at"] == "2026-01-01T00:00:00Z"
              and len(st3["history"]) == 3 and "at" in st3["history"][-1] and "entered_at" not in st3["history"][-1],
              st3)
        st4 = advance_state(root, "PLAN", by="lead", generation=1)
        check("a new generation in the same state is a transition: re-stamped, with its own entered_at row",
              st4["entered_at"] != "2026-01-01T00:00:00Z" and len(st4["history"]) == 4
              and st4["history"][-1].get("entered_at") == st4["entered_at"] and st4["history"][-1]["generation"] == 1, st4)
        _sw = Path(tempfile.mkdtemp())
        advance_state(_sw, "SWEEP", by="lead", study_id="sweep_selftest")
        check("a fixed-point sweep has its own state (SWEEP)", json.loads((_sw / "STATE.json").read_text())["state"] == "SWEEP")
        _sc = write_array_script(_sw / "a.sh", ["c0", "c1"], "mpirun -np 4 simpleFoam -parallel", job_name="t", ntasks=4, nodes=1)
        _txt = Path(_sc).read_text() if not isinstance(_sc, dict) else (_sw / "a.sh").read_text()
        check("an MPI array element gets --ntasks (mpirun -np N needs N tasks) and --nodes",
              "#SBATCH --ntasks=4" in _txt and "#SBATCH --nodes=1" in _txt)
        inputs = {"baseline": {"objective_coarse": 1.0}}

        def _req(hid="h-001", inp=None):
            return write_handoff_request(root, hid, frm="lead", to_identity_class="parameter_tuning_agent", question="design",
                                         inputs=inputs if inp is None else inp, deliverable="contracts/design.contract.json")
        check("design consult refused before phases/baseline_result.json exists (HANDOFFSEQ)", raises(lambda: _req()))
        write_phase_result(root, "baseline", {"producer": "cfd_worker", "objective_coarse": 1.0})
        check("design consult refused without a measured baseline in inputs", raises(lambda: _req(inp={"x": 1})))
        hp = _req()
        hreq = json.loads(Path(hp).read_text())
        base_at = json.loads(phase_result_path(root, "baseline").read_text())["produced_at"]
        check("request stamped from the clock, not before the baseline",
              hreq["status"] == "requested" and hreq["requested_at"] >= base_at, hreq)
        check("an existing request is never overwritten", raises(lambda: _req()))
        (root / "run_manifest.json").write_text(json.dumps({"mesh": {"production": "coarse"}}))
        check("a design consult on a study with a settled mesh is refused without inputs.mesh", raises(lambda: _req("h-002")))
        _req("h-003", inp={**inputs, "mesh": {"production": "coarse", "finer": "fine", "change_pct": {"J": 1.2}, "tolerance_pct": 2}})
        check("... and accepted with the production mesh named", (root / "handoffs" / "h-003.request.json").is_file())
        (root / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {"a": {"production": "c"}}}}))
        check("a suite's design consult is refused without inputs.mesh", raises(lambda: _req("h-004")))
        _lvs = [{"name": "c", "cells": 9800, "qoi": {"J": 1.0}}, {"name": "f", "cells": 20000, "qoi": {"J": 1.0}}]
        (root / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {"a": {"production": "c", "levels": _lvs},
                                                                              "b": {"production": "c", "levels": _lvs}}}}))
        _sm = {"production": "production", "finer": "finer", "tolerance_pct": 2,
               "cases": {"a": {"production": "c", "finer": "f", "change_pct": {"J": 0.5}}}}
        check("a suite's design consult is refused when a case is missing from inputs.mesh.cases",
              raises(lambda: _req("h-005", inp={**inputs, "mesh": _sm})))
        check("a suite's design consult is refused with the single-mesh shape",
              raises(lambda: _req("h-005", inp={**inputs, "mesh": {"production": "c", "finer": "f", "change_pct": {"J": 1}}})))
        _sm["cases"]["b"] = {"production": "c", "finer": "f", "change_pct": {"J": 0.8}}
        _req("h-005", inp={**inputs, "mesh": _sm})
        check("... and accepted in the suite shape", (root / "handoffs" / "h-005.request.json").is_file())
        (root / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {
            "a": {"production": "m_a", "provenance": "trusted-acquired"}, "b": {"production": "m_b", "provenance": "trusted-acquired"}}}}))
        _tm = {"production": "production", "cases": {"a": {"production": "m_a"}, "b": {"production": "m_b"}}}
        _req("h-006", inp={**inputs, "mesh": _tm})
        check("a suite on trusted meshes consults with no finer mesh and no mesh-change numbers (none exist)",
              (root / "handoffs" / "h-006.request.json").is_file())
        check("... but not claiming a finer mesh it does not have",
              raises(lambda: _req("h-007", inp={**inputs, "mesh": dict(_tm, finer="finer")})))
        (root / "run_manifest.json").unlink()
        check("an answered response must name its contract",
              raises_msg(lambda: write_handoff_response(root, "h-001", by="tuner"), "must name the contract"))
        check("a NEEDS_INFO response must list what is missing",
              raises(lambda: write_handoff_response(root, "h-001", by="tuner", status="NEEDS_INFO")))
        ni = json.loads(Path(write_handoff_response(root, "h-001", by="tuner", status="NEEDS_INFO",
                                                    missing=["solve time"])).read_text())
        check("NEEDS_INFO response records what is missing", ni["status"] == "NEEDS_INFO" and ni["missing"] == ["solve time"], ni)
        # the helper answers in ITS OWN checkout's copy of the study; its skill reads travel inside the response
        _hc = Path(tempfile.mkdtemp()) / "study"
        (_hc / "handoffs").mkdir(parents=True)
        shutil.copy(hp, _hc / "handoffs" / "h-001.request.json")
        _sk = Path(tempfile.mkdtemp()) / "opt-problem-triage" / "SKILL.md"
        _sk.parent.mkdir()
        _sk.write_text("triage")
        _ans = lambda: write_handoff_response(_hc, "h-001", by="tuner", contract="contracts/design.contract.json", pr="pr-url")
        import contextlib as _ctx
        import io as _io

        def _warned(fn):                  # (the response written, what was printed on stderr)
            _buf = _io.StringIO()
            with _ctx.redirect_stderr(_buf):
                _out = json.loads(Path(fn()).read_text())
            return _out, _buf.getvalue()
        _w0, _e0 = _warned(_ans)
        check("an answered design consult with no skill read recorded is still written, carrying none, with a printed "
              "warning (no pressure toward a made-up read record)",
              _w0["status"] == "answered" and not _w0.get("skills_read") and "WARNING: no skill read recorded" in _e0
              and "never record a skill you did not open" in _e0, (_w0, _e0))
        record_skill_read(_hc, _sk, role="cfd_scientist_agent")
        _w1, _e1 = _warned(_ans)
        check("... and a read by another role is not the helper's (still warned, carries none)",
              not _w1.get("skills_read") and "WARNING: no skill read recorded" in _e1, (_w1, _e1))
        record_skill_read(_hc, _sk, role="parameter_tuning_agent")
        rp = _ans()
        _rd = json.loads(Path(rp).read_text())
        check("the response carries the helper's own reads, and only those",
              [(r["role"], r["name"]) for r in _rd.get("skills_read") or []] == [("parameter_tuning_agent", "opt-problem-triage")], _rd)
        check("response stamped answered_at", _rd["answered_at"] >= hreq["requested_at"])
        check("consuming is refused while only a NEEDS_INFO response is here, naming its status",
              raises_msg(lambda: mark_handoff_consumed(root, "h-001", by="lead"), "this one is 'NEEDS_INFO'"))
        shutil.copy(rp, root / "handoffs" / "h-001.response.json")      # fetched from the helper's PR; its skills_read.json is not
        record_skill_read(root, _sk, role="cfd_scientist_agent")
        mark_handoff_consumed(root, "h-001", by="lead")
        check("request marked consumed", json.loads(Path(hp).read_text())["status"] == "consumed")
        _sr = read_skills_read(root)["read"]
        check("consuming adds the carried reads to the requester's record and keeps its own",
              [r["role"] for r in _sr if r.get("via") == "h-001"] == ["parameter_tuning_agent"]
              and any(r["role"] == "cfd_scientist_agent" and not r.get("via") for r in _sr), _sr)
        mark_handoff_consumed(root, "h-001", by="lead")
        check("... once: consuming again adds nothing", len(read_skills_read(root)["read"]) == len(_sr))
        # a helper whose copy of the study already holds relayed rows (`via`) must still record its OWN reads
        _hc2 = Path(tempfile.mkdtemp()) / "study"
        (_hc2 / "handoffs").mkdir(parents=True)
        shutil.copy(hp, _hc2 / "handoffs" / "h-001.request.json")
        shutil.copy(root / SKILLS_READ_FILE, _hc2 / SKILLS_READ_FILE)
        _w2, _e2 = _warned(lambda: write_handoff_response(_hc2, "h-001", by="tuner", contract="c.json"))
        check("relayed reads (`via`) do not count as the helper's own reads for a new answer (warned, carries none)",
              not _w2.get("skills_read") and "WARNING: no skill read recorded" in _e2, (_w2, _e2))
        record_skill_read(_hc2, _sk, role="parameter_tuning_agent")      # same skill, same hash, as a relayed row
        _rc = json.loads(Path(write_handoff_response(_hc2, "h-001", by="tuner", contract="c.json")).read_text())
        check("a re-consult: the helper's own read of a skill already relayed in is recorded and carried",
              [(r["role"], r.get("via")) for r in _rc.get("skills_read") or []] == [("parameter_tuning_agent", None)], _rc)
        # a request that never reached the helper's checkout: answered from the tracking issue's text, and recorded so
        _hc3 = Path(tempfile.mkdtemp()) / "study"
        check("no request file and no source: refused, naming the way to answer anyway",
              raises_msg(lambda: write_handoff_response(_hc3, "h-001", by="parameter_tuning_agent", note="n"),
                         "--request-source"))
        _fb, _ = _warned(lambda: write_handoff_response(_hc3, "h-001", by="parameter_tuning_agent", note="https://x/issues/9#c",
                                                        request_source="https://x/issues/9"))
        check("... with the tracking issue's link it is written, recording that source (kind read from what it delivers)",
              _fb["status"] == "answered" and _fb["kind"] == "advice" and _fb["request_source"] == "https://x/issues/9", _fb)
        # a hand-edited response cannot inject reads for another role
        _fake = dict(_rd, skills_read=_rd["skills_read"] + [dict(_rd["skills_read"][0], role="cfd_worker", sha256="f" * 64)])
        (root / "handoffs" / "h-001.response.json").write_text(json.dumps(_fake))
        _, _inj = _warned(lambda: mark_handoff_consumed(root, "h-001", by="lead"))
        check("consuming adds only the addressed role's carried reads, and names the others it leaves out",
              not any(r["role"] == "cfd_worker" for r in read_skills_read(root)["read"])
              and "skill reads for cfd_worker" in _inj, _inj)
        # a corrupt skills_read.json is refused, never rebuilt from scratch (that would drop the reads in it)
        _good = (root / SKILLS_READ_FILE).read_text()
        (root / SKILLS_READ_FILE).write_text("<<<<<<< HEAD\n" + _good)
        check("consuming refuses a corrupt skills_read.json and leaves it as it was",
              raises_msg(lambda: mark_handoff_consumed(root, "h-001", by="lead"), "not valid JSON")
              and (root / SKILLS_READ_FILE).read_text().startswith("<<<<<<<"))
        check("record_skill_read refuses a corrupt skills_read.json too",
              raises_msg(lambda: record_skill_read(root, _sk, role="cfd_judge"), "not valid JSON"))
        (root / SKILLS_READ_FILE).write_text("[]")
        check("a skills_read.json that is valid JSON but not an object with a `read` list is refused, not a crash",
              raises_msg(lambda: record_skill_read(root, _sk, role="cfd_judge"), "must be an object"))
        (root / SKILLS_READ_FILE).write_text(_good)
        check("another team's identity class (e.g. materials_discovery_agent) can be asked for advice",
              Path(write_handoff_request(_hc2, "h-008", frm="lead", to_identity_class="materials_discovery_agent",
                                         question="q", inputs={"x": 1}, deliverable="advice", kind="advice")).is_file())
        check("single-word or hyphenated identity classes the engine allows (chemist, materials-discovery-agent) are accepted",
              all(Path(write_handoff_request(_hc2, hid, frm="lead", to_identity_class=c, question="q", inputs={"x": 1},
                                             deliverable="advice", kind="advice")).is_file()
                  for hid, c in (("h-010", "chemist"), ("h-011", "materials-discovery-agent"))))
        check("literature_agent is refused: a literature question goes to the coadvisor in plain words",
              raises_msg(lambda: write_handoff_request(_hc2, "h-012", frm="lead", to_identity_class="literature_agent",
                                                       question="q", inputs={"x": 1}, deliverable="advice", kind="advice"),
                         "coadvisor"))
        check("a request to a name that is not an identity class is refused (its reads could never match)",
              raises_msg(lambda: write_handoff_request(_hc2, "h-009", frm="lead", to_identity_class="ParameterTuningAgent",
                                                       question="q", inputs={"x": 1}, deliverable="advice", kind="advice"),
                         "identity class"))
        # a request written before kinds existed (no `kind` key) is a design consult; an unknown kind is refused
        _lg = Path(tempfile.mkdtemp()) / "study"
        (_lg / "handoffs").mkdir(parents=True)
        _legacy = {k: v for k, v in hreq.items() if k != "kind"}
        (_lg / "handoffs" / "h-001.request.json").write_text(json.dumps(_legacy))
        check("a request written before kinds existed reads as a design consult",
              raises_msg(lambda: write_handoff_response(_lg, "h-001", by="tuner", note="n"), "must name the contract"))
        (_lg / "handoffs" / "h-001.request.json").write_text(json.dumps(dict(_legacy, kind="Design")))
        check("an unknown kind in a request is refused when answering",
              raises_msg(lambda: write_handoff_response(_lg, "h-001", by="tuner", contract="c.json"), "must be one of"))
        (_lg / "handoffs" / "h-001.request.json").write_text("{not json")
        check("an unparsable request is refused with a library error, not a crash",
              raises_msg(lambda: write_handoff_response(_lg, "h-001", by="tuner", contract="c.json"), "not a JSON object"))
        check("malformed handoff id refused", raises(lambda: handoff_path(root, "h1", "request")))
        # the ML agent owning a combined task asks the tuner: no CFD baseline, no contract required for advice
        _ml = root / "ml_owned"; _ml.mkdir()
        _adv = lambda hid, k: write_handoff_request(_ml, hid, frm="machine_learning_agent", to_identity_class="parameter_tuning_agent",
                                                    question="which search on this surrogate?", inputs={"surrogate": "model.pt"},
                                                    deliverable="advice", kind=k)
        check("a DESIGN consult to the tuner from a study with no baseline is still refused", raises(lambda: _adv("h-001", "design")))
        check("an ADVICE request to the tuner needs no CFD baseline", Path(_adv("h-002", "advice")).is_file())
        check("an IMPLEMENT request to the tuner needs no CFD baseline", Path(_adv("h-003", "implement")).is_file())
        check("an unknown handoff kind is refused", raises(lambda: _adv("h-004", "chat")))
        check("answered advice with neither contract nor written-answer link is refused",
              raises_msg(lambda: write_handoff_response(_ml, "h-002", by="tuner"), "complete written answer"))
        _w3, _e3 = _warned(lambda: write_handoff_response(_ml, "h-002", by="tuner", note="https://example/answer"))
        check("answered advice with no skill read recorded is written with a printed warning, carrying none",
              _w3["status"] == "answered" and not _w3.get("skills_read") and "WARNING: no skill read recorded" in _e3,
              (_w3, _e3))
        check("answered implementation without manifest and outputs is refused",
              raises(lambda: write_handoff_response(_ml, "h-003", by="tuner", outputs=["x.json"])))
        _ri = json.loads(Path(write_handoff_response(_ml, "h-003", by="tuner", manifest="opt_manifest.json",
                                                     outputs=["results/best.json", "results/trace.jsonl"])).read_text())
        check("answered implementation names manifest and outputs (its reads live in the helper's own study)",
              _ri["kind"] == "implement" and _ri["manifest"] == "opt_manifest.json" and len(_ri["outputs"]) == 2
              and "skills_read" not in _ri, _ri)
        record_skill_read(_ml, _sk, role="parameter_tuning_agent")
        _ra = json.loads(Path(write_handoff_response(_ml, "h-002", by="tuner", note="https://example/answer")).read_text())
        check("answered advice links the written answer", _ra["kind"] == "advice" and _ra["note"] == "https://example/answer", _ra)
        check("an unavailable response without the manifest that declares the gap is refused",
              raises_msg(lambda: write_handoff_response(_ml, "h-003", by="tuner", status="unavailable", note="no solver licence"),
                         "names the manifest"))
        check("... and without the gap in one line",
              raises_msg(lambda: write_handoff_response(_ml, "h-003", by="tuner", status="unavailable", manifest="opt_manifest.json"),
                         "names the manifest"))
        _ru = json.loads(Path(write_handoff_response(_ml, "h-003", by="tuner", status="unavailable", manifest="opt_manifest.json",
                                                     note="no solver licence on the cluster")).read_text())
        check("an unavailable response records the manifest and the gap",
              _ru["status"] == "unavailable" and _ru["manifest"] == "opt_manifest.json" and _ru["note"], _ru)
        check("an unavailable response is never consumed",
              raises_msg(lambda: mark_handoff_consumed(_ml, "h-003", by="lead"), "this one is 'unavailable'"))

        db = root / "results_db.jsonl"
        contract_c = {"parameters": {"a": {"bounds": [0.0, 1.0], "nominal": 0.5}, "b": {"bounds": [0.0, 1.0], "nominal": 0.5}},
                      "bounds_protocol": {"near_bound_frac": 0.05, "action": "report; widen only with a recorded decision"}}
        db_append(db, _row("s0", "screen", None, 1.0, {"a": 0.5, "b": 0.5}))
        db_append(db, _row("g1", "optimize", 1, 0.8, {"a": 0.99, "b": 0.5}))     # the best row sits on a's upper bound
        db_append(db, _row("g2", "optimize", 1, 0.9, {"a": 0.5, "b": 0.5}))
        check("record_phase_from_db refuses a phase with no rows",
              raises(lambda: record_phase_from_db(root, "confirm", producer="w", db_path=db)))
        pr_ = json.loads(Path(record_phase_from_db(root, "optimize", producer="cfd_worker", db_path=db, generation=1,
                                                   contract=contract_c)).read_text())
        with tempfile.TemporaryDirectory() as _tdk:          # the driver writes status ok: it counts as converged
            _dbk = Path(_tdk) / "results_db.jsonl"
            for _i, _st in enumerate(("ok", "ok", "converged", "failed")):
                db_append(_dbk, {**_row(f"k{_i}", "screen", 0, None if _st == "failed" else 1.0 + _i, {"a": 0.5, "b": 0.5}),
                                 "status": _st, "feasible": _st != "failed"})
            _pk = json.loads(Path(record_phase_from_db(Path(_tdk), "screen", producer="cfd_worker", db_path=_dbk)).read_text())
        check("a phase record counts the driver's ok rows as converged, and a failed row as failed",
              _pk["n_converged"] == 3 and _pk["n_failed"] == 1, _pk)
        check("optimize phase record: optimize_gen01 with the spec's counts and db_range from the DB",
              pr_["phase"] == "optimize_gen01" and pr_["n_cases"] == 2 and pr_["n_converged"] == 2 and pr_["n_failed"] == 0
              and pr_["best"]["eval_id"] == "g1" and pr_["db_range"] == {"min": 0.8, "min_eval_id": "g1", "max": 0.9}, pr_)
        check("bounds_decision recorded from the contract when the best row sits on a bound",
              pr_["bounds_decision"]["decision"] == "reported_not_widened"
              and pr_["bounds_decision"]["near_bound_rows"][0]["eval_id"] == "g1", pr_)
        ps_ = json.loads(Path(record_phase_from_db(root, "screen", producer="cfd_worker", db_path=db,
                                                   contract=contract_c)).read_text())
        check("no near-bound row at or better than the incumbent -> none_needed",
              ps_["bounds_decision"]["decision"] == "none_needed", ps_)

        sc = {"optimizer": {"screen_fidelity": "coarse"},
              "stop_rules": [{"id": "STOP-C", "type": "stall", "window": 3, "min_rel_improvement": 0.01, "max_restarts": 2}]}
        srows = [_row("s", "screen", None, 1.0, {"a": .5})] + \
                [_row(f"o{g}", "optimize", g, v, {"a": .5}) for g, v in ((0, 0.90), (1, 0.899), (2, 0.899))]
        stall = [c for c in stop_check(sc, srows, state={})["checked"] if c.get("id") == "STOP-C"][0]
        check("first stall window ignores the jump away from the screen (0.11% < 1% -> stalled)",
              stall.get("stalled") is True and abs(stall["rel_improvement_over_window"] - (0.90 - 0.899) / 0.90) < 1e-12, stall)
        srows2 = srows + [_row("o3", "optimize", 3, 0.899, {"a": .5})]
        stall2 = [c for c in stop_check(sc, srows2, state={})["checked"] if c.get("id") == "STOP-C"][0]
        check("later windows unchanged: compare with everything before the window",
              "window_baseline" not in stall2 and stall2.get("window_generations") == [1, 2, 3], stall2)

    # campaign_health: the campaign checked WHILE it runs (records, anchor, held-out, failures, bounds, fidelity)
        hr = root / "health"
        hr.mkdir()
        hdb = hr / "results_db.jsonl"
        hc = {"parameters": {"a": {"bounds": [0.0, 1.0], "nominal": 0.5}, "b": {"bounds": [0.0, 1.0], "nominal": 0.5}},
              "bounds_protocol": {"near_bound_frac": 0.05, "action": "report; widen only with a recorded decision"},
              "anchor": {"expected": 1.0, "tol_frac": 0.02}, "screen": {"method": "lhs"},
              "optimizer": {"screen_fidelity": "coarse", "target_fidelity": "fine"}}
        st_ = lambda h: {r["id"]: r["status"] for r in h["rows"]}  # noqa: E731
        h0 = campaign_health(hr, contract=hc)
        check("health of an empty study: nothing to judge, no halt",
              st_(h0)["HEALTHRECORDS"] == "N/A" and st_(h0)["HEALTHANCHOR"] == "N/A" and not h0["halt"], h0)
        for i, (a_, f_) in enumerate(((0.5, 1.0), (0.3, 0.9), (0.7, 0.95), (0.4, 0.92))):
            db_append(hdb, _row(f"sc{i}", "screen", None, f_, {"a": a_, "b": 0.5}))
        h1 = campaign_health(hr, contract=hc)
        check("screen rows with no anchor at all -> ANCHOR FAIL and halt; the missing screen file is a WARN",
              st_(h1)["HEALTHANCHOR"] == "FAIL" and st_(h1)["HEALTHRECORDS"] == "WARN" and h1["halt"], h1)
        hr3 = root / "health3"
        hr3.mkdir()
        db_append(hr3 / "results_db.jsonl", _row("anchor_nominal", "anchor", None, 1.0, {"a": 0.5, "b": 0.5}))
        db_append(hr3 / "results_db.jsonl", _row("sc0", "screen", None, 0.9, {"a": 0.4, "b": 0.5}))
        h6 = campaign_health(hr3, contract=hc)
        check("an anchor row with no recorded verdict -> ANCHOR WARN, no halt",
              st_(h6)["HEALTHANCHOR"] == "WARN" and not h6["halt"], h6)
        write_phase_result(hr, "anchor", {"producer": "w", "anchor_pass": True, "tol_frac": 0.02})
        record_phase_from_db(hr, "screen", producer="w", contract=hc)
        h2 = campaign_health(hr, contract=hc)
        check("anchor passed and the screen recorded -> no halt; interior incumbent; fidelity check waits for two confirmations",
              st_(h2)["HEALTHANCHOR"] == "PASS" and st_(h2)["HEALTHRECORDS"] == "PASS" and st_(h2)["HEALTHBOUNDS"] == "PASS"
              and st_(h2)["HEALTHFIDELITY"] == "N/A" and not h2["halt"], h2)
        g1 = [_row("o1a", "optimize", 1, 0.85, {"a": 0.99, "b": 0.5}), _row("o1b", "optimize", 1, 0.95, {"a": 0.2, "b": 0.5})]
        g1 += [dict(_row(f"o1f{i}", "optimize", 1, None, {"a": 0.1 * i, "b": 0.6}), feasible=False, status="failed")
               for i in (1, 2)]
        for r_ in g1:
            db_append(hdb, r_)
        record_phase_from_db(hr, "optimize", producer="w", generation=1, contract=hc)
        h3 = campaign_health(hr, contract=hc)
        _d3 = {r["id"]: r["detail"] for r in h3["rows"]}
        check("failures rising (0% -> 50%) while the incumbent improves -> FAILURES WARN, not a halt",
              st_(h3)["HEALTHFAILURES"] == "WARN" and "improved" in _d3["HEALTHFAILURES"] and not h3["halt"], h3)
        check("incumbent on a bound with only the library's automatic record -> BOUNDS WARN",
              st_(h3)["HEALTHBOUNDS"] == "WARN" and "bounds_protocol" in _d3["HEALTHBOUNDS"], h3)
        write_phase_result(hr, "bounds_widening", {"producer": "lead", "bounds_decision": {"decision": "widened", "a": [0.0, 1.5]}})
        check("a recorded bounds decision settles BOUNDS", st_(campaign_health(hr, contract=hc))["HEALTHBOUNDS"] == "PASS")
        db_append(hdb, _row("c1", "confirm_periodic", None, 1.00, {"a": 0.3, "b": 0.5}, fid="fine"))
        db_append(hdb, _row("c2", "confirm_periodic", None, 1.10, {"a": 0.99, "b": 0.5}, fid="fine"))
        record_phase_from_db(hr, "confirm_periodic", producer="w", contract=hc)
        h4 = campaign_health(hr, contract=hc)
        check("the search-fidelity winner is worse at the target fidelity -> FIDELITY WARN, not a halt",
              st_(h4)["HEALTHFIDELITY"] == "WARN" and not h4["halt"], h4)
        hr2 = root / "health2"
        hr2.mkdir()
        hc2 = dict(hc, anchor=None)
        for r_ in (_row("sc0", "screen", None, 0.9, {"a": 0.5, "b": 0.5}), _row("sc1", "screen", None, 0.8, {"a": 0.4, "b": 0.5}),
                   _row("cT", "confirm_periodic", None, 0.95, {"a": 0.5, "b": 0.5}, fid="fine"),
                   _row("cU", "confirm_periodic", None, 0.90, {"a": 0.4, "b": 0.5}, fid="fine")):
            db_append(hr2 / "results_db.jsonl", r_)
        for ph_ in ("screen", "confirm_periodic"):
            record_phase_from_db(hr2, ph_, producer="w")
        check("the ranking holds at the target fidelity -> FIDELITY PASS",
              st_(campaign_health(hr2, contract=hc2))["HEALTHFIDELITY"] == "PASS")
        lockbox_init(hr2, 1, test_cases=["caseT"], allowed_phases=("final",))
        db_append(hr2 / "results_db.jsonl", dict(_row("sc2", "screen", None, 0.7, {"a": 0.45, "b": 0.5}), case_dir="runs/caseT/sc2"))
        record_phase_from_db(hr2, "screen", producer="w")
        h5 = campaign_health(hr2, contract=hc2)
        check("a screen row on a held-out case -> LOCKBOX FAIL and halt", st_(h5)["HEALTHLOCKBOX"] == "FAIL" and h5["halt"], h5)
        with (hr2 / "results_db.jsonl").open("a") as f_:
            f_.write('{"eval_id": "junk"}\n')
        check("a non-§4 DB row -> RECORDS FAIL, never an exception",
              st_(campaign_health(hr2, contract=hc2))["HEALTHRECORDS"] == "FAIL")

    # review fixes: provenance-only gaps never halt; top-k confirmation; manifest anchor and contract; failures incl.
        # infeasible; held-out rows matched as whole tokens and accepted by the user; approvals outside the manifest
        hr4 = root / "health4"
        hr4.mkdir()
        with (hr4 / "results_db.jsonl").open("a") as f_:   # ml_lib.aposteriori_record writes case_dir null
            f_.write(json.dumps(dict(_row("aposteriori_c1_00", "aposteriori", None, 0.5, {"a": 0.5, "b": 0.5}), case_dir=None)) + "\n")
        h7 = campaign_health(hr4, contract=hc2)
        check("a row missing only provenance (case_dir null) is not a RECORDS FAIL", st_(h7)["HEALTHRECORDS"] != "FAIL"
              and not h7["halt"], h7)
        hr5 = root / "health5"
        hr5.mkdir()
        _tk = (("A", 0.40, 0.80, 1.20), ("B", 0.45, 0.85, 1.00), ("C", 0.55, 0.90, 1.05))
        for e_, a_, s_, t_ in _tk:
            db_append(hr5 / "results_db.jsonl", _row(f"o_{e_}", "optimize", 0, s_, {"a": a_, "b": 0.5}))
        for e_, a_, s_, t_ in _tk:              # confirm(): the incumbent first, then the runners-up
            db_append(hr5 / "results_db.jsonl", _row(f"cf_{e_}", "confirm", None, t_, {"a": a_, "b": 0.5}, fid="fine"))
        h8 = campaign_health(hr5, contract=hc2)
        check("a top-k confirmation whose runner-up beats the search's best at the target -> FIDELITY WARN",
              st_(h8)["HEALTHFIDELITY"] == "WARN" and "o_A" in [r for r in h8["rows"] if r["id"] == "HEALTHFIDELITY"][0]["detail"], h8)
        (hr5 / "run_manifest.json").write_text(json.dumps({"campaign_result": {"anchor_result": {"anchor_pass": True}}}))
        check("an anchor recorded only in the manifest's campaign_result counts",
              st_(campaign_health(hr5, contract=hc))["HEALTHANCHOR"] == "PASS")
        (hr5 / "run_manifest.json").write_text(json.dumps({"plan": {"campaign": hc}}))
        check("with no contract file, the manifest's plan.campaign is the contract (its anchor is required)",
              st_(campaign_health(hr5))["HEALTHANCHOR"] == "FAIL")
        write_phase_result(hr5, "anchor", {"producer": "w", "anchor_pass": False, "tol_frac": 0.02})
        h10 = campaign_health(hr5, contract=hc)
        check("a FAILED anchor -> ANCHOR FAIL and halt", st_(h10)["HEALTHANCHOR"] == "FAIL" and h10["halt"], h10)
        hr6 = root / "health6"
        hr6.mkdir()
        db_append(hr6 / "results_db.jsonl", _row("s0", "screen", None, 0.9, {"a": 0.5, "b": 0.5}))
        for i in range(4):
            db_append(hr6 / "results_db.jsonl", dict(_row(f"g0_{i}", "optimize", 0, 0.95, {"a": 0.1 * i + 0.1, "b": 0.5}),
                                                     feasible=False))
        check("infeasible rows count as failures (4 of 4) -> FAILURES WARN",
              st_(campaign_health(hr6, contract=hc2))["HEALTHFAILURES"] == "WARN")
        _lbd = {"test_cases": ["Re180"], "allowed_phases": ["final"]}
        check("held-out names match whole tokens only (Re180 is not Re1800; the study's own folder never matches)",
              not lockbox_violations(_lbd, [{"eval_id": "g1", "phase": "optimize", "case_dir": "runs/Re1800"}])
              and len(lockbox_violations(_lbd, [{"eval_id": "g1", "phase": "optimize", "case_dir": "runs/Re180/g1"}])) == 1
              and not lockbox_violations({"test_cases": ["AR_1_Ret_180"], "allowed_phases": ["final"]},
                                         [{"eval_id": "g1", "phase": "optimize",
                                           "case_dir": str(root / "AR_1_Ret_180_study" / "runs" / "g1")}],
                                         study_root=root / "AR_1_Ret_180_study"))
        hr7 = root / "health7"
        hr7.mkdir()
        db_append(hr7 / "results_db.jsonl", dict(_row("sc0", "screen", None, 0.8, {"a": 0.4, "b": 0.5}), case_dir="runs/caseT/sc0"))
        record_phase_from_db(hr7, "screen", producer="w")
        lockbox_init(hr7, 1, test_cases=["caseT"], allowed_phases=("final",))
        check("a held-out row halts until the user's acceptance is recorded", campaign_health(hr7, contract=hc2)["halt"] is True)
        check("lockbox_acknowledge needs the link to the user's decision",
              raises(lambda: lockbox_acknowledge(hr7, ["sc0"], link="ok", by="lead")))
        lockbox_acknowledge(hr7, ["sc0"], link="https://github.com/o/r/issues/1#issuecomment-1", by="lead")
        h9 = campaign_health(hr7, contract=hc2)
        check("an accepted held-out row is a WARN to disclose, no longer a halt",
              st_(h9)["HEALTHLOCKBOX"] == "WARN" and not h9["halt"], h9)
        check("one row per HEALTH_ROWS id, in order", [r["id"] for r in h9["rows"]] == list(HEALTH_ROWS), h9)
        _lb7 = lockbox_read(hr7)
        _lb7["contacts"] = [{}, {}]
        _write_json_atomic(hr7 / LOCKBOX_FILE, _lb7)
        check("held-out contacts beyond the budget -> LOCKBOX FAIL", st_(campaign_health(hr7, contract=hc2))["HEALTHLOCKBOX"] == "FAIL")

        # HEALTHRESPONSE: does the evaluator respond to the parameters? Seen live: a finer-mesh case built with the
        # coefficients hard-coded ran the stock model for every point a confirm sent it; only bit-identical objectives showed it.
        _resp = lambda h: [r for r in h["rows"] if r["id"] == "HEALTHRESPONSE"][0]  # noqa: E731
        hrr1 = root / "health_resp1"
        hrr1.mkdir()
        for r_ in (_row("s0", "screen", None, 1.25, {"a": 0.5, "b": 0.5}),
                   _row("f0", "final_check", None, 1.25, {"a": 0.4, "b": 0.5}, fid="finer"),
                   _row("f0r", "final_check", None, 1.25, {"a": 0.4, "b": 0.5}, fid="finer")):   # the same point again
            db_append(hrr1 / "results_db.jsonl", r_)
        h11 = campaign_health(hrr1, contract=hc2)
        check("one parameter set per fidelity (a repeat is not a second set; fidelities never pooled) -> RESPONSE N/A",
              _resp(h11)["status"] == "N/A" and not h11["halt"], h11)
        for r_ in (_row("s1", "screen", None, 0.8, {"a": 0.3, "b": 0.5}),
                   _row("f1", "final_check", None, 1.25, {"a": 0.3, "b": 0.5}, fid="finer")):
            db_append(hrr1 / "results_db.jsonl", r_)
        h14 = campaign_health(hrr1, contract=hc2)
        check("2 parameter sets tie at a fidelity with no evidence elsewhere -> RESPONSE WARN, no halt (rounding or a "
              "discrete objective can tie them)",
              _resp(h14)["status"] == "WARN" and not h14["halt"] and "HEALTHRESPONSE" in h14["warn"]
              and _resp(h14)["detail"].startswith("the evaluator returns the same objective for 2 different parameter sets "
                                                  "at fidelity finer: the case may not be reading the parameters")
              and _resp(h14)["detail"].endswith("check that the case reads the parameters before more evaluations"), h14)
        db_append(hrr1 / "results_db.jsonl", _row("f2", "final_check", None, 1.25, {"a": 0.6, "b": 0.7}, fid="finer"))
        h15 = campaign_health(hrr1, contract=hc2)
        check("3 sets tie and no other fidelity holds two of them -> still WARN, no halt",
              _resp(h15)["status"] == "WARN" and not h15["halt"]
              and "same objective for 3 different parameter sets at fidelity finer" in _resp(h15)["detail"], h15)
        db_append(hrr1 / "results_db.jsonl", _row("s2", "screen", None, 0.95, {"a": 0.4, "b": 0.5}))
        h12 = campaign_health(hrr1, contract=hc2)
        check("the same 3 tie at finer while two of them differ at coarse -> RESPONSE FAIL and halt, naming the exit "
              "(confirm --rerun at that fidelity)",
              _resp(h12)["status"] == "FAIL" and h12["halt"] and "HEALTHRESPONSE" in h12["fail"]
              and _resp(h12)["detail"].startswith("the evaluator returns the same objective for 3 different parameter sets "
                                                  "at fidelity finer, while 2 of those sets give 2 different objectives at "
                                                  "coarse: the case is not reading the parameters (e.g. coefficients "
                                                  "hard-coded in the case)")
              and "--phase final_check --fidelity finer --top-k 3 --rerun" in _resp(h12)["detail"], h12)
        hrr3 = root / "health_resp3"
        hrr3.mkdir()
        for r_ in (_row("c0", "screen", None, 0.9, {"a": 0.1, "b": 0.5}), _row("c1", "screen", None, 0.7, {"a": 0.2, "b": 0.5}),
                   _row("k0", "confirm", None, 3.0, {"a": 0.1, "b": 0.5}, fid="fine"),
                   _row("k1", "confirm", None, 3.0, {"a": 0.2, "b": 0.5}, fid="fine")):
            db_append(hrr3 / "results_db.jsonl", r_)
        h16 = campaign_health(hrr3, contract=hc2)
        check("a cross-fidelity PAIR (2 sets: one objective at fine, two at coarse) -> RESPONSE FAIL",
              _resp(h16)["status"] == "FAIL" and h16["halt"] and "--phase confirm --fidelity fine --top-k 2 --rerun"
              in _resp(h16)["detail"], h16)
        for i_, (a_, o_) in enumerate(((0.1, 1.1), (0.2, 0.95))):   # the case fixed; the re-run supersedes k0, k1
            db_append(hrr3 / "results_db.jsonl", dict(_row(f"k{2 + i_}", "confirm", None, o_, {"a": a_, "b": 0.5}, fid="fine"),
                                                      supersedes=["k0", "k1"]))
        h17 = campaign_health(hrr3, contract=hc2)
        _rows17 = read_db(hrr3 / "results_db.jsonl")
        check("re-run rows that supersede the tied ones clear it (PASS), and the incumbent there is a real row",
              _resp(h17)["status"] == "PASS" and not h17["halt"] and superseded_ids(_rows17) == {"k0", "k1"}
              and incumbent(_rows17, "fine")["eval_id"] == "k3", (h17, incumbent(_rows17, "fine")))
        check("a malformed `supersedes` is not a §4 row",
              raises(lambda: validate_db_row(dict(_row("z", "confirm", None, 1.0, {"a": 0.1}), supersedes="k0"))))
        hrr4 = root / "health_resp4"
        hrr4.mkdir()
        for i_ in range(5):
            db_append(hrr4 / "results_db.jsonl", _row(f"m{i_}", "confirm", None, 2.0, {"a": 0.1 * (i_ + 1), "b": 0.5}, fid="mid"))
        h18 = campaign_health(hrr4, contract=hc2)
        db_append(hrr4 / "results_db.jsonl", _row("m5", "confirm", None, 2.0, {"a": 0.6, "b": 0.5}, fid="mid"))
        h19 = campaign_health(hrr4, contract=hc2)
        check("5 sets tie with nothing elsewhere -> WARN; a 6th tied set -> FAIL (no rounding ties six spread points)",
              _resp(h18)["status"] == "WARN" and _resp(h19)["status"] == "FAIL" and h19["halt"]
              and _resp(h19)["detail"].startswith("the evaluator returns the same objective for 6 different parameter sets "
                                                  "at fidelity mid: the case is not reading the parameters"), (h18, h19))
        hrr2 = root / "health_resp2"
        hrr2.mkdir()
        for r_ in (_row("t0", "screen", None, 0.9, {"a": 0.1, "b": 0.5}), _row("t1", "screen", None, 0.9, {"a": 0.2, "b": 0.5}),
                   _row("t2", "screen", None, 0.7, {"a": 0.3, "b": 0.5}),
                   _row("x0", "final", None, 2.0, {"a": 0.1, "b": 0.5}, fid="fine"),      # held-out: other cases
                   _row("x1", "final", None, 2.0, {"a": 0.3, "b": 0.5}, fid="fine"),
                   _row("v0", CHECK_PHASE, None, 4.0, {"a": 0.1, "b": 0.5}, fid="fine@validation"),   # role checks
                   _row("v1", CHECK_PHASE, None, 4.0, {"a": 0.2, "b": 0.5}, fid="fine@validation"),
                   _row("d0", "confirm", None, 3.0, {"a": 0.3, "b": 0.5}, fid="dup"),   # one set: equal to 1e-13
                   _row("d1", "confirm", None, 3.0, {"a": 0.3 + 1e-13, "b": 0.5}, fid="dup"),
                   dict(_row("y0", "screen", None, 5.0, {"a": 0.1, "b": 0.5}, fid="mid"), feasible=False),   # infeasible
                   dict(_row("y1", "screen", None, 5.0, {"a": 0.2, "b": 0.5}, fid="mid"), feasible=False)):
            db_append(hrr2 / "results_db.jsonl", r_)
        h13 = campaign_health(hrr2, contract=hc2)
        check("a partial tie (two of three points equal: a parameter can be non-identifiable) -> RESPONSE PASS; held-out, "
              "role-check and infeasible rows are not judged; parameters equal to 1e-13 are one set",
              _resp(h13)["status"] == "PASS" and _resp(h13)["detail"] == "the objective changes with the parameters at "
              "coarse (3 parameter sets, 2 distinct objectives)" and not h13["halt"], h13)
        import time as _tm_
        hrr5 = root / "health_resp5"
        hrr5.mkdir()
        with (hrr5 / "results_db.jsonl").open("w") as f_:                 # 4000 rows, written in one go
            for i_ in range(4000):
                f_.write(json.dumps(_row(f"q{i_}", "screen", None, 1.0 + (i_ % 7) * 1e-3,
                                         {"a": i_ * 1e-4, "b": 0.5})) + "\n")
        _t0 = _tm_.time()
        h20 = campaign_health(hrr5, contract=hc2)
        _dt20 = _tm_.time() - _t0
        check("HEALTHRESPONSE stays linear: 4000 rows judged in well under the 6 s the pairwise version took",
              _resp(h20)["status"] == "PASS" and "coarse (4000 parameter sets, 7 distinct objectives)" in _resp(h20)["detail"]
              and _dt20 < 3.0, (_dt20, _resp(h20)))

        # progress.log (spec §1): one line per finished piece of a long library command, in the agents' format
        pg_ = root / "progress_t"
        pg_.mkdir()
        check("not a study and no progress.log: nothing is written",
              append_progress(pg_, "w", "p", "r") is None and not (pg_ / PROGRESS_FILE).exists())
        (pg_ / "STATE.json").write_text("{}")
        _jid0 = os.environ.pop("SLURM_JOB_ID", None)
        try:
            _ln1 = append_progress(pg_, "tuning_lib drive", "generation 3", "done: 12 run | 12\nfeasible", "phases/x.json")
            os.environ["SLURM_JOB_ID"] = "98765"
            _ln2 = append_progress(pg_, "campaign_lib run_generation", "batch 3", "harvested")
        finally:
            os.environ.pop("SLURM_JOB_ID", None)
            if _jid0 is not None:
                os.environ["SLURM_JOB_ID"] = _jid0
        _pgl = (pg_ / PROGRESS_FILE).read_text().splitlines()
        _pf = _pgl[0].split(" | ") if _pgl else []
        check("a study gets progress.log lines: <UTC time> | who | - | piece | result | ref ('|' and newlines folded)",
              len(_pgl) == 2 and len(_pf) == 6 and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", _pf[0]) is not None
              and _pf[1:] == ["tuning_lib drive", "-", "generation 3", "done: 12 run / 12 feasible", "phases/x.json"]
              and _ln1 == _pgl[0], _pgl)
        check("inside a Slurm job the reference names the job ($SLURM_JOB_ID)", _ln2 == _pgl[1]
              and _pgl[1].endswith(" | campaign_lib run_generation | - | batch 3 | harvested | job 98765"), _pgl)
        pg3_ = root / "progress_t3"
        (pg3_ / PROGRESS_FILE).mkdir(parents=True)              # unwritable: a folder where the file should be
        (pg3_ / "run_manifest.json").write_text("{}")
        check("an unwritable progress.log never raises (the command carries on)", append_progress(pg3_, "w", "p", "r") is None)
        ar_ = root / "approvals"
        ar_.mkdir()
        (ar_ / "run_manifest.json").write_text(json.dumps({"plan": {"team": {"approvals": [
            {"id": "A1", "point": "before the campaign", "owner": "@pi", "before_step": "SCREEN"}]}}}))
        check("record_approval refuses an id the plan does not name",
              raises(lambda: record_approval(ar_, "A9", by="lead", link="https://x.org/1")))
        check("record_approval needs a URL, not a word", raises(lambda: record_approval(ar_, "A1", by="lead", link="yes")))
        check("record_approval takes exactly one of link and skipped", raises(lambda: record_approval(ar_, "A1", by="lead")))
        record_approval(ar_, "A1", by="lead", link="https://github.com/o/r/issues/2#issuecomment-9")
        _ap = json.loads((ar_ / APPROVALS_FILE).read_text())
        check("the go-ahead is recorded outside the manifest", _ap["approvals"][0]["id"] == "A1"
              and _ap["approvals"][0]["link"].startswith("https://"), _ap)
        check("a recorded approval is not rewritten", raises(lambda: record_approval(ar_, "A1", by="lead", skipped="x")))
        check("a misspelt class is refused as a likely misspelling",
              raises(lambda: write_handoff_request(ar_, "h-001", frm="lead", to_identity_class="parameter_tunning_agent",
                                                   question="q", inputs={"x": 1}, deliverable="d", kind="advice")))
        check("a CFD sub-agent is not a handoff target",
              raises(lambda: write_handoff_request(ar_, "h-001", frm="lead", to_identity_class="cfd_worker",
                                                   question="q", inputs={"x": 1}, deliverable="d", kind="advice")))

    # case roles: train fits, validation chooses and may stop, guardrail must not regress, test is scored once
        _suite = [{"id": "a", "role": "train", "validated_by": "g", "reference": {"q": 1}},
                  {"id": "b", "role": "validation", "validated_by": "g", "reference": {"q": 1}},
                  {"id": "c", "role": "guardrail", "validated_by": "g", "reference": {"q": 1}}]
        check("validation and guardrail roles are accepted and kept out of the training cases",
              [x["id"] for x in validate_suite(_suite, ["q"], require_paths=False)] == ["a"]
              and [x["id"] for x in validate_suite(_suite, ["q"], roles=("validation",), require_paths=False)] == ["b"])
        vc = {"optimizer": {"screen_fidelity": "coarse", "target_fidelity": "fine"},
              "parameters": {"a": {"nominal": 0.5, "bounds": [0.0, 1.0]}, "b": {"nominal": 0.5, "bounds": [0.0, 1.0]}},
              "validation": {"roles": ["validation", "guardrail"], "select": True, "guardrail_tol_frac": 0.0},
              "stop_rules": [{"id": "VS", "type": "validation_stall", "window": 2, "min_rel_improvement": 0.01}]}
        P_ = lambda a_: {"a": a_, "b": 0.5}  # noqa: E731
        vrows_ = [_row("c1", "confirm_periodic", None, 0.80, P_(0.3), fid="fine"),
                  _row("c2", "confirm_periodic", None, 0.70, P_(0.6), fid="fine"),
                  _row("validation_nominal", "validation", None, 1.00, P_(0.5), fid="fine@validation"),
                  _row("guardrail_nominal", "validation", None, 0.50, P_(0.5), fid="fine@guardrail"),
                  _row("validation_x1", "validation", None, 0.90, P_(0.3), fid="fine@validation"),
                  _row("guardrail_x1", "validation", None, 0.49, P_(0.3), fid="fine@guardrail"),
                  _row("validation_x2", "validation", None, 0.95, P_(0.6), fid="fine@validation"),
                  _row("guardrail_x2", "validation", None, 0.40, P_(0.6), fid="fine@guardrail")]
        vs_ = validation_selection(vrows_, vc)
        check("validation chooses: the training best (c2, 0.70) loses to the better validation score (c1, 0.90 < 0.95)",
              vs_["status"] == "chosen" and vs_["chosen"]["eval_id"] == "c1" and vs_["chosen"]["validation"] == 0.90, vs_)
        vs_b = validation_selection([dict(r, objective=0.60) if r["eval_id"] == "guardrail_x1" else r for r in vrows_], vc)
        check("a guardrail regression excludes the point (c1: 0.60 > nominal 0.50), so c2 is chosen",
              vs_b["chosen"]["eval_id"] == "c2" and any(x["breach"] for x in vs_b["candidates"]), vs_b)
        vrows_c = [dict(r, objective=0.9) if r["eval_id"] in ("guardrail_x1", "guardrail_x2") else r for r in vrows_]
        check("every point breaching a guardrail chooses nothing until the owner accepts it",
              validation_selection(vrows_c, vc)["status"] == "all_breach"
              and validation_selection(vrows_c, vc, accept_breach=True)["chosen"]["eval_id"] == "c1")
        check("validation and guardrail rows never compete as the training best (guardrail_x2 0.40 < c2 0.70)",
              incumbent(vrows_, None)["eval_id"] == "c2" and incumbent(vrows_, "fine")["eval_id"] == "c2")
        _vs_rule = lambda rows_: [d for d in stop_check(vc, rows_, state={})["checked"] if d["id"] == "VS"][0]  # noqa: E731
        check("validation_stall fires when the validation score stops improving (0.90, 0.95, 0.905)",
              _vs_rule(vrows_ + [_row("validation_x3", "validation", None, 0.905, P_(0.7), fid="fine@validation")])["fired"])
        check("... and not while it still improves (0.90, 0.95, 0.80)",
              not _vs_rule(vrows_ + [_row("validation_x4", "validation", None, 0.80, P_(0.8), fid="fine@validation")])["fired"])
        hr8 = root / "health8"
        hr8.mkdir()
        for r_ in [dict(r, objective=0.60) if r["eval_id"] == "guardrail_x2" else r for r in vrows_]:
            db_append(hr8 / "results_db.jsonl", r_)
        h11 = campaign_health(hr8, contract=vc)
        check("the latest checked point regressing on the guardrail cases -> GUARDRAIL WARN, not a halt",
              st_(h11)["HEALTHGUARDRAIL"] == "WARN" and not h11["halt"], h11)
        hr9 = root / "health9"
        hr9.mkdir()
        for r_ in ([dict(r, objective=0.60) if r["eval_id"] == "guardrail_x2" else r for r in vrows_
                    if r["eval_id"] != "guardrail_nominal"]
                   + [_row("guardrail_nominal_r1", "validation", None, 0.50, P_(0.5), fid="fine@guardrail")]):
            db_append(hr9 / "results_db.jsonl", r_)
        check("the reference is found by its parameters and is never the 'latest checked point' (a nominal re-run last)",
              st_(campaign_health(hr9, contract=vc))["HEALTHGUARDRAIL"] == "WARN")
        jrb = root / "judge_roles"
        (jrb / "contracts").mkdir(parents=True)
        for r_ in [dict(r, objective=0.9) if r["eval_id"] in ("guardrail_x1", "guardrail_x2") else r for r in vrows_]:
            db_append(jrb / "results_db.jsonl", r_)
        (jrb / "contracts" / "design.contract.json").write_text(json.dumps(vc))
        _jm = {"plan": {"mode": "E"},
               "campaign_result": {"best": {"eval_id": "c1", "fidelity": "fine", "objective": 0.80, "parameters": P_(0.3)},
                                   "selection": {"by": "validation", "accepted": True}, "results_db": "results_db.jsonl"}}
        (jrb / "run_manifest.json").write_text(json.dumps(_jm))
        _jd1 = {c_["name"]: c_ for c_ in judge_checks(jrb, report=None)["checks"]}
        _jm["campaign_result"]["selection"]["accepted"] = "https://x.org/c/1"
        (jrb / "run_manifest.json").write_text(json.dumps(_jm))
        _jd2 = {c_["name"]: c_ for c_ in judge_checks(jrb, report=None)["checks"]}
        jrc = root / "judge_plan_fid"
        (jrc / "contracts").mkdir(parents=True)
        for r_ in vrows_:
            db_append(jrc / "results_db.jsonl", r_)
        (jrc / "contracts" / "design.contract.json").write_text(json.dumps({k: v for k, v in vc.items() if k != "optimizer"}))
        (jrc / "run_manifest.json").write_text(json.dumps({"plan": {"mode": "E", "campaign": {"optimizer": vc["optimizer"]}},
            "campaign_result": {"best": {"eval_id": "c1", "fidelity": "fine", "objective": 0.80, "parameters": P_(0.3)},
                                "selection": {"by": "validation"}, "results_db": "results_db.jsonl"}}))
        _jd3 = {c_["name"]: c_ for c_ in judge_checks(jrc, report=None)["checks"]}
        jrd = root / "judge_list_contract"
        (jrd / "contracts").mkdir(parents=True)
        for r_ in vrows_:
            db_append(jrd / "results_db.jsonl", r_)
        (jrd / "contracts" / "design.contract.json").write_text("[1]")
        (jrd / "run_manifest.json").write_text(json.dumps({"plan": {"mode": "E", "campaign": vc},
            "campaign_result": {"best": {"eval_id": "c1", "fidelity": "fine", "objective": 0.80, "parameters": P_(0.3)},
                                "selection": {"by": "validation"}, "results_db": "results_db.jsonl"}}))
        _jd4 = {c_["name"]: c_ for c_ in judge_checks(jrd, report=None)["checks"]}
        check("a contract file that is a list is reported and the plan decides, never a crash",
              _jd4["contract"]["status"] == "FAIL" and _jd4["db_min"]["status"] == "PASS", (_jd4.get("contract"), _jd4.get("db_min")))
        check("a contract with no optimizer block: the judge takes the target fidelity from the plan, as the gate, and "
              "accepts the validation choice", _jd3["db_min"]["status"] == "PASS", _jd3.get("db_min"))
        check("the judge takes only a link as the owner's acceptance of a guardrail regression (true is none)",
              _jd1["db_min"]["status"] == "FAIL" and _jd2["db_min"]["status"] == "PASS", (_jd1.get("db_min"), _jd2.get("db_min")))
        check("a contract that names no guardrail role gets no guardrail health row",
              st_(campaign_health(hr9, contract=dict(vc, validation={"roles": ["validation"]})))["HEALTHGUARDRAIL"] == "N/A")
        vs_r = validation_selection([dict(r, eval_id="guardrail_nominal_r1") if r["eval_id"] == "guardrail_nominal" else r
                                     for r in vrows_], vc)
        check("the nominal reference is the row with the contract's nominal parameters, whatever its eval_id (a re-run)",
              vs_r["status"] == "chosen" and vs_r["chosen"]["eval_id"] == "c1", vs_r)
        vs_v1 = validation_selection([dict(r, objective=0.9) if r["eval_id"] in ("guardrail_x1", "guardrail_x2") else r
                                      for r in vrows_], dict(vc, validation={"roles": ["validation"]}))
        check("a validation-only contract ignores guardrail rows left in the DB", vs_v1["status"] == "chosen"
              and vs_v1["by"] == "validation" and vs_v1["chosen"]["eval_id"] == "c1", vs_v1)
        vs_g1 = validation_selection(vrows_, dict(vc, validation={"roles": ["guardrail"]}))
        check("a guardrail-only contract chooses the best training score among the points that keep the guardrail",
              vs_g1["status"] == "chosen" and vs_g1["by"] == "guardrail" and vs_g1["chosen"]["eval_id"] == "c2", vs_g1)
        check("a contract that names no role chooses nothing",
              validation_selection(vrows_, dict(vc, validation={}))["status"] == "no_candidate")
        vc1 = dict(vc, stop_rules=[{"id": "VS", "type": "validation_stall", "window": 1, "min_rel_improvement": 0.01}])
        _r_vs = [_row("validation_y0", "validation", None, 0.5, P_(0.9), fid="coarse@validation"),
                 _row("validation_y1", "validation", None, 0.9, P_(0.8), fid="fine@validation"),
                 _row("validation_y2", "validation", None, 0.6, P_(0.7), fid="fine@validation")]
        def _rg_stage(r_, e_, p_):
            d_ = Path(r_) / "runs" / e_
            d_.mkdir(parents=True, exist_ok=True)
            (d_ / "p.json").write_text(json.dumps(p_))
            return str(d_)
        vgr = root / "role_batch"
        vgr.mkdir()
        _vsc = {"validation_b0": 0.60, "validation_b1": 0.65, "validation_b2": 0.70}
        run_generation(vgr, None, [(e_, P_(0.1 + 0.1 * i)) for i, e_ in enumerate(_vsc)], fidelity="fine@validation",
                       stage_fn=_rg_stage, run_cmd="x", job_name="val", phase="validation", checkpoint_key="validation@t",
                       score_fn=lambda c_: {"objective": _vsc[Path(c_).name], "feasible": True, "status": "ok"},
                       submit_fn=lambda s: "5151", poll_fn=lambda j: {0: "COMPLETED", 1: "COMPLETED", 2: "COMPLETED"},
                       sleep_fn=lambda s: None)
        _vb1 = read_db(vgr / "results_db.jsonl")
        check("one real role-check batch (an array: job ids 5151_0, 5151_1, ...) is one check: a healthy first batch "
              "does not stall", _vb1[0]["job_id"] == "5151_0"
              and not _vs_rule([r for r in vrows_ if r["fidelity"] != "fine@validation"] + _vb1)["fired"])
        check("the nominal reference never counts as a check (a nominal scoring 0.1 does not stall 0.90 -> 0.80)",
              not _vs_rule([dict(r, objective=0.1) if r["eval_id"] == "validation_nominal" else r for r in vrows_]
                           + [_row("validation_x5", "validation", None, 0.80, P_(0.8), fid="fine@validation")])["fired"])
        check("validation_stall reads only the target fidelity's validation rows (a coarse 0.5 does not stall 0.9 -> 0.6)",
              not [d for d in stop_check(vc1, _r_vs, state={})["checked"] if d["id"] == "VS"][0]["fired"])
        _r_rr = [dict(_row(f"validation_q{i}", "validation", None, v_, P_(0.1 + 0.1 * i), fid="fine@validation"),
                      job_id=f"7054_{i}") for i, v_ in enumerate((0.90, 0.95, 0.97))]
        _r_rr.append(dict(_row("validation_q3_r1", "validation", None, 0.905, P_(0.4), fid="fine@validation"), job_id="7056_0"))
        check("a failed point's re-run belongs to its batch: one check, not two (window 1 does not stall)",
              not [d for d in stop_check(vc1, _r_rr, state={})["checked"] if d["id"] == "VS"][0]["fired"])

    # reference uncertainty, imported pieces, the Pareto front
        _ob = {"quantities": {"xr": {"reference": 6.0, "normalization": "uncertainty", "uncertainty": 0.1, "source": "exp"}},
               "aggregate": "mean", "failure_policy": {"mode": "skip"}}
        _ag = aggregate([{"task_id": "a", "status": "ok", "parameters": {}, "quantities": {"xr": 6.2}}], _ob)
        check("normalization 'uncertainty' reads the error in units of the reference's sigma (0.2 / 0.1 = 2)",
              abs(_ag["objective"] - 2.0) < 1e-12, _ag)
        check("... and refuses a quantity with no sigma", raises(lambda: aggregate(
            [{"task_id": "a", "status": "ok", "parameters": {}, "quantities": {"xr": 6.2}}],
            {**_ob, "quantities": {"xr": {"reference": 6.0, "normalization": "uncertainty", "source": "exp"}}})))
        check("the floor is 1 sigma in those units, sigma/|ref| for a reference-normalized quantity, unknown without sigma",
              reference_floor(_ob)["floor"] == 1.0
              and abs(reference_floor({"quantities": {"xr": {"reference": 6.0, "normalization": "reference",
                                                              "uncertainty": 0.12}}})["floor"] - 0.02) < 1e-12
              and reference_floor({"quantities": {"xr": {"reference": 6.0, "normalization": "reference"}}})["floor"] is None)
        _sf = {"quantities": {"q": {"normalization": "reference", "source": "s"}}, "aggregate": "rms"}
        _st = [{"id": "a", "role": "train", "reference": {"q": 1.0}, "reference_uncertainty": {"q": 0.1}},
               {"id": "b", "role": "train", "reference": {"q": 10.0}, "reference_uncertainty": {"q": 0.1}}]
        check("the floor combines a suite's cases as the objective does (rms and max of 0.1 and 0.01)",
              abs(reference_floor(_sf, _st)["floor"] - ((0.1 ** 2 + 0.01 ** 2) / 2) ** 0.5) < 1e-12
              and reference_floor(dict(_sf, aggregate="max"), _st)["floor"] == 0.1)
        check("... and an uncertainty-normalized quantity with no sigma has no floor",
              reference_floor({"quantities": {"xr": {"reference": 6.0, "normalization": "uncertainty"}}})["floor"] is None)
        ip = root / "imports"
        ip.mkdir()
        (ip / "stage_a.json").write_text('{"best": 1}')
        _P = {"a": 0.4, "b": 0.5}
        check("an import cannot take a name the library writes from DB rows",
              raises(lambda: import_piece(ip, "screen", source="x", kind="study", by="lead")))
        import_piece(ip, "stage_a", source="stages/a/run_manifest.json", kind="stage", by="lead",
                     files=[ip / "stage_a.json"], params=_P, values={"objective": 0.5})
        _im = json.loads((ip / "phases" / "stage_a_result.json").read_text())
        check("an import is recorded with its source, file hashes and parameters, unverified",
              _im["producer"] == "import" and _im["verified"] is None and len(_im["imported"]["files"][0]["sha256"]) == 64, _im)
        check("an imported file's path is kept relative to the study root", _im["imported"]["files"][0]["path"] == "stage_a.json", _im)
        check("an import is a record: it is not written twice",
              raises(lambda: import_piece(ip, "stage_a", source="x", kind="stage", by="lead")))
        db_append(ip / "results_db.jsonl", _row("chk_other", "import_check", None, 0.502, {"a": 0.9, "b": 0.5}))
        db_append(ip / "results_db.jsonl", _row("chk", "import_check", None, 0.502, _P))
        db_append(ip / "results_db.jsonl", _row("chk_far", "import_check", None, 50.0, _P))
        (ip / "r.log").write_text("reproduced\n")
        check("an import cannot take a held-out phase name, or one this study's DB already uses",
              raises(lambda: import_piece(ip, "baseline_check", source="x", kind="study", by="lead"))
              and raises(lambda: import_piece(ip, "import_check", source="x", kind="study", by="lead")))
        check("verify_import refuses a re-evaluation whose objective differs from the imported one (50 vs 0.5)",
              raises(lambda: verify_import(ip, "stage_a", by="lead", eval_id="chk_far")))
        check("verify_import refuses a row that evaluated other parameters",
              raises(lambda: verify_import(ip, "stage_a", by="lead", eval_id="chk_other")))
        check("verify_import refuses reproduced values that differ beyond the tolerance",
              raises(lambda: verify_import(ip, "stage_a", by="lead", reproduced={"objective": 0.6}, run_log="r.log")))
        _vi = verify_import(ip, "stage_a", by="lead", eval_id="chk")
        check("a re-evaluation here verifies the import", _vi["verified"]["eval_id"] == "chk"
              and _vi["verified"]["imported_objective"] == 0.5, _vi)
        import_piece(ip, "stage_b", source="doi:10.1/x", kind="published", by="lead", values={"objective": 0.5, "cd": 1.2})
        check("an import with no params cannot be verified by a row", raises(lambda: verify_import(ip, "stage_b", by="lead", eval_id="chk")))
        check("reproduced values must cover every value the import carries",
              raises(lambda: verify_import(ip, "stage_b", by="lead", reproduced={"objective": 0.5}, run_log="r.log")))
        check("... and need a run log that exists", raises(lambda: verify_import(
            ip, "stage_b", by="lead", reproduced={"objective": 0.5, "cd": 1.2}, run_log="missing.log")))
        _vb = verify_import(ip, "stage_b", by="lead", reproduced={"objective": 0.5, "cd": 1.2}, run_log="r.log")
        check("... and record the log's hash", len(_vb["verified"]["run_log_sha256"]) == 64, _vb)
        itr = root / "imports_trace"
        itr.mkdir()
        import_piece(itr, "prior", source="doi:10.1/y", kind="published", by="opt", params=_P)
        (itr / "trace.jsonl").write_text(json.dumps({"eval_id": "t1", "params": _P, "objective": 0.4, "feasible": True}) + "\n")
        check("an optimizer study verifies an import from its trace.jsonl",
              verify_import(itr, "prior", by="opt", eval_id="t1")["verified"]["source"] == "trace.jsonl")
        _oth = root / "other_study"
        _oth.mkdir()
        (_oth / "results_db.jsonl").write_text(json.dumps(_row("x9", "screen", None, 0.3, {"a": 0.4, "b": 0.5})) + "\n")
        import_piece(itr, "prior2", source="s", kind="study", by="opt", params={"a": 0.4}, values={"objective": 0.3})
        _cwd0 = os.getcwd()
        try:
            os.chdir(_oth)
            check("verify_import reads THIS study's files, never a results DB in the current directory",
                  raises(lambda: verify_import(itr, "prior2", by="opt", eval_id="x9")))
        finally:
            os.chdir(_cwd0)
        check("... and an explicit trace outside the study is refused",
              raises(lambda: verify_import(itr, "prior2", by="opt", eval_id="x9", trace=str(_oth / "results_db.jsonl"))))
        ito = root / "imports_opt"
        ito.mkdir()
        import_piece(ito, "prior", source="doi:10.1/y", kind="published", by="opt", params={"a": 0.4},
                     values={"objective": 0.3, "cd": 1.2})
        (ito / "opt_trace.jsonl").write_text(
            json.dumps({"eval_id": "t0", "params": {"a": 0.4, "c": 2.0}, "objective": 0.3, "feasible": True}) + "\n"
            + json.dumps({"eval_id": "t1", "params": {"a": 0.4, "c": 2.0}, "objective": 0.3, "feasible": True,
                          "objectives": {"cd": 1.5}}) + "\n"
            + json.dumps({"eval_id": "t2", "params": {"a": 0.4, "c": 2.0}, "objective": 0.3, "feasible": True,
                          "objectives": {"cd": 1.2}}) + "\n")
        check("an imported value the row does not show is refused (reproduce it instead)",
              raises(lambda: verify_import(ito, "prior", by="opt", eval_id="t0")))
        check("every imported value is compared, not only the objective (cd 1.5 vs 1.2)",
              raises(lambda: verify_import(ito, "prior", by="opt", eval_id="t1")))
        _vo = verify_import(ito, "prior", by="opt", eval_id="t2")["verified"]
        check("an optimizer's opt_trace.jsonl row with more parameters than the import (a later stage) verifies it",
              _vo["source"] == "opt_trace.jsonl" and _vo["compared"]["cd"] == [1.2, 1.2], _vo)
        check("imported values must be numbers",
              raises(lambda: import_piece(ito, "prior_s", source="x", kind="published", by="opt", values={"objective": "0.5"})))
        import_piece(ip, "stage_p", source="s", kind="stage", by="lead", files=["stage_a.json"])
        check("a relative imported file is taken from the study root, and recorded relative to it",
              json.loads((ip / "phases" / "stage_p_result.json").read_text())["imported"]["files"][0]["path"] == "stage_a.json")
        check("a later phase of the same name never overwrites an import",
              raises(lambda: write_phase_result(ip, "stage_p", {"producer": "cfd_worker"})))
        _pr = [dict(_row(f"p{i}", "optimize", 0, 1.0, {"a": 0.1 * i, "b": 0.5}), objectives={"f1": f1, "f2": f2})
               for i, (f1, f2) in enumerate(((1, 3), (2, 2), (3, 1), (2.5, 2.5), (0.5, 4)))]
        _pr.append(dict(_row("p9", "optimize", 0, None, {"a": 0.95, "b": 0.5}), feasible=False, status="failed",
                        objectives={"f1": 0.0, "f2": 0.0}))
        _pf = pareto_front(_pr, ["f1", "f2"])
        check("the Pareto front keeps the non-dominated feasible points (drops (2.5, 2.5) and the failed one)",
              [r["eval_id"] for r in _pf] == ["p4", "p0", "p1", "p2"], [r["eval_id"] for r in _pf])
        check("a front needs two named objectives", raises(lambda: pareto_front(_pr, ["f1"])))
        _pm = _pr[:3] + [dict(_row("v1", "validation", None, 0.1, {"a": 0.33, "b": 0.5}, fid="coarse"),
                              objectives={"f1": 0.01, "f2": 0.01}),
                         dict(_row("fin", "final", None, 0.1, {"a": 0.34, "b": 0.5}), objectives={"f1": 0.01, "f2": 0.01})]
        check("held-out and role-check rows never enter the front",
              [r["eval_id"] for r in pareto_front(_pm, ["f1", "f2"], fidelity="coarse")] == ["p0", "p1", "p2"])
        _pf2 = _pr[:3] + [dict(_row("p0f", "confirm", None, 5.0, {"a": 0.0, "b": 0.5}, fid="fine"),
                               objectives={"f1": 5.0, "f2": 5.0})]
        check("rows at several fidelities need fidelity= (a cheap number must not stand in for an expensive one)",
              raises(lambda: pareto_front(_pf2, ["f1", "f2"]))
              and [r["eval_id"] for r in pareto_front(_pf2, ["f1", "f2"], fidelity="fine")] == ["p0f"])
        check("a sense other than min or max is refused",
              raises(lambda: pareto_front(_pr, ["f1", "f2"], senses={"f2": "maximize"})))
        pgr = root / "pareto_rg"
        pgr.mkdir()

        def _p_stage(r_, e_, p_):
            d_ = Path(r_) / "runs" / e_
            d_.mkdir(parents=True, exist_ok=True)
            (d_ / "p.json").write_text(json.dumps(p_))
            return str(d_)

        def _p_score(c_):
            a_ = json.loads((Path(c_) / "p.json").read_text())["a"]
            if Path(c_).name.startswith("g1_"):
                return {"objective": None, "feasible": False, "status": "failed"}
            return {"objective": a_, "feasible": True, "status": "ok", "objectives": {"f1": a_, "f2": 1.0 - a_}}
        for g_, pts_ in ((0, [0.1, 0.2, 0.3]), (1, [0.2])):
            run_generation(pgr, g_, [(f"g{g_}_{i}", {"a": a_, "b": 0.5}) for i, a_ in enumerate(pts_)], fidelity="coarse",
                           stage_fn=_p_stage, run_cmd="x", job_name=f"p{g_}", score_fn=_p_score, submit_fn=lambda s: "77",
                           poll_fn=lambda j, n=len(pts_): {i: "COMPLETED" for i in range(n)}, sleep_fn=lambda s: None)
        _prg = read_db(pgr / "results_db.jsonl")
        check("a point whose real re-check failed (a harvested failure row carries no objectives) leaves the front",
              "objectives" not in _prg[-1] and sorted(r["params"]["a"] for r in pareto_front(_prg, ["f1", "f2"])) == [0.1, 0.3])
        check("a sense for an objective not on the front is refused (a misspelt name would minimize what should be maximized)",
              raises(lambda: pareto_front(_pr, ["f1", "f2"], senses={"Lift": "max"})))
        _pl = _pr + [dict(_row("p1r", "optimize", 1, None, {"a": 0.1, "b": 0.5}), feasible=False, status="failed",
                          objectives={"f1": 2, "f2": 2})]
        check("a point whose latest re-check failed leaves the front (and (2.5, 2.5) is no longer dominated)",
              [r["eval_id"] for r in pareto_front(_pl, ["f1", "f2"])] == ["p4", "p0", "p3", "p2"])
        _hd = root / "harvest_obj"
        _hd.mkdir()
        (_hd / "score.json").write_text(json.dumps({"objective": 1.5, "objectives": {"f1": 1.0, "f2": 2.0}}))
        check("a scorer's named objectives reach the harvested row", harvest_scores([_hd])[0].get("objectives") == {"f1": 1.0, "f2": 2.0})

    with tempfile.TemporaryDirectory() as _mtd:
        _mm = Path(_mtd) / "run_manifest.json"
        _mm.write_text(json.dumps({"plan": {"mode": "A"}, "models": {"sa_case1": {"converged": True}}}))
        _r1 = manifest_merge(_mm, {"models": {"sa_case2": {"converged": False}}, "mesh": {"cases": {"case2": {"production": "m2"}}}})
        _d1 = json.loads(_mm.read_text())
        check("a merged part keeps the other writers' keys (models.sa_case1 survives models.sa_case2)",
              _d1["models"] == {"sa_case1": {"converged": True}, "sa_case2": {"converged": False}}
              and _d1["plan"] == {"mode": "A"} and _r1["changed"] and _r1["overwritten"] == [])
        _r2 = manifest_merge(_mm, {"mesh": {"cases": {"case2": {"production": "m3"}}}})
        check("changing another value is reported as overwritten, by its dotted key",
              _r2["overwritten"] == ["mesh.cases.case2.production"])
        check("merging the same part again changes nothing", not manifest_merge(_mm, {"plan": {"mode": "A"}})["changed"])
        check("the lock is released after a merge", not (Path(_mtd) / "run_manifest.json.lock").exists())
        (Path(_mtd) / "run_manifest.json.lock").write_text("someone")
        check("a held lock makes the merge wait, then refuse (never a silent lost update)",
              raises(lambda: manifest_merge(_mm, {"x": 1}, wait_s=0.6)))
        os.utime(Path(_mtd) / "run_manifest.json.lock", (1, 1))
        check("a lock older than LOCK_STALE_S (a dead writer's) is taken over",
              manifest_merge(_mm, {"x": 1}, wait_s=0.6)["changed"] and json.loads(_mm.read_text())["x"] == 1)
        check("an empty part is refused", raises(lambda: manifest_merge(_mm, {})))
        manifest_merge(_mm, {"campaign_result": {"best": 1, "anchor_result": {"ok": True}}}, replace=("campaign_result",))
        check("a replaced block that is not there yet is written",
              json.loads(_mm.read_text())["campaign_result"] == {"best": 1, "anchor_result": {"ok": True}})
        manifest_merge(_mm, {"campaign_result": {"best": 2}}, replace=("campaign_result",))
        check("a replaced block drops the keys its writer no longer writes (no stale anchor_result)",
              json.loads(_mm.read_text())["campaign_result"] == {"best": 2})
        _new = Path(_mtd) / "sub" / "fresh_manifest.json"
        _new.parent.mkdir()
        check("a manifest that does not exist yet is created", manifest_merge(_new, {"plan": {}})["changed"] and _new.exists())

    with tempfile.TemporaryDirectory() as _ptd:
        _pm, _pc = Path(_ptd) / "run_manifest.json", Path(_ptd) / "contracts" / "design.contract.json"
        _pc.parent.mkdir()
        _rules = [{"id": "STOP-A", "type": "target_met", "fidelity": "production", "basis": "0.9 * baseline", "threshold": 0.0024},
                  {"id": "STOP-B", "type": "budget", "max_generations": 15}]
        _pc.write_text(json.dumps({"schema": 1, "producer": "T", "identity_class": "parameter_tuning_agent",
                                   "for_handoff": "h-002", "produced_at": "2026-11-04T00:00:00Z",
                                   "parameters": {"Cb1": {"nominal": 0.1355, "bounds": [0.095, 0.175], "source": "S"}},
                                   "objective": {"quantity": "Cf_RMSE", "normalization": "n", "reference": "r"},
                                   "stop_rules": _rules, "anchor": {"quantity": "Cf_RMSE", "expected": 0.0027, "tol_frac": 0.02},
                                   "failure_policy": "report best-found",
                                   "validation": {"roles": ["validation"], "select": True}}))
        _pm.write_text(json.dumps({"plan": {"mode": "E", "campaign": {
            "objective": {"quantities": {"Cf": {"reference": 1}}}, "budget": {"cost_per_eval_s": 60},
            "suite": {"cases": [{"id": "c1", "role": "train"}]}, "split": {"train": ["c1"], "test": ["c2"], "test_peek": False}}},
            "models": {"sa": {}}}))
        _pr = promote_contract(_pm, _pc)
        _pd = json.loads(_pm.read_text())
        _pcmp = _pd["plan"]["campaign"]
        check("promote_contract copies the contract's keys whole (stop rules with every key, the objective, the anchor)",
              _pcmp["stop_rules"] == _rules and _pcmp["objective"]["quantity"] == "Cf_RMSE"
              and _pcmp["anchor"]["expected"] == 0.0027 and _pcmp["failure_policy"] == "report best-found", _pcmp)
        check("promote_contract keeps the architect's suite and split, records the path and handoff, and drops the draft budget",
              _pcmp["suite"]["cases"][0]["id"] == "c1" and _pcmp["split"]["test"] == ["c2"]
              and _pcmp["contract"] == "contracts/design.contract.json" and _pcmp["for_handoff"] == "h-002"
              and "budget" not in _pcmp and _pr["dropped"] == ["budget"] and _pr["kept"] == ["split", "suite"]
              and _pr["beside_manifest"], _pr)
        check("promote_contract leaves the rest of the manifest alone and leaves the envelope in the contract",
              _pd["plan"]["mode"] == "E" and _pd["models"] == {"sa": {}}
              and not {"schema", "producer", "identity_class", "produced_at"} & set(_pcmp))
        check("promote_contract copies an optional contract block too (validation, which validation_stall needs)",
              _pcmp.get("validation") == {"roles": ["validation"], "select": True}, _pcmp)
        check("promoting the same contract again drops nothing", promote_contract(_pm, _pc)["dropped"] == [])
        _po = Path(_ptd) / "elsewhere.json"
        _po.write_text(_pc.read_text())
        check("a contract that is not the one beside the manifest is reported (plancheck compares that one)",
              promote_contract(_pm, _po)["beside_manifest"] is False)
        _psr = Path(_ptd) / "sr"
        (_psr / "contracts").mkdir(parents=True)
        (_psr / "contracts" / "design.contract.json").write_text(_pc.read_text())
        _pm2 = Path(_ptd) / "m2" / "run_manifest.json"
        _pm2.parent.mkdir()
        _pm2.write_text(json.dumps({"plan": {"environment": {"study_root": "../sr"}}}))
        check("with an existing plan.environment.study_root, its contract is the one plancheck compares",
              promote_contract(_pm2, _psr / "contracts" / "design.contract.json")["beside_manifest"]
              and not promote_contract(_pm2, _po)["beside_manifest"])
        _ps = Path(_ptd) / "study"
        _ps.mkdir()
        (_ps / "run_manifest.json").write_text(json.dumps({"plan": {}}))
        promote_contract(_ps / "run_manifest.json", Path(os.path.relpath(_po)))   # given relative to the cwd
        check("a contract outside the manifest's folder is recorded by its absolute path, never one relative to the cwd",
              json.loads((_ps / "run_manifest.json").read_text())["plan"]["campaign"]["contract"] == str(_po.resolve()))
        _pbad = Path(_ptd) / "bad.json"
        _pbad.write_text(json.dumps({"parameters": {"a": {}}}))
        check("a contract without stop_rules is refused", raises(lambda: promote_contract(_pm, _pbad)))
        _pbad.write_text("[1, 2]")
        check("a contract that is not a JSON object is refused", raises(lambda: promote_contract(_pm, _pbad)))
        check("a manifest that does not exist is refused (write the plan first)",
              raises(lambda: promote_contract(Path(_ptd) / "none.json", _pc)))

    total = passed + failed
    if failed:
        print(f"FAIL selftest: {failed} of {total} checks failed")
        return 1
    print(f"PASS selftest: campaign_lib agrees with all {total} known-answer cases")
    return 0


def _usage_rows(cmd):
    """The command-table rows of USAGE.md (beside this file) for one command: [(arguments, what it does)]; [] when no
    row names it, None when the card is not here (a copy staged on the cluster)."""
    try:
        text = Path(__file__).with_name("USAGE.md").read_text()
    except OSError:
        return None
    want = str(cmd).replace("_", "-")
    return [(m.group(1), m.group(2)) for m in re.finditer(r"(?m)^\| `([^`]+)` \| (.*) \|$", text)
            if m.group(1).split()[0].replace("_", "-") == want]


if __name__ == "__main__":
    if len(sys.argv) > 2 and any(a in ("-h", "--help") for a in sys.argv[2:]):
        # <command> --help: that command's row of the usage card
        _rows = _usage_rows(sys.argv[1])
        if _rows is None:
            print("USAGE.md is not beside this copy of campaign_lib.py: read it in the cfd-campaign-lib skill folder")
            sys.exit(0)
        if not _rows:
            print(f"ERROR: unknown command {sys.argv[1]!r} (see USAGE.md)", file=sys.stderr)
            sys.exit(2)
        for _c, _w in _rows:
            print(f"python3 campaign_lib.py {_c}\n  {_w}")
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(_selftest())
    if len(sys.argv) > 2 and sys.argv[1] in ("judge-checks", "judge_checks"):
        # python campaign_lib.py judge-checks <study_root> [--manifest run_manifest.json] [--report report.md]
        args = sys.argv[2:]
        kw = {}
        if "--manifest" in args:
            kw["manifest"] = args[args.index("--manifest") + 1]
        if "--report" in args:
            kw["report"] = args[args.index("--report") + 1]
        _doc = judge_checks(args[0], **kw)
        for _c in _doc["checks"]:
            print(f"  {_c['status']:4s} {_c['name']:16s} {_c['detail'][:110]}")
        print(f"judge_checks: {_doc['summary']}  floor={_doc['verdict_floor']}  inputs_sha256={_doc['inputs_sha256'][:12]}  -> {Path(args[0]) / 'verdicts' / JUDGE_CHECKS_FILE}")
        sys.exit(1 if _doc["verdict_floor"] == "FAIL" else 0)
    if len(sys.argv) > 2 and sys.argv[1] in ("design-review-check", "design_review_check"):
        # python campaign_lib.py design-review-check <study_root>  -> PASS (exit 0) | WARN absent (exit 3) | FAIL (exit 1)
        _st, _dt = design_review_problems(sys.argv[2])
        print(f"DESIGNREVIEW {_st}: {_dt}")
        sys.exit({"PASS": 0, "WARN": 3}.get(_st, 1))
    if len(sys.argv) > 3 and sys.argv[1] in ("resolve_env", "resolve-env"):
        # python campaign_lib.py resolve_env <study_root> <manifest.json>   (reads plan.environment)
        _m = json.loads(Path(sys.argv[3]).read_text())
        _ctr = ((_m.get("plan") or {}).get("environment") or {})
        try:
            _r = resolve_environment(sys.argv[2], _ctr)
        except CampaignError as e:
            print(f"ERROR: {e}"); sys.exit(2)
        print(f"interpreter {_r['interpreter']['version']} ({_r['interpreter']['path']})")
        if not _ctr.get("packages"):
            print("WARN nothing declared under plan.environment.packages: no package was probed")
        if Path(sys.argv[2]).resolve() != Path(sys.argv[3]).resolve().parent:
            print(f"WARN the gate reads environment_resolved.json beside the manifest ({Path(sys.argv[3]).resolve().parent}), "
                  f"not in {sys.argv[2]}: give the manifest's folder as <study_root>")
        for _b in ("provided_by_site", "installed", "unavailable"):
            for _x in _r[_b]:
                print(f"  {_b:<17} {_x.get('package')} {_x.get('version') or _x.get('reason','')}")
        sys.exit(1 if _r["unavailable"] else 0)
    if len(sys.argv) > 3 and sys.argv[1] in ("record_skill_read", "record-skill-read"):
        # python campaign_lib.py record_skill_read <study dir in your checkout> <listed SKILL.md path> --role <you> [--note x]
        _a = sys.argv[4:]
        _opt = lambda k: _a[_a.index(k) + 1] if k in _a and _a.index(k) + 1 < len(_a) else None
        _paths = []
        for _x in sys.argv[3:]:
            if _x.startswith("--"):
                break
            _paths.append(_x)
        _role = _opt("--role")
        if _role and _role not in KNOWN_READER_ROLES:
            print(f"WARNING: role {_role!r} is not one of {KNOWN_READER_ROLES} — a plan requirement written with the "
                  f"canonical id will not match it", file=sys.stderr)
        _d = record_skill_reads(sys.argv[2], _paths, role=_role, note=_opt("--note"))
        print(f"recorded {len(_d['read'])} skill read(s); latest: {_d['read'][-1]['name']} "
              f"{_d['read'][-1]['sha256'][:12]}")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] in ("skills_read", "skills-read"):
        _d = read_skills_read(sys.argv[2])
        print(json.dumps(_d, indent=1) if _d else "no skills_read.json")
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] in ("campaign-health", "campaign_health"):
        # python campaign_lib.py campaign-health <study_root> [--contract <design.contract.json>] [--json]
        #   -> exit 1 when a row FAILs (the driver ends its stretch on one), else 0
        _a = sys.argv[2:]
        _h = campaign_health(_a[0], contract=_a[_a.index("--contract") + 1] if "--contract" in _a else None)
        if "--json" in _a:
            print(json.dumps(_h))
        else:
            for _r in _h["rows"]:
                print(f"  {_r['status']:4s} {_r['id']:15s} {_r['detail'][:160]}")
            print(f"campaign_health: {len(_h['fail'])} FAIL, {len(_h['warn'])} WARN"
                  + (" -> fix the FAIL rows before more evaluations" if _h["halt"] else ""))
        sys.exit(1 if _h["halt"] else 0)
    if len(sys.argv) > 2 and sys.argv[1] in ("lockbox-record", "lockbox_record"):
        # python campaign_lib.py lockbox-record <study_root> --purpose "..." --by <who> --phase <phase> --cases a,b
        a = sys.argv[2:]
        def _opt(name, default=None):
            return a[a.index(name) + 1] if name in a else default
        doc = lockbox_record(a[0], _opt("--purpose", ""), (_opt("--cases", "") or "").split(",") if _opt("--cases") else [],
                             _opt("--by", ""), _opt("--phase", ""))
        print(f"lockbox: {len(doc['contacts'])} of {doc['max_contacts']} contacts used"); sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] in ("lockbox-extend", "lockbox_extend"):
        # python campaign_lib.py lockbox-extend <study_root> --link <the person's go-ahead> --by <who>
        a = sys.argv[2:]
        def _opt(name, default=None):
            return a[a.index(name) + 1] if name in a and a.index(name) + 1 < len(a) else default
        try:
            doc = lockbox_extend(a[0], link=_opt("--link"), by=_opt("--by"))
        except (CampaignError, OSError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(2)
        print(f"lockbox: budget {doc['max_contacts']} contacts ({len(doc['contacts'])} used); the go-ahead is recorded in "
              f"{LOCKBOX_FILE}: now lockbox-record the look"); sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] in ("lockbox-status", "lockbox_status"):
        doc = lockbox_read(sys.argv[2]); print(json.dumps(doc, indent=1) if doc else "no lockbox.json"); sys.exit(0)
    _RECORD_CMDS = ("advance-state", "handoff-request", "handoff-response", "handoff-consumed", "record-phase",
                    "phase-result", "require-phase", "lockbox-init", "record-approval", "lockbox-acknowledge",
                    "import-piece", "verify-import")

    def _json_arg(v):
        """A JSON argument given inline ('{...}') or as a file path."""
        v = str(v or "")
        return json.loads(v) if v.lstrip()[:1] in ("{", "[") else json.loads(Path(v).read_text())
    if len(sys.argv) > 3 and sys.argv[1] in ("manifest-merge", "manifest_merge"):
        # python campaign_lib.py manifest-merge <run_manifest.json> <part.json|'{...}'>  (locked; exit 2 on an error)
        try:
            _r = manifest_merge(sys.argv[2], _json_arg(sys.argv[3]))
        except (CampaignError, OSError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(2)
        print(f"merged into {_r['path']}" + ("" if _r["changed"] else " (no change)")
              + (f"; overwrote {', '.join(_r['overwritten'])}" if _r["overwritten"] else ""))
        sys.exit(0)
    if len(sys.argv) > 3 and sys.argv[1] in ("promote-contract", "promote_contract"):
        # python campaign_lib.py promote-contract <run_manifest.json> <design.contract.json>  (locked; exit 2 on an error)
        try:
            _r = promote_contract(sys.argv[2], sys.argv[3])
        except (CampaignError, OSError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(2)
        print(f"plan.campaign in {_r['path']} is the contract: {', '.join(_r['copied'])}"
              + (f"; kept your {', '.join(_r['kept'])}" if _r["kept"] else "")
              + (f"; dropped the earlier {', '.join(_r['dropped'])}" if _r["dropped"] else ""))
        if not _r["beside_manifest"]:
            print("WARN plancheck compares plan.campaign with contracts/design.contract.json under "
                  "plan.environment.study_root (else beside the manifest), and this contract is not that file")
        sys.exit(0)
    if len(sys.argv) > 3 and sys.argv[1] in _RECORD_CMDS:
        # Record writers stamped from the clock (USAGE.md lists the arguments). Errors print one line, exit 2.
        _a = sys.argv[4:]

        def _o(k):
            return _a[_a.index(k) + 1] if k in _a and _a.index(k) + 1 < len(_a) else None

        def _int(k):
            v = _o(k)
            return int(v) if v is not None else None

        def _list(k):   # every value after k up to the next --flag, space- or comma-separated
            if k not in _a:
                return []
            vals = []
            for t in _a[_a.index(k) + 1:]:
                if t.startswith("--"):
                    break
                vals += [x.strip() for x in t.split(",") if x.strip()]
            return vals
        try:
            cmd, root, arg = sys.argv[1], sys.argv[2], sys.argv[3]
            if cmd == "advance-state":
                before = read_state(root)
                d = advance_state(root, arg, by=_o("--by"), study_id=_o("--study-id"), generation=_int("--generation"),
                                  next_step=_o("--next"), note=_o("--note"),
                                  cost_usd=float(_o("--cost-usd")) if _o("--cost-usd") else None)
                kept = isinstance(before, dict) and before.get("entered_at") == d["entered_at"]
                print(f"STATE {d['state']} entered_at {d['entered_at']} by {d['entered_by']}"
                      + (" (same state: its time is kept)" if kept else ""))
            elif cmd == "handoff-request":
                if not _o("--inputs"):
                    raise CampaignError("--inputs <inputs.json> is required (the measured facts)")
                if _int("--from-issue") is None:
                    raise CampaignError("--from-issue <your issue number> is required: the helper's notice names it so the "
                                        "coadvisor can wake you on that issue")
                out = write_handoff_request(root, arg, frm=_o("--from"), to_identity_class=_o("--to"), question=_o("--question"),
                                            inputs=_json_arg(_o("--inputs")), deliverable=_o("--deliverable"),
                                            from_issue=_int("--from-issue"), tracking_issue=_int("--tracking-issue"),
                                            kind=_o("--kind") or "design")
                print(f"wrote {out}")
                print(push_hint(out, "the helper reads it on your pushed branch, not in your checkout; then give the "
                                     "coadvisor that branch and path"))
            elif cmd == "handoff-response":
                out = write_handoff_response(root, arg, by=_o("--by"), status=_o("--status") or "answered",
                                             contract=_o("--contract"), pr=_o("--pr"), note=_o("--note"),
                                             missing=_list("--missing") or None,
                                             manifest=_o("--manifest"),
                                             outputs=_list("--outputs") or None,
                                             kind=_o("--kind"), request_source=_o("--request-source"))
                _rd = json.loads(Path(out).read_text())
                _nc = len(_rd.get("skills_read") or [])
                print(f"wrote {out}" + (f" (carries {_nc} skill read(s) of yours to the requester)" if _nc else "")
                      + (f" (no request file here: answered from {_rd['request_source']})" if _rd.get("request_source") else "")
                      + (f"; kind {_rd['kind']} read from what you deliver: give --kind if the request asks for another"
                         if _rd.get("kind_inferred") else ""))
                print(push_hint(out, "the requester takes it from your pull request"))
            elif cmd == "handoff-consumed":
                _n0 = len((read_skills_read(root) or {}).get("read") or [])
                print(f"wrote {mark_handoff_consumed(root, arg, by=_o('--by'))}")
                _n1 = len((read_skills_read(root) or {}).get("read") or [])
                if _n1 > _n0:
                    print(f"added {_n1 - _n0} skill read(s) carried by the response to {SKILLS_READ_FILE}: "
                          f"upload it to STUDY_ROOT again")
            elif cmd == "record-phase":
                c = json.loads(Path(_o("--contract")).read_text()) if _o("--contract") else None
                ex = _json_arg(_o("--extra")) if _o("--extra") else None
                out = record_phase_from_db(root, arg, producer=_o("--producer"), db_path=_o("--db"),
                                           generation=_int("--generation"), contract=c, extra=ex)
                print(f"wrote {out}")
            elif cmd == "phase-result":    # a phase with no DB rows of its own, e.g. baseline: write_phase_result
                if not _o("--json"):
                    raise CampaignError("--json '<payload>' (inline or a file) is required; it needs \"producer\"")
                print(f"wrote {write_phase_result(root, arg, _json_arg(_o('--json')))}")
            elif cmd == "require-phase":   # exit 2 unless phases/<phase>_result.json exists
                require_phase(root, arg)
                print(f"phase {arg!r}: result file present")
            elif cmd == "lockbox-init":    # lockbox-init <study_root> <max_contacts> --test-cases a,b [--allowed-phases final]
                doc_p = lockbox_init(root, int(arg), test_cases=[t for t in (_o("--test-cases") or "").split(",") if t],
                                     allowed_phases=tuple(x for x in (_o("--allowed-phases") or "baseline_check,final").split(",") if x))
                print(f"wrote {doc_p}")
            elif cmd == "import-piece":   # import-piece <study_root> <phase> --kind K --source S --by B [--files a,b] [--params J] [--values J]
                print(f"wrote {import_piece(root, arg, source=_o('--source'), kind=_o('--kind'), by=_o('--by'), files=_list('--files'), params=_json_arg(_o('--params')) if _o('--params') else None, values=_json_arg(_o('--values')) if _o('--values') else None, summary=_o('--summary'))}")
            elif cmd == "verify-import":   # verify-import <study_root> <phase> --by B (--eval-id E [--trace T] | --reproduced J --run-log L) [--tol-frac x] [--abs-tol y]
                _d = verify_import(root, arg, by=_o("--by"), eval_id=_o("--eval-id"),
                                   reproduced=_json_arg(_o("--reproduced")) if _o("--reproduced") else None,
                                   run_log=_o("--run-log"), tol_frac=float(_o("--tol-frac") or 0.01),
                                   abs_tol=float(_o("--abs-tol") or 0.0), trace=_o("--trace"))
                print(f"verified {arg}: {_d['verified']}")
            elif cmd == "record-approval":   # record-approval <study_root> <id> (--link <url> | --skipped <why>) --by <you>
                print(f"wrote {record_approval(root, arg, by=_o('--by'), link=_o('--link'), skipped=_o('--skipped'))}")
            elif cmd == "lockbox-acknowledge":   # lockbox-acknowledge <study_root> <eval_id[,eval_id]> --link <url> --by <you>
                _d = lockbox_acknowledge(root, [x for x in arg.split(",") if x.strip()], link=_o("--link"), by=_o("--by"))
                print(f"recorded the user's acceptance ({len(_d['acknowledged'])} acknowledgement(s) in {LOCKBOX_FILE})")
        except (CampaignError, OSError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)
            sys.exit(2)
        sys.exit(0)
    if len(sys.argv) > 2 and sys.argv[1] == "read_db":
        for _r in read_db(sys.argv[2]):
            print(json.dumps(_r))
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] not in ("-h", "--help", "help"):
        # an unknown command (or a known one missing its arguments) must not pass silently as "done"
        _rows = _usage_rows(sys.argv[1])
        if _rows:
            _name = _rows[0][0].split()[0]
            print((f"ERROR: run it as {_name} (hyphens), with its arguments" if _name != sys.argv[1]
                   else f"ERROR: missing arguments for {sys.argv[1]}") + "; its usage:", file=sys.stderr)
            for _c, _w in _rows:
                print(f"  python3 campaign_lib.py {_c}", file=sys.stderr)
        else:
            print(f"ERROR: unknown command or missing arguments: {' '.join(sys.argv[1:4])!r} (see USAGE.md)", file=sys.stderr)
        sys.exit(2)
    print(__doc__)

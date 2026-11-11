#!/usr/bin/env python3
"""cfd-tuning-lib — the parameter_tuning specialist's search machinery as ONE tested library.

WHY THIS EXISTS
    On issue #216 the specialist wrote six ad-hoc scripts (gen_screen_design, analyze_screen,
    cmaes_propose, cmaes_update, two smoke tests). They worked, but every campaign would
    re-derive them, and two campaigns run with different loops are not comparable. This module
    is those scripts as one library with planted-answer tests, so that:

      * the parameter_tuning identity CONFIGURES it by writing contracts/design.contract.json
        (STUDY_RECORD_SPEC §6) and may run `screen` / `identify` itself;
      * the cfd_worker CALLS it once per generation (`ask` -> array job -> `tell`) and never
        writes optimizer code;
      * NO LLM sits inside any loop. Everything here is deterministic for a seed.

WHAT IT DOES NOT DO
    It never talks to the cluster and never stages cases: that is campaign_lib (staging, array
    script, harvest, results_db). It never defines "best" on its own: the incumbent is ALWAYS
    `campaign_lib.incumbent` over the whole results_db (screen rows included); the optimizer's
    internal best is bookkeeping for stall detection and nothing more.

CONVENTIONS
    parameters  : the contract form {name: {"nominal": x, "bounds": [lo, hi], ...}}, contract order
    rows        : results_db rows (STUDY_RECORD_SPEC §4): eval_id, phase, generation, fidelity,
                  params, objective, feasible, status ...  A failed case has objective null and
                  feasible false. The latest row per eval_id wins (resume may duplicate).
    xn          : a parameter vector normalized to [0, 1] per bound (CMA-ES) or [-1, 1]
                  (Hessian), so coefficients of different scale are comparable.

PENALTY FOR INFEASIBLE ROWS (documented contract)
    In `cmaes_tell` an infeasible row receives objective = 1.10 x (worst FEASIBLE objective in
    the same generation). Bad enough that CMA-ES steers away, bounded so it cannot flatten the
    landscape the way an extreme sentinel does (opt-objective-design §7, opt-constraints §2).
    A generation with NO feasible row is not fed to the optimizer at all; it is recorded and
    `stop_check` fires the feasibility_collapse rule.

THE UNDERDETERMINATION GUARD
    A full quadratic + pairwise-interaction model in m variables has 1 + 2m + m(m-1)/2
    coefficients. `identifiability` NEVER fits it with fewer feasible points than that count
    plus `min_points_per_param`; it reports status "underdetermined" with a recommendation
    instead of printing an eigendecomposition that is pure interpolation.

CLI (JSON in / JSON out, so a worker can call it from bash)
    python3 tuning_lib.py selftest
    python3 tuning_lib.py screen   --contract C.json [--out design.json]
    python3 tuning_lib.py identify --contract C.json --db results_db.jsonl [--out verdict.json]
    python3 tuning_lib.py ask      --contract C.json --db results_db.jsonl --state optimizer/cmaes_state.pkl [--verdict V.json] [--array-width 4] [--out cands.json]
    python3 tuning_lib.py tell     --contract C.json --db results_db.jsonl --state optimizer/cmaes_state.pkl [--baseline B.json] [--array-width 4]
    python3 tuning_lib.py stop     --contract C.json --db results_db.jsonl [--state optimizer/cmaes_state.pkl] [--baseline B.json]
    python3 tuning_lib.py bounds   --contract C.json --db results_db.jsonl
    python3 tuning_lib.py contract-check C.json [--baseline B.json]
"""

from __future__ import annotations

import argparse
import datetime as _dt
import importlib
import importlib.metadata
import importlib.util
import json
import math
import os
import pickle
import re
import subprocess
import sys
from pathlib import Path

__version__ = "1.0.0"
SCHEMA_VERSION = 1

PENALTY_FACTOR = 1.10              # infeasible row -> 1.10 x worst feasible objective of the generation
DEFAULT_SIGMA0 = 0.25              # initial step in normalized [0,1] space (opt-method-select §3)
RESTART_SIGMA_FACTOR = 1.5
RESTART_POPSIZE_FACTOR = 1.5
MAX_SIGMA0 = 0.5
FLAT_FRAC = 0.01                   # mu* <= 1% of the largest mu*  => NOT IDENTIFIABLE
FLAT_EIG_FRAC = 0.01               # |lambda_min| < 1% of |lambda_max| => flat joint direction
DIRECTION_COMPONENT_MIN = 0.15     # eigenvector components below this are not reported
FIT_MISFIT_FACTOR = 3.0            # identify-local: a fit missing its points or centre by > 3 x delta gives no ranges
                                   # (delta and a sound fit's residual both estimate the noise: 1 x would fail half of them)
FIT_NOISE_FACTOR = 10.0            # ... 10 x when delta is the spread of only 2 evaluations (1 in 6 of those is under a
                                   # third of the noise); a misfit within 10 x delta is more likely noise than shape
NOT_IDENTIFIABLE = "NOT IDENTIFIABLE (fix at literature value)"
STOP_RULE_TYPES = ("target_met", "budget", "stall", "feasibility_collapse", "validation_stall")
STOP_PRECEDENCE = {"target_met": 0, "feasibility_collapse": 1, "budget": 2, "stall": 3, "validation_stall": 4}
DEFAULT_LIBRARY_CALLS = ["tuning_lib.screen_design", "tuning_lib.identifiability", "tuning_lib.cmaes_ask",
                         "tuning_lib.cmaes_tell", "tuning_lib.stop_check", "tuning_lib.bound_report"]
CONTRACT_REQUIRED = ("schema", "producer", "identity_class", "for_handoff", "produced_at", "parameters",
                     "frozen", "objective", "screen", "optimizer", "stop_rules", "anchor",
                     "bounds_protocol", "confirmation", "failure_policy", "library_calls")


class TuningError(RuntimeError):
    """A design is incomplete, inconsistent or statistically unsupported. Never silently defaulted."""


# ============================================================================ dependencies (lazy)
_DEPS: dict = {}
_PIP_TRIED = False
_DEP_SPECS = (("numpy", "numpy"), ("SALib", "SALib"), ("scipy", "scipy"), ("cma", "cma"))


def _try_import_deps():
    missing = []
    importlib.invalidate_caches()
    for pip_name, mod_name in _DEP_SPECS:
        if mod_name in _DEPS:
            continue
        try:
            _DEPS[mod_name] = importlib.import_module(mod_name)
        except ImportError:
            missing.append(pip_name)
    return missing


def ensure_deps(install=True):
    """Import numpy, SALib, scipy, cma. On ImportError run `python -m pip install --quiet SALib scipy cma`
    ONCE and re-import; otherwise raise a TuningError naming the missing package(s)."""
    global _PIP_TRIED
    missing = _try_import_deps()
    if missing and install and not _PIP_TRIED:
        _PIP_TRIED = True
        sys.stderr.write(f"[tuning_lib] installing missing package(s) {missing}: "
                         f"{sys.executable} -m pip install --quiet SALib scipy cma\n")
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "SALib", "scipy", "cma"], check=False)
        missing = _try_import_deps()
    if missing:
        raise TuningError(f"missing Python package(s) {missing}; install with: "
                          f"{sys.executable} -m pip install SALib scipy cma")
    return _DEPS


def _np():
    return ensure_deps()["numpy"]


def dep_versions():
    d = ensure_deps()
    try:
        salib_v = importlib.metadata.version("SALib")   # SALib has no __version__ attribute
    except Exception:  # pragma: no cover
        salib_v = "unknown"
    return {"tuning_lib": __version__, "numpy": d["numpy"].__version__, "scipy": d["scipy"].__version__,
            "SALib": salib_v, "cma": d["cma"].__version__}


# ============================================================================ campaign_lib bridge
_CL = None
_CL_SEARCHED = False
_CL_WARNED = False


def _campaign_lib():
    """Locate the installed campaign_lib (import path, $CAMPAIGN_LIB, sibling skill dir, same dir). None if absent."""
    global _CL, _CL_SEARCHED
    if _CL_SEARCHED:
        return _CL
    _CL_SEARCHED = True
    try:
        _CL = importlib.import_module("campaign_lib")
        return _CL
    except ImportError:
        pass
    here = Path(__file__).resolve().parent
    candidates = []
    env = os.environ.get("CAMPAIGN_LIB")
    if env:
        p = Path(env)
        candidates.append(p / "campaign_lib.py" if p.is_dir() else p)
    candidates += [here.parent / "cfd-campaign-lib" / "campaign_lib.py",            # installed: sibling skills
                   here.parent.parent / "cfd-campaign-lib" / "campaign_lib.py",     # source tree: _common/cfd/ -> _common/
                   here / "campaign_lib.py"]
    for c in candidates:
        if c.is_file():
            spec = importlib.util.spec_from_file_location("campaign_lib", str(c))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            sys.modules.setdefault("campaign_lib", mod)
            _CL = mod
            return _CL
    return None


def _warn_no_cl(what):
    global _CL_WARNED
    if not _CL_WARNED:
        _CL_WARNED = True
        sys.stderr.write(f"[tuning_lib] campaign_lib not found; using built-in fallback for {what} "
                         f"(set $CAMPAIGN_LIB to the installed campaign_lib.py)\n")


def db_rows(path):
    """All rows of a results_db.jsonl via campaign_lib.read_db (fallback: plain JSONL read)."""
    cl = _campaign_lib()
    if cl is not None and hasattr(cl, "read_db"):
        return cl.read_db(path)
    _warn_no_cl("read_db")
    p = Path(path)
    if not p.is_file():
        return []
    return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]


def db_append(path, row):
    """Append one row via campaign_lib.db_append (or campaign_lib.record); fallback: JSONL append."""
    cl = _campaign_lib()
    if cl is not None:
        if hasattr(cl, "db_append"):
            return cl.db_append(path, row)
        if hasattr(cl, "record"):
            return cl.record(path, row)
    _warn_no_cl("db_append")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return str(p)


def _is_feasible(row):
    if not row.get("feasible", False):
        return False
    obj = row.get("objective")
    if obj is None or isinstance(obj, bool):
        return False
    try:
        return math.isfinite(float(obj))
    except (TypeError, ValueError):
        return False


def _latest_rows(rows):
    """eval_id -> row, the LAST occurrence wins (a resumed generation may re-record a case)."""
    if isinstance(rows, (str, Path)):
        rows = db_rows(rows)
    out = {}
    for r in rows:
        eid = r.get("eval_id")
        if eid is None:
            raise TuningError(f"results_db row without eval_id: {r!r}")
        out[eid] = r
    return out


_LOCKBOX_PHASES = ("final", "aposteriori", "baseline_check")   # held-out scores: never a candidate for "best"


def incumbent(rows, fidelity=None):
    """The feasible row with the minimum objective at `fidelity` (None = any). campaign_lib.incumbent when present.
    THERE IS NO OTHER DEFINITION OF 'BEST' (STUDY_RECORD_SPEC §4)."""
    if isinstance(rows, (str, Path)):
        rows = db_rows(rows)
    cl = _campaign_lib()
    if cl is not None and hasattr(cl, "incumbent"):
        try:
            return cl.incumbent(rows, fidelity)
        except TypeError:
            pass
    best = None
    gone = {str(x) for r in rows if isinstance(r.get("supersedes"), list) for x in r["supersedes"]}
    for r in _latest_rows(rows).values():
        if fidelity is not None and r.get("fidelity") != fidelity:
            continue
        if not _is_feasible(r) or r.get("phase") in _LOCKBOX_PHASES or r.get("eval_id") in gone:
            continue
        if best is None or float(r["objective"]) < float(best["objective"]):
            best = r
    return best


def _row_summary(row):
    if row is None:
        return None
    return {"eval_id": row.get("eval_id"), "objective": row.get("objective"), "fidelity": row.get("fidelity"),
            "phase": row.get("phase"), "generation": row.get("generation")}


# ============================================================================ parameters
def _param_table(parameters):
    """Contract-form parameters -> (names, nominal, lb, ub) in contract order, validated."""
    if not isinstance(parameters, dict) or not parameters:
        raise TuningError("parameters must be a non-empty mapping {name: {nominal, bounds}}")
    names, nom, lb, ub = [], [], [], []
    for n, spec in parameters.items():
        if not isinstance(spec, dict) or "bounds" not in spec:
            raise TuningError(f"parameter {n!r} needs {{'nominal': x, 'bounds': [lo, hi]}}")
        b = spec["bounds"]
        if not (isinstance(b, (list, tuple)) and len(b) == 2):
            raise TuningError(f"parameter {n!r}: bounds must be [lo, hi]")
        lo, hi = float(b[0]), float(b[1])
        if not lo < hi:
            raise TuningError(f"parameter {n!r}: bounds [{lo}, {hi}] need lo < hi")
        if spec.get("nominal") is None:
            raise TuningError(f"parameter {n!r}: nominal is required")
        x = float(spec["nominal"])
        if not lo <= x <= hi:
            raise TuningError(f"parameter {n!r}: nominal {x} outside bounds [{lo}, {hi}]")
        names.append(n)
        nom.append(x)
        lb.append(lo)
        ub.append(hi)
    return names, nom, lb, ub


def _xvec(row, names, np):
    try:
        return np.array([float(row["params"][n]) for n in names])
    except KeyError as e:
        raise TuningError(f"row {row.get('eval_id')!r} lacks parameter {e.args[0]!r}") from None


# ============================================================================ screen design
def screen_design(parameters, n_morris_traj, n_lhs, seed, levels=4, id_prefix=""):
    """Morris trajectories (SALib) + Latin hypercube (scipy.stats.qmc) + the nominal anchor point.

    Returns a list of {eval_id, phase, source, params, ...}: "anchor_nominal" first, then
    "screen_morris_NN" (n_morris_traj*(k+1) points, trajectory-ordered) and "screen_lhs_NN".
    Deterministic for a seed. Morris trajectory membership is in "trajectory".
    """
    deps = ensure_deps()
    np = deps["numpy"]
    from SALib.sample import morris as morris_sample
    from scipy.stats import qmc

    names, nominal, lb, ub = _param_table(parameters)
    k = len(names)
    n_morris_traj, n_lhs, levels = int(n_morris_traj), int(n_lhs), int(levels)
    if n_morris_traj < 0 or n_lhs < 0:
        raise TuningError("n_morris_traj and n_lhs must be >= 0")
    if levels < 2:
        raise TuningError("levels must be >= 2")
    lb_a, ub_a = np.array(lb), np.array(ub)

    out = [{"eval_id": f"{_id_prefix(id_prefix)}anchor_nominal", "phase": "anchor", "source": "nominal",
            "params": {n: float(v) for n, v in zip(names, nominal)}}]
    if n_morris_traj:
        problem = {"num_vars": k, "names": names, "bounds": [[l, u] for l, u in zip(lb, ub)]}
        X = morris_sample.sample(problem, N=n_morris_traj, num_levels=levels, seed=int(seed))
        if X.shape != (n_morris_traj * (k + 1), k):
            raise TuningError(f"SALib returned a Morris design of shape {X.shape}, expected {(n_morris_traj*(k+1), k)}")
        for i, row in enumerate(X):
            out.append({"eval_id": f"{_id_prefix(id_prefix)}screen_morris_{i:02d}", "phase": "screen", "source": "morris",
                        "trajectory": i // (k + 1),
                        "params": {n: float(v) for n, v in zip(names, np.clip(row, lb_a, ub_a))}})
    if n_lhs:
        unit = qmc.LatinHypercube(d=k, seed=int(seed)).random(n=n_lhs)
        X = lb_a + unit * (ub_a - lb_a)
        for i, row in enumerate(X):
            out.append({"eval_id": f"{_id_prefix(id_prefix)}screen_lhs_{i:02d}", "phase": "screen", "source": "lhs",
                        "params": {n: float(v) for n, v in zip(names, row)}})
    return out


def _id_prefix(p):
    """'' or '<p>_' for a re-screen's point names (screen --id-prefix): letters and digits only."""
    p = str(p or "").strip().rstrip("_")
    if p and not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", p):
        raise TuningError(f"--id-prefix {p!r}: letters and digits only (e.g. s2)")
    return f"{p}_" if p else ""


_PREFIXED_SCREEN = re.compile(r"^[A-Za-z][A-Za-z0-9]*_(screen_(morris|lhs)_\d+|anchor_nominal)$")
_SCREEN_ID = re.compile(r"^(?:[A-Za-z][A-Za-z0-9]*_)?(screen_(morris|lhs)_\d+|anchor_nominal)$")   # a screen's point, re-screens' too


def screen_rows(rows, id_prefix=""):
    """The rows of ONE screen for identifiability: with a prefix, that re-screen's points (its own anchor included);
    without one, every row except the prefixed re-screens', so two screens of one study never mix in the Morris count."""
    pre = _id_prefix(id_prefix)
    if pre:
        return [r for r in rows if str(r.get("eval_id", "")).startswith(pre)]
    return [r for r in rows if not _PREFIXED_SCREEN.match(str(r.get("eval_id", "")))]


# ============================================================================ identifiability
def identifiability(rows, parameters, active_frac=0.10, min_points_per_param=5, levels=4,
                    noise_floor=None, flat_frac=FLAT_FRAC):
    """Morris elementary effects (individual) + local-quadratic Hessian eigenstructure (joint).

    rows: results_db rows of the screen (anchor + screen_morris_* + screen_lhs_*). Morris rows are
    identified by the `morris_NN` suffix and ordered by NN; a trajectory containing an infeasible
    point is dropped WHOLE from the Morris indices (SALib would propagate NaN into every mu*).
    The joint fit pools EVERY feasible row passed in, in normalized [-1,1] coordinates, restricted to
    the Morris-active set (mu* > active_frac x max mu*), and is guarded against underdetermination:
    it needs n_params + min_points_per_param feasible points and a full-rank design matrix.

    Returns the identifiability_verdict.json shape (see STUDY_RECORD_SPEC §8 IDENTCLAIM):
    morris{name: mu_star, sigma, ratio, verdict}, fixed_not_identifiable, joint_identifiability{
    active_vars_modelled, n_params_in_quadratic_model, n_feasible_points_used, condition_number,
    flattest_direction_if_near_zero, status, recommendation}, jointly_modelled_count.
    """
    deps = ensure_deps()
    np = deps["numpy"]
    from SALib.analyze import morris as morris_analyze

    names, nominal, lb, ub = _param_table(parameters)
    k = len(names)
    lb_a, ub_a = np.array(lb), np.array(ub)
    latest = _latest_rows(rows)
    if not latest:
        raise TuningError("identifiability needs results_db rows; none given")

    # ---- 1. Morris ------------------------------------------------------------------------
    morris_rows = []
    for r in latest.values():
        m = re.search(r"morris_(\d+)$", str(r["eval_id"]))
        if m:
            morris_rows.append((int(m.group(1)), r))
    morris_rows.sort(key=lambda t: t[0])
    n_lhs = sum(1 for r in latest.values() if re.search(r"lhs_(\d+)$", str(r["eval_id"])))
    traj_len = k + 1
    n_morris = len(morris_rows)
    if n_morris and [i for i, _ in morris_rows] != list(range(n_morris)):
        raise TuningError("Morris eval_ids are not contiguous 0..N-1; every designed point must be in the DB "
                          "(a failed one with feasible=false, objective=null)")
    if n_morris % traj_len:
        raise TuningError(f"{n_morris} Morris rows is not a whole number of trajectories of length {traj_len}")
    n_traj = n_morris // traj_len
    feas = np.array([_is_feasible(r) for _, r in morris_rows], dtype=bool)
    good = [t for t in range(n_traj) if feas[t * traj_len:(t + 1) * traj_len].all()]
    dropped = [t for t in range(n_traj) if t not in good]

    morris_out, mu, morris_status = {}, None, "not_run"
    if n_traj == 0:
        morris_status = "no_morris_rows"
    elif len(good) < 2:
        morris_status = f"insufficient ({len(good)} clean trajectories; need >= 2)"
    else:
        keep = np.concatenate([np.arange(t * traj_len, (t + 1) * traj_len) for t in good])
        X = np.array([_xvec(r, names, np) for _, r in morris_rows])[keep]
        Y = np.array([float(r["objective"]) if _is_feasible(r) else np.nan for _, r in morris_rows])[keep]
        problem = {"num_vars": k, "names": names, "bounds": [[l, u] for l, u in zip(lb, ub)]}
        Si = morris_analyze.analyze(problem, X, Y, num_levels=int(levels), print_to_console=False, seed=0)
        mu = np.nan_to_num(np.array(Si["mu_star"], dtype=float))
        sg = np.nan_to_num(np.array(Si["sigma"], dtype=float))
        mu_max = float(mu.max()) if mu.size else 0.0
        flat_thr = max(flat_frac * mu_max, float(noise_floor or 0.0))
        for i, n in enumerate(names):
            if mu[i] <= flat_thr:
                verdict, ratio = NOT_IDENTIFIABLE, None
            else:
                ratio = float(sg[i] / mu[i])
                verdict = "nonlinear/interacting" if ratio > 1.0 else "linear/additive"
            morris_out[n] = {"mu_star": float(mu[i]), "sigma": float(sg[i]), "ratio": ratio, "verdict": verdict}
        morris_status = "computed"
    fixed = [n for n, v in morris_out.items() if v["verdict"] == NOT_IDENTIFIABLE]

    # ---- 2. Joint: local quadratic on the active set ------------------------------------
    if morris_status == "computed":
        mu_max = float(mu.max())
        active = [n for i, n in enumerate(names) if n not in fixed and mu[i] > active_frac * mu_max]
        active_rule = f"mu* > {active_frac:g} x max(mu*) and not NOT IDENTIFIABLE"
    else:
        active = list(names)
        active_rule = "all parameters (Morris unavailable)"
    m = len(active)
    n_params = 1 + 2 * m + m * (m - 1) // 2
    pooled = [r for r in latest.values() if _is_feasible(r)]
    P = len(pooled)
    need = n_params + int(min_points_per_param)
    joint = {"active_vars_modelled": active, "active_set_rule": active_rule,
             "n_params_in_quadratic_model": n_params, "n_feasible_points_used": P,
             "min_points_per_param": int(min_points_per_param), "points_required": need,
             "design_rank": None, "condition_number": None, "eigenvalues": None,
             "flattest_direction_if_near_zero": None, "status": None, "recommendation": None}
    modelled = 0
    if m < 2:
        joint["status"] = "skipped"
        joint["recommendation"] = ("Fewer than 2 active variables survive the Morris screen; there is no joint "
                                   "structure to model. Treat the active variable(s) as individually identifiable.")
    elif P < need:
        joint["status"] = "underdetermined"
        joint["recommendation"] = (
            f"UNDERDETERMINED: {P} feasible points for a {n_params}-coefficient quadratic+interaction model in "
            f"m={m} active variables (need >= {need} = n_params + {int(min_points_per_param)}). Reporting an "
            f"eigenstructure would be a vacuous minimum-norm interpolation, so none is reported. Either add "
            f">= {need - P} LHS points over just the active set {active} before claiming joint identifiability, "
            f"or restrict the interaction terms to the pairs Morris flagged 'nonlinear/interacting'. Prose may "
            f"claim 0 jointly-identified parameters from this screen.")
    else:
        Xp = np.array([_xvec(r, names, np) for r in pooled])
        Yp = np.array([float(r["objective"]) for r in pooled])
        Xn = 2.0 * (Xp - lb_a) / (ub_a - lb_a) - 1.0
        idx = [names.index(n) for n in active]
        Xa = Xn[:, idx]
        cols = [np.ones(P)] + [Xa[:, i] for i in range(m)] + [Xa[:, i] ** 2 for i in range(m)]
        for i in range(m):
            for j in range(i + 1, m):
                cols.append(Xa[:, i] * Xa[:, j])
        A = np.column_stack(cols)
        coef, _res, rank, _sv = np.linalg.lstsq(A, Yp, rcond=None)
        joint["design_rank"] = int(rank)
        if rank < n_params:
            joint["status"] = "underdetermined"
            joint["recommendation"] = (
                f"UNDERDETERMINED: the design matrix has rank {int(rank)} < {n_params} coefficients although "
                f"{P} points are available (the screen points do not span the interaction terms). Add LHS "
                f"points over the active set {active}; no eigenstructure is reported.")
        else:
            quad = coef[1 + m:1 + 2 * m]
            inter = coef[1 + 2 * m:]
            H = np.zeros((m, m))
            np.fill_diagonal(H, 2.0 * quad)
            q = 0
            for i in range(m):
                for j in range(i + 1, m):
                    H[i, j] = H[j, i] = inter[q]
                    q += 1
            eigvals, eigvecs = np.linalg.eigh(H)
            order = np.argsort(np.abs(eigvals))
            lam_max = float(np.max(np.abs(eigvals)))
            lam_min = float(np.abs(eigvals[order[0]]))
            cond = lam_max / max(lam_min, 1e-12)
            flat = None
            if lam_min < FLAT_EIG_FRAC * lam_max:
                vec = eigvecs[:, order[0]]
                flat = {active[i]: float(vec[i]) for i in range(m) if abs(vec[i]) > DIRECTION_COMPONENT_MIN}
            joint.update({"condition_number": float(cond), "eigenvalues": [float(v) for v in eigvals],
                          "eigenvectors": {active[i]: [float(v) for v in eigvecs[i, :]] for i in range(m)},
                          "flattest_direction_if_near_zero": flat, "status": "computed"})
            modelled = m
            if flat:
                joint["recommendation"] = (
                    f"The combination {flat} is jointly NON-identifiable (|lambda_min|/|lambda_max| = "
                    f"{lam_min/max(lam_max,1e-300):.1e}) although each member screened as individually sensitive: "
                    f"keep ONE representative free (prefer the larger Morris mu*) and fix the other at its nominal, "
                    f"in addition to fixed_not_identifiable. Report the combination, not the individual values.")
            else:
                joint["recommendation"] = (
                    f"All {m} active variables are jointly identifiable at this screen's resolution "
                    f"(condition number {cond:.2e}); none of them is flat in combination.")

    return {"schema": SCHEMA_VERSION, "producer": "tuning_lib", "library_version": __version__,
            "n_rows": len(latest), "n_morris_trajectories_total": n_traj,
            "n_morris_trajectories_used": len(good), "morris_trajectories_dropped": dropped,
            "n_lhs_points": n_lhs, "morris_status": morris_status,
            "thresholds": {"flat_frac_of_max_mu_star": flat_frac, "noise_floor": noise_floor,
                           "active_frac_of_max_mu_star": active_frac, "flat_eig_frac": FLAT_EIG_FRAC,
                           "levels": int(levels)},
            "morris": morris_out, "fixed_not_identifiable": fixed,
            "joint_identifiability": joint, "jointly_modelled_count": modelled}


LOCAL_IDENT = "optimizer/local_identifiability.json"


def _fit_pool(rows, fid):
    """The rows identify-local fits at `fid`: the latest feasible training rows there (no held-out or role-check row)."""
    train = [r for r in rows if r.get("phase") not in _LOCKBOX_PHASES and r.get("phase") != "validation"]
    return [r for r in _latest_rows(train).values() if _is_feasible(r) and r.get("fidelity") == fid]


def _pool_tag(pool):
    return _point_tag(sorted(str(r.get("eval_id")) for r in pool))


def local_identifiability(rows, contract, *, fidelity=None, radius_frac=0.15, min_points_per_param=5, delta=None,
                          fixed=None, around=None, accept_breach=False):
    """Step 3 of the identifiability ladder: are the parameters the screen kept still told apart NEAR THE OPTIMUM?
    The centre is the reported result: `around` (parameters) when given, else the point the role cases choose
    (contract.validation; `accept_breach` when the owner accepted a guardrail regression), else the incumbent at the target fidelity, else at `fidelity`; it needs a row at `fidelity`
    (default the search fidelity). A full quadratic is fitted to the feasible rows at `fidelity` within radius_frac of
    each free parameter's range from the centre (widened up to 3.4x when there are too few points) whose other
    parameters equal the centre's. Free: the parameters the rows vary, minus `fixed` and the contract's
    optimizer.fixed. Returns the Hessian's eigenstructure, the flat direction if any, the fitted minimum, and for each
    free parameter the range over which the fitted objective stays within `delta` of that minimum with the others
    re-optimized (its uncertainty at that tolerance), clipped to the bounds (`at_bound` names the clipped ones). delta
    is given, else the repeat spread at the centre when it was evaluated more than once, else 1 % of its objective;
    the result says which, and a delta that is not > 0 gives no ranges (status delta_unknown). A quadratic that does
    not fit its points (residual RMS, or its misfit at the centre, above FIT_MISFIT_FACTOR x delta, FIT_NOISE_FACTOR x
    when delta is the spread of two evaluations: fit_residual_rms, fit_centre_misfit), a Hessian that is not positive definite (both not_determined), a fitted minimum beyond the
    bounds (at_bound) or outside the spread of the fitted points (underdetermined) gives no ranges either. `pool`
    fingerprints the rows fitted: campaign-result states the ranges only while they are unchanged. `more_points` is
    the evaluation the recommendation asks for, when it asks for one ({centre, radius_frac, n, repeat_centre}):
    `identify-local --design-out` writes it as a design for `run-points --phase local`."""
    deps = ensure_deps()
    np = deps["numpy"]
    c = validate_contract(contract)
    if delta is not None and not (isinstance(delta, (int, float)) and not isinstance(delta, bool)
                                  and math.isfinite(delta) and delta > 0):
        raise TuningError(f"delta must be a number > 0 (the objective rise you take as insignificant), got {delta!r}")
    names, _nominal, lb, ub = _param_table(c["parameters"])
    lb_a, ub_a = np.array(lb, dtype=float), np.array(ub, dtype=float)
    fid = fidelity or c["optimizer"].get("screen_fidelity")
    tf = c["optimizer"].get("target_fidelity")
    train = [r for r in rows if r.get("phase") not in _LOCKBOX_PHASES and r.get("phase") != "validation"]
    pool = _fit_pool(rows, fid)
    by = "given" if around is not None else None
    val = c.get("validation") or {}
    if around is None and val.get("roles") and val.get("select", True):
        clm = _campaign_lib()
        vs = (clm.validation_selection(rows, c, accept_breach=bool(accept_breach))
              if clm is not None and hasattr(clm, "validation_selection") else {})
        if (vs or {}).get("chosen"):
            around, by = dict(vs["chosen"]["params"]), f"the {vs.get('by') or 'validation'} cases' choice"
    if around is None and tf and tf != fid:
        it = incumbent(train, tf)
        if it is not None and any(_params_equal(r.get("params"), it.get("params")) for r in pool):
            around, by = dict(it["params"]), f"the incumbent at {tf}"
    if around is not None:
        at = [r for r in pool if _params_equal(r.get("params"), around)]
        if not at:
            raise TuningError(f"no feasible row at fidelity {fid!r} has the centre's parameters ({by}): evaluate them "
                              "there, or give --fidelity")
        inc = min(at, key=lambda r: float(r["objective"]))
    else:
        inc, by = incumbent(pool, fid), f"the incumbent at {fid}"
    if inc is None:
        raise TuningError(f"no feasible row at fidelity {fid!r}: nothing to examine")
    fixed = set(fixed or []) | set((c.get("optimizer") or {}).get("fixed") or [])
    X = np.array([_xvec(r, names, np) for r in pool])
    Y = np.array([float(r["objective"]) for r in pool])
    Xn = 2.0 * (X - lb_a) / (ub_a - lb_a) - 1.0
    xi = 2.0 * (np.array(_xvec(inc, names, np)) - lb_a) / (ub_a - lb_a) - 1.0
    fx = [i for i, n in enumerate(names) if n in fixed]
    if fx:                                # rows that moved a fixed parameter belong to another problem: not this fit
        keep = np.all(np.abs(Xn[:, fx] - xi[fx]) <= 1e-9, axis=1)
        Xn, Y = Xn[keep], Y[keep]
    free = [n for i, n in enumerate(names) if n not in fixed and float(np.ptp(Xn[:, i])) > 1e-9]
    m = len(free)
    idx = [names.index(n) for n in free]
    n_coef = 1 + m + m * (m + 1) // 2
    need = n_coef + int(min_points_per_param)
    reps = [float(r["objective"]) for r in pool if _params_equal(r.get("params"), inc.get("params"))]
    if delta is not None:
        dlt, dsrc = float(delta), "given"
    elif len(reps) >= 2 and max(reps) > min(reps):
        dlt, dsrc = float(max(reps) - min(reps)), f"repeat spread at the centre ({len(reps)} evaluations)"
    else:
        dlt, dsrc = 0.01 * abs(float(inc["objective"])), "assumed: 1 % of the centre's objective (no repeats)"
    out = {"schema": SCHEMA_VERSION, "producer": "tuning_lib.local_identifiability", "library_version": __version__,
           "fidelity": fid, "incumbent": _row_summary(inc),
           "centre": {"by": by, "eval_id": inc.get("eval_id"), "params": dict(inc.get("params") or {})},
           "pool": {"n": len(pool), "tag": _pool_tag(pool)}, "free": free, "fixed": sorted(fixed), "points_required": need, "n_points_used": 0,
           "radius_frac": None, "delta": dlt, "delta_source": dsrc, "fit_residual_rms": None, "fit_centre_misfit": None,
           "eigenvalues": None, "condition_number": None,
           "flat_direction": None, "fit_minimum": None, "intervals": None, "at_bound": [], "status": None,
           "recommendation": None, "more_points": None}
    _DESIGN = ("`identify-local --design-out optimizer/local_design.json` writes it, `run-points --design "
               "optimizer/local_design.json --phase local` runs it")

    def ask(centre, rad_, n_, repeat=False):   # the evaluation a recommendation asks for (identify-local --design-out)
        return {"centre": dict(centre), "radius_frac": float(rad_), "n": max(1, int(n_)), "repeat_centre": bool(repeat),
                "fidelity": fid}
    if m == 0:
        out.update(status="no_free_parameters", recommendation="no parameter varies among the rows: nothing to examine")
        return out
    sel, rad = None, None
    for k in range(4):
        r_ = radius_frac * (1.5 ** k)
        s_ = np.where(np.max(np.abs(Xn[:, idx] - xi[idx]), axis=1) <= 2.0 * r_)[0]
        if len(s_) >= need:
            sel, rad = s_, r_
            break
    if sel is None:
        n_near = int(np.sum(np.max(np.abs(Xn[:, idx] - xi[idx]), axis=1) <= 2.0 * radius_frac))
        out.update(status="underdetermined", more_points=ask(inc["params"], radius_frac, need - n_near), recommendation=(
            f"fewer than {need} feasible points near the centre: evaluate a small design around it ({need - n_near} points "
            f"within {radius_frac:g} of each range; {_DESIGN}), then identify-local again, before claiming the parameters "
            "are determined there"))
        return out
    D = Xn[sel][:, idx] - xi[idx]
    cols = [np.ones(len(sel))] + [D[:, i] for i in range(m)]
    pairs = [(i, j) for i in range(m) for j in range(i, m)]
    cols += [(0.5 if i == j else 1.0) * D[:, i] * D[:, j] for i, j in pairs]
    A = np.column_stack(cols)
    coef, _res, rank, _sv = np.linalg.lstsq(A, Y[sel], rcond=None)
    out.update(n_points_used=int(len(sel)), radius_frac=rad)
    if rank < A.shape[1]:
        out.update(status="underdetermined", more_points=ask(inc["params"], rad, n_coef), recommendation=(
            f"the {len(sel)} points near the centre do not span a quadratic in {free} (rank {int(rank)} < "
            f"{A.shape[1]}): add points spread around it ({_DESIGN})"))
        return out
    # The fit checks itself before anything is read from it: the ranges say where the FITTED objective stays within
    # delta of its minimum, which means nothing when the quadratic misses its own points, or the centre, by much more.
    # Delta (a repeat spread, or a given noise) and a sound fit's residual both measure the noise, so the bar is
    # FIT_MISFIT_FACTOR x delta, FIT_NOISE_FACTOR x when delta is the spread of two evaluations only; a misfit within
    # FIT_NOISE_FACTOR x delta is more likely noise than shape.
    res_rms = float(np.sqrt(np.mean((A.dot(coef) - Y[sel]) ** 2)))
    c_mis = abs(float(coef[0]) - float(np.mean(reps)))      # the fitted value at the centre vs its evaluations
    out.update(fit_residual_rms=res_rms, fit_centre_misfit=c_mis)
    fk = FIT_NOISE_FACTOR if (delta is None and len(reps) == 2 and max(reps) > min(reps)) else FIT_MISFIT_FACTOR
    if dlt > 0 and max(res_rms, c_mis) > fk * dlt:
        what = (f"the quadratic fitted to the {len(sel)} points near the centre does not fit them to within "
                f"{fk:g} x delta {dlt:.3g} ({dsrc}): residual RMS {res_rms:.3g} ({res_rms / dlt:.3g} x delta), "
                f"misfit at the centre {c_mis:.3g} ({c_mis / dlt:.3g} x delta), so no range at this tolerance is determined")
        if max(res_rms, c_mis) <= FIT_NOISE_FACTOR * dlt:
            out["more_points"] = ask(inc["params"], 0.0, max(3, len(reps) + 2) - len(reps), repeat=True)
            how = (f"; a misfit of this size is more likely noise than shape: evaluate the centre again ({max(3, len(reps) + 2)} "
                   f"evaluations in all; {_DESIGN}) so delta is the measured repeat spread, or give --delta with its source, "
                   "and run identify-local again")
        else:
            out["more_points"] = ask(inc["params"], rad / 2.0, need)
            how = (f"; the objective is not quadratic over this neighbourhood (radius_frac {rad:g}): evaluate more points "
                   f"closer to the centre ({_DESIGN}) and run identify-local again with a smaller --radius-frac ({rad / 2.0:g})"
                   + ("" if len(reps) >= 3 else " (if the objective is noisy, first evaluate the centre again, so delta "
                                                  "measures the noise)"))
        out.update(status="not_determined",
                   recommendation=what + how + ", or report the parameters' uncertainty as not determined there")
        return out
    H = np.zeros((m, m))
    for q, (i, j) in enumerate(pairs):
        H[i, j] = H[j, i] = coef[1 + m + q]
    ev, evec = np.linalg.eigh(H)
    lam_max = float(np.max(np.abs(ev)))
    order = np.argsort(np.abs(ev))
    lam_min = float(np.abs(ev[order[0]]))
    out.update(eigenvalues=[float(v) for v in ev], condition_number=float(lam_max / max(lam_min, 1e-300)))
    if lam_min < FLAT_EIG_FRAC * lam_max:
        vec = evec[:, order[0]]
        out["flat_direction"] = {free[i]: float(vec[i]) for i in range(m) if abs(vec[i]) > DIRECTION_COMPONENT_MIN}
    if float(np.min(ev)) <= 0 or out["flat_direction"]:
        out.update(status="not_determined", recommendation=(
            f"near the optimum the objective is flat or not a minimum along {out['flat_direction'] or 'a direction'}"
            " (Hessian eigenvalues " + ", ".join(f"{v:.3g}" for v in ev) + "): those parameters are not told apart "
            "there; report the combination, not the individual values, or fix one at its cited value"))
        return out
    g = np.array(coef[1:1 + m], dtype=float)
    cov = np.linalg.inv(H)
    dx = -cov.dot(g)                      # the fitted minimum, from the centre, in [-1, 1] coordinates
    half = (ub_a[idx] - lb_a[idx]) / 2.0
    xs = xi[idx] + dx
    phys = lb_a[idx] + (xs + 1.0) * half
    out["fit_minimum"] = {"params": {n: float(v) for n, v in zip(free, phys)},
                          "objective": float(coef[0] - 0.5 * g.dot(cov).dot(g)),
                          "shift_from_centre": {n: float(d * h) for n, d, h in zip(free, dx, half)}}
    beyond = [n for n, v in zip(free, xs) if v < -1.0 - 1e-12 or v > 1.0 + 1e-12]
    spread = np.max(np.abs(D), axis=0)
    if beyond and bool(np.all(np.abs(np.clip(xs, -1.0, 1.0) - xi[idx]) <= spread + 1e-12)):
        out.update(status="at_bound", at_bound=beyond, recommendation=(
            f"the fitted minimum lies beyond the bounds of {beyond}: the optimum sits on the bound, where the curvature "
            "gives no range; report the bound as active (bounds_protocol) and say so"))
        return out
    if beyond or bool(np.any(np.abs(dx) > spread + 1e-12)):
        near = dict(inc["params"], **{n: float(min(max(v, lb_a[k]), ub_a[k])) for n, k, v in zip(free, idx, phys)})
        out.update(status="underdetermined", more_points=ask(near, rad, need), recommendation=(
            "the fitted minimum lies outside the spread of the points used (" + ", ".join(
                f"{n}={v:.4g}" for n, v in out["fit_minimum"]["params"].items()) + "): the optimum is not where the "
            f"points are; evaluate around it ({_DESIGN}), then run identify-local again"))
        return out
    if not dlt > 0:
        out.update(status="delta_unknown", recommendation=(
            f"the centre's objective is {float(inc['objective']):.3g}, so 1 % of it is no tolerance: give --delta (the "
            "objective rise you take as insignificant, with its source) or evaluate the centre again for a repeat spread"))
        return out
    w = np.sqrt(2.0 * dlt * np.clip(np.diag(cov), 0.0, None)) * half
    iv, atb = {}, []
    for n, k, p_, w_ in zip(free, idx, phys, w):
        lo, hi = float(p_ - w_), float(p_ + w_)
        if lo < float(lb_a[k]) or hi > float(ub_a[k]):
            atb.append(n)
        iv[n] = [max(lo, float(lb_a[k])), min(hi, float(ub_a[k]))]
    out.update(intervals=iv, at_bound=atb, status="computed", recommendation=(
        f"all {m} free parameters are determined near the optimum (condition number {out['condition_number']:.2e}); "
        f"each range keeps the fitted objective within {dlt:.3g} of its minimum ({dsrc})"
        + (f"; clipped at the bounds: {atb}" if atb else "")))
    return out


def _local_design(rows, contract, li, *, seed):
    """identify-local --design-out: the evaluation li["more_points"] asks for, as a design for `run-points --phase
    local`: `n` points drawn by Latin hypercube within radius_frac of each free parameter's range from the centre
    (clipped to the bounds; every other parameter at the centre's value), or the centre `n` times. The ids continue
    after the study's last `local_NN`, so a second round never reuses one."""
    np = ensure_deps()["numpy"]
    from scipy.stats import qmc
    more = li["more_points"]
    names, _nom, lb, ub = _param_table(contract["parameters"])
    free = [n for n in li.get("free") or [] if n in names]
    n0 = 1 + max((int(m.group(1)) for m in (re.fullmatch(r"local_(\d+)", str(r.get("eval_id", ""))) for r in rows) if m),
                 default=-1)
    pts = [dict(more["centre"]) for _ in range(int(more["n"]))]
    if not more.get("repeat_centre") and free:
        c_, r_ = more["centre"], more["radius_frac"]
        span = {n: (lb[names.index(n)], ub[names.index(n)]) for n in free}
        lo = np.array([max(span[n][0], float(c_[n]) - r_ * (span[n][1] - span[n][0])) for n in free])
        hi = np.array([min(span[n][1], float(c_[n]) + r_ * (span[n][1] - span[n][0])) for n in free])
        X = lo + qmc.LatinHypercube(d=len(free), seed=int(seed)).random(n=len(pts)) * (hi - lo)
        for p_, x in zip(pts, X):
            p_.update({n: float(v) for n, v in zip(free, x)})
    cases = [{"eval_id": f"local_{n0 + i:02d}", "phase": "local", "source": "repeat" if more.get("repeat_centre") else "lhs",
              "fidelity": more["fidelity"], "params": p_} for i, p_ in enumerate(pts)]
    return {"schema": SCHEMA_VERSION, "producer": "tuning_lib.identify-local", "library_version": __version__,
            "phase": "local", "fidelity": more["fidelity"], "seed": int(seed), "centre": more["centre"],
            "radius_frac": more["radius_frac"], "repeat_centre": bool(more.get("repeat_centre")), "n_cases": len(cases),
            "cases": cases}


# ============================================================================ batch size
def batch_size(n_params, array_width=None):
    """popsize = max(4 + floor(3 ln n), 8), rounded UP to a multiple of array_width when given."""
    n = int(n_params)
    if n < 1:
        raise TuningError("batch_size needs n_params >= 1")
    pop = max(4 + int(math.floor(3.0 * math.log(n))), 8)
    if array_width:
        w = int(array_width)
        if w < 1:
            raise TuningError("array_width must be >= 1")
        pop = int(math.ceil(pop / w)) * w
    return pop


# ============================================================================ CMA-ES ask / tell
def _make_es(x0n, sigma0, popsize, seed):
    deps = ensure_deps()
    np, cma = deps["numpy"], deps["cma"]
    # A PRIVATE RandomState: pycma otherwise seeds the GLOBAL numpy RNG, and a resumed (unpickled)
    # state would then not reproduce the next ask. The bound method pickles with the state.
    rs = np.random.RandomState(int(seed))
    opts = {"bounds": [0.0, 1.0], "popsize": int(popsize), "seed": np.nan, "randn": rs.randn, "verbose": -9}
    es = cma.CMAEvolutionStrategy([float(v) for v in x0n], float(sigma0), opts)
    return es


def cmaes_init(contract, x0_params, bounds, popsize, seed, *, sigma0=DEFAULT_SIGMA0, fixed=None, fidelity=None):
    """Create an ask/tell state.

    contract : the design contract (parameters give the full name set and nominal fallbacks; may be None)
    x0_params: FULL parameter dict to start from -- `campaign_lib.incumbent(db, screen_fidelity).params`
    bounds   : {name: [lo, hi]} for the FREE parameters only; every other contract parameter is FIXED at its
               contract NOMINAL (x0_params[name] only when the contract gives no nominal). `fixed` overrides
               explicitly, e.g. to hold parameters at values an earlier stage optimized. A non-free parameter is
               non-identifiable or excluded by design, so the defensible value is the nominal, never whatever an
               incumbent screen draw happened to carry.
    popsize  : from batch_size(); seed: int. Deterministic: same inputs -> same ask sequence.
    """
    deps = ensure_deps()
    np, cma = deps["numpy"], deps["cma"]
    if not isinstance(bounds, dict) or not bounds:
        raise TuningError("bounds must be a non-empty {name: [lo, hi]} for the free parameters")
    free = list(bounds)
    lb, ub = [], []
    for n in free:
        b = bounds[n]
        if not (isinstance(b, (list, tuple)) and len(b) == 2 and float(b[0]) < float(b[1])):
            raise TuningError(f"bounds[{n!r}] must be [lo, hi] with lo < hi")
        lb.append(float(b[0]))
        ub.append(float(b[1]))
    cparams = (contract or {}).get("parameters") or {}
    all_names = list(cparams) if cparams else list(x0_params)
    for n in free:
        if n not in all_names:
            all_names.append(n)
    fixed_vals, fixed_source = {}, {}
    for n in all_names:
        if n in bounds:
            continue
        if n in cparams and cparams[n].get("nominal") is not None:
            fixed_vals[n], fixed_source[n] = float(cparams[n]["nominal"]), "contract nominal"
        elif n in x0_params:
            fixed_vals[n], fixed_source[n] = float(x0_params[n]), "x0 (no nominal in contract)"
        else:
            raise TuningError(f"no value for fixed parameter {n!r} (no nominal in contract, not in x0_params)")
    if fixed:
        fixed_vals.update({k: float(v) for k, v in fixed.items()})
        fixed_source.update({k: "explicit" for k in fixed})
    try:
        x0 = [float(x0_params[n]) for n in free]
    except KeyError as e:
        raise TuningError(f"x0_params lacks free parameter {e.args[0]!r}") from None
    lb_a, ub_a = np.array(lb), np.array(ub)
    x0n = np.clip((np.array(x0) - lb_a) / (ub_a - lb_a), 0.0, 1.0)
    if int(popsize) < 2:
        raise TuningError("popsize must be >= 2")
    es = _make_es(x0n, sigma0, popsize, seed)
    opt = (contract or {}).get("optimizer") or {}
    return {"schema": SCHEMA_VERSION, "library_version": __version__, "cma_version": cma.__version__,
            "es": es, "param_order": all_names, "free": free, "fixed": fixed_vals, "fixed_source": fixed_source,
            "lb": lb, "ub": ub,
            "x0": dict(zip(free, x0)), "sigma0": float(sigma0), "popsize": int(popsize), "seed": int(seed),
            "fidelity": fidelity or opt.get("screen_fidelity"), "eval_id_prefix": "optimize",
            "generation": 0, "pending": {}, "pending_candidates": [],
            "incumbent": None, "incumbent_obj": None, "incumbent_eval_id": None,
            "stop_reason": None, "restarts_used": 0, "restarts": [], "history": [],
            "created_at": _now()}


def _denorm_params(state, xn, np):
    lb_a, ub_a = np.array(state["lb"]), np.array(state["ub"])
    xc = np.clip(np.asarray(xn, dtype=float), 0.0, 1.0)      # box constraint: never violated
    x = lb_a + xc * (ub_a - lb_a)
    vals = dict(state["fixed"])
    vals.update({n: float(v) for n, v in zip(state["free"], x)})
    return {n: vals[n] for n in state["param_order"] if n in vals}


def cmaes_ask(state):
    """Propose one generation: list of {eval_id, phase, generation, fidelity, params}, clipped to bounds.
    Idempotent while a generation is pending (a resumed worker gets the SAME candidates again)."""
    np = _np()
    if state.get("stop_reason"):
        raise TuningError(f"state is stopped ({state['stop_reason']}); not proposing a new generation")
    if state["pending"]:
        return [dict(c, params=dict(c["params"])) for c in state["pending_candidates"]]
    X = state["es"].ask()
    g = int(state["generation"])
    cands, pending = [], {}
    for i, xn in enumerate(X):
        eid = f"{state['eval_id_prefix']}_gen{g:02d}_{i:02d}"
        cands.append({"eval_id": eid, "phase": "optimize", "generation": g, "fidelity": state["fidelity"],
                      "params": _denorm_params(state, xn, np)})
        pending[eid] = [float(v) for v in np.asarray(xn, dtype=float)]
    state["pending"] = pending
    state["pending_candidates"] = cands
    return [dict(c, params=dict(c["params"])) for c in cands]


def cmaes_tell(state, rows):
    """Feed the pending generation's results_db rows back. Every pending eval_id must have a row.
    Infeasible rows get PENALTY_FACTOR x worst feasible objective of this generation (see module doc)."""
    np = _np()
    if not state["pending"]:
        raise TuningError("nothing pending: call cmaes_ask before cmaes_tell")
    latest = _latest_rows(rows)
    order = list(state["pending"])
    missing = [e for e in order if e not in latest]
    if missing:
        raise TuningError(f"results_db lacks {len(missing)} of {len(order)} proposed candidates "
                          f"(every candidate must be recorded, failed ones with feasible=false): {missing[:6]}")
    objs = {e: (float(latest[e]["objective"]) if _is_feasible(latest[e]) else None) for e in order}
    feasible_objs = [v for v in objs.values() if v is not None]
    g = int(state["generation"])
    entry = {"generation": g, "n": len(order), "n_feasible": len(feasible_objs),
             "feasibility_rate": len(feasible_objs) / len(order), "penalty": None, "told": False,
             "gen_best_obj": None, "gen_best_eval_id": None, "sigma_after": None, "improved": False}
    if feasible_objs:
        penalty = PENALTY_FACTOR * max(feasible_objs)
        es = state["es"]
        es.tell([state["pending"][e] for e in order], [objs[e] if objs[e] is not None else penalty for e in order])
        best_eid = min((e for e in order if objs[e] is not None), key=lambda e: objs[e])
        entry.update({"penalty": penalty, "told": True, "gen_best_obj": objs[best_eid],
                      "gen_best_eval_id": best_eid, "sigma_after": float(es.sigma)})
        if state["incumbent_obj"] is None or objs[best_eid] < state["incumbent_obj"]:
            p = latest[best_eid].get("params") or {}
            inc = dict(state["fixed"])
            inc.update({n: float(p[n]) for n in state["free"] if n in p})
            state.update({"incumbent": inc, "incumbent_obj": objs[best_eid], "incumbent_eval_id": best_eid})
            entry["improved"] = True
    state["history"].append(entry)
    state["pending"] = {}
    state["pending_candidates"] = []
    state["generation"] = g + 1
    return state


def cmaes_restart(state, array_width=None):
    """Stall restart (opt-search-loop §8): a FRESH strategy centred on the incumbent with sigma0 x1.5 and
    popsize x1.5 (rounded up to array_width), new seed = seed + restarts_used + 1. Never resumes the stalled es."""
    np = _np()
    if state["pending"]:
        raise TuningError("cannot restart with a pending generation; tell it first")
    centre = state["incumbent"] or {**state["fixed"], **state["x0"]}
    lb_a, ub_a = np.array(state["lb"]), np.array(state["ub"])
    x0n = np.clip((np.array([float(centre[n]) for n in state["free"]]) - lb_a) / (ub_a - lb_a), 0.0, 1.0)
    new_sigma = min(state["sigma0"] * RESTART_SIGMA_FACTOR, MAX_SIGMA0)
    new_pop = int(math.ceil(state["popsize"] * RESTART_POPSIZE_FACTOR))
    if array_width:
        new_pop = int(math.ceil(new_pop / int(array_width))) * int(array_width)
    seed = int(state["seed"]) + int(state["restarts_used"]) + 1
    state["es"] = _make_es(x0n, new_sigma, new_pop, seed)
    state["restarts_used"] += 1
    state["restarts"].append({"at_generation": int(state["generation"]), "popsize": new_pop, "sigma0": new_sigma,
                              "seed": seed, "centre": {n: float(centre[n]) for n in state["free"]},
                              "centre_eval_id": state.get("incumbent_eval_id")})
    state["sigma0"], state["popsize"] = new_sigma, new_pop
    return state


def state_summary(state):
    """The JSON sidecar: everything a human or a gate needs without unpickling."""
    es = state.get("es")
    return {"schema": SCHEMA_VERSION, "library_version": state.get("library_version", __version__),
            "cma_version": state.get("cma_version"), "generation": state["generation"],
            "incumbent": state["incumbent"], "incumbent_obj": state["incumbent_obj"],
            "incumbent_eval_id": state["incumbent_eval_id"],
            "incumbent_note": "optimizer-internal best over TOLD rows; the campaign incumbent is "
                              "campaign_lib.incumbent over the whole results_db (screen included)",
            "stop_reason": state["stop_reason"], "popsize": state["popsize"], "sigma0": state["sigma0"],
            "sigma_now": (float(es.sigma) if es is not None else None), "seed": state["seed"],
            "free": state["free"], "fixed": state["fixed"], "lb": state["lb"], "ub": state["ub"],
            "x0": state["x0"], "fidelity": state["fidelity"], "restarts_used": state["restarts_used"],
            "restarts": state["restarts"], "pending_eval_ids": list(state["pending"]),
            "history": state["history"], "created_at": state.get("created_at"), "saved_at": _now()}


def _sidecar_path(path):
    p = Path(path)
    return p.with_suffix(".json") if p.suffix == ".pkl" else Path(str(p) + ".json")


def save_state(state, path):
    """Pickle the state atomically and write the JSON sidecar next to it."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with tmp.open("wb") as f:
        pickle.dump(state, f, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, p)
    side = _sidecar_path(p)
    stmp = side.with_name(side.name + ".tmp")
    stmp.write_text(json.dumps(state_summary(state), indent=2, sort_keys=True) + "\n")
    os.replace(stmp, side)
    return {"state": str(p), "sidecar": str(side)}


def load_state(path):
    """Unpickle a state; the sidecar's generation must agree. Resume reproduces the same ask sequence."""
    ensure_deps()
    p = Path(path)
    if not p.is_file():
        raise TuningError(f"no saved state at {p}")
    with p.open("rb") as f:
        state = pickle.load(f)
    if state.get("schema") != SCHEMA_VERSION or "es" not in state:
        raise TuningError(f"{p} is not a tuning_lib CMA-ES state")
    side = _sidecar_path(p)
    try:
        meta = json.loads(side.read_text()) if side.is_file() else None
    except Exception:                     # noqa: BLE001 - a truncated sidecar is rewritten below
        meta = "unreadable"
    if meta is None or meta == "unreadable" or meta.get("generation") != state["generation"]:
        # the pickle is written first and IS the state; a missing, truncated or lagging sidecar (an interrupt between
        # the two writes) is regenerated from it instead of wedging the study
        why = 'missing' if meta is None else 'unreadable' if meta == 'unreadable' else 'lags the pickle'
        try:
            stmp = side.with_name(side.name + ".tmp")
            stmp.write_text(json.dumps(state_summary(state), indent=2, sort_keys=True) + "\n")
            os.replace(stmp, side)
            sys.stderr.write(f"[tuning_lib] warning: sidecar {side} {why}; rewritten from the pickle\n")
        except OSError:                   # a read-only copy of a study is still readable
            sys.stderr.write(f"[tuning_lib] warning: sidecar {side} {why} (not rewritten: read-only)\n")
    if state.get("library_version") != __version__:
        sys.stderr.write(f"[tuning_lib] warning: state written by tuning_lib {state.get('library_version')}, "
                         f"this is {__version__}\n")
    return state


# ============================================================================ stop rules
def _basis_value(basis, baseline):
    m = re.match(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?\d+)?)\s*\*\s*baseline\.([A-Za-z_]\w*)\s*$", str(basis))
    if not m:
        raise TuningError(f"basis {basis!r} is not of the form '<factor> * baseline.<key>'")
    key = m.group(2)
    if key not in baseline:
        raise TuningError(f"basis {basis!r} refers to baseline.{key}, which the baseline lacks ({sorted(baseline)})")
    return float(m.group(1)) * float(baseline[key])


def _check_target_rule(rule, baseline=None):
    for f in ("fidelity", "basis", "threshold"):
        if rule.get(f) in (None, ""):
            raise TuningError(f"target_met rule {rule.get('id')!r} lacks {f!r} (CAMPSTOPFID)")
    thr = float(rule["threshold"])
    if baseline is not None:
        expected = _basis_value(rule["basis"], baseline)
        if abs(thr - expected) > 0.01 * abs(expected):
            raise TuningError(f"{rule.get('id')}: threshold {thr:.6g} differs from basis {rule['basis']!r} = "
                              f"{expected:.6g} by more than 1% (CAMPSTOPFID)")
    return thr


def stop_check(contract, rows, state=None, baseline=None):
    """Evaluate the contract's stop_rules against the results_db. Delegates to campaign_lib.stop_check when present.

    Returns {"stop": bool, "action": "continue"|"restart"|"stop", "rule_id", "reason", "checked": [...],
    "incumbent": {...}}. Precedence: target_met, feasibility_collapse, budget, stall, validation_stall. `state` may be the
    live ask/tell state or its sidecar dict (restarts_used / restarts drive the stall window).
    """
    if isinstance(rows, (str, Path)):
        rows = db_rows(rows)
    meta = state_summary(state) if isinstance(state, dict) and "es" in state else (state or {})
    cl = _campaign_lib()
    if cl is not None and hasattr(cl, "stop_check"):
        result = cl.stop_check(contract, rows, state=meta, baseline=baseline)
        # campaign_lib FLAGS a stop threshold that contradicts its declared basis (and uses the recomputed
        # value); tuning_lib's contract is stricter: a mislabelled rule must stop the campaign loudly, never
        # fire silently on the wrong ruler. Translate the flag into the error this library promises.
        for flag in (result.get("flags") or []):
            text = str(flag)
            if "basis" in text.lower() or "mislabel" in text.lower():
                raise TuningError(f"stop rule threshold contradicts its basis: {text}")
        return result
    return _stop_check_impl(contract, rows, meta, baseline)


def _stop_check_impl(contract, rows, meta, baseline):
    rules = contract.get("stop_rules")
    if not isinstance(rules, list) or not rules:
        raise TuningError("contract.stop_rules is missing or empty")
    opt = contract.get("optimizer") or {}
    screen_fid = opt.get("screen_fidelity")
    latest = list(_latest_rows(rows).values())
    opt_rows = [r for r in latest if r.get("phase") == "optimize" and r.get("generation") is not None]
    gens = sorted({int(r["generation"]) for r in opt_rows})
    result = {"stop": False, "action": "continue", "rule_id": None, "reason": None, "checked": [],
              "incumbent": _row_summary(incumbent(latest, screen_fid)), "generations_done": len(gens)}

    for rule in sorted(rules, key=lambda r: STOP_PRECEDENCE.get(r.get("type"), 99)):
        t, rid = rule.get("type"), rule.get("id")
        if t not in STOP_RULE_TYPES:
            raise TuningError(f"stop rule {rid!r} has unknown type {t!r}")
        if t == "validation_stall":
            raise TuningError(f"stop rule {rid!r}: validation_stall needs campaign_lib next to tuning_lib (it reads the "
                              "role checks); without it the rule would never fire")
        fired, detail = False, {"id": rid, "type": t}
        if t == "target_met":
            thr = _check_target_rule(rule, baseline)
            inc = incumbent(latest, rule["fidelity"])
            fired = inc is not None and float(inc["objective"]) <= thr
            detail.update({"fidelity": rule["fidelity"], "threshold": thr, "incumbent": _row_summary(inc)})
        elif t == "feasibility_collapse":
            frac = float(rule["min_feasible_fraction"])
            if gens:
                scope_rows = [r for r in opt_rows if int(r["generation"]) == gens[-1]]
                scope = f"generation {gens[-1]}"
            else:
                scope_rows = [r for r in latest if r.get("phase") == "screen"]
                scope = "screen"
            rate = (sum(1 for r in scope_rows if _is_feasible(r)) / len(scope_rows)) if scope_rows else None
            fired = rate is not None and rate < frac
            detail.update({"scope": scope, "feasible_fraction": rate, "min_feasible_fraction": frac})
        elif t == "budget":
            mx = int(rule["max_generations"])
            fired = len(gens) >= mx
            detail.update({"generations_done": len(gens), "max_generations": mx})
        elif t == "stall":
            W, min_rel, max_restarts = int(rule["window"]), float(rule["min_rel_improvement"]), int(rule["max_restarts"])
            restarts_used = int(meta.get("restarts_used", 0) or 0)
            last_restart = (meta.get("restarts") or [{}])[-1].get("at_generation") if meta.get("restarts") else None
            since = [g for g in gens if last_restart is None or g >= int(last_restart)]
            detail.update({"window": W, "min_rel_improvement": min_rel, "generations_since_restart": len(since),
                           "restarts_used": restarts_used, "max_restarts": max_restarts, "rel_improvement": None})
            if len(since) >= W:
                window = since[-W:]
                # first window after a start/restart: measure from the end of its first generation (as campaign_lib)
                cut = window[0] + 1 if (window[0] == since[0] and W >= 2) else window[0]
                before = [r for r in latest if r.get("phase") != "optimize"
                          or (r.get("generation") is not None and int(r["generation"]) < cut)]
                inc_b, inc_n = incumbent(before, screen_fid), incumbent(latest, screen_fid)
                if inc_b is not None and inc_n is not None:
                    ob, on = float(inc_b["objective"]), float(inc_n["objective"])
                    rel = (ob - on) / abs(ob) if ob != 0 else 0.0
                    detail["rel_improvement"] = rel
                    detail["window_generations"] = window
                    if rel < min_rel:
                        if restarts_used < max_restarts:
                            result.update({"action": "restart", "rule_id": rid,
                                           "reason": f"{rid}: incumbent improved {rel:.2%} < {min_rel:.0%} over "
                                                     f"generations {window}; restart {restarts_used+1}/{max_restarts}"})
                            detail["fired"] = "restart"
                            result["checked"].append(detail)
                            return result
                        fired = True
                        detail["reason"] = f"stalled after {max_restarts} restarts"
        detail["fired"] = bool(fired)
        result["checked"].append(detail)
        if fired:
            reason = {"target_met": lambda: f"{rid}: incumbent {detail['incumbent']['objective']:.6g} at "
                                            f"{rule['fidelity']} <= threshold {detail['threshold']:.6g}",
                      "feasibility_collapse": lambda: f"{rid}: feasible fraction {detail['feasible_fraction']:.2f} "
                                                      f"in {detail['scope']} < {detail['min_feasible_fraction']}",
                      "budget": lambda: f"{rid}: {len(gens)} generations done >= max_generations {rule['max_generations']}",
                      "stall": lambda: f"{rid}: incumbent improved {detail['rel_improvement']:.2%} < "
                                       f"{rule['min_rel_improvement']:.0%} over {rule['window']} generations "
                                       f"after {rule['max_restarts']} restarts"}[t]()
            result.update({"stop": True, "action": "stop", "rule_id": rid, "reason": reason})
            return result
    return result


# ============================================================================ bound report
def bound_report(rows, parameters, near_bound_frac, fidelity=None, top_k=None):
    """Feasible rows (best first) whose parameters sit within near_bound_frac x (ub-lb) of a bound,
    as [{eval_id, objective, near: ["Cb1@ub", ...]}]. Delegates to campaign_lib.bound_report when present."""
    if isinstance(rows, (str, Path)):
        rows = db_rows(rows)
    cl = _campaign_lib()
    if cl is not None and hasattr(cl, "bound_report"):
        try:
            return cl.bound_report(rows, parameters, near_bound_frac, fidelity=fidelity, top_k=top_k)
        except TypeError:
            return cl.bound_report(rows, parameters, near_bound_frac)
    names, nominal, lb, ub = _param_table(parameters)
    frac = float(near_bound_frac)
    if not 0 <= frac < 0.5:
        raise TuningError("near_bound_frac must be in [0, 0.5)")
    feas = [r for r in _latest_rows(rows).values()
            if _is_feasible(r) and (fidelity is None or r.get("fidelity") == fidelity)]
    feas.sort(key=lambda r: float(r["objective"]))
    out = []
    for r in feas:
        near = []
        for n, lo, hi in zip(names, lb, ub):
            if n not in (r.get("params") or {}):
                continue
            x, tol = float(r["params"][n]), frac * (hi - lo)
            if x - lo <= tol:
                near.append(f"{n}@lb")
            elif hi - x <= tol:
                near.append(f"{n}@ub")
        if near:
            out.append({"eval_id": r["eval_id"], "objective": float(r["objective"]), "near": near})
    return out[:int(top_k)] if top_k else out


# ============================================================================ contracts
def _now():
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def validate_contract(contract, baseline=None):
    """Raise TuningError unless `contract` (dict or path) is a complete §6 design.contract.json.
    With `baseline` (the handoff's inputs.baseline) every target_met threshold is checked against its basis."""
    doc = contract
    if isinstance(contract, (str, Path)):
        doc = json.loads(Path(contract).read_text())
    if not isinstance(doc, dict):
        raise TuningError("contract must be a JSON object")
    missing = [k for k in CONTRACT_REQUIRED if k not in doc]
    if missing:
        raise TuningError(f"contract lacks required field(s) {missing}")
    if doc["schema"] != SCHEMA_VERSION:
        raise TuningError(f"contract schema {doc['schema']!r} != {SCHEMA_VERSION}")
    if doc["identity_class"] != "parameter_tuning_agent":
        raise TuningError(f"identity_class must be 'parameter_tuning_agent', got {doc['identity_class']!r}")
    names, nominal, lb, ub = _param_table(doc["parameters"])
    for n in names:
        spec = doc["parameters"][n]
        if spec.get("grounding") not in ("cited", "assumed"):
            raise TuningError(f"parameter {n!r}: grounding must be 'cited' or 'assumed'")
        if not str(spec.get("source", "")).strip():
            raise TuningError(f"parameter {n!r}: source is required (what grounds the bounds)")
    scr = doc["screen"]
    for f in ("method", "n_lhs", "fidelity", "seed", "identifiability"):
        if f not in scr:
            raise TuningError(f"screen lacks {f!r}")
    if "n_morris_traj" not in scr and "n_morris" not in scr:
        raise TuningError("screen needs n_morris_traj (trajectories) or n_morris (Morris cases)")
    if "min_points_per_param" not in (scr["identifiability"] or {}):
        raise TuningError("screen.identifiability lacks min_points_per_param")
    opt = doc["optimizer"]
    for f in ("method", "popsize_rule", "maxiter", "x0", "screen_fidelity", "target_fidelity"):
        if f not in opt:
            raise TuningError(f"optimizer lacks {f!r}")
    fids = {scr["fidelity"], opt["screen_fidelity"], opt["target_fidelity"], (doc["anchor"] or {}).get("fidelity")}
    rules = doc["stop_rules"]
    if not isinstance(rules, list) or not rules:
        raise TuningError("stop_rules must be a non-empty list")
    ids = [r.get("id") for r in rules]
    if len(set(ids)) != len(ids) or any(not i for i in ids):
        raise TuningError("every stop rule needs a unique non-empty id")
    need = {"target_met": ("fidelity", "basis", "threshold"), "budget": ("max_generations",),
            "stall": ("window", "min_rel_improvement", "max_restarts"),
            "feasibility_collapse": ("min_feasible_fraction",),
            "validation_stall": ("window", "min_rel_improvement")}
    for r in rules:
        t = r.get("type")
        if t not in need:
            raise TuningError(f"stop rule {r.get('id')!r}: unknown type {t!r} (want one of {STOP_RULE_TYPES})")
        for f in need[t]:
            if r.get(f) in (None, ""):
                raise TuningError(f"stop rule {r.get('id')!r} ({t}) lacks {f!r}")
        if t == "target_met":
            _check_target_rule(r, baseline)
            if r["fidelity"] not in fids:
                raise TuningError(f"stop rule {r['id']!r}: fidelity {r['fidelity']!r} is not one the contract names {sorted(x for x in fids if x)}")
    val = doc.get("validation")
    if val is not None:          # optional: the suite's cases that choose (validation) and guard (guardrail)
        if not isinstance(val, dict):
            raise TuningError("validation must be an object: {roles, select, guardrail_tol_frac, top_k}")
        vr = val.get("roles")
        if not isinstance(vr, list) or not vr or any(r not in CHECK_ROLES for r in vr):
            raise TuningError(f"validation.roles must list one or both of {CHECK_ROLES}: the suite's cases that choose and guard")
        if "select" in val and not isinstance(val["select"], bool):
            raise TuningError("validation.select must be true or false")
        gt = val.get("guardrail_tol_frac", 0.0)
        if not (isinstance(gt, (int, float)) and not isinstance(gt, bool) and gt >= 0):
            raise TuningError("validation.guardrail_tol_frac must be a number >= 0")
        tk = val.get("top_k", VALIDATION_TOP_K)
        if not (isinstance(tk, int) and not isinstance(tk, bool) and tk >= 1):
            raise TuningError("validation.top_k must be an integer >= 1: how many of the best points at the target "
                              "fidelity the role checks cover")
    if any(r.get("type") == "validation_stall" for r in rules) and "validation" not in ((val or {}).get("roles") or []):
        raise TuningError("a validation_stall stop rule needs contract.validation with the 'validation' role")
    anc = doc["anchor"]
    for f in ("quantity", "fidelity", "expected", "tol_frac"):
        if f not in anc:
            raise TuningError(f"anchor lacks {f!r}")
    if "near_bound_frac" not in doc["bounds_protocol"]:
        raise TuningError("bounds_protocol lacks near_bound_frac")
    if not isinstance(doc["library_calls"], list) or not doc["library_calls"]:
        raise TuningError("library_calls must be a non-empty list")
    return doc


def confirmation_due(contract, rows, *, cadence=None):
    """Is a periodic confirmation at the target fidelity due now? Returns {due, reason, generations_done,
    cadence, incumbent}.

    Due when the number of optimizer generations is a positive multiple of `cadence` (argument, else
    contract.optimizer.periodic_fine_confirmation.cadence_generations) AND the screen-fidelity incumbent differs
    from the point last confirmed at the target fidelity. Re-running an unchanged incumbent repeats a known
    number and spends a target-fidelity solve for nothing."""
    if isinstance(rows, (str, Path)):
        rows = db_rows(rows)
    opt = (contract or {}).get("optimizer") or {}
    if cadence is None:
        cadence = (opt.get("periodic_fine_confirmation") or {}).get("cadence_generations")
    latest = list(_latest_rows(rows).values())
    gens = sorted({int(r["generation"]) for r in latest if r.get("phase") == "optimize" and r.get("generation") is not None})
    inc = incumbent(latest, opt.get("screen_fidelity"))
    out = {"due": False, "reason": None, "generations_done": len(gens), "cadence": cadence, "incumbent": _row_summary(inc)}
    if not cadence:
        out["reason"] = "no periodic confirmation cadence in the contract"
        return out
    if not gens or len(gens) % int(cadence):
        out["reason"] = f"{len(gens)} generation(s) done; next confirmation at a multiple of {cadence}"
        return out
    if inc is None:
        out["reason"] = "no feasible incumbent at the screen fidelity"
        return out
    tf = opt.get("target_fidelity")      # confirmation.fidelity is the FINAL check's mesh, never the target
    if not tf:
        out["reason"] = "the contract declares no target fidelity (optimizer.target_fidelity)"
        return out
    # ANY row already evaluated at the target fidelity counts, whatever its phase is called
    # (e.g. confirm_periodic, final_confirmation, or a baseline that happens to equal the incumbent)
    conf = [r for r in latest if r.get("fidelity") == tf]
    ip = inc.get("params") or {}

    def _same(r):
        rp = r.get("params") or {}
        try:
            return bool(ip) and all(k in rp and abs(float(rp[k]) - float(ip[k])) <= 1e-9 * max(1.0, abs(float(ip[k])))
                                    for k in ip)
        except (TypeError, ValueError):
            return False
    prev = [r for r in conf if _same(r)]
    if prev:
        out["reason"] = (f"incumbent {inc.get('eval_id')} unchanged since its confirmation "
                         f"{prev[-1].get('eval_id')} at {tf}: skip, the number is already known")
        return out
    out.update({"due": True, "reason": f"generation {len(gens)} is a multiple of {cadence} and incumbent "
                                     f"{inc.get('eval_id')} has not been confirmed at {tf}"})
    return out


def write_contract(path, *, producer, for_handoff, parameters, frozen, objective, screen, optimizer, stop_rules,
                   anchor, bounds_protocol, confirmation, failure_policy, library_calls=None,
                   identity_class="parameter_tuning_agent", produced_at=None, baseline=None, **extra):
    """Write a schema-1 contracts/design.contract.json (STUDY_RECORD_SPEC §6), validated first."""
    doc = {"schema": SCHEMA_VERSION, "producer": producer, "identity_class": identity_class,
           "for_handoff": for_handoff, "produced_at": produced_at or _now(), "parameters": parameters,
           "frozen": frozen, "objective": objective, "screen": screen, "optimizer": optimizer,
           "stop_rules": stop_rules, "anchor": anchor, "bounds_protocol": bounds_protocol,
           "confirmation": confirmation, "failure_policy": failure_policy,
           "library_calls": library_calls or list(DEFAULT_LIBRARY_CALLS)}
    doc.update(extra)
    validate_contract(doc, baseline=baseline)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=2) + "\n")
    return doc


def _screen_traj_count(contract):
    scr, k = contract["screen"], len(contract["parameters"])
    if "n_morris_traj" in scr:
        return int(scr["n_morris_traj"])
    n_cases = int(scr["n_morris"])
    if n_cases % (k + 1):
        raise TuningError(f"screen.n_morris={n_cases} Morris cases is not a multiple of k+1={k+1}; "
                          f"give n_morris_traj explicitly")
    return n_cases // (k + 1)


def _screen_size(contract):
    """contract-check on the screen's size: (problem or None, warnings). The identifiability verdict needs at least 2
    clean Morris trajectories (fewer: no individual verdict at all), so a Morris screen with fewer is refused. A screen
    with fewer points than a full quadratic in every parameter needs (coefficients + min_points_per_param) warns: the
    joint fit runs on the Morris-active set only, which is often smaller."""
    scr, k = contract["screen"], len(contract["parameters"])
    traj = _screen_traj_count(contract)
    morris = "morris" in str(scr.get("method", "")).lower() or "morris" in str((scr.get("identifiability") or {}).get("individual", "")).lower()
    given = (f"n_morris_traj {traj}" if "n_morris_traj" in scr
             else f"n_morris {scr['n_morris']} Morris cases = {traj} trajectories of k+1 = {k + 1} cases")
    warns = []
    if traj < 2 and morris:
        return (f"the screen has {traj} Morris trajectories ({given}): the identifiability verdict needs at least 2 clean "
                "ones, and a failed point drops its whole trajectory — give n_morris_traj >= 2 (n_morris counts cases, "
                "trajectories x (k+1); STUDY_RECORD_SPEC §6)"), warns
    if traj < 2:
        warns.append(f"no Morris screen ({given}): identify gives no individual verdict and fits the joint model in every parameter")
    n_pts = 1 + traj * (k + 1) + int(scr["n_lhs"])
    need = 1 + 2 * k + k * (k - 1) // 2 + int((scr.get("identifiability") or {}).get("min_points_per_param", 5))
    if n_pts < need:
        warns.append(f"the screen has {n_pts} points (the anchor, {traj * (k + 1)} Morris, {scr['n_lhs']} LHS), fewer than the "
                     f"{need} a full quadratic in all {k} parameters needs: the joint verdict is underdetermined unless Morris "
                     "finds fewer parameters active — add LHS points if all of them may matter")
    return None, warns


def _screen_seed(seed, id_prefix=""):
    """The seed a screen is drawn with: the contract's, or for a re-screen (`--id-prefix`) one derived from it and the
    prefix, so a re-screen draws new points instead of repeating the first screen's under new names."""
    pre = _id_prefix(id_prefix)
    if not pre:
        return int(seed)
    import hashlib
    return int(hashlib.sha256(f"{int(seed)}:{pre}".encode()).hexdigest()[:8], 16)


# ============================================================================ the campaign driver
# The loop is code. One call runs a STRETCH of generations on the cluster: [a scheduled confirmation when one is due]
# -> ask -> campaign_lib.run_generation (stage, ONE job array, wait, harvest, db_append) -> tell -> stop rules ->
# phases/optimize_genNN_result.json, until a stop rule fires, `max_generations` ran, or the deadline passes. Every
# step is resumable from files: the ask/tell state (an asked generation is re-asked identically) and run_generation's
# checkpoint (a submitted array is waited on, never re-submitted). A model turn per generation did the same work for
# ~$4-6 a generation on #228.
DRIVE_STATE = "optimizer/cmaes_state.pkl"
DRIVE_REPORT = "optimizer/drive_report.json"


def load_evaluator(evaluator):
    """The study's evaluator: the path of a module (tools/evaluator.py) or an object with the same attributes.

    stage(study_root, eval_id, params, fidelity) -> case dir    stage ONE evaluation's case (required)
    RUN_CMD                                                     shell command each array task runs in its case dir (required)
    POST_CMD  or  score(case_dir) -> {objective, feasible, status}
                                                                the scorer: a shell command writing score.json, or an
                                                                in-process function (one of the two is required)
    array_kwargs(fidelity) -> dict  or  ARRAY_KWARGS            campaign_lib.write_array_script options per fidelity
                                                                (account, partition, time_limit, cpus_per_task, env_lines)
    JOB_PREFIX                                                  job-name prefix (default "opt")
    """
    ev = evaluator
    if isinstance(evaluator, (str, Path)):
        p = Path(evaluator)
        if not p.is_file():
            raise TuningError(f"evaluator module not found: {p}")
        spec = importlib.util.spec_from_file_location(f"study_evaluator_{abs(hash(str(p.resolve())))}", p)
        ev = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ev)
    problems = []
    if not callable(getattr(ev, "stage", None)):
        problems.append("stage(study_root, eval_id, params, fidelity) -> case_dir")
    if not str(getattr(ev, "RUN_CMD", "") or "").strip():
        problems.append("RUN_CMD (the shell command run in each case dir)")
    if not (str(getattr(ev, "POST_CMD", "") or "").strip() or callable(getattr(ev, "score", None))):
        problems.append("POST_CMD (a shell scorer writing score.json) or score(case_dir)")
    if problems:
        raise TuningError(f"evaluator lacks {problems}")
    return ev


def _params_equal(a, b):
    """True when every parameter of `a` is in `b` with the same value (b may carry extra keys): numbers to a relative
    1e-9 (so 1e-12 and 2e-12 differ), anything else by plain equality."""
    a, b = a or {}, b or {}
    if not (isinstance(a, dict) and isinstance(b, dict)) or not a:
        return False

    def same(x, y):
        if not isinstance(x, bool) and not isinstance(y, bool):
            try:
                return math.isclose(float(x), float(y), rel_tol=1e-9, abs_tol=1e-300)
            except (TypeError, ValueError):
                pass
        return x == y
    return all(k in b and same(a[k], b[k]) for k in a)


def init_state(contract, rows, *, verdict=None, array_width=None, x0="db_best"):
    """A fresh ask/tell state from the contract and the DB. Free parameters = the contract's minus optimizer.fixed and
    the identifiability verdict's fixed_not_identifiable; x0 = the DB incumbent at the screen fidelity (the nominal
    only with x0="nominal"); popsize = optimizer.popsize or batch_size; seed = optimizer.seed or screen.seed."""
    c = contract
    opt, params = c["optimizer"], c["parameters"]
    fixed_names = set(opt.get("fixed") or [])
    if verdict:
        v = _load_json(verdict) if isinstance(verdict, (str, Path)) else verdict
        fixed_names |= set((v or {}).get("fixed_not_identifiable") or [])
    free = [n for n in params if n not in fixed_names]
    if not free:
        raise TuningError("no free parameters left after fixing the non-identifiable ones")
    screen_fid = opt.get("screen_fidelity")
    inc = incumbent(rows, screen_fid)
    if inc is None:
        if x0 != "nominal":
            raise TuningError(f"results_db has no feasible row at fidelity {screen_fid!r}; run the screen "
                              f"first (x0 = db_best) or pass --x0 nominal explicitly")
        start = {n: params[n]["nominal"] for n in params}
    else:
        start = {n: float((inc.get("params") or {}).get(n, params[n]["nominal"])) for n in params}
    popsize = int(opt.get("popsize") or batch_size(len(free), array_width))
    seed = int(opt.get("seed", c["screen"]["seed"]))
    state = cmaes_init(c, start, {n: params[n]["bounds"] for n in free}, popsize, seed,
                       sigma0=float(opt.get("sigma0", DEFAULT_SIGMA0)), fidelity=screen_fid)
    state["x0_eval_id"] = inc["eval_id"] if inc else "nominal"
    return state


def _stop_text(sc):
    """'<rule>: <reason>' once — the reason of a fired rule often starts with its id already."""
    rid, why = str(sc.get("rule_id") or ""), str(sc.get("reason") or "")
    return why if why.startswith(rid + ":") else f"{rid}: {why}"


def tell_and_stop(state, rows, contract=None, baseline=None, array_width=None):
    """cmaes_tell, then the contract's stop rules: a stall restarts the strategy, a stop is written into the state.
    Returns the stop_check result, or None without a contract."""
    cmaes_tell(state, rows)
    if contract is None:
        return None
    sc = stop_check(contract, rows, state=state, baseline=baseline)
    if sc["action"] == "restart":
        cmaes_restart(state, array_width)
        sc["restart_applied"] = state["restarts"][-1]
    elif sc["stop"]:
        state["stop_reason"] = _stop_text(sc)
    return sc


def _run_batch(cl, root, ev, *, generation, candidates, fidelity, phase, key, job_name, deadline_s, hooks,
               supersedes=None):
    post = str(getattr(ev, "POST_CMD", "") or "").strip() or None
    fn = getattr(ev, "array_kwargs", None)
    kw = fn(fidelity) if callable(fn) else getattr(ev, "ARRAY_KWARGS", None)
    return cl.run_generation(root, generation, candidates, fidelity=fidelity,
                             stage_fn=lambda r, e, p: ev.stage(r, e, p, fidelity), run_cmd=ev.RUN_CMD, post_cmd=post,
                             score_fn=None if post else getattr(ev, "score", None), job_name=job_name,
                             array_kwargs=dict(kw or {}), phase=phase, checkpoint_key=key, deadline_s=deadline_s, **hooks,
                             **({"supersedes": supersedes} if supersedes else {}))


def _manifest_mesh(root):
    try:
        mesh = json.loads((Path(root) / "run_manifest.json").read_text()).get("mesh")
    except Exception:                     # noqa: BLE001
        return None
    return mesh if isinstance(mesh, dict) and mesh else None


def _finer_mesh(root, production):
    """The mesh level just finer than `production` in the manifest's mesh.levels (cfd-mesh-independence), or None."""
    try:
        mesh = (json.loads((Path(root) / "run_manifest.json").read_text()).get("mesh") or {})
    except Exception:                     # noqa: BLE001
        return None
    def cells(x):
        try:
            return None if isinstance(x, bool) else float(x)
        except (TypeError, ValueError):
            return None

    def finer_of(blk, prod):
        raw = blk.get("levels") if isinstance(blk.get("levels"), list) else []
        lv = sorted((l for l in raw if isinstance(l, dict) and l.get("name") and (cells(l.get("cells")) or 0) > 0),
                    key=lambda l: cells(l["cells"]))
        names = [str(l["name"]) for l in lv]
        return names[names.index(prod) + 1] if prod in names and names.index(prod) < len(names) - 1 else None
    if isinstance(mesh.get("cases"), dict) and mesh.get("cases"):
        # a suite: every case on its own finer mesh in one evaluation (cfd-evaluator-build 4b) — when any case has one;
        # a suite on trusted/provided meshes has none, so no final check
        own = [finer_of(b, str(b.get("production") or "")) for b in mesh["cases"].values() if isinstance(b, dict)]
        return "finer" if any(own) else None
    return finer_of(mesh, str(mesh.get("production") or production or ""))


def _next_step(contract, status, root=None, health=None):
    opt = contract.get("optimizer") or {}
    sf, tf = opt.get("screen_fidelity"), opt.get("target_fidelity")
    cf = (contract.get("confirmation") or {}).get("fidelity")
    if status == "halted":
        return ("fix what `health` names as FAIL (`campaign_lib.py campaign-health <study_root>` prints the rows), then "
                "drive again: it checks again before it runs a generation"
                + ("; HEALTHRESPONSE: fix the case at the fidelity it names, then run the `tuning_lib.py confirm ... "
                   "--rerun` its detail gives (the new rows supersede the old ones there), then drive again"
                   if "HEALTHRESPONSE" in ((health or {}).get("fail") or []) else ""))
    if status != "stopped":
        return "drive again: the state and the checkpoint resume where this call stopped"
    if root is not None and _manifest_mesh(root):
        finer = _finer_mesh(root, tf)     # the mesh study decides: no finer mesh (e.g. trusted meshes) = no final check
    else:
        finer = cf if cf and cf != tf else None
    steps = []
    if sf and tf and sf != tf:
        steps.append(f"CONFIRM: tuning_lib.py confirm --phase confirm --fidelity {tf} (the stop was decided at {sf})")
    roles = (contract.get("validation") or {}).get("roles")
    if roles:
        steps.append("role-check: tuning_lib.py role-check (the best points at the target fidelity on the role cases the "
                     "contract names)")
    steps.append("uncertainty: tuning_lib.py identify-local --verdict identifiability_verdict.json (are the parameters "
                 "still told apart near the optimum, and over what range; when it asks for more points, `--design-out "
                 "optimizer/local_design.json` writes that small design and `run-points --design optimizer/local_design.json "
                 "--phase local` runs it, then " + ("role-check again and " if roles else "") + "identify-local again)")
    steps.append("campaign-result (the reported best, chosen on the role cases when the contract names them, with its "
                 "uncertainty)")
    if finer:
        steps.append(f"final check: tuning_lib.py confirm --phase final_check --fidelity {finer} (once, on the mesh finer "
                     "than production); then campaign-result again, which records the mesh effect")
    return "; then ".join(steps) if steps else "CONFIRM as the contract's confirmation block says"


def _health(cl, root, contract):
    """campaign_lib.campaign_health after a generation, or None when the staged campaign_lib predates it. A crash in
    the check is reported in the result, never fatal to the campaign."""
    fn = getattr(cl, "campaign_health", None)
    if fn is None:
        return None
    try:
        return fn(root, contract=contract)
    except Exception as e:                # noqa: BLE001
        return {"rows": [], "fail": [], "warn": ["HEALTHERROR"], "halt": False, "error": f"{type(e).__name__}: {e}"[:300]}


def _progress(root, cmd, piece, result, ref=None):
    """One line in STUDY_ROOT/progress.log for a finished piece of `tuning_lib.py <cmd>` (campaign_lib.append_progress,
    spec §1); nothing when the staged campaign_lib predates it. Never raises: a trace is never why a command fails."""
    try:
        fn = getattr(_campaign_lib(), "append_progress", None)
        return fn(root, f"tuning_lib {cmd}", piece, result, ref) if fn is not None else None
    except Exception:                     # noqa: BLE001
        return None


def _num(x):
    """A number for a progress line: 6 significant digits; anything else as it is."""
    return f"{x:.6g}" if isinstance(x, (int, float)) and not isinstance(x, bool) else str(x)


def _role_key(cl, root, role, cands):
    """A role check's checkpoint key: this role's own submitted batch when one is in flight (resumed even after a partial
    harvest changed what is due), else a new key from the points due."""
    try:
        ck = cl.checkpoint_read(root) if hasattr(cl, "checkpoint_read") else None
    except Exception:                     # noqa: BLE001 - an unreadable checkpoint: a new batch
        ck = None
    if isinstance(ck, dict) and ck.get("status") == "submitted" and str(ck.get("key", "")).startswith(f"{role}@"):
        return ck["key"]
    return f"{role}@{_point_tag(sorted(e for e, _ in cands))}"


def _role_order(cl, root, roles):
    """The roles in the order role-check runs them: the one whose batch is in flight first (it is harvested before
    anything new is submitted), then CHECK_ROLES order. Returns (roles, the in-flight role or None)."""
    try:
        ck = cl.checkpoint_read(root) if hasattr(cl, "checkpoint_read") else None
    except Exception:                     # noqa: BLE001 - an unreadable checkpoint: nothing in flight
        ck = None
    infl = None
    if isinstance(ck, dict) and ck.get("status") == "submitted":
        infl = next((r for r in CHECK_ROLES if str(ck.get("key", "")).startswith(f"{r}@")), None)
    return sorted(roles, key=lambda r: (r != infl, CHECK_ROLES.index(r))), infl


def _should_halt(health, state, cl, root, contract, rows):
    """A FAIL health row halts the loop before another evaluation, once no batch of its own is in flight (that one is
    harvested first); a run that has already stopped halts at once."""
    if not (health and health.get("halt")) or state.get("pending"):
        return False
    return bool(state.get("stop_reason")) or not _own_batch_in_flight(cl, root, contract, rows)


def _own_batch_in_flight(cl, root, contract, rows):
    """A batch of THIS loop's, submitted and not yet harvested (campaign_lib's checkpoint), that the loop resumes: a due
    confirmation or a due role check (the pending generation is the state's own). A halt waits for it; a batch the loop
    would not resume (e.g. a CLI `confirm`) does not hold the halt off, and is left for its owner."""
    fn = getattr(cl, "checkpoint_read", None)
    try:
        ck = fn(root) if fn else None
    except Exception:                     # noqa: BLE001 - an unreadable checkpoint is not a batch in flight
        return False
    if not (isinstance(ck, dict) and ck.get("status") == "submitted"):
        return False
    key = ck.get("key", ck.get("generation"))
    due = confirmation_due(contract, rows)
    if due.get("due") and key == f"confirm_after_gen{int(due['generations_done']):02d}":
        return True
    vd = validation_due(contract, rows)
    return any(str(key).startswith(f"{role}@") for role in CHECK_ROLES if any(rr == role for rr, _, _ in vd))


def _cl_required(what):
    cl = _campaign_lib()
    if cl is None or not hasattr(cl, "run_generation") or not hasattr(cl, "record_phase_from_db"):
        raise TuningError(f"{what} needs campaign_lib (run_generation, record_phase_from_db) next to tuning_lib")
    return cl


def _design_review_gate(cl, root, contract, allow_unreviewed=False):
    """The design that spends must be the reviewed one (spec §3.1, state DESIGN_REVIEWED): a stale or unclosed review
    refuses; so does a missing one when the study has a contract file, unless `allow_unreviewed` (a study that predates
    the review, or an owner study with no judge: a specialist owning a solver-free task). Returns (status, detail)."""
    if not hasattr(cl, "design_review_problems"):
        return "WARN", "not checked (campaign_lib without design_review_problems)"
    cpath = Path(contract) if isinstance(contract, (str, Path)) else Path(root) / "contracts" / "design.contract.json"
    st, dt = cl.design_review_problems(root, contract_path=cpath)
    if st == "FAIL":
        raise TuningError(f"design review: {dt} — re-run the judge's design review on the current contract first")
    if st == "WARN" and cpath.is_file() and "no verdicts/design_review.json" in dt and not allow_unreviewed:
        raise TuningError("no design review: the campaign design must be reviewed against the issue before it spends "
                          "(DESIGN_REVIEWED; the judge's design review). For a study that predates the review, or an owner study with no "
                          "judge (a specialist owning a solver-free task), post the design on your issue for its owner, then pass "
                          "--allow-unreviewed-design and say so in the report")
    return st, dt


def drive(study_root, contract, evaluator, *, state_path=None, baseline=None, verdict=None, array_width=None,
          max_generations=None, deadline_s=None, producer="cfd_worker", submit_fn=None, poll_fn=None, sleep_fn=None,
          interval_s=60, clock=None, allow_unreviewed=False):
    """Run optimizer generations as code until a stop rule fires, `max_generations` ran in this call, or `deadline_s`
    passes. Writes optimizer/drive_report.json and returns it: status stopped | stretch_done | deadline | pending |
    halted, the generations run, the confirmations, the stop, the incumbents, `health` and the next step. Call it again
    to continue. `health` is campaign_lib.campaign_health, run after each generation and confirmation: a FAIL row
    (unreadable records, no anchor, a held-out case touched, one objective for 3+ parameter sets at a fidelity) ends
    the stretch as `halted` before another evaluation, because more evaluations would only spend the budget; WARN rows
    are for the owner to act on. Each generation and the stretch's end append a line to progress.log (spec §1).
    `submit_fn`, `poll_fn`, `sleep_fn` and `clock` are injected by tests; on a cluster they are sbatch, sacct, sleep."""
    import time as _time
    clock = clock or _time.time
    t0 = clock()
    cl = _cl_required("drive")
    root = Path(study_root)
    c = validate_contract(contract)
    ev = load_evaluator(evaluator)
    db = root / "results_db.jsonl"
    sp = Path(state_path) if state_path else root / DRIVE_STATE
    hooks = {"submit_fn": submit_fn, "poll_fn": poll_fn, "sleep_fn": sleep_fn, "interval_s": interval_s}
    read = lambda: db_rows(db) if db.is_file() else []  # noqa: E731
    opt = c["optimizer"]
    sf = opt.get("screen_fidelity")
    tf = opt.get("target_fidelity")
    out = root / DRIVE_REPORT
    lock = None
    report = {"schema": SCHEMA_VERSION, "producer": "tuning_lib.drive", "library_version": __version__,
              "started_at": _now(), "status": "running", "study_root": str(root), "state": str(sp), "db": str(db),
              "generations": [], "confirmations": [], "caught_up": [], "pending_job": None, "stop": None}
    import signal as _signal
    _prev_term = None
    try:
        try:                              # the scheduler's SIGTERM at the wall time becomes a recorded error
            _prev_term = _signal.signal(_signal.SIGTERM, _sigterm_to_exit)
        except ValueError:                # not the main thread
            _prev_term = None
        lock = _take_lock(root / DRIVE_LOCK, deadline_s)   # one driver per study; a refusal never touches its report
        _write_report(out, report)        # from here on, a failure can never leave the PREVIOUS report looking current
        # the design that runs must be the reviewed one (spec §3.1): a stale or unclosed review stops here
        dr_status, dr_detail = _design_review_gate(cl, root, contract, allow_unreviewed)
        report["design_review"] = {"status": dr_status, "detail": dr_detail}
        return _drive_loop(root, c, ev, cl, sp, db, read, report, out, baseline=baseline, verdict=verdict,
                           array_width=array_width, max_generations=max_generations, deadline_s=deadline_s,
                           producer=producer, hooks=hooks, clock=clock, t0=t0, sf=sf, tf=tf)
    except BaseException as e:            # noqa: BLE001 - recorded, then re-raised unchanged
        if lock is None:                  # refused (another driver holds the study) or stopped before the lock:
            raise                         # the report on disk belongs to someone else
        try:                              # a second SIGTERM must not interrupt the error report
            _signal.signal(_signal.SIGTERM, _signal.SIG_IGN)
        except ValueError:
            pass
        try:
            ck = (cl.checkpoint_read(root) or {}) if hasattr(cl, "checkpoint_read") else {}
        except Exception:                 # noqa: BLE001 - the error report matters more
            ck = {}
        report.update({"status": "error", "ended_at": _now(), "error": f"{type(e).__name__}: {e}"[:2000],
                       "pending_job": ck.get("job_id") if ck.get("status") == "submitted" else report.get("pending_job"),
                       "next": "read the error; fix it; drive again (the state and the checkpoint resume)"})
        try:
            _write_report(out, report)
        except Exception:                 # noqa: BLE001 - the original error matters more
            pass
        _progress(root, "drive", "stretch", f"ended with an error: {report['error']}"
                  + (f"; array {report['pending_job']} still in flight" if report.get("pending_job") else ""), DRIVE_REPORT)
        raise
    finally:
        if _prev_term is not None:
            try:
                _signal.signal(_signal.SIGTERM, _prev_term)
            except ValueError:
                pass
        if lock is not None:
            _release_lock(lock)


def _sigterm_to_exit(*_):
    raise SystemExit("SIGTERM (wall time or scancel)")


DRIVE_LOCK = "optimizer/drive.lock"


_SLURM_ALIVE = {"PENDING", "RUNNING", "CONFIGURING", "COMPLETING", "SUSPENDED", "REQUEUED", "REQUEUE_HOLD", "REQUEUE_FED",
                "RESIZING", "SIGNALING", "STAGE_OUT", "STOPPED", "RESV_DEL_HOLD", "SPECIAL_EXIT", "POWER_UP_NODE"}


def _job_alive(job_id):
    """Is Slurm job `job_id` still queued or running? squeue shows a finished job for a while (MinJobAge), so the
    STATE decides, not the presence of a line. True when it cannot be told (no squeue, controller down): safe."""
    if not job_id:
        return True
    try:
        r = subprocess.run(["squeue", "-h", "-j", str(job_id), "-o", "%T"], capture_output=True, text=True, timeout=30)
    except Exception:                     # noqa: BLE001 - no scheduler here
        return True
    if r.returncode != 0:
        return "Invalid job id" not in (r.stderr or "")
    states = {ln.strip().upper() for ln in r.stdout.splitlines() if ln.strip()}
    return bool(states & _SLURM_ALIVE)


LOCAL_JOBS = "optimizer/local_jobs.json"


def _local_jobs(root):
    try:
        d = json.loads((Path(root) / LOCAL_JOBS).read_text())
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _local_hooks(study_root):
    """The batch commands' executor with --local (a sandbox or a workstation): the submit_fn / poll_fn pair
    campaign_lib.run_generation takes. Submitting only records the array's tasks as PENDING in
    optimizer/local_jobs.json (it runs while SIGTERM is deferred, so it must be quick). Polling runs the pending tasks
    here, one after another, with SLURM_ARRAY_TASK_ID set, each in its own process group, its output in
    <script dir>/<job name>_<id>_<task>.out: at the script's --time, or when this process is stopped (SIGTERM, SIGHUP,
    Ctrl-C), the whole group is stopped, the solver included. A stopped task is PENDING again, so the next call with
    --local runs it; the batch's checkpoint stays `submitted`. The runner holds the study's lock
    (optimizer/local_jobs.lock) while it runs tasks, so a second --local call is refused, naming the holder. The kernel
    drops the lock when its holder dies, SIGKILL included, so a task still RUNNING under a free lock lost its runner:
    while its process group lives (the solver in its own session) the call is refused, naming the group; once the group
    is gone the task runs again. `poll.peek` reads the states without running anything (the in-flight checks). A job id
    the file does not know is a Slurm job: polling it is refused (resume it without --local)."""
    root = Path(study_root)

    def submit(script):
        txt = Path(script).read_text()
        arr = re.search(r"^#SBATCH --array=0-(\d+)", txt, re.M)
        lim = re.search(r"^#SBATCH --time=(\S+)", txt, re.M)
        name = re.search(r"^#SBATCH --job-name=(\S+)", txt, re.M)
        job = f"local{_dt.datetime.now(_dt.timezone.utc):%Y%m%d%H%M%S%f}"
        rec = {"script": str(Path(script).resolve()), "name": name.group(1) if name else "job",
               "limit_s": (_seconds(lim.group(1)) or None) if lim else None, "submitted_at": _now(),   # 0: none, as Slurm
               "states": {str(i): "PENDING" for i in range(int(arr.group(1)) + 1 if arr else 1)}}
        _write_report(root / LOCAL_JOBS, dict(_local_jobs(root), **{job: rec}))
        return job

    def _set(job, i, st, **extra):
        reg = _local_jobs(root)
        reg[job]["states"][i] = st
        reg[job].setdefault("tasks", {})[i] = dict(extra, state=st, at=_now())
        _write_report(root / LOCAL_JOBS, reg)

    def poll(job_id):
        if str(job_id) not in _local_jobs(root):
            raise TuningError(f"the batch in flight is job {job_id}, a Slurm job, not one --local ran: resume it without "
                              "--local where Slurm is (or `scancel` it, then `abandon-batch`)")
        fd, held = _runner_lock(root)
        if fd is None:
            raise TuningError(f"another --local call is running this study's batch ({held}): wait for it to end, or stop "
                              "that process, then call again; a task never runs twice at once")
        try:
            rec = _local_jobs(root)[str(job_id)]          # read again under the lock
            for i, st in sorted(rec["states"].items(), key=lambda kv: int(kv[0])):
                if st == "RUNNING":                       # the lock was free, so its runner died
                    pg = ((rec.get("tasks") or {}).get(i) or {}).get("pgid")
                    if pg and _group_alive(pg):
                        raise TuningError(f"task {i} of {job_id} still runs in process group {pg}, left by a --local "
                                          f"runner that died: wait for it, or stop the group (`kill -TERM -- -{pg}`), "
                                          "then call again")
                    _set(str(job_id), i, "PENDING", stopped="its runner died and its process group is gone: run again")
                    st = "PENDING"
                if st != "PENDING":
                    continue
                out = Path(rec["script"]).parent / f"{rec['name']}_{job_id}_{i}.out"
                _set(str(job_id), i, "RUNNING", runner=os.getpid())
                try:
                    st = _run_task(["bash", rec["script"]], dict(os.environ, SLURM_ARRAY_TASK_ID=i, SLURM_ARRAY_JOB_ID=str(job_id)),
                                   out, rec.get("limit_s"),
                                   on_start=lambda pg, i=i: _set(str(job_id), i, "RUNNING", runner=os.getpid(), pgid=pg))
                except BaseException:
                    pg = ((_local_jobs(root)[str(job_id)].get("tasks") or {}).get(i) or {}).get("pgid")
                    if pg and _group_alive(pg):   # the stop did not end it: keep its group, so no call runs it twice
                        _set(str(job_id), i, "RUNNING", pgid=pg, stopped="this process was stopped, but the task's "
                             "process group still runs: the next --local call refuses until it is gone")
                    else:
                        _set(str(job_id), i, "PENDING", stopped="this process was stopped; the next call with --local runs it")
                    raise
                _set(str(job_id), i, st)
            return peek(job_id)
        finally:
            os.close(fd)

    def peek(job_id):
        return {int(k): v for k, v in ((_local_jobs(root).get(str(job_id)) or {}).get("states") or {}).items()}
    poll.peek = peek
    return {"submit_fn": submit, "poll_fn": poll}


LOCAL_LOCK = "optimizer/local_jobs.lock"


def _runner_lock(root):
    """The study's --local runner lock, taken without waiting: (fd, None), the holder's record written into it; or
    (None, the holder's record) when another process holds it. Close the fd to release it; the kernel releases it when
    the holder dies, SIGKILL included."""
    import fcntl
    import socket
    lp = Path(root) / LOCAL_LOCK
    lp.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lp), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        held = lp.read_text(errors="replace").strip() or "a process"
        os.close(fd)
        return None, held
    except OSError as e:
        os.close(fd)
        raise TuningError(f"cannot lock {lp} ({e}): the local executor needs a filesystem with flock") from None
    os.ftruncate(fd, 0)
    os.write(fd, f"pid {os.getpid()} on {socket.gethostname()} since {_now()}".encode())
    return fd, None


def _group_alive(pgid):
    """Does process group `pgid` still have a live process (a task's solver, in its own session)? A group that holds
    only zombies is gone: in a container whose PID 1 never reaps orphans, a dead runner's task stays a zombie for good,
    and counting it alive wedged the study."""
    pg = int(pgid)
    try:
        os.killpg(pg, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return True                       # no /proc: killpg's answer stands
    for p in pids:
        try:
            f = Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()   # state, ppid, pgrp, ...
        except (OSError, IndexError):
            continue
        if len(f) > 2 and f[2] == str(pg) and f[0] != "Z":
            return True
    return False


def _local_busy(root, job):
    """Why the local batch `job` is still running (a runner holds the study's lock, or a task's process group lives),
    or None."""
    fd, held = _runner_lock(root)
    if fd is None:
        return f"a --local runner holds the study: {held}"
    try:
        for i, t in sorted(((_local_jobs(root).get(str(job)) or {}).get("tasks") or {}).items()):
            if t.get("state") == "RUNNING" and t.get("pgid") and _group_alive(t["pgid"]):
                return f"task {i} still runs in process group {t['pgid']}"
    finally:
        os.close(fd)
    return None


def _pid_alive(pid):
    if not pid or int(pid) == os.getpid():
        return False
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except OSError:                       # another user's process: alive
        return True
    try:                                  # a zombie (not yet reaped) is dead
        return Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _stop_signal(signum, _frame):
    import signal
    raise SystemExit(f"{signal.Signals(signum).name}: stopped")


def _run_task(cmd, env, out, limit_s, on_start=None):
    """One local task in its own process group: COMPLETED | FAILED | TIMEOUT. `on_start(pgid)` records the group. At
    `limit_s`, or when this process gets SIGTERM or SIGHUP (raised here as SystemExit) or Ctrl-C, the group gets SIGTERM,
    then SIGKILL after 10 s if any of it is left."""
    import signal
    import time
    stops = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
    # held from before the task starts until its group is recorded and the handlers are in, so a stop in between is
    # delivered inside the try below (it once killed the runner and left the task RUNNING with no group to find)
    held = signal.pthread_sigmask(signal.SIG_BLOCK, stops)
    try:
        with open(out, "w") as fh:
            pr = subprocess.Popen(cmd, env=env, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True,
                                  preexec_fn=lambda: signal.pthread_sigmask(signal.SIG_SETMASK, held))   # the task's own
    except BaseException:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)
        raise

    def stop():
        for s in stops:                   # a second stop during the grace must not cut the SIGKILL short
            try:
                signal.signal(s, signal.SIG_IGN)
            except ValueError:            # not the main thread
                pass
        for sig, grace in ((signal.SIGTERM, 10.0), (signal.SIGKILL, 5.0)):
            try:
                os.killpg(pr.pid, sig)
            except ProcessLookupError:
                return
            t_end = time.monotonic() + grace
            while time.monotonic() < t_end:
                pr.poll()                 # reap the group's leader, or a zombie keeps the group alive
                if not _group_alive(pr.pid):
                    return
                time.sleep(0.1)
    prev = {}
    for sig in stops:
        try:
            prev[sig] = signal.signal(sig, signal.default_int_handler if sig == signal.SIGINT else _stop_signal)
        except ValueError:                # not the main thread
            pass
    try:
        if on_start is not None:
            on_start(pr.pid)              # start_new_session: the task's pid is its group's id
        signal.pthread_sigmask(signal.SIG_SETMASK, held)   # a stop held until now arrives here
        pr.wait(timeout=limit_s)
        return "COMPLETED" if pr.returncode == 0 else "FAILED"
    except subprocess.TimeoutExpired:
        stop()
        return "TIMEOUT"
    except BaseException:
        stop()
        raise
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, held)
        for sig, h in prev.items():
            signal.signal(sig, h)


def _executor(a):
    """The hooks a batch command runs with: Slurm (none) by default, the local executor with --local. Never by itself
    when sbatch is missing: on a cluster login node without Slurm loaded that would run the evaluations on the login
    node. A host with no sbatch and no --local is refused by campaign_lib.submit_array, which names --local."""
    return _local_hooks(a.study_root) if getattr(a, "local", False) else {}


def _lock_stale(held, now, alive):
    try:
        exp = float(held.get("expires_at"))
    except (TypeError, ValueError):
        return True                       # an unreadable lock is a stale lock
    if exp <= now:
        return True
    jid, me = held.get("job_id"), os.environ.get("SLURM_JOB_ID")
    if jid:
        if me and str(jid) == str(me):
            return True                   # our own job, requeued: the old instance is gone (one driver per job, by design)
        return not alive(jid)
    import socket
    if held.get("host") == socket.gethostname() and held.get("pid"):
        try:
            os.kill(int(held["pid"]), 0)  # a login-node driver on this host: is its process alive?
            return False
        except ProcessLookupError:
            return True
        except (OSError, ValueError):
            return False
    return False


class _flocked:
    """An exclusive flock on a guard file for a few lines (serializes check-and-take between drivers); a no-op where
    the filesystem has no flock."""
    def __init__(self, path):
        self.path, self.f = path, None

    def __enter__(self):
        try:
            import fcntl
            self.f = open(self.path, "a")
            fcntl.flock(self.f.fileno(), fcntl.LOCK_EX)
        except (ImportError, OSError):
            if self.f:
                self.f.close()
            self.f = None
        return self

    def __exit__(self, *exc):
        if self.f:
            self.f.close()                # closing releases the flock
        return False


def _take_lock(path, deadline_s, *, alive_fn=None):
    """optimizer/drive.lock: one driver per study, created atomically (O_EXCL) with a token only its holder removes;
    the check-and-take runs under a flock on a guard file, so two drivers that find the same stale lock cannot both
    take it. A held lock is stale when its expires_at has passed (the holder's deadline + 15 minutes, 12 hours without
    one), when it is unreadable, when its holder's Slurm job is no longer queued or running (or is this very job,
    requeued), or when a login-node holder's process on this host is gone. Returns (path, token)."""
    import socket
    import time as _t
    import uuid
    alive = alive_fn or _job_alive
    path.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    doc = {"token": token, "job_id": os.environ.get("SLURM_JOB_ID"), "host": socket.gethostname(), "pid": os.getpid(),
           "started_at": _now(), "expires_at": _t.time() + (float(deadline_s) + 900 if deadline_s is not None else 12 * 3600)}
    with _flocked(path.with_name(path.name + ".guard")):
        for _ in range(2):
            try:
                fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            except FileExistsError:
                try:
                    held = json.loads(path.read_text())
                except Exception:         # noqa: BLE001 - an unreadable lock is a stale lock
                    held = {}
                if not _lock_stale(held, _t.time(), alive):
                    exp = float(held["expires_at"])
                    raise TuningError(f"another driver holds this study (job {held.get('job_id')}, host {held.get('host')}, "
                                      f"started {held.get('started_at')}) until "
                                      f"{_dt.datetime.fromtimestamp(exp, _dt.timezone.utc):%Y-%m-%dT%H:%MZ}; wait for it (its "
                                      f"report is optimizer/drive_report.json). If it is certainly dead, delete {path}") from None
                try:
                    path.unlink()         # stale: take it over
                except FileNotFoundError:
                    pass
                continue
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(doc))
            return (path, token)
    raise TuningError(f"could not take {path}: another driver took it at the same moment")


def _release_lock(lock):
    """Remove the lock only if it is still ours (a holder that outlived its expiry must not delete its successor's)."""
    path, token = lock
    try:
        if json.loads(path.read_text()).get("token") == token:
            path.unlink()
    except (FileNotFoundError, ValueError):
        pass


def _write_report(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    os.replace(tmp, path)


def _drive_loop(root, c, ev, cl, sp, db, read, report, out, *, baseline, verdict, array_width, max_generations,
                deadline_s, producer, hooks, clock, t0, sf, tf):
    if sp.exists():
        state = load_state(sp)
    else:
        state = init_state(c, read(), verdict=verdict, array_width=array_width)
        save_state(state, sp)
    # Catch up what an interrupted call may have left undone: the phase file of every generation told and of a
    # harvested confirmation, and a stop rule that holds already (the screen alone, or a confirmation's rows).
    for h in state["history"]:
        if not cl.phase_result_path(root, f"optimize_gen{int(h['generation']):02d}").is_file():
            cl.record_phase_from_db(root, "optimize", generation=h["generation"], producer=producer, contract=c)
            report["caught_up"].append(f"optimize_gen{int(h['generation']):02d}")
    n_conf = sum(1 for r in read() if r.get("phase") == "confirm_periodic")
    if n_conf:                            # the confirm_periodic file is shared: it must cover EVERY confirmation's rows
        cpf = cl.phase_result_path(root, "confirm_periodic")
        try:
            have = json.loads(cpf.read_text()).get("n_rows") if cpf.is_file() else None
        except Exception:                 # noqa: BLE001 - an unreadable file is rewritten
            have = None
        if have != n_conf:
            cl.record_phase_from_db(root, "confirm_periodic", producer=producer, contract=c)
            report["caught_up"].append("confirm_periodic")
    last = None
    if not state.get("stop_reason") and not state["pending"]:
        # only a TARGET already met by existing rows (a screen point, a confirmation's rows) stops a call before it asks;
        # budget, stall and feasibility rules are about generations and are evaluated after each tell
        sc0 = stop_check(c, read(), state=state, baseline=baseline)
        types = {r.get("id"): r.get("type") for r in c.get("stop_rules") or []}
        if sc0["stop"] and types.get(sc0.get("rule_id")) == "target_met":
            state["stop_reason"] = _stop_text(sc0)
            save_state(state, sp)
            last = sc0
    prefix = str(getattr(ev, "JOB_PREFIX", "") or "opt")
    remaining = lambda: None if deadline_s is None else deadline_s - (clock() - t0)  # noqa: E731
    status, ran = None, 0
    health = _health(cl, root, c)
    while True:
        if _should_halt(health, state, cl, root, c, read()):
            # a FAIL row: more evaluations would only spend the budget (a batch of its own in flight is harvested first)
            status = "halted"
            break
        if state.get("stop_reason"):
            status = "stopped"
            break
        rem = remaining()
        if rem is not None and rem <= 0:
            status = "deadline"
            break
        if not state["pending"]:          # a scheduled confirmation runs between generations, never inside one,
            #                               and before a stretch ends at a cadence point
            rows = read()
            due = confirmation_due(c, rows)
            if due["due"]:
                n = int(due["generations_done"])
                inc = incumbent(rows, sf)
                res = _run_batch(cl, root, ev, generation=None, candidates=[(f"confirm_g{n:02d}_00", dict(inc["params"]))],
                                 fidelity=tf, phase="confirm_periodic", key=f"confirm_after_gen{n:02d}",
                                 job_name=f"{prefix}_conf{n:02d}", deadline_s=remaining(), hooks=hooks)
                if res["status"] == "pending":
                    status, report["pending_job"] = "pending", res["job_id"]
                    break
                cl.record_phase_from_db(root, "confirm_periodic", producer=producer, contract=c)
                report["confirmations"].append({"after_generation": n, "fidelity": tf, "job_id": res["job_id"],
                                                "of": inc.get("eval_id"), "rows": [_row_summary(r) for r in res["rows"]]})
                sc = stop_check(c, read(), state=state, baseline=baseline)   # a rule at the target fidelity may now hold
                if sc["stop"]:
                    state["stop_reason"] = _stop_text(sc)
                    save_state(state, sp)
                    last = sc
                health = _health(cl, root, c)
                continue
        if not state["pending"] and validation_due(c, read()):
            # a confirmed point on the validation and guardrail cases (contract.validation), before the next generation
            vr = role_check(root, c, ev, producer=producer, deadline_s=remaining(),
                            resume_only=bool(health and health.get("halt")), **hooks)
            if vr["status"] == "pending":
                status, report["pending_job"] = "pending", vr["job_id"]
                break
            report.setdefault("validations", []).append({"checked": vr["checked"]})
            sc = stop_check(c, read(), state=state, baseline=baseline)   # validation_stall may now hold
            if sc["stop"]:
                state["stop_reason"] = _stop_text(sc)
                save_state(state, sp)
                last = sc
            health = _health(cl, root, c)
            continue
        if max_generations is not None and ran >= int(max_generations):
            status = "stretch_done"
            break
        cands = cmaes_ask(state)
        save_state(state, sp)
        g = int(cands[0]["generation"])
        res = _run_batch(cl, root, ev, generation=g, candidates=[(x["eval_id"], x["params"]) for x in cands],
                         fidelity=state["fidelity"], phase="optimize", key=g, job_name=f"{prefix}_g{g:02d}",
                         deadline_s=remaining(), hooks=hooks)
        if res["status"] == "pending":
            status, report["pending_job"] = "pending", res["job_id"]
            break
        last = tell_and_stop(state, read(), c, baseline=baseline, array_width=array_width)
        save_state(state, sp)
        cl.record_phase_from_db(root, "optimize", generation=g, producer=producer, contract=c)
        h = state["history"][-1]
        report["generations"].append({"generation": g, "job_id": res["job_id"], "n": h["n"], "n_feasible": h["n_feasible"],
                                      "gen_best": h["gen_best_obj"], "gen_best_eval_id": h["gen_best_eval_id"],
                                      "improved": h["improved"], "stop_action": last["action"],
                                      "stop_rule": last.get("rule_id")})
        ran += 1
        health = _health(cl, root, c)
        if health is not None:
            report["generations"][-1]["health"] = {"fail": health["fail"], "warn": health["warn"]}
        _hf = (health or {}).get("fail") or []
        _progress(root, "drive", f"generation {g}",
                  f"done: {h['n']} run, {h['n_feasible']} feasible, generation best {_num(h['gen_best_obj'])} "
                  f"({h['gen_best_eval_id']})" + (", improved" if h["improved"] else "")
                  + f"; stop rules: {last['action']}" + (f" {last.get('rule_id')}" if last.get("rule_id") else "")
                  + (f"; health FAIL: {', '.join(_hf)}" if _hf else ""),
                  f"phases/optimize_gen{g:02d}_result.json; array {res['job_id']}")
    rows = read()
    if state.get("stop_reason"):
        report["stop"] = ({k: last.get(k) for k in ("rule_id", "reason", "provisional", "action")}
                          if last and last.get("stop") else {"reason": state["stop_reason"]})
    h_end = _health(cl, root, c)
    report.update({"status": status, "ended_at": _now(), "generations_run": ran,
                   "generations_total": int(state["generation"]),
                   "health": h_end,
                   "incumbent": {str(sf): _row_summary(incumbent(rows, sf)),
                                 **({str(tf): _row_summary(incumbent(rows, tf))} if tf and tf != sf else {})},
                   "next": _next_step(c, status, root, h_end)})
    _write_report(out, report)
    _hf = (report.get("health") or {}).get("fail") or []
    _progress(root, "drive", "stretch",
              f"{status}: {ran} generation(s) run in this call, {int(state['generation'])} in all"
              + (f"; stop: {state['stop_reason']}" if state.get("stop_reason") else "")
              + (f"; waiting on array {report['pending_job']}" if status == "pending" and report.get("pending_job") else "")
              + (f"; health FAIL: {', '.join(_hf)}" if _hf else ""), DRIVE_REPORT)
    return report


def confirm(study_root, contract, evaluator, *, phase, fidelity, top_k=1, from_fidelity=None, producer="cfd_worker",
            deadline_s=None, submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, manifest="run_manifest.json",
            rerun=False):
    """Run the incumbent at `from_fidelity` (default the screen fidelity), and up to top_k - 1 runners-up with
    different parameters, ONCE at `fidelity` as phase `phase`: `confirm` at the target fidelity after a provisional
    stop, `final_check` on the finer mesh after a single-fidelity campaign. A point already evaluated at `fidelity` is
    not run again. Writes the rows and phases/<phase>_result.json; returns what was run and the incumbent there, and
    `health` (campaign_lib.campaign_health after it, as drive reports it: HEALTHRESPONSE FAILs when the points at a
    fidelity all return one objective although they differ elsewhere, a case that does not read the parameters).
    `rerun` is that row's exit once the case is fixed: the points run again under new eval_ids, and their rows
    supersede EVERY earlier row at `fidelity` (campaign_lib.superseded_ids: no longer done, the incumbent, or judged by
    HEALTHRESPONSE); the DB stays append-only. A superseded row never counts as done here."""
    cl = _cl_required("confirm")
    root = Path(study_root)
    c = validate_contract(contract)
    ev = load_evaluator(evaluator)
    db = root / "results_db.jsonl"
    all_rows = [r for r in (db_rows(db) if db.is_file() else []) if r.get("phase") not in _LOCKBOX_PHASES]
    gone = cl.superseded_ids(all_rows) if hasattr(cl, "superseded_ids") else set()
    rows = [r for r in all_rows if r.get("eval_id") not in gone]
    src = from_fidelity or c["optimizer"].get("screen_fidelity")
    ranked = sorted((r for r in _latest_rows(rows).values() if _is_feasible(r) and r.get("fidelity") == src),
                    key=lambda r: float(r["objective"]))
    picks = []
    for r in ranked:
        if not any(_params_equal(p, r.get("params")) for p in picks):
            picks.append(dict(r["params"]))
        if len(picks) >= int(top_k):
            break
    if phase == "final_check":          # the final check runs the REPORTED result once it is written (validation
        try:                              # cases may have chosen another point than the training incumbent)
            mp_ = Path(manifest) if Path(manifest).is_absolute() else root / manifest
            bp = ((json.loads(mp_.read_text()).get("campaign_result") or {}).get("best") or {})
            bp = bp.get("parameters")
        except Exception:                 # noqa: BLE001 - no manifest yet: the incumbent
            bp = None
        if isinstance(bp, dict) and bp:
            picks = [dict(bp)]
    if not picks:
        raise TuningError(f"no feasible results_db row at fidelity {src!r} to confirm")
    done = lambda p: any(r.get("fidelity") == fidelity and _params_equal(p, r.get("params")) for r in rows)  # noqa: E731
    old = None
    if rerun:                             # the case at `fidelity` was fixed: run the points again, superseding its rows
        old = [r.get("eval_id") for r in rows if r.get("fidelity") == fidelity]
        if not old:
            raise TuningError(f"--rerun: no row at fidelity {fidelity!r} to supersede; run confirm without --rerun")
        todo = list(picks)
    else:
        todo = [p for p in picks if not done(p)]
    job = None
    if not todo and not any(r.get("phase") == phase for r in rows):
        # every point is already evaluated at this fidelity under another phase (e.g. a periodic confirmation of the
        # same incumbent): the number is known, so nothing is run and no empty phase file is written
        reused = [r for r in rows if r.get("fidelity") == fidelity and any(_params_equal(p, r.get("params")) for p in picks)]
        return {"status": "done", "phase": phase, "fidelity": fidelity, "from_fidelity": src, "job_id": None,
                "already_done": len(picks), "reused_from": sorted({r.get("phase") for r in reused}),
                "reused_eval_ids": [r.get("eval_id") for r in reused],
                "phase_file": None, "note": f"nothing run: these points were already evaluated at {fidelity}; their rows "
                                            f"and phase file ({sorted({r.get('phase') for r in reused})}) are the record",
                "points": [{"params": p, "rows": [_row_summary(r) for r in rows
                                                  if r.get("fidelity") == fidelity and _params_equal(p, r.get("params"))]}
                           for p in picks],
                "incumbent_at_fidelity": _row_summary(incumbent(rows, fidelity))}
    if todo:
        n0 = sum(1 for r in all_rows if r.get("phase") == phase)   # superseded rows keep their eval_ids
        res = _run_batch(cl, root, ev, generation=None,
                         candidates=[(f"{phase}_{n0 + i:02d}", p) for i, p in enumerate(todo)], fidelity=fidelity,
                         phase=phase, key=f"{phase}@{fidelity}#{n0}",
                         job_name=f"{str(getattr(ev, 'JOB_PREFIX', '') or 'opt')}_{phase}", deadline_s=deadline_s,
                         hooks={"submit_fn": submit_fn, "poll_fn": poll_fn, "sleep_fn": sleep_fn, "interval_s": interval_s},
                         supersedes=old)
        if res["status"] == "pending":
            return dict({"status": "pending", "job_id": res["job_id"], "phase": phase, "fidelity": fidelity},
                        **({"next": "confirm again with the same --rerun: it resumes this job"} if rerun else {}))
        job = res["job_id"]
    cl.record_phase_from_db(root, phase, producer=producer, contract=c)
    rows = db_rows(db)
    health = _health(cl, root, c)       # as after a drive generation: e.g. HEALTHRESPONSE, a new fidelity whose case
    hf = (health or {}).get("fail") or []   # returns one objective for every point (coefficients hard-coded in it)
    inc_f = incumbent(rows, fidelity) or {}
    _progress(root, "confirm", f"{phase} at {fidelity}",
              f"done: {len(todo)} point(s) run, {len(picks) - len(todo)} already there; best there "
              f"{_num(inc_f.get('objective'))} ({inc_f.get('eval_id')})" + (f"; health FAIL: {', '.join(hf)}" if hf else ""),
              f"phases/{phase}_result.json" + (f"; array {job}" if job else ""))
    return {"status": "done", "phase": phase, "fidelity": fidelity, "from_fidelity": src, "job_id": job,
            "already_done": len(picks) - len(todo),
            "points": [{"params": p, "rows": [_row_summary(r) for r in rows
                                              if r.get("fidelity") == fidelity and _params_equal(p, r.get("params"))]}
                       for p in picks],
            "incumbent_at_fidelity": _row_summary(incumbent(rows, fidelity)), "health": health}


def _request_mesh(request):
    """(inputs.mesh as a dict or None, problem or None) from a handoff request; a malformed one is a problem, not a crash."""
    if not isinstance(request, dict):
        return None, None
    inputs = request.get("inputs")
    if inputs is None:
        return None, None
    if not isinstance(inputs, dict):
        return None, f"the request's inputs is a {type(inputs).__name__}, not an object"
    mesh = inputs.get("mesh")
    if mesh is None:
        return None, None
    if not isinstance(mesh, dict):
        return None, (f"the request's inputs.mesh is {mesh!r}, not an object: it carries the mesh study's result "
                      "(production, finer, change_pct, tolerance_pct; for a suite also cases)")
    return mesh, None


def mesh_fidelity_problem(contract, request):
    """MESHFID where the contract is written, as far as the request can show it: the target fidelity is the
    requester's production mesh (for a suite, "production"); the finer mesh is for the final check only (it agrees
    with production by the mesh study's definition, so searching on it buys nothing); any other search fidelity
    states why in optimizer.fidelity_reason — a coarser mesh with its measured difference from production, a short
    run or an offline model with why it ranks candidates like production. plancheck MESHFID then checks a coarser
    mesh's difference against the levels. None when the request carries no mesh study."""
    mesh, prob = _request_mesh(request)
    if prob:
        return prob
    prod = (mesh or {}).get("production")
    if not prod:
        return None
    opt = (contract or {}).get("optimizer") or {}
    if str(opt.get("target_fidelity")) != str(prod):
        return f"optimizer.target_fidelity {opt.get('target_fidelity')!r} is not the requester's production mesh {prod!r}: the claim is made on it"
    finer = mesh.get("finer")
    search = {str(x) for x in (((contract or {}).get("screen") or {}).get("fidelity"), opt.get("screen_fidelity")) if x}
    if finer and str(finer) in search:
        return (f"the search runs on the finer mesh {finer!r}: it agrees with the production mesh {prod!r} within the "
                "tolerance and costs more — search on the production mesh; the finer mesh is for the final check only")
    other = sorted(search - {str(prod)})
    if other and not str(opt.get("fidelity_reason") or "").strip():
        return (f"search fidelity {other} is not the production mesh {prod!r} and the contract gives no "
                "optimizer.fidelity_reason: a coarser mesh is used only when it disagrees with production (state the "
                "measured difference); a short run or an offline model only with why it ranks candidates like production")
    return None


def mesh_name_problem(contract, request):
    """The optimized quantity must be one the mesh study tracked, by the same name: the requester's
    inputs.mesh.change_pct keys (cfd-mesh-independence). None when the request carries no mesh study, and for a
    suite (inputs.mesh.cases): its objective aggregates the cases, whose tracked quantities meshdepth checks per case."""
    mesh, prob = _request_mesh(request)
    if prob:
        return prob
    if not mesh or (isinstance(mesh.get("cases"), dict) and mesh.get("cases")):
        return None
    cp = mesh.get("change_pct")
    if not isinstance(cp, dict) or not cp:
        return None
    q = ((contract or {}).get("objective") or {}).get("quantity")
    if q not in cp:
        return (f"objective.quantity {q!r} is not a quantity the mesh study tracked {sorted(cp)} — name (and define) the "
                "objective exactly as the requester's mesh study did, or the mesh independence shown is not for it")
    return None


def run_design(study_root, contract, evaluator, *, design, phase, fidelity=None, producer="cfd_worker", deadline_s=None,
               submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, allow_unreviewed=False):
    """Run a fixed list of points (e.g. the screen from `tuning_lib.py screen`) as ONE array, resumably: points whose
    eval_id is already in the results DB are skipped, a submitted array is waited on, and phases/<phase>_result.json is
    written once every point has a row. `design` is that JSON (a dict with "cases") or the list itself. Call it again
    (e.g. with deadline_s=240 from a login-node command) until status is "done"."""
    res = _run_design(study_root, contract, evaluator, design=design, phase=phase, fidelity=fidelity, producer=producer,
                      deadline_s=deadline_s, submit_fn=submit_fn, poll_fn=poll_fn, sleep_fn=sleep_fn,
                      interval_s=interval_s, allow_unreviewed=allow_unreviewed)
    if res.get("status") == "done":
        inc = res.get("incumbent") or {}
        _progress(study_root, "run-points", f"phase {res.get('phase')} at {res.get('fidelity')}",
                  f"done: {res.get('n_rows')} row(s), {res.get('n_feasible')} feasible"
                  + (f", {res.get('skipped_existing')} already in the DB" if res.get("skipped_existing") else "")
                  + f"; best there {_num(inc.get('objective'))} ({inc.get('eval_id')})",
                  f"phases/{res.get('phase')}_result.json" + (f"; array {res['job_id']}" if res.get("job_id") else ""))
    return res


def _run_design(study_root, contract, evaluator, *, design, phase, fidelity=None, producer="cfd_worker", deadline_s=None,
                submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, allow_unreviewed=False):
    """run_design without its progress line (anchor_check writes its own)."""
    cl = _cl_required("run_design")
    root = Path(study_root)
    c = validate_contract(contract)
    ev = load_evaluator(evaluator)
    _design_review_gate(cl, root, contract, allow_unreviewed)   # the screen is the first spend of a campaign
    cases = design.get("cases") if isinstance(design, dict) else design
    if isinstance(design, (str, Path)):
        d = _load_json(design)
        cases = d.get("cases") if isinstance(d, dict) else d
    if not isinstance(cases, list) or not cases:
        raise TuningError("design has no cases")
    ids = [x.get("eval_id") for x in cases]
    dup = sorted({e for e in ids if ids.count(e) > 1})
    if dup or any(not e for e in ids):
        raise TuningError(f"design eval_ids must be present and unique (repeated: {dup[:5]})")
    fid = fidelity or (c.get("screen") or {}).get("fidelity")
    wrong = sorted({str(x.get("fidelity")) for x in cases if x.get("fidelity") and x.get("fidelity") != fid})
    if wrong:
        raise TuningError(f"design cases are marked fidelity {wrong} but would run at {fid!r}: pass --fidelity, one fidelity per call")
    db = root / "results_db.jsonl"
    by_db = {}
    for r in (db_rows(db) if db.is_file() else []):
        by_db[r.get("eval_id")] = r
    clash = [x["eval_id"] for x in cases if x["eval_id"] in by_db and isinstance(x.get("params"), dict)
             and not _params_equal(x["params"], by_db[x["eval_id"]].get("params"))]
    if clash:
        raise TuningError(f"design point(s) {clash[:5]} already have results_db rows with OTHER parameter values (an earlier "
                          "design): a revised design is a new screen with new names — `screen --id-prefix s2`, then "
                          "`run-points` and `identify --id-prefix s2`; the DB keeps every evaluation")
    have = set(by_db)
    todo = [x for x in cases if x.get("eval_id") not in have]
    other = sorted({x.get("phase") for x in todo if x.get("phase") and x.get("phase") != phase})
    if other == ["anchor"] and any(r.get("phase") == "anchor" for r in by_db.values()):
        other = []                        # a re-screen's own anchor: the evaluator already passed its anchor check
    if other and other != ["anchor"]:
        raise TuningError(f"the design's points are marked phase {other}, not {phase!r}: run it with --phase {other[0]} "
                          "(one phase per call; the design identify-local asks for around the optimum is --phase local)")
    if other:
        raise TuningError(f"design points of phase(s) {other} are not in the results DB yet: run them first — the anchor is "
                          "`tuning_lib.py anchor-check` (it runs the nominal point and records it), then this phase")
    if phase == "screen" and (root / "phases" / "screen_result.json").is_file():
        stray = [x["eval_id"] for x in todo if not _SCREEN_ID.match(str(x["eval_id"]))]
        if stray:                         # e.g. a design around the optimum: in the screen record it would mix into identify
            raise TuningError(f"the screen is recorded (phases/screen_result.json) and {stray[:3]} are not screen points: "
                              "give them their own phase — the design identify-local asks for around the optimum is "
                              "--phase local; a re-screen is `screen --id-prefix s2`")
    ap = root / "phases" / "anchor_result.json"
    if phase != "anchor" and ap.is_file():
        try:
            a_doc = json.loads(ap.read_text())
        except Exception:                 # noqa: BLE001
            a_doc = {}
        if a_doc.get("anchor_pass") is False:
            raise TuningError("the anchor check FAILED (phases/anchor_result.json): the evaluator does not reproduce the "
                              "known answer — fix it and re-run `anchor-check` before any screen or generation")
    import hashlib
    import time as _t
    by_id = {x["eval_id"]: x for x in cases}
    hooks = {"submit_fn": submit_fn, "poll_fn": poll_fn, "sleep_fn": sleep_fn, "interval_s": interval_s}
    job = None
    n_skipped = len(cases) - len(todo)    # points already in the DB when this call started
    t0 = _t.monotonic()
    for _ in range(2):                    # at most: finish this design's own interrupted batch, then the rest
        if not todo:
            break
        ck = (cl.checkpoint_read(root) or {}) if hasattr(cl, "checkpoint_read") else {}
        ck_key, ck_ids = ck.get("key", ck.get("generation")), list(ck.get("eval_ids") or [])
        ck_par = ck.get("params") if isinstance(ck.get("params"), list) else []
        own = (ck.get("status") == "submitted" and str(ck_key).startswith(f"{phase}@design#") and ck_ids
               and set(ck_ids) <= set(by_id) and len(ck_par) == len(ck_ids)
               and all(_params_equal(by_id[e].get("params"), p) and _params_equal(p, by_id[e].get("params"))
                       for e, p in zip(ck_ids, ck_par)))
        if own and ck.get("fidelity") not in (None, fid):
            raise TuningError(f"this design's batch (job {ck.get('job_id')}) was staged at fidelity {ck['fidelity']!r}, not "
                              f"{fid!r}: call again with --fidelity {ck['fidelity']}, so its rows name the mesh they ran on")
        if own:
            # this design's own batch (same points, same parameter values), interrupted, perhaps part-way through its
            # harvest: resume it, never resubmit. Ids alone are not enough: screen ids repeat between designs.
            key, batch = ck_key, [by_id[e] for e in ck_ids]
        else:
            if ck.get("status") == "submitted":
                why = (" with other parameter values (an earlier version of this design)"
                       if str(ck_key).startswith(f"{phase}@design#") and set(ck_ids) <= set(by_id) else "")
                raise TuningError(f"another batch is in flight in this study{why} (job {ck.get('job_id')}, {ck_key!r}): "
                                  "finish it first with the same call that started it (drive, confirm or run-points with "
                                  f"the same design), or `scancel {ck.get('job_id')}` and `tuning_lib.py abandon-batch "
                                  "<study_root> --reason ...` — never start a second batch over it")
            key = f"{phase}@design#" + hashlib.sha256(json.dumps(sorted(x["eval_id"] for x in todo)).encode()).hexdigest()[:12]
            batch = todo
        left = None if deadline_s is None else max(0.0, deadline_s - (_t.monotonic() - t0))   # one deadline per call
        res = _run_batch(cl, root, ev, generation=None, candidates=[(x["eval_id"], dict(x["params"])) for x in batch],
                         fidelity=fid, phase=phase, key=key, job_name=f"{str(getattr(ev, 'JOB_PREFIX', '') or 'opt')}_{phase}",
                         deadline_s=left, hooks=hooks)
        if res["status"] == "pending":
            return {"status": "pending", "job_id": res["job_id"], "phase": phase, "n_todo": len(todo)}
        job = res["job_id"]
        have = {r.get("eval_id") for r in db_rows(db)}
        todo = [x for x in cases if x.get("eval_id") not in have]
    now = {r.get("eval_id") for r in db_rows(db)}
    missing = [e for e in ids if e not in now]
    if missing:
        raise TuningError(f"{len(missing)} design point(s) have no results_db row after the batch ({missing[:5]}): not recorded as done")
    cl.record_phase_from_db(root, phase, producer=producer, contract=c)
    rows = [r for r in db_rows(db) if r.get("phase") == phase]
    return {"status": "done", "phase": phase, "fidelity": fid, "job_id": job, "n_rows": len(rows),
            "n_feasible": sum(1 for r in rows if _is_feasible(r)), "skipped_existing": n_skipped,
            "incumbent": _row_summary(incumbent(db_rows(db), fid))}


def anchor_check(study_root, contract, evaluator, *, producer="cfd_worker", deadline_s=None, submit_fn=None,
                 poll_fn=None, sleep_fn=None, interval_s=60, allow_unreviewed=False):
    """The anchor, run through the evaluator before any screen (cfd-evaluator-build step 3): the nominal parameters
    once, as eval_id `anchor_nominal` (the id `screen` gives it, so the screen then skips it), at the contract's
    anchor fidelity; the objective is compared with `anchor.expected` within `anchor.tol_frac`, and
    phases/anchor_result.json records anchor_pass, rows and tol_frac — which `campaign-result` copies into the
    manifest. A failed anchor makes run-points and drive refuse: the evaluator is wrong, not the physics."""
    root = Path(study_root)
    c = validate_contract(contract)
    anc = c.get("anchor") or {}
    exp, tol = anc.get("expected"), anc.get("tol_frac")
    if not (isinstance(exp, (int, float)) and not isinstance(exp, bool)) or not (isinstance(tol, (int, float)) and tol > 0):
        raise TuningError("the contract's anchor needs a numeric `expected` and a positive `tol_frac` (spec §6)")
    fid = anc.get("fidelity") or (c.get("optimizer") or {}).get("target_fidelity")
    nominal = {k: v["nominal"] for k, v in c["parameters"].items() if isinstance(v, dict) and "nominal" in v}
    res = _run_design(root, contract, evaluator, design=[{"eval_id": "anchor_nominal", "phase": "anchor", "params": nominal}],
                      phase="anchor", fidelity=fid, producer=producer, deadline_s=deadline_s, submit_fn=submit_fn,
                      poll_fn=poll_fn, sleep_fn=sleep_fn, interval_s=interval_s, allow_unreviewed=allow_unreviewed)
    if res["status"] == "pending":
        return dict(res, next="anchor-check again: it resumes this job")
    row = next((r for r in db_rows(root / "results_db.jsonl") if r.get("eval_id") == "anchor_nominal"), {})
    got = row.get("objective")
    num = isinstance(got, (int, float)) and not isinstance(got, bool)
    rel = abs(got - exp) / (abs(exp) or 1.0) if num else None
    passed = bool(num and _is_feasible(row) and rel <= tol)
    rows = [{"quantity": anc.get("quantity") or "objective", "expected": exp, "got": got, "rel_error": rel,
             "tol_frac": tol, "status": "PASS" if passed else "FAIL"}]
    cl = _cl_required("anchor_check")
    cl.record_phase_from_db(root, "anchor", producer=producer, contract=c,
                            extra={"anchor_pass": passed, "rows": rows, "tol_frac": tol, "fidelity": fid})
    _progress(root, "anchor-check", f"anchor at {fid}",
              f"{'PASS' if passed else 'FAIL'}: got {_num(got)}, expected {_num(exp)} (relative error {_num(rel)}, "
              f"tolerance {_num(tol)})", "phases/anchor_result.json" + (f"; array {res['job_id']}" if res.get("job_id") else ""))
    return {"status": "done", "anchor_pass": passed, "rows": rows, "fidelity": fid,
            "next": "screen: `run-points --phase screen`" if passed else
                    "FIX THE EVALUATOR (wrong sample, column, normalisation or case), then anchor-check again"}


CHECK_ROLES = ("validation", "guardrail")
VALIDATION_TOP_K = 3                # the best points at the target fidelity a role check covers (contract.validation.top_k)
ROLE_CHECK_TRIES = 2                # a failed role check is re-run once; after that it is reported as failed


def _takes_roles(ev):
    import inspect
    try:
        sp = inspect.signature(ev.stage).parameters
    except (TypeError, ValueError):
        return False
    return "roles" in sp or any(v.kind == v.VAR_KEYWORD for v in sp.values())


def _point_tag(obj):
    import hashlib
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:10]


def validation_due(contract, rows):
    """The role checks still missing: [(role, eval_id, params)] for the nominal parameters and the best
    contract.validation.top_k (default 3) points at the target fidelity, on each role the contract names. The points are
    the training rows there, whatever their phase: after a single-fidelity search the search's own best rows, after a
    multi-fidelity one the confirmed points. A point with a feasible row on a role's cases (any eval_id) is checked; a
    failed check is re-run once under a new eval_id (`<id>_r1`), and after ROLE_CHECK_TRIES failures it is left as
    failed (campaign-result then names it). Empty when the contract names no role or nothing is left to run."""
    c = contract if isinstance(contract, dict) else {}
    val = c.get("validation") or {}
    roles = [r for r in CHECK_ROLES if r in (val.get("roles") or [])]
    if not roles:
        return []
    tf = (c.get("optimizer") or {}).get("target_fidelity")
    k = int(val.get("top_k") or VALIDATION_TOP_K)
    nominal = {n: v["nominal"] for n, v in (c.get("parameters") or {}).items() if isinstance(v, dict) and "nominal" in v}
    ranked = sorted((r for r in _latest_rows(rows).values() if r.get("fidelity") == tf and _is_feasible(r)
                     and r.get("phase") not in _LOCKBOX_PHASES and r.get("phase") != "validation"
                     and isinstance(r.get("params"), dict)), key=lambda r: float(r["objective"]))
    points = []
    for r in ranked:
        if len(points) >= k:
            break
        if not _params_equal(r["params"], nominal) and not any(_params_equal(r["params"], p) for p in points):
            points.append(dict(r["params"]))
    ids = {r.get("eval_id") for r in rows}
    out = []
    for role in roles:
        rf = f"{tf}@{role}"
        for p, base in ([(nominal, f"{role}_nominal")] if nominal else []) + [(q, f"{role}_{_point_tag(q)}") for q in points]:
            at = [r for r in rows if r.get("fidelity") == rf and _params_equal(r.get("params"), p)]
            if any(_is_feasible(r) for r in at) or len(at) >= ROLE_CHECK_TRIES:
                continue                  # checked; or failed ROLE_CHECK_TRIES times: reported as failed, not run again
            eid, n = base, 0
            while eid in ids:
                n += 1
                eid = f"{base}_r{n}"
            out.append((role, eid, p))
    return out


def role_check(study_root, contract, evaluator, *, producer="cfd_worker", deadline_s=None, submit_fn=None, poll_fn=None,
               sleep_fn=None, interval_s=60, resume_only=False):
    """Score the nominal parameters and the best points at the target fidelity (validation_due) on the suite's validation and
    guardrail cases (contract.validation.roles), each once, at the target fidelity: the cases that choose and guard,
    never part of the objective. One batch per role: rows phase `validation`, fidelity `<target>@<role>`, eval_id
    `<role>_nominal` / `<role>_<sha10 of the parameters>`; then phases/validation_result.json. The evaluator stages a
    role's cases with stage(..., roles=(role,)) and names them in roles.json (cfd-evaluator-build step 4b). After a
    pending return, call it again: it resumes the same job. One deadline covers all its batches. Returns {status: done |
    pending | deadline (no time left for the next batch) | incomplete (checks still due after its passes, listed in
    `due`: call it again; the validation phase file is written only when nothing is due; `resume_only` harvests the
    batch in flight and returns done, writing the phase file only when nothing is due), checked (the eval_ids that ran), job_id}."""
    cl = _cl_required("role_check")
    root = Path(study_root)
    c = validate_contract(contract)
    if not (c.get("validation") or {}).get("roles"):
        raise TuningError("the contract has no validation block (validation.roles): nothing to check")
    ev = load_evaluator(evaluator)
    if not _takes_roles(ev):
        raise TuningError("the evaluator's stage() takes no `roles`, so it cannot stage the validation or guardrail cases: "
                          "give it stage(study_root, eval_id, params, fidelity, roles=(\"train\",)) (cfd-evaluator-build step 4b)")
    tf = c["optimizer"]["target_fidelity"]
    db = root / "results_db.jsonl"
    todo = validation_due(c, db_rows(db) if db.is_file() else [])
    post = str(getattr(ev, "POST_CMD", "") or "").strip() or None
    fn = getattr(ev, "array_kwargs", None)
    kw = fn(tf) if callable(fn) else getattr(ev, "ARRAY_KWARGS", None)
    prefix = str(getattr(ev, "JOB_PREFIX", "") or "opt")
    import time as _tm
    t_end = None if deadline_s is None else _tm.monotonic() + float(deadline_s)
    checked = []
    for _pass in range(ROLE_CHECK_TRIES + 1):  # a failed check is due again once: run until nothing is left to run
        todo = validation_due(c, db_rows(db) if db.is_file() else [])
        roles, infl = _role_order(cl, root, [r for r in CHECK_ROLES if any(x[0] == r for x in todo)])
        if resume_only:                    # a halted loop only harvests the batch already in flight
            roles = [r for r in roles if r == infl]
        if not roles:
            break
        for role in roles:
            cands = [(e, p) for rr, e, p in todo if rr == role]

            def stage(r, e, p, role=role):
                try:
                    d = ev.stage(r, e, p, tf, roles=(role,))
                except TuningError:
                    raise
                except Exception as exc:  # noqa: BLE001 - the evaluator's own failure: a refusal, not a traceback
                    raise TuningError(f"the evaluator's stage() failed for the {role} cases: {type(exc).__name__}: {exc}") from exc
                try:
                    ok = role in json.loads((Path(d) / "roles.json").read_text())
                except Exception:         # noqa: BLE001
                    ok = False
                if not ok:
                    raise TuningError(f"the evaluator staged {d} without roles.json naming {role!r}: it would score the "
                                      f"training cases as {role} — make stage() honour roles and write roles.json "
                                      "(cfd-evaluator-build step 4b)")
                return d
            rem = None if t_end is None else max(0.0, t_end - _tm.monotonic())
            if rem is not None and rem <= 0:
                return {"status": "deadline", "checked": checked, "job_id": None,
                        "next": "role-check again: the time ran out before the next batch"}
            res = cl.run_generation(root, None, cands, fidelity=f"{tf}@{role}", stage_fn=stage, run_cmd=ev.RUN_CMD,
                                    post_cmd=post, score_fn=None if post else getattr(ev, "score", None),
                                    job_name=f"{prefix}_{role[:3]}", array_kwargs=dict(kw or {}), phase="validation",
                                    checkpoint_key=_role_key(cl, root, role, cands), deadline_s=rem,
                                    submit_fn=submit_fn, poll_fn=poll_fn, sleep_fn=sleep_fn, interval_s=interval_s)
            if res["status"] == "pending":
                return {"status": "pending", "job_id": res["job_id"], "role": role, "checked": checked,
                        "next": "role-check again: it resumes this job"}
            checked += [r_.get("eval_id") for r_ in res.get("rows") or []]
        if resume_only:
            break
    left = validation_due(c, db_rows(db) if db.is_file() else [])
    if left and not resume_only:           # rare (a stale batch plus failures in both roles): never report done early
        return {"status": "incomplete", "checked": checked, "job_id": None, "due": [e for _r, e, _p in left],
                "next": f"role-check again: {len(left)} check(s) still due"}
    if checked and not left:
        cl.record_phase_from_db(root, "validation", producer=producer)
    return {"status": "done", "checked": checked, "job_id": None}


def final_eval(study_root, contract, evaluator, *, by="cfd_worker", producer="cfd_worker", deadline_s=None,
               submit_fn=None, poll_fn=None, sleep_fn=None, interval_s=60, manifest="run_manifest.json"):
    """The held-out evaluation, ONCE, after the parameters are frozen (spec §9: phase `final`, a lockbox contact).
    In order: refuse until the manifest has campaign_result.best (`campaign-result`) and lockbox.json names the test
    cases; resume this evaluation's own batch if it is in flight (no second contact); return the recorded rows if it
    already ran; refuse while another batch is in flight; otherwise record the lockbox contact FIRST (refused past
    the budget or for a phase lockbox.json does not allow), then stage the frozen parameters on the TEST cases
    (`evaluator.stage(..., roles=("test",))`), run them once at the target fidelity, and write the rows (phase
    `final`) and phases/final_result.json. `confirm` cannot do this: it would find the parameters already run at
    that fidelity on the training cases and run nothing."""
    import hashlib
    import inspect
    cl = _cl_required("final_eval")
    root = Path(study_root)
    c = validate_contract(contract)
    ev = load_evaluator(evaluator)
    try:
        sp = inspect.signature(ev.stage).parameters
        takes_roles = "roles" in sp or any(v.kind == v.VAR_KEYWORD for v in sp.values())
    except (TypeError, ValueError):
        takes_roles = False
    if not takes_roles:
        raise TuningError("the evaluator's stage() takes no `roles`, so it cannot stage the held-out cases: give it "
                          "stage(study_root, eval_id, params, fidelity, roles=(\"train\",)) (cfd-evaluator-build step 4b)")
    man = _load_json(root / manifest) if (root / manifest).is_file() else {}
    best = ((man.get("campaign_result") or {}).get("best") or {}) if isinstance(man, dict) else {}
    params = best.get("parameters") if isinstance(best, dict) else None
    if not isinstance(params, dict) or not params:
        raise TuningError("no campaign_result.best.parameters in the manifest: the parameters are not frozen — run "
                          "`campaign-result` first")
    lb = cl.lockbox_read(root) if hasattr(cl, "lockbox_read") else None
    if not isinstance(lb, dict) or not lb.get("test_cases"):
        raise TuningError("no lockbox.json naming test_cases: declare the held-out set first (campaign_lib.lockbox_init)")
    fid = (c.get("optimizer") or {}).get("target_fidelity")
    if not fid:
        raise TuningError("the contract declares no optimizer.target_fidelity: the held-out cases run at the claim's fidelity")
    tag = hashlib.sha256(json.dumps(params, sort_keys=True).encode()).hexdigest()[:10]
    key, eid = f"final@{tag}", f"final_{tag}"
    db = root / "results_db.jsonl"
    done = [r for r in (db_rows(db) if db.is_file() else []) if r.get("phase") == "final" and r.get("eval_id") == eid]
    ck = (cl.checkpoint_read(root) or {}) if hasattr(cl, "checkpoint_read") else {}
    resuming = ck.get("status") == "submitted" and ck.get("key") == key
    if done and not resuming:
        if not (root / "phases" / "final_result.json").is_file():   # harvested, then interrupted before the phase file
            cl.record_phase_from_db(root, "final", producer=producer, contract=c)
        return {"status": "done", "phase": "final", "already_done": True, "rows": [_row_summary(r) for r in done],
                "contacts_used": len(lb.get("contacts") or []), "note": "already evaluated: no new contact"}
    purpose = f"final held-out evaluation {eid} of the frozen parameters"
    contacted = any(eid in str(x.get("purpose", "")) for x in (lb.get("contacts") or []) if isinstance(x, dict))
    if not resuming and ck.get("status") == "submitted":
        try:
            st = cl.array_states(ck.get("job_id"), poll_fn, peek=True)   # a query: a local poll would run the batch
        except Exception:                 # noqa: BLE001 - cannot tell: assume it runs
            st = {}
        n_old = len(ck.get("eval_ids") or [])
        if not (st and len(st) >= n_old and all(v in getattr(cl, "_TERMINAL", ()) for v in st.values())):
            raise TuningError(f"another batch is in flight (job {ck.get('job_id')}, {ck.get('key')!r}): finish or abandon it "
                              "before the held-out evaluation, so no lockbox contact is spent on a run that cannot start")
    if not resuming and not contacted:   # this evaluation's contact, recorded once: a retry after a failure reuses it
        try:
            cl.lockbox_record(root, purpose, lb["test_cases"], by, "final")
        except RuntimeError as e:
            if type(e).__name__ != "CampaignError":
                raise
            raise TuningError(f"lockbox refused the held-out evaluation, nothing was run: {e}") from e
    post = str(getattr(ev, "POST_CMD", "") or "").strip() or None
    fn = getattr(ev, "array_kwargs", None)
    kw = fn(fid) if callable(fn) else getattr(ev, "ARRAY_KWARGS", None)
    def stage_test(r, e, p):
        try:
            d = ev.stage(r, e, p, fid, roles=("test",))
        except TuningError:
            raise
        except Exception as exc:          # noqa: BLE001 - the evaluator's own failure: a refusal, not a traceback
            raise TuningError(f"the evaluator's stage() failed for the held-out cases: {type(exc).__name__}: {exc} — fix "
                              "it and call final-eval again; the lockbox contact is kept for the retry") from exc
        rj = Path(d) / "roles.json"
        try:
            ok = "test" in json.loads(rj.read_text())
        except Exception:                 # noqa: BLE001
            ok = False
        if not ok:                        # the stager ignored roles: it would score the TRAINING flows as phase final
            Path(d).rename(Path(d).with_name(Path(d).name + ".rejected"))
            raise TuningError(f"the evaluator staged {d} without roles.json naming 'test': it would run the training flows "
                              "as the held-out evaluation — make stage() honour roles and write roles.json "
                              "(cfd-evaluator-build step 4b); the lockbox contact is kept for the retry")
        return d
    res = cl.run_generation(root, None, [(eid, dict(params))], fidelity=fid, stage_fn=stage_test, run_cmd=ev.RUN_CMD,
                            post_cmd=post, score_fn=None if post else getattr(ev, "score", None),
                            job_name=f"{str(getattr(ev, 'JOB_PREFIX', '') or 'opt')}_final", array_kwargs=dict(kw or {}),
                            phase="final", checkpoint_key=key, deadline_s=deadline_s, submit_fn=submit_fn,
                            poll_fn=poll_fn, sleep_fn=sleep_fn, interval_s=interval_s)
    if res["status"] == "pending":
        return {"status": "pending", "phase": "final", "job_id": res["job_id"], "next": "final-eval again: it resumes this job"}
    cl.record_phase_from_db(root, "final", producer=producer, contract=c)
    rows = [r for r in db_rows(db) if r.get("phase") == "final" and r.get("eval_id") == eid]
    _progress(root, "final-eval", f"held-out evaluation {eid} at {fid}",
              "done: " + (", ".join(f"{r.get('eval_id')} {_num(r.get('objective'))}" + ("" if _is_feasible(r) else " (failed)")
                                    for r in rows) or "no row recorded"),
              "phases/final_result.json" + (f"; array {res['job_id']}" if res.get("job_id") else ""))
    return {"status": "done", "phase": "final", "fidelity": fid, "job_id": res.get("job_id"),
            "rows": [_row_summary(r) for r in rows], "contacts_used": len((cl.lockbox_read(root) or {}).get("contacts") or [])}


def abandon_batch(study_root, *, reason, alive_fn=None):
    """The way out after `scancel`: mark the in-flight batch in optimizer/loop_checkpoint.json as abandoned (with the
    reason and time) so the next drive / confirm / run-points can start. Refused while Slurm still shows the job
    queued or running, and when no batch is in flight. Rows the cancelled job never harvested are not recorded; the
    next call runs those points again."""
    cl = _cl_required("abandon_batch")
    root = Path(study_root)
    ck = (cl.checkpoint_read(root) or {}) if hasattr(cl, "checkpoint_read") else {}
    if ck.get("status") != "submitted":
        raise TuningError(f"no batch is in flight (checkpoint status {ck.get('status')!r}): nothing to abandon")
    if not str(reason or "").strip():
        raise TuningError("abandon-batch needs --reason (why the job was cancelled): it is the study's record")
    job = ck.get("job_id")
    if str(job) in _local_jobs(root):     # a local batch: not while its runner or any task's process group lives
        why = _local_busy(root, job)
        if why:
            raise TuningError(f"the local batch {job} is still running ({why}): stop it first, then abandon it")
    elif (alive_fn or _job_alive)(str(job) if job else None):
        raise TuningError(f"job {job} is still queued or running (or Slurm cannot say): `scancel {job}` first, then abandon")
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    moved = []
    have = {r.get("eval_id") for r in (db_rows(root / "results_db.jsonl") if (root / "results_db.jsonl").is_file() else [])}
    for e, d in zip(ck.get("eval_ids") or [], ck.get("case_dirs") or []):   # aside, never deleted: the re-run stages
        if e in have:                     # fresh and no stale score is harvested; a point already recorded keeps its dir
            continue
        pd = Path(d) if Path(d).is_absolute() else root / d
        if pd.exists():
            dest = pd.with_name(f"{pd.name}.abandoned-{stamp}")
            pd.rename(dest)
            moved.append(str(dest))
    doc = dict(ck, status="abandoned", abandoned_at=_dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               abandon_reason=str(reason).strip(), case_dirs_moved_aside=moved)
    cl.checkpoint_write(root, doc)
    return {"abandoned": True, "job_id": job, "key": ck.get("key", ck.get("generation")), "eval_ids": ck.get("eval_ids"),
            "reason": doc["abandon_reason"], "case_dirs_moved_aside": moved,
            "next": "run the design (or drive / confirm) again: its points are re-run"}


def campaign_result(study_root, contract, *, manifest="run_manifest.json", accept_guardrail=None, uncertainty_gap=None,
                    state_path=None):
    """Write the manifest's campaign_result from the files, never by hand: best = incumbent(results_db,
    target_fidelity) with its parameters, stop_reason from the optimizer state (`state_path`, default
    STUDY_ROOT/optimizer/cmaes_state.pkl, the path `drive` writes; else the driver report), generations
    (best objective and failure rate of each, from the state history) and the DB path. Keys already there that this
    does not compute (anchor_result, test_evaluations, bounds_decision, plot) are kept. Idempotent: the manifest is
    rewritten only when the block changes, so a re-run never stales a verdict that hashed it. Returns the block.
    With contract.validation (select, the default), best is the point the role cases chose (campaign_lib
    validation_selection: the lowest validation score, or with guardrail cases alone the lowest training score, among
    the checked points that keep the guardrail cases), recorded in `selection`; it refuses when no point was checked, or when every one regresses on a guardrail and `accept_guardrail` (the link to the
    owner's acceptance) is not given. `uncertainty` states what is known about the result's uncertainty: the
    parameters' ranges near the optimum (optimizer/local_identifiability.json, `identify-local`) or, without it, the
    reason given as `uncertainty_gap`; the repeat spread of the best; the reference's own floor (the contract
    objective's reference_floor, else campaign_lib.reference_floor of plan.campaign.objective); the mesh effect at the
    final check. The gate (CAMPUNC) fails a result whose parameter uncertainty is neither quantified nor explained."""
    root = Path(study_root)
    c = validate_contract(contract)
    mp = Path(manifest) if Path(manifest).is_absolute() else root / manifest
    try:
        man = json.loads(mp.read_text()) if mp.is_file() else {}
    except ValueError as e:
        raise TuningError(f"{mp} is not valid JSON: {e}") from None
    if not isinstance(man, dict):
        raise TuningError(f"{mp} is not a JSON object")
    rows = db_rows(root / "results_db.jsonl")
    _gone = {str(x) for r in rows if isinstance(r.get("supersedes"), list) for x in r["supersedes"]}
    rows = [r for r in rows if r.get("eval_id") not in _gone]   # superseded rows (confirm --rerun) are not results
    tf = c["optimizer"].get("target_fidelity")
    inc = incumbent(rows, tf)
    if inc is None:
        raise TuningError(f"no feasible results_db row at the target fidelity {tf!r}: nothing to report as best")
    sel = None
    val = c.get("validation") or {}
    if val.get("roles") and val.get("select", True):
        due_now = validation_due(c, rows)
        if due_now:
            raise TuningError(f"{len(due_now)} role check(s) are still due ({[e for _r, e, _p in due_now][:6]}, re-runs of "
                              "failed ones included): run role-check again before campaign-result")
        clm = _campaign_lib()
        if clm is None or not hasattr(clm, "validation_selection"):
            raise TuningError("the contract chooses the result on the validation cases, but campaign_lib.validation_selection "
                              "is not available next to tuning_lib")
        if accept_guardrail is not None and not re.match(r"https?://\S+$", str(accept_guardrail).strip()):
            raise TuningError("--accept-guardrail must be the link to the owner's comment accepting the regression")
        vs = clm.validation_selection(rows, c, accept_breach=bool(accept_guardrail))
        if vs["status"] == "no_candidate":
            failed = [r.get("eval_id") for r in rows if str(r.get("fidelity", "")).startswith(f"{tf}@") and not _is_feasible(r)]
            raise TuningError(f"the contract chooses the result on its role cases (contract.validation), but {vs['reason']}"
                              + (f"; these role checks failed: {failed[:6]} (role-check re-runs a failed check once; "
                                 "after that, fix the evaluator's role cases and run them by hand)" if failed else ""))
        if vs["status"] == "all_breach":
            why = sorted({str(x["breach"]) for x in vs["candidates"] if x.get("breach")})
            raise TuningError(f"no checked point keeps the guardrail cases ({'; '.join(why)[:300]}): the owner decides; ask "
                              "them, and with their acceptance pass --accept-guardrail <link to their comment>")
        ch = vs["chosen"]
        inc = {"eval_id": ch["eval_id"], "objective": ch["objective"], "params": ch["params"]}
        sel = {"by": vs.get("by") or "validation", "status": vs["status"], "reason": vs["reason"], "validation": ch["validation"],
               "guardrail": ch["guardrail"],
               "candidates": [{k: x[k] for k in ("eval_id", "objective", "validation", "guardrail", "breach")}
                              for x in vs["candidates"]]}
        if vs["status"] == "chosen_accepted":
            sel["accepted"] = str(accept_guardrail).strip()
    sp = Path(state_path) if state_path else root / DRIVE_STATE
    if state_path and not sp.is_file():
        raise TuningError(f"--state {state_path}: no such file (without --state the study's {DRIVE_STATE} is read)")
    state = load_state(sp) if sp.is_file() else None
    try:
        rep = json.loads((root / DRIVE_REPORT).read_text()) if (root / DRIVE_REPORT).is_file() else {}
    except ValueError:
        rep = {}
    if state is None and not rep:
        raise TuningError(f"no optimizer record ({DRIVE_STATE}, {DRIVE_REPORT}): the stop reason and the generations would be "
                          "invented — run the optimizer with `drive` first, or give --state <the ask/tell state you used>")
    stop = (state or {}).get("stop_reason") or ((rep.get("stop") or {}).get("reason"))
    if not stop:
        raise TuningError("the optimizer has no stop reason yet (it has not stopped, or its last call ended in an error): "
                          "finish the campaign before writing campaign_result")
    gens = [{"generation": h["generation"], "objective": h.get("gen_best_obj"),
             "failure_rate": round(1.0 - float(h.get("feasibility_rate") or 0.0), 6)} for h in (state or {}).get("history", [])]
    dbp = root / "results_db.jsonl"
    try:
        dbrel = os.path.relpath(dbp, mp.parent)
    except ValueError:
        dbrel = str(dbp.resolve())
    block = dict(man.get("campaign_result") or {})
    block.update({"best": {"eval_id": inc["eval_id"], "fidelity": tf, "objective": inc["objective"],
                           "parameters": dict(inc.get("params") or {})},
                  "stop_reason": stop, "generations": gens, "results_db": dbrel, "written_by": "tuning_lib.campaign_result"})
    if sel:
        block["selection"] = sel
    else:
        block.pop("selection", None)
    unc = {}
    li = _load_json(root / LOCAL_IDENT) if (root / LOCAL_IDENT).is_file() else None
    gap = str(uncertainty_gap) if uncertainty_gap else None
    if isinstance(li, dict) and li.get("status"):
        cen = (li.get("centre") or {}).get("params")
        if not isinstance(cen, dict) or not _params_equal(cen, inc.get("params")):
            unc["parameters"] = {"status": "not_quantified", "basis": LOCAL_IDENT, "reason": (
                f"{LOCAL_IDENT} was computed around {(li.get('centre') or li.get('incumbent') or {}).get('eval_id')}, not "
                f"the reported best {inc['eval_id']}: run identify-local again with --around '{json.dumps(inc.get('params'))}'"
                + (f"; {gap}" if gap else ""))}
        elif not isinstance(li.get("pool"), dict):
            unc["parameters"] = {"status": "not_quantified", "basis": LOCAL_IDENT, "reason": (
                f"{LOCAL_IDENT} predates the fingerprint of the rows it fitted: run identify-local again"
                + (f"; {gap}" if gap else ""))}
        elif li["pool"].get("tag") != _pool_tag(_fit_pool(rows, li.get("fidelity"))):
            unc["parameters"] = {"status": "not_quantified", "basis": LOCAL_IDENT, "reason": (
                f"the rows identify-local fitted at {li.get('fidelity')} changed since it ran ({li['pool'].get('n')} -> "
                f"{len(_fit_pool(rows, li.get('fidelity')))} rows): run it again" + (f"; {gap}" if gap else ""))}
        elif li["status"] == "computed":
            unc["parameters"] = {"status": "quantified", "intervals": li.get("intervals"), "at_bound": li.get("at_bound") or [],
                                 "fit_minimum": li.get("fit_minimum"), "delta": li.get("delta"),
                                 "delta_source": li.get("delta_source"), "around": (li.get("centre") or {}).get("eval_id"),
                                 "around_params": cen, "basis": LOCAL_IDENT}
        elif li["status"] == "not_determined":
            unc["parameters"] = {"status": "not_determined", "flat_direction": li.get("flat_direction"),
                                 "reason": li.get("recommendation"), "basis": LOCAL_IDENT}
        else:                             # underdetermined, at_bound, delta_unknown, no_free_parameters: its own reason
            unc["parameters"] = {"status": "not_quantified", "basis": LOCAL_IDENT,
                                 "reason": gap or f"identify-local {li['status']}: {li.get('recommendation')}"}
    else:
        unc["parameters"] = {"status": "not_quantified", "reason": gap}
    reps = [float(r["objective"]) for r in rows if r.get("fidelity") == tf and _is_feasible(r)
            and r.get("phase") not in _LOCKBOX_PHASES and _params_equal(r.get("params"), inc.get("params"))]
    unc["repeat_spread"] = {"n": len(reps), "spread": max(reps) - min(reps)} if len(reps) >= 2 else None
    rf = (c.get("objective") or {}).get("reference_floor")
    if isinstance(rf, dict) and rf.get("value") is not None:
        unc["reference_floor"] = {"floor": rf.get("value"), "basis": rf.get("source") or "contract objective"}
    else:
        clm2 = _campaign_lib()
        camp = ((man.get("plan") or {}).get("campaign") or {}) if isinstance(man.get("plan"), dict) else {}
        unc["reference_floor"] = (clm2.reference_floor(camp.get("objective"), camp.get("suite")) if clm2 is not None
                                  and hasattr(clm2, "reference_floor") else None)
    fc = [float(r["objective"]) for r in rows if r.get("phase") == "final_check" and _is_feasible(r)
          and _params_equal(r.get("params"), inc.get("params"))]
    unc["mesh_effect"] = ({"final_check": fc[-1], "rel_change": abs(fc[-1] - float(inc["objective"])) / abs(fc[-1])}
                          if fc and fc[-1] else None)
    block["uncertainty"] = unc
    try:
        a_doc = json.loads((root / "phases" / "anchor_result.json").read_text())
    except Exception:                     # noqa: BLE001
        a_doc = None
    if isinstance(a_doc, dict) and "anchor_pass" in a_doc:   # anchor-check's record, never typed
        block["anchor_result"] = {"anchor_pass": a_doc["anchor_pass"], "rows": a_doc.get("rows") or [],
                                  "tol_frac": a_doc.get("tol_frac"), "source": "phases/anchor_result.json"}
    block.pop("written_at", None)
    changed = man.get("campaign_result") != block
    if changed:
        cl = _campaign_lib()
        if cl is not None and hasattr(cl, "manifest_merge"):   # locked: a task in the same wave may be merging too
            cl.manifest_merge(mp, {"campaign_result": block}, replace=("campaign_result",))
        else:
            man["campaign_result"] = block
            tmp = mp.with_name(mp.name + ".tmp")
            tmp.write_text(json.dumps(man, indent=2) + "\n")
            os.replace(tmp, mp)
    _progress(root, "campaign-result", "campaign_result",
              f"{'written' if changed else 'unchanged'}: best {inc['eval_id']} {_num(inc['objective'])} at {tf}; stop {stop}",
              f"{mp.name} campaign_result")
    return block


def _seconds(time_limit):
    """Seconds in a Slurm time limit, by Slurm's own grammar: M, M:S, H:M:S, D-H, D-H:M, D-H:M:S."""
    t = str(time_limit).strip()
    m = re.fullmatch(r"(\d+)-(\d+)(?::(\d+))?(?::(\d+))?", t)
    if m:
        d, h, mi, se = (int(x) if x else 0 for x in m.groups())
        return ((d * 24 + h) * 60 + mi) * 60 + se
    parts = t.split(":")
    if 1 <= len(parts) <= 3 and all(re.fullmatch(r"\d+", x) for x in parts):
        v = [int(x) for x in parts]
        if len(v) == 1:
            return 60 * v[0]                              # minutes
        if len(v) == 2:
            return 60 * v[0] + v[1]                       # minutes:seconds
        return 3600 * v[0] + 60 * v[1] + v[2]             # hours:minutes:seconds
    raise TuningError(f"time limit {time_limit!r} is not a Slurm time (M, M:S, H:M:S, D-H, D-H:M, D-H:M:S)")


def _minutes(time_limit):
    """Whole minutes in a Slurm time limit (_seconds)."""
    return _seconds(time_limit) // 60


def drive_script(path, study_root, *, site, time_limit, drive_args=(), python="python3", env_lines=(),
                 job_name="sh_drive", lib=None):
    """Write the ONE batch script that runs `tuning_lib.py drive` for a stretch. One task and no MPI: the driver only
    stages, submits each generation's array, waits and does the arithmetic. Its deadline is the wall time minus 10
    minutes (half of it for a short limit), so optimizer/drive_report.json is written before the scheduler stops the
    job. `drive_args` is a list of separate arguments, each quoted as one."""
    import shlex
    cl = _campaign_lib()
    if cl is None:
        raise TuningError("drive_script needs campaign_lib next to tuning_lib")
    if isinstance(site, dict) and isinstance(site.get("plan"), dict):
        site = site["plan"].get("environment") or {}
    mins = _minutes(time_limit)
    if mins < 2:
        raise TuningError(f"time limit {time_limit!r} is too short for a driver job")
    deadline = mins - 10 if mins > 20 else max(1, mins // 2)    # always ends before the scheduler's kill
    root = Path(study_root).resolve()
    lines = ["#!/usr/bin/env bash"]
    lines += cl.sbatch_directives(site, job_name=job_name, ntasks=1, time_limit=time_limit,
                                  output=str(root / "optimizer" / "drive_%j.out"))
    lines += ["set -uo pipefail", *cl.site_env_lines(site), *[str(x) for x in env_lines], f"cd {shlex.quote(str(root))} || exit 2",
              f"{python} {shlex.quote(str(Path(lib or __file__).resolve()))} drive {shlex.quote(str(root))} --deadline-min {deadline} "
              + " ".join(shlex.quote(str(a)) for a in drive_args)]
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n")
    os.chmod(p, 0o755)
    return {"script": str(p), "deadline_min": deadline, "time_limit": str(time_limit)}


# ============================================================================ CLI
def _load_json(path):
    return json.loads(Path(path).read_text())


def _load_baseline(path):
    if not path:
        return None
    d = _load_json(path)
    if isinstance(d, dict) and isinstance(d.get("inputs"), dict) and isinstance(d["inputs"].get("baseline"), dict):
        return d["inputs"]["baseline"]
    if isinstance(d, dict) and isinstance(d.get("baseline"), dict):
        return d["baseline"]
    return d


def _rel(a, path):
    """drive / confirm / drive-script: a relative path is relative to the study root, whatever the current directory."""
    if path is None:
        return None
    return str(path) if Path(path).is_absolute() else str(Path(a.study_root) / path)


def _emit(obj, out=None):
    text = json.dumps(obj, indent=2, sort_keys=False)
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(text + "\n")
    print(text)


def _cli_screen(a):
    c = validate_contract(a.contract)
    scr = c["screen"]
    seed = _screen_seed(scr["seed"], a.id_prefix)
    design = screen_design(c["parameters"], _screen_traj_count(c), scr["n_lhs"], seed, scr.get("levels", 4),
                           id_prefix=a.id_prefix)
    for d in design:
        d["fidelity"] = scr["fidelity"]
    _emit({"schema": SCHEMA_VERSION, "producer": "tuning_lib", "library_version": __version__, "seed": seed,
           "contract_seed": scr["seed"], "n_morris_traj": _screen_traj_count(c), "n_lhs": scr["n_lhs"],
           "levels": scr.get("levels", 4), "n_cases": len(design), "fidelity": scr["fidelity"], "cases": design}, a.out)


def _cli_identify(a):
    c = validate_contract(a.contract)
    phases = set(p.strip() for p in a.phases.split(",") if p.strip())
    in_phase = [r for r in db_rows(a.db) if r.get("phase") in phases]
    rows = screen_rows(in_phase, a.id_prefix)
    kept = {id(r) for r in rows}
    left_out = [str(r.get("eval_id")) for r in in_phase if id(r) not in kept]
    ident = c["screen"].get("identifiability") or {}
    v = identifiability(rows, c["parameters"], active_frac=float(ident.get("active_frac", 0.10)),
                        min_points_per_param=int(ident.get("min_points_per_param", 5)),
                        levels=int(c["screen"].get("levels", 4)), noise_floor=ident.get("noise_floor"))
    v["source"] = {"db": str(a.db), "phases": sorted(phases), "contract": str(a.contract), "id_prefix": a.id_prefix or None,
                   "rows_left_out": len(left_out), "rows_left_out_sample": left_out[:5]}
    _emit(v, a.out)


def _cli_ask(a):
    c = validate_contract(a.contract)
    rows = db_rows(a.db) if a.db else []
    if Path(a.state).exists():
        state = load_state(a.state)
    else:
        state = init_state(c, rows, verdict=a.verdict, array_width=a.array_width, x0=a.x0)
    cands = cmaes_ask(state)
    saved = save_state(state, a.state)
    _emit({"generation": cands[0]["generation"], "n": len(cands), "popsize": state["popsize"],
           "free": state["free"], "fixed": state["fixed"], "x0_eval_id": state.get("x0_eval_id"),
           "state": saved["state"], "sidecar": saved["sidecar"], "candidates": cands}, a.out)


def _cli_tell(a):
    state = load_state(a.state)
    rows = db_rows(a.db)
    c = validate_contract(a.contract) if a.contract else None
    g = state["generation"]
    sc = tell_and_stop(state, rows, c, baseline=_load_baseline(a.baseline), array_width=a.array_width)
    res = {"generation_told": g, "next_generation": state["generation"], **state["history"][-1],
           "optimizer_incumbent": {"eval_id": state["incumbent_eval_id"], "objective": state["incumbent_obj"]},
           "db_incumbent": _row_summary(incumbent(rows, state["fidelity"]))}
    if sc is not None:
        res["stop"] = sc
    saved = save_state(state, a.state)
    res.update(saved)
    _emit(res, a.out)


def _cli_stop(a):
    c = validate_contract(a.contract)
    state = load_state(a.state) if a.state and Path(a.state).exists() else None
    _emit(stop_check(c, db_rows(a.db), state=state, baseline=_load_baseline(a.baseline)), a.out)


def _cli_bounds(a):
    c = validate_contract(a.contract)
    _emit({"near_bound_frac": c["bounds_protocol"]["near_bound_frac"],
           "fidelity": c["optimizer"].get("screen_fidelity"),
           "bound_report": bound_report(db_rows(a.db), c["parameters"], c["bounds_protocol"]["near_bound_frac"],
                                        fidelity=c["optimizer"].get("screen_fidelity"))}, a.out)


def _cli_contract_check(a):
    doc = validate_contract(a.contract, baseline=_load_baseline(a.baseline))
    prob, warns = _screen_size(doc)
    if prob:
        raise TuningError(prob)
    mesh_checked = "no --baseline request given"
    if a.baseline:
        req = _load_json(a.baseline)
        prob = mesh_name_problem(doc, req) or mesh_fidelity_problem(doc, req)
        if prob:
            raise TuningError(prob)
        mesh = _request_mesh(req)[0] or {}
        if isinstance(mesh.get("cases"), dict) and mesh.get("cases"):
            mesh_checked = "a suite: target 'production' checked; per-case quantities are meshdepth's (MESHQTY[case])"
        elif mesh.get("change_pct"):
            mesh_checked = True
        else:
            mesh_checked = "the request carries no inputs.mesh.change_pct: objective name not checked against a mesh study"
    _emit({"ok": True, "contract": str(a.contract), "parameters": list(doc["parameters"]),
           "stop_rules": [r["id"] for r in doc["stop_rules"]], "basis_checked": a.baseline is not None,
           "mesh_name_checked": mesh_checked, "warnings": warns})


_LOCAL_HELP = ("run the batch here, one task after another, instead of submitting it to Slurm (a sandbox or a "
               "workstation; never a cluster login node). Without it, a host with no sbatch refuses the batch")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tuning_lib.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest", help="planted known-answer suite").set_defaults(fn=lambda a: _selftest())
    sub.add_parser("deps", help="install SALib/scipy/cma once (pip) and print versions").set_defaults(
        fn=lambda a: print(json.dumps({"python": sys.executable, "installed": (ensure_deps(install=True), dep_versions())[1]}, indent=2)))
    p = sub.add_parser("screen", help="Morris+LHS design (+anchor) from the contract")
    p.add_argument("--contract", required=True); p.add_argument("--out")
    p.add_argument("--id-prefix", default="", help="a re-screen of the same study: name its points <p>_screen_*")
    p.set_defaults(fn=_cli_screen)
    p = sub.add_parser("identify", help="identifiability verdict from results_db screen rows")
    p.add_argument("--contract", required=True); p.add_argument("--db", required=True); p.add_argument("--out")
    p.add_argument("--phases", default="screen,anchor")
    p.add_argument("--id-prefix", default="", help="the re-screen to analyse (the --id-prefix given to screen)")
    p.set_defaults(fn=_cli_identify)
    p = sub.add_parser("ask", help="propose one CMA-ES generation (init from the DB incumbent if no state)")
    p.add_argument("--contract", required=True); p.add_argument("--db"); p.add_argument("--state", required=True)
    p.add_argument("--verdict", help="identifiability_verdict.json (fixed_not_identifiable are held fixed)")
    p.add_argument("--array-width", type=int); p.add_argument("--x0", choices=["db_best", "nominal"], default="db_best")
    p.add_argument("--out"); p.set_defaults(fn=_cli_ask)
    p = sub.add_parser("tell", help="feed the pending generation back from results_db, then stop_check")
    p.add_argument("--contract"); p.add_argument("--db", required=True); p.add_argument("--state", required=True)
    p.add_argument("--baseline"); p.add_argument("--array-width", type=int); p.add_argument("--out"); p.set_defaults(fn=_cli_tell)
    p = sub.add_parser("stop", help="evaluate the stop rules against results_db")
    p.add_argument("--contract", required=True); p.add_argument("--db", required=True); p.add_argument("--state")
    p.add_argument("--baseline"); p.add_argument("--out"); p.set_defaults(fn=_cli_stop)
    p = sub.add_parser("bounds", help="near-bound report over feasible rows")
    p.add_argument("--contract", required=True); p.add_argument("--db", required=True); p.add_argument("--out"); p.set_defaults(fn=_cli_bounds)
    p = sub.add_parser("confirm-due", help="is a periodic target-fidelity confirmation due (skips an unchanged incumbent)")
    p.add_argument("--contract", required=True); p.add_argument("--db", required=True); p.add_argument("--cadence", type=int)
    p.set_defaults(fn=lambda a: _emit(confirmation_due(validate_contract(a.contract), db_rows(a.db), cadence=a.cadence)))
    p = sub.add_parser("drive", help="run optimizer generations as code (ask, array, harvest, tell, stop, phase files) for a stretch")
    p.add_argument("study_root"); p.add_argument("--contract", required=True)
    p.add_argument("--evaluator", required=True, help="tools/evaluator.py: stage(), RUN_CMD, POST_CMD or score(); relative paths are from study_root")
    p.add_argument("--state", help=f"ask/tell state (default STUDY_ROOT/{DRIVE_STATE})"); p.add_argument("--baseline")
    p.add_argument("--verdict", help="identifiability_verdict.json, used when the state is created")
    p.add_argument("--array-width", type=int); p.add_argument("--max-generations", type=int)
    p.add_argument("--deadline-min", type=float); p.add_argument("--poll-s", type=float, default=60.0)
    p.add_argument("--producer", default="cfd_worker")
    p.add_argument("--allow-unreviewed-design", action="store_true", help="a study that predates the design review")
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(drive(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), state_path=_rel(a, a.state),
                                            allow_unreviewed=a.allow_unreviewed_design,
                                            baseline=_load_baseline(_rel(a, a.baseline)), verdict=_rel(a, a.verdict), array_width=a.array_width,
                                            max_generations=a.max_generations, producer=a.producer, interval_s=a.poll_s,
                                            deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("confirm", help="run the incumbent (+ runners-up) once at a fidelity: confirm or final_check")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--phase", required=True, help="confirm | final_check"); p.add_argument("--fidelity", required=True)
    p.add_argument("--top-k", type=int, default=1); p.add_argument("--from-fidelity")
    p.add_argument("--deadline-min", type=float); p.add_argument("--poll-s", type=float, default=60.0)
    p.add_argument("--producer", default="cfd_worker")
    p.add_argument("--manifest", default="run_manifest.json", help="the manifest whose campaign_result.best a final_check runs")
    p.add_argument("--rerun", action="store_true",
                   help="HEALTHRESPONSE's exit, once the case is fixed: run the points again; the new rows supersede every earlier row at --fidelity")
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(confirm(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), phase=a.phase, fidelity=a.fidelity,
                                              top_k=a.top_k, from_fidelity=a.from_fidelity, producer=a.producer,
                                              manifest=a.manifest, rerun=a.rerun,
                                              interval_s=a.poll_s,
                                              deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("drive-script", help="write the one-task batch script that runs `drive` for a stretch")
    p.add_argument("study_root"); p.add_argument("--site", required=True, help="site facts JSON, or the run manifest (plan.environment); relative paths are relative to study_root")
    p.add_argument("--time", required=True, help="wall time HH:MM:SS; the driver stops 10 minutes before it")
    p.add_argument("--out", required=True); p.add_argument("--python", default="python3")
    p.add_argument("--env-line", action="append", default=[], help="a line run before the driver (e.g. activate the venv)")
    p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--state"); p.add_argument("--baseline"); p.add_argument("--verdict")
    p.add_argument("--array-width", type=int); p.add_argument("--max-generations", type=int)
    p.add_argument("--allow-unreviewed-design", action="store_true")
    def _cli_drive_script(a):
        args = ["--contract", a.contract, "--evaluator", a.evaluator] + (["--allow-unreviewed-design"] if a.allow_unreviewed_design else [])
        for flag, val in (("--state", a.state), ("--baseline", a.baseline), ("--verdict", a.verdict),
                          ("--array-width", a.array_width), ("--max-generations", a.max_generations)):
            if val is not None:
                args += [flag, str(val)]
        _emit(drive_script(_rel(a, a.out), a.study_root, site=_load_json(_rel(a, a.site)), time_limit=a.time, drive_args=args,
                           python=a.python, env_lines=a.env_line))
    p.set_defaults(fn=_cli_drive_script)
    p = sub.add_parser("run-points", help="run a fixed design (e.g. the screen) as one array, resumably; call again until done")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--design", required=True, help="the `screen` output JSON (cases) or a list of {eval_id, params}")
    p.add_argument("--phase", default="screen"); p.add_argument("--fidelity"); p.add_argument("--deadline-min", type=float)
    p.add_argument("--poll-s", type=float, default=60.0); p.add_argument("--producer", default="cfd_worker")
    p.add_argument("--allow-unreviewed-design", action="store_true", help="a study that predates the design review")
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(run_design(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), design=_rel(a, a.design),
                                                 allow_unreviewed=a.allow_unreviewed_design,
                                                 phase=a.phase, fidelity=a.fidelity, producer=a.producer, interval_s=a.poll_s,
                                                 deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("campaign-result", help="write the manifest's campaign_result (best, stop_reason, generations) from the files")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--manifest", default="run_manifest.json")
    p.add_argument("--accept-guardrail", help="the link to the owner's comment accepting a guardrail regression")
    p.add_argument("--uncertainty-gap", help="why the parameters' uncertainty is not quantified (no identify-local)")
    p.add_argument("--state", help=f"the ask/tell state the search used (default STUDY_ROOT/{DRIVE_STATE})")
    p.set_defaults(fn=lambda a: _emit(campaign_result(a.study_root, _rel(a, a.contract), manifest=_rel(a, a.manifest),
                                                      accept_guardrail=a.accept_guardrail,
                                                      uncertainty_gap=a.uncertainty_gap, state_path=_rel(a, a.state))))
    p = sub.add_parser("identify-local", help="identifiability near the optimum and each parameter's range (step 3)")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--fidelity")
    p.add_argument("--delta", type=float); p.add_argument("--radius-frac", type=float, default=0.15)
    p.add_argument("--verdict", help="identifiability_verdict.json (default: the study's own): its fixed_not_identifiable stay fixed")
    p.add_argument("--around", help="the centre's parameters as JSON (default: the reported result)")
    p.add_argument("--accept-guardrail", help="the link to the owner's acceptance, as given to campaign-result")
    p.add_argument("--out", default=LOCAL_IDENT)
    p.add_argument("--design-out", help="when the result asks for more points, write them here as a design for "
                                        "`run-points --phase local` (relative to study_root)")

    def _cli_identify_local(a):
        root = Path(a.study_root)
        vp = _rel(a, a.verdict) if a.verdict else (root / "identifiability_verdict.json")
        if a.verdict and not Path(vp).is_file():
            raise TuningError(f"--verdict {a.verdict}: no such file (without --verdict the study's own is used when present)")
        fx = (_load_json(vp) or {}).get("fixed_not_identifiable") if Path(vp).is_file() else None
        if a.accept_guardrail is not None and not re.match(r"https?://\S+$", str(a.accept_guardrail).strip()):
            raise TuningError("--accept-guardrail must be the link to the owner's comment accepting the regression")
        res = local_identifiability(db_rows(root / "results_db.jsonl"), _rel(a, a.contract), fidelity=a.fidelity,
                                    radius_frac=a.radius_frac, delta=a.delta, fixed=fx,
                                    accept_breach=bool(a.accept_guardrail),
                                    around=json.loads(a.around) if a.around else None)
        outp = Path(a.out) if Path(a.out).is_absolute() else root / a.out
        outp.parent.mkdir(parents=True, exist_ok=True)
        outp.write_text(json.dumps(res, indent=2) + "\n")
        if a.design_out is None:
            return _emit(res)
        if not res.get("more_points"):
            return _emit(dict(res, design={"path": None, "why": f"identify-local {res['status']} asks for no evaluation"}))
        c_ = validate_contract(_rel(a, a.contract))
        n0 = sum(1 for r in db_rows(root / "results_db.jsonl") if r.get("phase") == "local")
        des = _local_design(db_rows(root / "results_db.jsonl"), c_, res, seed=_screen_seed(c_["screen"]["seed"], f"local{n0}"))
        dp = Path(_rel(a, a.design_out))
        dp.parent.mkdir(parents=True, exist_ok=True)
        dp.write_text(json.dumps(des, indent=2) + "\n")
        _emit(dict(res, design={"path": str(dp), "n_cases": des["n_cases"], "phase": "local", "next": (
            f"run-points {a.study_root} --contract {a.contract} --evaluator tools/evaluator.py --design {a.design_out} "
            f"--phase local --fidelity {des['fidelity']}, then identify-local again")}))
    p.set_defaults(fn=_cli_identify_local)
    p = sub.add_parser("role-check", help="score the confirmed points on the validation and guardrail cases (contract.validation)")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--deadline-min", type=float); p.add_argument("--poll-s", type=float, default=60)
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(role_check(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), interval_s=a.poll_s,
                                                 deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("anchor-check", help="run the nominal point through the evaluator once and compare with the contract's anchor")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--deadline-min", type=float); p.add_argument("--poll-s", type=float, default=60)
    p.add_argument("--allow-unreviewed-design", action="store_true")
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(anchor_check(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), interval_s=a.poll_s,
                                                   allow_unreviewed=a.allow_unreviewed_design,
                                                   deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("final-eval", help="the held-out evaluation, once: frozen parameters on the lockbox test cases (phase final)")
    p.add_argument("study_root"); p.add_argument("--contract", required=True); p.add_argument("--evaluator", required=True)
    p.add_argument("--by", default="cfd_worker"); p.add_argument("--deadline-min", type=float); p.add_argument("--poll-s", type=float, default=60)
    p.add_argument("--local", action="store_true", help=_LOCAL_HELP)
    p.set_defaults(fn=lambda a: _emit(final_eval(a.study_root, _rel(a, a.contract), _rel(a, a.evaluator), by=a.by,
                                                 interval_s=a.poll_s,
                                                 deadline_s=None if a.deadline_min is None else 60.0 * a.deadline_min, **_executor(a))))
    p = sub.add_parser("abandon-batch", help="after scancel: mark the in-flight batch abandoned so the study can go on")
    p.add_argument("study_root"); p.add_argument("--reason", required=True)
    p.set_defaults(fn=lambda a: _emit(abandon_batch(a.study_root, reason=a.reason)))
    p = sub.add_parser("contract-check", help="validate a design.contract.json")
    p.add_argument("contract"); p.add_argument("--baseline"); p.set_defaults(fn=_cli_contract_check)
    a = ap.parse_args(argv)
    try:
        return a.fn(a) or 0
    except TuningError as e:
        sys.stderr.write(f"tuning_lib: {e}\n")
        return 2
    except RuntimeError as e:
        if type(e).__name__ != "CampaignError":   # campaign_lib's refusals are refusals here too, not tracebacks
            raise
        sys.stderr.write(f"tuning_lib: {e}\n")
        return 2


# ============================================================================ selftest
def _selftest():
    import tempfile
    deps = ensure_deps()
    np = deps["numpy"]
    n_ok = 0

    def check(cond, msg):
        nonlocal n_ok
        if not cond:
            raise AssertionError(f"FAIL: {msg}")
        n_ok += 1

    def raises(fn, msg):
        try:
            fn()
        except TuningError:
            check(True, msg)
        else:
            raise AssertionError(f"FAIL (no TuningError): {msg}")

    # ---- deps + versions ------------------------------------------------------------------
    v = dep_versions()
    check(all(v[k] for k in ("numpy", "scipy", "SALib", "cma")), "ensure_deps imported numpy, scipy, SALib, cma")

    # ---- batch_size -----------------------------------------------------------------------
    check(batch_size(7) == 9, "batch_size(7) == 9 (4+floor(3 ln 7))")
    check(batch_size(7, 4) == 12, "batch_size(7, 4) == 12 (rounded up to array width)")
    check(batch_size(1) == 8, "batch_size(1) == 8 (floor of 8)")
    check(batch_size(2, 12) == 12, "batch_size(2, 12) == 12")
    check(batch_size(20, 8) == 16, "batch_size(20, 8) == 16")
    check(batch_size(100) == 17, "batch_size(100) == 17")
    raises(lambda: batch_size(0), "batch_size(0) raises")

    # ---- the planted 7-parameter screen ---------------------------------------------------
    names = ["Cb1", "Cb2", "Cv1", "sigmaNut", "Cw2", "Cw3", "Cs"]
    bounds = {"Cb1": [0.095, 0.175], "Cb2": [0.40, 0.90], "Cv1": [4.0, 11.0], "sigmaNut": [0.50, 1.00],
              "Cw2": [0.05, 0.60], "Cw3": [1.2, 3.0], "Cs": [0.10, 0.60]}
    nominal = {"Cb1": 0.1355, "Cb2": 0.622, "Cv1": 7.1, "sigmaNut": 2.0 / 3.0, "Cw2": 0.3, "Cw3": 2.0, "Cs": 0.3}
    params = {n: {"nominal": nominal[n], "bounds": bounds[n], "source": "Spalart & Allmaras 1992 (selftest)",
                  "grounding": "cited"} for n in names}
    lb_a = np.array([bounds[n][0] for n in names]); ub_a = np.array([bounds[n][1] for n in names])

    def planted_screen_objective(p):
        # flat: Cw3, Cs | aliased as a SUM: Cv1 + sigmaNut | additive: Cb1, Cb2, Cw2
        xn = 2 * (np.array([p[n] for n in names]) - lb_a) / (ub_a - lb_a) - 1
        return (2.769e-3 + 0.4e-3 * xn[0] ** 2 + 0.25e-3 * xn[1] ** 2 + 0.3e-3 * xn[4] ** 2
                + 0.2e-3 * (xn[2] + xn[3]) ** 2 + 0.0 * xn[5] + 0.0 * xn[6])

    d1 = screen_design(params, 4, 12, 20261002)
    d2 = screen_design(params, 4, 12, 20261002)
    d3 = screen_design(params, 4, 12, 7)
    check(d1 == d2, "screen_design is deterministic for a seed")
    check(d1 != d3, "screen_design changes with the seed")
    check(len(d1) == 1 + 4 * 8 + 12, "screen_design count = anchor + r(k+1) + n_lhs = 45")
    check(d1[0]["eval_id"] == "anchor_nominal" and d1[0]["params"] == nominal, "anchor_nominal is the nominal point")
    check(all(bounds[n][0] <= c["params"][n] <= bounds[n][1] for c in d1 for n in names), "every design point within bounds")
    check(sum(1 for c in d1 if c["source"] == "morris") == 32 and sum(1 for c in d1 if c["source"] == "lhs") == 12,
          "32 Morris + 12 LHS points")

    def rows_from(design, fail_ids=(), fidelity="coarse"):
        out = []
        for c in design:
            ok = c["eval_id"] not in fail_ids
            out.append({"eval_id": c["eval_id"], "phase": c["phase"], "generation": None, "fidelity": fidelity,
                        "params": c["params"], "objective": planted_screen_objective(c["params"]) if ok else None,
                        "feasible": ok, "status": "converged" if ok else "failed"})
        return out

    rows = rows_from(d1, fail_ids=("screen_morris_05",))
    ver = identifiability(rows, params, active_frac=0.10, min_points_per_param=5)
    check(ver["n_morris_trajectories_total"] == 4 and ver["n_morris_trajectories_used"] == 3
          and ver["morris_trajectories_dropped"] == [0], "an infeasible Morris point drops its WHOLE trajectory (4 -> 3)")
    check(sorted(ver["fixed_not_identifiable"]) == ["Cs", "Cw3"], "the two planted flat parameters come back NOT IDENTIFIABLE")
    check(all(ver["morris"][n]["verdict"] != NOT_IDENTIFIABLE for n in ("Cb1", "Cb2", "Cv1", "sigmaNut", "Cw2")),
          "no sensitive parameter is called NOT IDENTIFIABLE")
    j = ver["joint_identifiability"]
    check(j["status"] == "computed", "joint model computed when points suffice")
    check(sorted(j["active_vars_modelled"]) == ["Cb1", "Cb2", "Cv1", "Cw2", "sigmaNut"], "active set = the 5 non-flat parameters")
    check(j["n_params_in_quadratic_model"] == 21 and j["n_feasible_points_used"] == 44, "21-coefficient model on 44 feasible points")
    check(ver["jointly_modelled_count"] == 5, "jointly_modelled_count == 5 (what prose may claim)")
    flat = j["flattest_direction_if_near_zero"]
    check(flat is not None and sorted(flat) == ["Cv1", "sigmaNut"], "Hessian isolates the aliased pair Cv1/sigmaNut as the flat direction")
    check(flat["Cv1"] * flat["sigmaNut"] < 0 and abs(abs(flat["Cv1"]) - 0.7071) < 0.05 and abs(abs(flat["sigmaNut"]) - 0.7071) < 0.05,
          "flat direction is (Cv1 - sigmaNut)/sqrt2: the SUM is constrained, the difference is not")
    check(j["condition_number"] > 1e6, "condition number reports the near-singular Hessian")
    check("jointly NON-identifiable" in j["recommendation"], "recommendation names the joint non-identifiability")
    print(f"  identifiability: fixed={ver['fixed_not_identifiable']} active={j['active_vars_modelled']} "
          f"flat_direction={ {k: round(v, 3) for k, v in flat.items()} } cond={j['condition_number']:.2e} "
          f"({j['n_feasible_points_used']} points, {j['n_params_in_quadratic_model']} coefficients)")

    # ---- the underdetermination guard -----------------------------------------------------
    d_small = screen_design(params, 3, 0, 20261002)
    ver_u = identifiability(rows_from(d_small), params, active_frac=0.10, min_points_per_param=5)
    ju = ver_u["joint_identifiability"]
    check(sorted(ver_u["fixed_not_identifiable"]) == ["Cs", "Cw3"], "guard case still screens the flat pair individually")
    check(ju["status"] == "underdetermined", "25 points for 21 coefficients (+5) -> status 'underdetermined'")
    check(ju["condition_number"] is None and ju["flattest_direction_if_near_zero"] is None and ju["eigenvalues"] is None,
          "underdetermined verdict carries NO eigenstructure numbers")
    check(ver_u["jointly_modelled_count"] == 0, "jointly_modelled_count == 0 when underdetermined")
    check("UNDERDETERMINED" in ju["recommendation"] and "26" in ju["recommendation"], "recommendation states the point count needed")
    print(f"  underdetermination guard: {ju['n_feasible_points_used']} points < {ju['points_required']} required "
          f"-> status={ju['status']!r}, jointly_modelled_count={ver_u['jointly_modelled_count']}")
    raises(lambda: identifiability(rows_from(d1)[:30], params), "incomplete Morris design (29 of 32 rows) raises")

    # ---- contract write / validate --------------------------------------------------------
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        baseline = {"objective_coarse": 2.736e-3, "objective_fine": 2.769e-3, "solve_s_coarse": 72, "cores_per_case": 4}
        fields = dict(producer="SelftestAgent", for_handoff="h-000", parameters=params,
                      frozen={"kappa": 0.41}, objective={"quantity": "Cf_RMSE", "aggregate": "rms",
                                                        "normalization": "tau_w/(0.5*rho*u_b^2)", "reference": "ref.dat"},
                      screen={"method": "morris+lhs", "n_morris_traj": 4, "n_lhs": 12, "fidelity": "coarse", "seed": 20261002,
                              "identifiability": {"individual": "morris_mu_star", "joint": "hessian_active_set", "min_points_per_param": 5}},
                      optimizer={"method": "cmaes", "popsize_rule": "max(4+3ln(n), 8) rounded to array width", "maxiter": 15,
                                 "x0": "db_best", "screen_fidelity": "coarse", "target_fidelity": "fine"},
                      stop_rules=[{"id": "STOP-A", "type": "target_met", "fidelity": "coarse", "basis": "0.9 * baseline.objective_coarse", "threshold": 0.9 * 2.736e-3},
                                  {"id": "STOP-B", "type": "budget", "max_generations": 15},
                                  {"id": "STOP-C", "type": "stall", "window": 4, "min_rel_improvement": 0.01, "max_restarts": 2},
                                  {"id": "STOP-D", "type": "feasibility_collapse", "min_feasible_fraction": 0.5}],
                      anchor={"quantity": "Cf_RMSE", "fidelity": "coarse", "expected": 2.736e-3, "tol_frac": 0.02},
                      bounds_protocol={"near_bound_frac": 0.08, "action": "report; widen only with a recorded bounds_decision"},
                      confirmation={"fidelity": "fine", "candidates": "db_best + up to 2 runners-up"},
                      failure_policy="report best-found as budget-limited")
        cpath = td / "contracts" / "design.contract.json"
        doc = write_contract(cpath, baseline=baseline, **fields)
        check(cpath.is_file() and doc["schema"] == 1 and doc["library_calls"] == DEFAULT_LIBRARY_CALLS, "write_contract writes a schema-1 contract")
        check(validate_contract(cpath, baseline=baseline)["for_handoff"] == "h-000", "validate_contract accepts it (basis within 1%)")
        bad = json.loads(json.dumps(doc)); del bad["anchor"]
        raises(lambda: validate_contract(bad), "missing field raises")
        bad = json.loads(json.dumps(doc)); del bad["stop_rules"][0]["fidelity"]
        raises(lambda: validate_contract(bad), "target_met without fidelity raises")
        bad = json.loads(json.dumps(doc)); del bad["stop_rules"][0]["basis"]
        raises(lambda: validate_contract(bad), "target_met without basis raises")
        bad = json.loads(json.dumps(doc)); bad["stop_rules"][0]["threshold"] = 2.49e-3
        raises(lambda: validate_contract(bad, baseline=baseline), "threshold 1.1% off its basis raises when the baseline is given")
        bad = json.loads(json.dumps(doc)); bad["parameters"]["Cs"]["grounding"] = "guessed"
        raises(lambda: validate_contract(bad), "grounding outside {cited, assumed} raises")
        bad = json.loads(json.dumps(doc)); bad["parameters"]["Cs"]["nominal"] = 0.9
        raises(lambda: validate_contract(bad), "nominal outside bounds raises")

        # ---- bound_report -------------------------------------------------------------------
        br_rows = [{"eval_id": "a", "phase": "screen", "fidelity": "coarse", "feasible": True, "objective": 1.0,
                    "params": {**nominal, "Cb1": 0.174, "Cs": 0.11}},
                   {"eval_id": "b", "phase": "screen", "fidelity": "coarse", "feasible": True, "objective": 0.5, "params": dict(nominal)},
                   {"eval_id": "c", "phase": "screen", "fidelity": "coarse", "feasible": False, "objective": None,
                    "params": {**nominal, "Cb1": 0.175}}]
        br = bound_report(br_rows, params, 0.08)
        check(br == [{"eval_id": "a", "objective": 1.0, "near": ["Cb1@ub", "Cs@lb"]}], "bound_report flags Cb1@ub and Cs@lb, skips interior and infeasible rows")

        # ---- CMA-ES on a planted quadratic --------------------------------------------------
        free = ["Cb1", "Cw2"]                               # Cs is FIXED (plays the non-identifiable role)
        t = {"Cb1": 0.2, "Cw2": 0.75}; w = {"Cb1": 1.5, "Cw2": 1.0}
        f_opt = 2.0e-3

        def planted_quadratic(p):
            s = 0.0
            for n in free:
                xn = (p[n] - bounds[n][0]) / (bounds[n][1] - bounds[n][0])
                s += w[n] * (xn - t[n]) ** 2
            return f_opt + 3.0e-3 * s

        x0 = dict(nominal)                                  # nominal maps to xn = 0.5 for Cb1 and Cw2
        f_x0 = planted_quadratic(x0)
        cq = json.loads(json.dumps(doc))
        # STOP-A declared from the measured x0 objective: 1% above the planted optimum, so the rule has to be
        # EARNED over several generations (0.9 x baseline would be met by the very first generation here)
        factor = (f_opt + 0.01 * (f_x0 - f_opt)) / f_x0
        cq["stop_rules"][0]["basis"] = f"{factor:.6f} * baseline.objective_coarse"
        cq["stop_rules"][0]["threshold"] = round(factor, 6) * f_x0
        base_q = {"objective_coarse": f_x0}
        pop = batch_size(len(free), 12)
        check(pop == 12, "popsize for 2 free parameters at array width 12 is 12")

        def run_campaign(contract, tag, objective_fn, fail_rng=None, max_gens=40, array_width=12):
            db = td / f"{tag}_results_db.jsonl"
            db_append(db, {"eval_id": "anchor_nominal", "phase": "anchor", "generation": None, "fidelity": "coarse",
                           "params": x0, "objective": objective_fn(x0), "feasible": True, "status": "converged"})
            inc0 = incumbent(db_rows(db), "coarse")
            st = cmaes_init(contract, dict(inc0["params"]), {n: bounds[n] for n in free}, pop, 20261002, fidelity="coarse")
            spath = td / f"{tag}_cmaes_state.pkl"
            save_state(st, spath)
            trace, last = [], None
            for _ in range(max_gens):
                st = load_state(spath)                          # every generation starts from disk, like a worker
                cands = cmaes_ask(st)
                save_state(st, spath)
                for c in cands:
                    fail = bool(fail_rng is not None and fail_rng.random() < 0.10)
                    db_append(db, {**c, "objective": None if fail else objective_fn(c["params"]),
                                   "feasible": not fail, "status": "failed" if fail else "converged"})
                st = load_state(spath)
                rows_now = db_rows(db)
                cmaes_tell(st, rows_now)
                sc = stop_check(contract, rows_now, state=st, baseline=base_q)
                trace.append({"gen": st["generation"] - 1, "stop": sc, "hist": st["history"][-1],
                              "db_inc": incumbent(rows_now, "coarse")})
                if sc["action"] == "restart":
                    cmaes_restart(st, array_width)
                elif sc["stop"]:
                    st["stop_reason"] = f"{sc['rule_id']}: {sc['reason']}"
                save_state(st, spath)
                last = sc
                if sc["stop"]:
                    break
            return st, trace, db, spath

        # (a) convergence under STOP-B only: STOP-A threshold made unreachable
        c_conv = json.loads(json.dumps(cq)); c_conv["stop_rules"][0]["threshold"] = 0.5 * f_x0
        c_conv["stop_rules"][0]["basis"] = "0.5 * baseline.objective_coarse"
        c_conv["stop_rules"][2]["min_rel_improvement"] = 0.0    # stall rule disarmed: this run measures convergence
        st, trace, db, spath = run_campaign(c_conv, "conv", planted_quadratic, fail_rng=np.random.default_rng(3))
        inc = incumbent(db_rows(db), "coarse")
        rel_gap = (inc["objective"] - f_opt) / (f_x0 - f_opt)
        dist = max(abs((inc["params"][n] - bounds[n][0]) / (bounds[n][1] - bounds[n][0]) - t[n]) for n in free)
        check(trace[-1]["stop"]["rule_id"] == "STOP-B" and len(trace) == 15,
              f"budget rule STOP-B fires after exactly 15 generations (got {trace[-1]['stop']['rule_id']} after {len(trace)})")
        check(rel_gap <= 1e-3, f"incumbent captures >= 99.9% of the planted improvement (gap {rel_gap:.2e}, |xn-t|max {dist:.2e})")
        check(all(abs(r["params"]["Cs"] - nominal["Cs"]) < 1e-12 for r in db_rows(db) if r["phase"] == "optimize"),
              "fixed parameter Cs stays at nominal in every candidate")
        check(all(bounds[n][0] <= r["params"][n] <= bounds[n][1] for r in db_rows(db) for n in free), "every candidate within bounds")
        pen = [h["hist"] for h in trace if h["hist"]["n_feasible"] < h["hist"]["n"]]
        check(len(pen) > 0, "the 10% synthetic failure rate exercised the penalty path")
        for h in pen:
            g = h["generation"]
            worst = max(r["objective"] for r in db_rows(db) if r["phase"] == "optimize" and r["generation"] == g and r["feasible"])
            check(abs(h["penalty"] - PENALTY_FACTOR * worst) < 1e-15, f"gen {g}: penalty == 1.10 x worst feasible objective")
            break
        db_inc = incumbent(db_rows(db), "coarse")
        check(db_inc["objective"] <= min(r["objective"] for r in db_rows(db) if _is_feasible(r)), "incumbent is the results_db minimum (CAMPDBMIN)")
        side = json.loads(_sidecar_path(spath).read_text())
        check(side["generation"] == 15 and side["stop_reason"].startswith("STOP-B") and side["cma_version"] == v["cma"]
              and side["library_version"] == __version__ and side["incumbent_obj"] is not None and "incumbent" in side,
              "sidecar carries generation, incumbent, incumbent_obj, stop_reason, library versions")
        raises(lambda: cmaes_ask(load_state(spath)), "ask on a stopped state raises")
        print(f"  cma-es convergence: 15 generations x popsize {pop} (10% synthetic failures): incumbent gap "
              f"{rel_gap:.2e} of the available improvement, max |xn - planted| = {dist:.2e}, stop={trace[-1]['stop']['rule_id']}")

        # (b) STOP-A fires at the declared threshold, not before
        st, trace, db, spath = run_campaign(cq, "stopA", planted_quadratic)
        thr = cq["stop_rules"][0]["threshold"]
        check(trace[-1]["stop"]["rule_id"] == "STOP-A" and trace[-1]["stop"]["stop"], "STOP-A (target_met) fires")
        check(2 <= len(trace) <= 15, f"STOP-A fired within 15 generations and not trivially at gen 0 (at generation {len(trace)-1})")
        check(trace[-1]["db_inc"]["objective"] <= thr, "incumbent at STOP-A is <= the declared threshold")
        check(all(h["db_inc"]["objective"] > thr for h in trace[:-1]), "STOP-A did not fire while the DB incumbent was above threshold")
        check(trace[-1]["stop"]["incumbent"]["eval_id"] == trace[-1]["db_inc"]["eval_id"], "stop_check reports the DB incumbent")
        raises(lambda: stop_check(cq, db_rows(db), state=st, baseline={"objective_coarse": 1.5 * f_x0}),
               "stop_check refuses a threshold that contradicts its basis")
        print(f"  cma-es STOP-A: threshold {thr:.6e} ({cq['stop_rules'][0]['basis']}, baseline {f_x0:.6e}) met at generation {len(trace)-1} "
              f"by {trace[-1]['db_inc']['eval_id']} = {trace[-1]['db_inc']['objective']:.6e}")

        # (c) a flat objective stalls: two restarts, then STOP-C
        c_flat = json.loads(json.dumps(cq)); c_flat["stop_rules"][1]["max_generations"] = 40
        st, trace, db, spath = run_campaign(c_flat, "flat", lambda p: f_x0)
        actions = [h["stop"]["action"] for h in trace]
        check(actions.count("restart") == 2 and actions[-1] == "stop" and trace[-1]["stop"]["rule_id"] == "STOP-C",
              "stall rule: 2 restarts then STOP-C")
        check([h["gen"] for h in trace if h["stop"]["action"] == "restart"] == [3, 7] and len(trace) == 12,
              "restarts after generations 3 and 7 (window 4), stop after generation 11")
        check(st["restarts_used"] == 2 and st["restarts"][0]["popsize"] == 24 and st["restarts"][1]["popsize"] == 36,
              "restart popsize x1.5 rounded up to the array width (12 -> 24 -> 36)")
        check(st["restarts"][0]["sigma0"] == 0.375 and st["restarts"][1]["sigma0"] == 0.5, "restart sigma0 x1.5, capped at 0.5")
        print(f"  cma-es stall: restarts after generations {[h['gen'] for h in trace if h['stop']['action'] == 'restart']} "
              f"(popsize {[r['popsize'] for r in st['restarts']]}), STOP-C after generation {trace[-1]['gen']}")

        # (d) a generation with no feasible row -> STOP-D, optimizer not told
        c_d = json.loads(json.dumps(cq))
        db = td / "collapse_results_db.jsonl"
        db_append(db, {"eval_id": "anchor_nominal", "phase": "anchor", "generation": None, "fidelity": "coarse",
                       "params": x0, "objective": f_x0, "feasible": True, "status": "converged"})
        st = cmaes_init(c_d, x0, {n: bounds[n] for n in free}, pop, 1, fidelity="coarse")
        for c in cmaes_ask(st):
            db_append(db, {**c, "objective": None, "feasible": False, "status": "failed"})
        cmaes_tell(st, db_rows(db))
        check(st["history"][-1]["told"] is False and st["history"][-1]["feasibility_rate"] == 0.0, "all-infeasible generation is recorded, not told")
        sc = stop_check(c_d, db_rows(db), state=st, baseline=base_q)
        check(sc["stop"] and sc["rule_id"] == "STOP-D", "feasibility_collapse STOP-D fires on an all-infeasible generation")
        raises(lambda: cmaes_tell(st, []), "tell with nothing pending raises")
        st2 = cmaes_init(c_d, x0, {n: bounds[n] for n in free}, pop, 1, fidelity="coarse")
        cmaes_ask(st2)
        raises(lambda: cmaes_tell(st2, db_rows(db)[:1]), "tell with missing candidate rows raises")

        # ---- save / load reproduces the next ask ---------------------------------------------
        sA = cmaes_init(cq, x0, {n: bounds[n] for n in free}, pop, 20261002, fidelity="coarse")
        spath = td / "repro.pkl"
        save_state(sA, spath)
        askA = cmaes_ask(sA)
        askB = cmaes_ask(load_state(spath))
        check(askA == askB, "a saved state reproduces the first ask exactly")
        sC = cmaes_init(cq, x0, {n: bounds[n] for n in free}, pop, 20261002, fidelity="coarse")
        np.random.seed(12345)                               # perturb the GLOBAL RNG: must not matter
        check(cmaes_ask(sC) == askA, "same seed -> same ask regardless of the global numpy RNG")
        rows_g0 = [{**c, "objective": planted_quadratic(c["params"]), "feasible": True, "status": "converged"} for c in askA]
        cmaes_tell(sA, rows_g0)
        save_state(sA, spath)
        nextA = cmaes_ask(sA)
        nextB = cmaes_ask(load_state(spath))
        check(nextA == nextB and nextA[0]["generation"] == 1, "after tell, save/load reproduces the NEXT ask")
        check(cmaes_ask(sA) == nextA, "re-asking a pending generation returns the same candidates (idempotent resume)")
        check(nextA[0]["eval_id"] == "optimize_gen01_00", "eval_ids are optimize_genGG_II")

        # ---- the campaign driver: the same campaign as the hand loop, run as code ---------------
        class _Ev:                                          # a fake evaluator: params.json in, the planted objective out
            RUN_CMD, JOB_PREFIX = "true", "t"

            def __init__(self, fn, fine_factor=1.01):
                self.fn, self.ff = fn, fine_factor

            def stage(self, root, eid, prm, fidelity):
                d = Path(root) / "runs" / eid
                d.mkdir(parents=True, exist_ok=True)
                (d / "in.json").write_text(json.dumps({"params": prm, "fidelity": fidelity}))
                return str(d)

            def score(self, case_dir):
                d = json.loads((Path(case_dir) / "in.json").read_text())
                return {"objective": self.fn(d["params"]) * (self.ff if d["fidelity"] == "fine" else 1.0),
                        "feasible": True, "status": "ok"}

        jobs = {"next": 7000, "n": {}, "submits": 0}

        def f_submit(script):
            jobs["next"] += 1; jobs["submits"] += 1
            jobs["n"][str(jobs["next"])] = int(re.search(r"--array=0-(\d+)", Path(script).read_text()).group(1)) + 1
            return str(jobs["next"])

        def f_poll(jid):
            return {i: "COMPLETED" for i in range(jobs["n"][str(jid)])}

        hooks = dict(submit_fn=f_submit, poll_fn=f_poll, sleep_fn=lambda s: None)
        verdict = {"fixed_not_identifiable": [n for n in names if n not in free]}

        def new_study(tag):
            r = td / tag
            (r / "optimizer").mkdir(parents=True)
            db_append(r / "results_db.jsonl", {"eval_id": "anchor_nominal", "phase": "anchor", "generation": None,
                                               "fidelity": "coarse", "params": x0, "objective": planted_quadratic(x0),
                                               "feasible": True, "status": "converged"})
            return r

        _, ref_trace, ref_db, _ = run_campaign(cq, "drive_ref", planted_quadratic)
        ref = {r["eval_id"]: r for r in db_rows(ref_db) if r["phase"] == "optimize"}
        ds = new_study("drive_a")
        rep = drive(ds, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, **hooks)
        got = {r["eval_id"]: r for r in db_rows(ds / "results_db.jsonl") if r["phase"] == "optimize"}
        check(rep["status"] == "stopped" and rep["stop"]["rule_id"] == "STOP-A" and rep["generations_run"] == len(ref_trace),
              f"drive runs the campaign to the same stop as the hand loop (STOP-A after {len(ref_trace)} generations)")
        check(set(got) == set(ref) and all(_params_equal(ref[e]["params"], got[e]["params"])
                                           and abs(ref[e]["objective"] - got[e]["objective"]) < 1e-15 for e in ref),
              "drive writes exactly the hand loop's results_db: same eval_ids, parameters and objectives (same seed)")
        check(all(cl_phase.is_file() for cl_phase in (ds / "phases" / f"optimize_gen{g:02d}_result.json" for g in range(len(ref_trace)))),
              "drive writes phases/optimize_genNN_result.json for every generation")
        check(jobs["submits"] == len(ref_trace) and rep["incumbent"]["coarse"]["eval_id"] == ref_trace[-1]["db_inc"]["eval_id"],
              "one array per generation; the report's incumbent is the DB incumbent")
        check("CONFIRM" in rep["next"] and "--fidelity fine" in rep["next"],
              "a stop decided at the screen fidelity points the lead at CONFIRM at the target fidelity")
        check(json.loads((ds / DRIVE_REPORT).read_text())["status"] == "stopped", "optimizer/drive_report.json is on disk")
        n_sub = jobs["submits"]
        rep2 = drive(ds, cq, _Ev(planted_quadratic), baseline=base_q, **hooks)
        check(rep2["status"] == "stopped" and rep2["generations_run"] == 0 and jobs["submits"] == n_sub,
              "drive on a stopped study does nothing and says so")

        # stretches, a deadline mid-generation, and a resume that waits on the SAME job
        ds_b = new_study("drive_b")
        r1 = drive(ds_b, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12,
                   max_generations=2, **hooks)
        check(r1["status"] == "stretch_done" and r1["generations_run"] == 2 and r1["next"].startswith("drive again"),
              "max_generations ends a stretch after 2 generations")
        tick = {"t": 0.0}

        def f_clock():
            tick["t"] += 0.75
            return tick["t"]
        r2 = drive(ds_b, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, deadline_s=1.0, clock=f_clock,
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None)
        check(r2["status"] == "pending" and r2["pending_job"] == str(jobs["next"]) and r2["generations_run"] == 0,
              "a deadline while the array runs ends the call 'pending' with the job id")
        r3 = drive(ds_b, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12,
                   submit_fn=lambda s: (_ for _ in ()).throw(AssertionError("resubmitted")) if "g02" in Path(s).name else f_submit(s),
                   poll_fn=f_poll, sleep_fn=lambda s: None)
        got_b = {r["eval_id"]: r for r in db_rows(ds_b / "results_db.jsonl") if r["phase"] == "optimize"}
        check(r3["status"] == "stopped" and set(got_b) == set(ref)
              and all(abs(ref[e]["objective"] - got_b[e]["objective"]) < 1e-15 for e in ref),
              "stretch + deadline + resume reach the same DB as one uninterrupted run, with no resubmission")

        # a scheduled confirmation runs between generations, once per new incumbent
        c_pc = json.loads(json.dumps(cq)); c_pc["optimizer"]["periodic_fine_confirmation"] = {"cadence_generations": 2}
        ds_c = new_study("drive_c")
        rc_ = drive(ds_c, c_pc, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12,
                    max_generations=4, **hooks)
        conf = [r for r in db_rows(ds_c / "results_db.jsonl") if r["phase"] == "confirm_periodic"]
        check(len(rc_["confirmations"]) == 2 and [x["after_generation"] for x in rc_["confirmations"]] == [2, 4][:len(rc_["confirmations"])]
              and len(conf) == len(rc_["confirmations"]) and all(r["fidelity"] == "fine" and r["generation"] is None for r in conf)
              and (ds_c / "phases" / "confirm_periodic_result.json").is_file(),
              "periodic confirmations run at the target fidelity after generations 2 and 4, with their phase file")
        inc2 = rc_["confirmations"][0]["of"]
        check(any(r["eval_id"] == inc2 for r in db_rows(ds_c / "results_db.jsonl")) and rc_["generations_run"] == 4,
              "the confirmation is of the DB incumbent at that point; the stretch still ran its 4 generations")

        # single fidelity (the production mesh): no periodic confirmation, the next step is the final check
        c_sf = json.loads(json.dumps(c_pc)); c_sf["optimizer"]["target_fidelity"] = "coarse"
        ds_d = new_study("drive_d")
        rd = drive(ds_d, c_sf, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, **hooks)
        check(rd["status"] == "stopped" and not rd["confirmations"]
              and not any(r["fidelity"] == "fine" for r in db_rows(ds_d / "results_db.jsonl"))
              and "final check" in rd["next"] and "--fidelity fine" in rd["next"],
              "single-fidelity: no periodic confirmation; the next step is the final check once on the finer mesh")
        fc = confirm(ds_d, c_sf, _Ev(planted_quadratic), phase="final_check", fidelity="fine", **hooks)
        fr = [r for r in db_rows(ds_d / "results_db.jsonl") if r["phase"] == "final_check"]
        check(fc["status"] == "done" and len(fr) == 1 and fr[0]["eval_id"] == "final_check_00" and fr[0]["fidelity"] == "fine"
              and _params_equal(incumbent(db_rows(ds_d / "results_db.jsonl"), "coarse")["params"], fr[0]["params"])
              and (ds_d / "phases" / "final_check_result.json").is_file(),
              "confirm runs the incumbent once on the finer mesh as phase final_check, with its phase file")
        n_sub = jobs["submits"]
        fc2 = confirm(ds_d, c_sf, _Ev(planted_quadratic), phase="final_check", fidelity="fine", **hooks)
        check(fc2["already_done"] == 1 and jobs["submits"] == n_sub
              and len([r for r in db_rows(ds_d / "results_db.jsonl") if r["phase"] == "final_check"]) == 1,
              "confirm is idempotent: a point already run at that fidelity is not run again")
        fc3 = confirm(ds, cq, _Ev(planted_quadratic), phase="confirm", fidelity="fine", top_k=2, **hooks)
        check(fc3["status"] == "done" and len(fc3["points"]) == 2 and not _params_equal(fc3["points"][0]["params"], fc3["points"][1]["params"]),
              "confirm --top-k 2 runs the incumbent and the best runner-up with different parameters")

        # ---- review fixes: a crash leaves an error report, never the previous one; interrupted work is caught up
        ds_e = new_study("drive_e")
        drive(ds_e, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=1, **hooks)

        class _Boom(_Ev):
            def stage(self, root, eid, prm, fidelity):
                raise RuntimeError("stage failed on purpose")
        try:
            drive(ds_e, cq, _Boom(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks)
            crashed = False
        except RuntimeError:
            crashed = True
        rep_e = json.loads((ds_e / DRIVE_REPORT).read_text())
        check(crashed and rep_e["status"] == "error" and "stage failed on purpose" in rep_e["error"],
              "a crashed drive call leaves status 'error' with the message, never the previous call's report")
        # a periodic confirmation harvested but its phase file never written: the next call writes it
        ds_f = new_study("drive_f")
        drive(ds_f, c_pc, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=2, **hooks)
        cpf = ds_f / "phases" / "confirm_periodic_result.json"
        check(cpf.is_file(), "the periodic confirmation after generation 2 wrote its phase file")
        cpf.unlink()
        drive(ds_f, c_pc, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=0, **hooks)
        check(cpf.is_file(), "a missing confirm_periodic phase file is written by the next drive call")
        # a stop rule that holds at the start of a call (e.g. after a confirmation's rows) is applied before any ask
        c_fine = json.loads(json.dumps(c_pc))
        c_fine["stop_rules"].append({"id": "STOP-F", "type": "target_met", "fidelity": "fine",
                                     "basis": "10 * baseline.objective_coarse", "threshold": 10 * f_x0})
        n_sub = jobs["submits"]
        rf = drive(ds_f, c_fine, _Ev(planted_quadratic), baseline=base_q, array_width=12, **hooks)
        check(rf["status"] == "stopped" and rf["stop"]["rule_id"] == "STOP-F" and jobs["submits"] == n_sub,
              "a stop rule already met by the DB stops the call before it asks or submits anything")
        # confirm after a periodic confirmation of the same incumbent: reuse, no crash, no empty phase file
        fc_r = confirm(ds_f, c_fine, _Ev(planted_quadratic), phase="confirm", fidelity="fine", **hooks)
        check(fc_r["status"] == "done" and fc_r["already_done"] == 1 and fc_r["reused_from"] == ["confirm_periodic"]
              and not (ds_f / "phases" / "confirm_result.json").exists() and jobs["submits"] == n_sub,
              "confirm of an incumbent already confirmed at that fidelity reuses the row (no run, no empty phase file)")
        check([_minutes(x) for x in ("30", "30:00", "02:00:00", "1-12", "1-12:30", "1-00:30:00")] == [30, 30, 120, 2160, 2190, 1470],
              "Slurm wall times parse by Slurm's grammar (M, M:S, H:M:S, D-H, D-H:M, D-H:M:S)")
        raises(lambda: _minutes("2h"), "a non-Slurm time limit is refused")
        qd = drive_script(td / "optimizer" / "drive_q.sh", td / "dir with $pace", site={}, time_limit="30",
                          drive_args=["--contract", "c.json"])
        check("'" in Path(qd["script"]).read_text().splitlines()[-1] and qd["deadline_min"] == 20,
              "drive_script quotes paths (a study root with spaces or $ stays one literal argument)")

        # one driver per study: a fresh lock is refused without touching the holder's report; an expired one is taken
        ds_l = new_study("drive_l")
        (ds_l / DRIVE_LOCK).write_text(json.dumps({"job_id": "777", "host": "h", "expires_at": __import__("time").time() + 3600}))
        (ds_l / DRIVE_REPORT).write_text(json.dumps({"status": "running", "started_at": "holder"}))
        raises(lambda: drive(ds_l, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, **hooks),
               "a second driver on a study whose lock is fresh is refused")
        check(json.loads((ds_l / DRIVE_REPORT).read_text())["started_at"] == "holder",
              "the refused driver does not overwrite the running driver's report")
        (ds_l / DRIVE_LOCK).write_text(json.dumps({"job_id": "777", "expires_at": 0}))
        rl = drive(ds_l, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=1, **hooks)
        check(rl["status"] == "stretch_done" and not (ds_l / DRIVE_LOCK).exists(),
              "an expired lock (a driver killed without cleanup) is taken over, and released at the end")
        # the reviewed design is the one that runs: a stale design review stops the driver
        (ds_l / "verdicts").mkdir(exist_ok=True); (ds_l / "contracts").mkdir(exist_ok=True)
        (ds_l / "contracts" / "design.contract.json").write_text(json.dumps(cq))
        (ds_l / "verdicts" / "design_review.json").write_text(json.dumps({"stage": "design", "producer_kind": "subagent", "verdict": "PASS",
                                                                         "subject": {"contract_sha256": "0" * 64}}))
        raises(lambda: drive(ds_l, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks),
               "drive refuses a design review of another contract (the campaign would run an unreviewed design)")
        # the next step names the final check on the mesh finer than production (from the manifest's mesh levels)
        (ds_l / "run_manifest.json").write_text(json.dumps({"mesh": {"production": "fine", "levels": [
            {"name": "coarse", "cells": 9800}, {"name": "fine", "cells": 20000}, {"name": "finer", "cells": 40000}]}}))
        nxt = _next_step(cq, "stopped", ds_l)
        check("--phase confirm --fidelity fine" in nxt and "--phase final_check --fidelity finer" in nxt,
              f"multi-fidelity: CONFIRM at the target, then the final check on the mesh finer than production ({nxt})")
        import io, contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            main(["drive-script", str(ds_l), "--site", "run_manifest.json", "--time", "01:00:00", "--out", "optimizer/drive.sh",
                  "--contract", "contracts/design.contract.json", "--evaluator", "tools/evaluator.py"])
        check((ds_l / "optimizer" / "drive.sh").is_file(), "drive-script resolves --site and --out from the study root, whatever the cwd")

        # ---- third review: the shared confirm_periodic file covers EVERY confirmation; only a target stops a call early
        r_conf = [r for r in db_rows(ds_f / "results_db.jsonl") if r["phase"] == "confirm_periodic"][0]
        db_append(ds_f / "results_db.jsonl", {**r_conf, "eval_id": "confirm_g04_00", "objective": r_conf["objective"] * 0.99})
        rc3 = drive(ds_f, c_pc, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=0, **hooks)
        check("confirm_periodic" in rc3["caught_up"] and json.loads((ds_f / "phases" / "confirm_periodic_result.json").read_text())["n_rows"] == 2,
              "a confirm_periodic file that misses a later confirmation's row is rewritten (not only a missing file)")
        ds_s = new_study("drive_s")
        for i in range(3):
            db_append(ds_s / "results_db.jsonl", {"eval_id": f"screen_{i}", "phase": "screen", "generation": None, "fidelity": "coarse",
                                                  "params": x0, "objective": None, "feasible": False, "status": "failed"})
        rs = drive(ds_s, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=1, **hooks)
        check(rs["status"] == "stretch_done" and rs["generations_run"] == 1,
              "a screen with many failed points does not stop the optimizer before generation 0 (only a met TARGET does)")
        # campaign health rides along: each generation carries its rows; a FAIL row ends the stretch before it spends
        ds_h = new_study("drive_h")
        rh = drive(ds_h, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=1, **hooks)
        check(rh["status"] == "stretch_done" and isinstance(rh.get("health"), dict) and not rh["health"]["halt"]
              and "health" in rh["generations"][-1], "a sound stretch carries its health rows and runs")
        (ds_h / "lockbox.json").write_text(json.dumps({"schema": 1, "max_contacts": 1, "test_cases": ["anchor_nominal"],
                                                        "allowed_phases": ["final"], "contacts": []}))
        n_rows_h = len(db_rows(ds_h / "results_db.jsonl"))
        rh2 = drive(ds_h, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks)
        check(rh2["status"] == "halted" and rh2["generations_run"] == 0 and "HEALTHLOCKBOX" in rh2["health"]["fail"]
              and len(db_rows(ds_h / "results_db.jsonl")) == n_rows_h and "health" in rh2["next"],
              "a FAIL health row (a held-out case touched) halts the driver before it spends another evaluation")
        _campaign_lib().checkpoint_write(ds_h, {"key": "confirm@fine#cli", "generation": None, "status": "submitted",
                                                "job_id": "999", "eval_ids": ["confirm_cli_00"], "case_dirs": []})
        rh4 = drive(ds_h, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks)
        check(rh4["status"] == "halted" and rh4["generations_run"] == 0
              and _campaign_lib().checkpoint_read(ds_h)["key"] == "confirm@fine#cli",
              "a batch the driver did not start (a CLI confirm) does not hold off the halt, and is left for its owner")
        ds_h3 = new_study("drive_h3")
        (ds_h3 / "lockbox.json").write_text(json.dumps({"schema": 1, "max_contacts": 1, "test_cases": ["optimize_gen01_00"],
                                                         "allowed_phases": ["final"], "contacts": []}))
        rh3 = drive(ds_h3, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=4, **hooks)
        check(rh3["status"] == "halted" and rh3["generations_run"] == 2
              and rh3["generations"][-1]["health"]["fail"] == ["HEALTHLOCKBOX"],
              "a FAIL that appears after a generation ends the stretch there: the next generation is not run")
        # validation and guardrail cases: checked after each confirmation, they choose the result and guard it
        class _EvV(_Ev):
            def stage(self, root, eid, prm, fidelity, roles=("train",)):
                d = super().stage(root, eid, prm, fidelity)
                (Path(d) / "roles.json").write_text(json.dumps(list(roles)))
                return d

            def score(self, case_dir):
                out = super().score(case_dir)
                rl = json.loads((Path(case_dir) / "roles.json").read_text())
                if "validation" in rl:
                    out["objective"] *= 1.2
                elif "guardrail" in rl:
                    out["objective"] *= 0.5
                return out

        class _EvG(_EvV):                 # a correction that helps the training cases and hurts the guardrail cases
            def score(self, case_dir):
                out = super().score(case_dir)
                if "guardrail" in json.loads((Path(case_dir) / "roles.json").read_text()):
                    out["objective"] = 1.0 / out["objective"]
                return out
        c_v = json.loads(json.dumps(c_pc))
        c_v["validation"] = {"roles": ["validation", "guardrail"], "select": True, "guardrail_tol_frac": 0.0}
        raises(lambda: validate_contract(dict(c_v, validation={"roles": ["dev"]})),
               "validation.roles names only the validation and guardrail roles")
        raises(lambda: validate_contract(dict(c_pc, stop_rules=c_pc["stop_rules"] + [
            {"id": "VS", "type": "validation_stall", "window": 2, "min_rel_improvement": 0.01}])),
               "a validation_stall rule needs the contract's validation block")
        ds_v = new_study("drive_val")
        rv = drive(ds_v, c_v, _EvV(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, **hooks)
        db_v = db_rows(ds_v / "results_db.jsonl")
        vrows = [r for r in db_v if r["phase"] == "validation"]
        conf_v = {json.dumps(r["params"], sort_keys=True) for r in db_v if r["phase"] == "confirm_periodic"}
        check(rv["status"] == "stopped" and bool(conf_v) and bool(rv.get("validations"))
              and {r["fidelity"] for r in vrows} == {"fine@validation", "fine@guardrail"}
              and (ds_v / "phases" / "validation_result.json").is_file(),
              "drive checks the nominal reference and the best confirmed points on the validation and guardrail cases")
        clv = _campaign_lib()
        role_check(ds_v, c_v, _EvV(planted_quadratic), **hooks)       # any confirmation left, as the next steps say
        db_v2 = db_rows(ds_v / "results_db.jsonl")
        vr2 = [r for r in db_v2 if r["fidelity"] == "fine@validation"]
        nom_v = {n: v["nominal"] for n, v in c_v["parameters"].items()}
        check(not validation_due(c_v, db_v2) and len({json.dumps(r["params"], sort_keys=True) for r in vr2}) == len(vr2)
              and any(_params_equal(r["params"], nom_v) for r in vr2),
              "after role-check nothing is due: the nominal and the best points at the target fidelity, each checked once")
        _one = [{"eval_id": f"o{i}", "phase": "optimize", "generation": 0, "fidelity": "fine", "feasible": True,
                 "status": "converged", "objective": 1.0 + i,
                 "params": dict(nom_v, Cb1=bounds["Cb1"][0] + 0.1 * (i + 1) * (bounds["Cb1"][1] - bounds["Cb1"][0]))}
                for i in range(5)]
        due1 = validation_due(c_v, _one)
        check(len(due1) == 8 and {e for _r, e, _p in due1} >= {"validation_nominal", "guardrail_nominal"}
              and all(any(_params_equal(p, r["params"]) for r in _one[:3]) for _r, e, p in due1 if not e.endswith("_nominal")),
              "with one fidelity (no confirm rows) the search's own best rows at the target fidelity are due, 3 per role")
        check(not validation_due(c_v, _one + [{"eval_id": f"{_r}_rerun_{i}", "phase": "validation", "fidelity": f"fine@{_r}",
                                               "params": p, "objective": 1.0, "feasible": True, "status": "converged"}
                                              for i, (_r, e, p) in enumerate(due1)]),
              "a point checked under any eval_id (a re-run) is not due again")
        _fail = {"eval_id": "guardrail_nominal", "phase": "validation", "fidelity": "fine@guardrail", "params": nom_v,
                 "objective": None, "feasible": False, "status": "failed"}
        check(("guardrail", "guardrail_nominal_r1") in {(r_, e) for r_, e, _p in validation_due(c_v, _one + [_fail])},
              "a failed role check is due again, once, under a new eval_id")
        check(not any(e.startswith("guardrail_nominal") for _r, e, _p in
                      validation_due(c_v, _one + [_fail, dict(_fail, eval_id="guardrail_nominal_r1")])),
              "... and after a second failure it is not run again (campaign-result names it)")
        _ob = td / "own_batch"
        _ob.mkdir()
        _clo = _campaign_lib()
        _clo.checkpoint_write(_ob, {"key": "validation@abc", "generation": None, "status": "submitted", "job_id": "1",
                                    "eval_ids": ["validation_x"], "case_dirs": []})
        _own1 = _own_batch_in_flight(_clo, _ob, c_v, _one)
        _clo.checkpoint_write(_ob, {"key": "confirm@fine#cli", "generation": None, "status": "submitted", "job_id": "1",
                                    "eval_ids": ["c"], "case_dirs": []})
        check(_own1 and not _own_batch_in_flight(_clo, _ob, c_v, _one),
              "the loop's own role-check batch holds a halt until it is harvested; a batch it did not start does not")
        check(_role_key(_clo, _ob, "validation", [("validation_y", {})]).startswith("validation@")
              and _role_key(_clo, _ob, "validation", [("validation_y", {})]) != "confirm@fine#cli",
              "a new role-check batch gets its own key while another batch's checkpoint stands")
        _clo.checkpoint_write(_ob, {"key": "guardrail@OLD", "generation": None, "status": "submitted", "job_id": "2",
                                    "eval_ids": ["guardrail_x"], "case_dirs": []})
        check(_role_key(_clo, _ob, "guardrail", [("guardrail_y", {})]) == "guardrail@OLD"
              and _role_order(_clo, _ob, ["validation", "guardrail"]) == (["guardrail", "validation"], "guardrail"),
              "role-check resumes its own role's batch under its key, and runs that role first")
        check(not _should_halt({"halt": True}, {"pending": {}}, _clo, _ob, c_v, _one)
              and _should_halt({"halt": True}, {"pending": {}, "stop_reason": "STOP-B"}, _clo, _ob, c_v, _one)
              and not _should_halt({"halt": False}, {"pending": {}}, _clo, _ob, c_v, []),
              "a FAIL waits for the loop's own batch in flight, but a stopped run halts at once")
        import shutil as _sh2
        ds_r = td / "role_retry"
        _sh2.copytree(ds_v, ds_r)
        (ds_r / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in db_rows(ds_r / "results_db.jsonl")
                                                       if r["phase"] != "validation"))

        class _EvF(_EvV):                 # the nominal's guardrail case fails once, then runs
            def __init__(self, fn):
                super().__init__(fn)
                self.failed = 0

            def score(self, case_dir):
                if Path(case_dir).name == "guardrail_nominal" and not self.failed:
                    self.failed += 1
                    return {"objective": None, "feasible": False, "status": "failed"}
                return super().score(case_dir)
        try:
            campaign_result(ds_r, c_v)
            _dmsg = ""
        except TuningError as e_:
            _dmsg = str(e_)
        check("still due" in _dmsg, f"campaign-result refuses while role checks are due: {_dmsg[:120]}")
        rr = role_check(ds_r, c_v, _EvF(planted_quadratic), **hooks)
        check(rr["status"] == "done" and {"guardrail_nominal", "guardrail_nominal_r1"} <= set(rr["checked"])
              and not validation_due(c_v, db_rows(ds_r / "results_db.jsonl")),
              "one role-check call re-runs a failed check (as _r1), reports the ids that ran, and returns when nothing is due")
        ds_r2 = td / "role_stale"
        _sh2.copytree(ds_v, ds_r2)
        (ds_r2 / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in db_rows(ds_r2 / "results_db.jsonl")
                                                        if r["phase"] != "validation"))
        _cd_old = _EvV(planted_quadratic).stage(ds_r2, "guardrail_old", nom_v, "fine", roles=("guardrail",))
        jobs["n"]["9999"] = 1
        _campaign_lib().checkpoint_write(ds_r2, {"key": "guardrail@STALE", "generation": None, "status": "submitted",
                                                 "job_id": "9999", "eval_ids": ["guardrail_old"], "case_dirs": [_cd_old],
                                                 "params": [nom_v], "fidelity": "fine@guardrail"})
        rr2 = role_check(ds_r2, c_v, _EvV(planted_quadratic), **hooks)
        check(rr2["status"] == "done" and "guardrail_old" in rr2["checked"]
              and not validation_due(c_v, db_rows(ds_r2 / "results_db.jsonl")),
              "role-check harvests its role's stale batch first, under its own key, and reports the ids that actually ran")
        ds_ri = td / "role_incomplete"
        _sh2.copytree(ds_v, ds_ri)
        (ds_ri / "phases" / "validation_result.json").unlink(missing_ok=True)
        _vd_real, _extra = validation_due, {"n": 0}

        def _vd_more(contract, rows):        # one more check falls due after every pass: the passes run out first
            _extra["n"] += 1
            return _vd_real(contract, rows) + [("validation", f"validation_extra_{_extra['n']:02d}", dict(nom_v))]
        globals()["validation_due"] = _vd_more
        try:
            rri = role_check(ds_ri, c_v, _EvV(planted_quadratic), **hooks)
        finally:
            globals()["validation_due"] = _vd_real
        check(rri["status"] == "incomplete" and rri["due"] and "role-check again" in rri["next"]
              and any(e.startswith("validation_extra_") for e in rri["checked"])
              and not (ds_ri / "phases" / "validation_result.json").exists(),
              "role-check that still has checks due after its passes says incomplete, lists them, and never says done")
        ds_r3 = td / "role_halt"
        _sh2.copytree(ds_v, ds_r3)
        (ds_r3 / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in db_rows(ds_r3 / "results_db.jsonl")
                                                        if r["phase"] != "validation"))
        _cd3 = _EvV(planted_quadratic).stage(ds_r3, "guardrail_old", nom_v, "fine", roles=("guardrail",))
        jobs["n"]["9998"] = 1
        _campaign_lib().checkpoint_write(ds_r3, {"key": "guardrail@STALE", "generation": None, "status": "submitted",
                                                 "job_id": "9998", "eval_ids": ["guardrail_old"], "case_dirs": [_cd3],
                                                 "params": [nom_v], "fidelity": "fine@guardrail"})
        _n_sub = jobs["submits"]
        rr3 = role_check(ds_r3, c_v, _EvV(planted_quadratic), resume_only=True, **hooks)
        check(rr3["status"] == "done" and rr3["checked"] == ["guardrail_old"] and jobs["submits"] == _n_sub
              and not any(r["fidelity"] == "fine@validation" for r in db_rows(ds_r3 / "results_db.jsonl")),
              "a halted loop's role-check only harvests the batch in flight: nothing new is submitted")
        ds_r4 = td / "role_deadline"
        _sh2.copytree(ds_v, ds_r4)
        (ds_r4 / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in db_rows(ds_r4 / "results_db.jsonl")
                                                        if r["phase"] != "validation"))
        _n_sub4 = jobs["submits"]
        rr4 = role_check(ds_r4, c_v, _EvV(planted_quadratic), deadline_s=0, **hooks)
        check(rr4["status"] == "deadline" and jobs["submits"] == _n_sub4,
              "with no time left role-check submits no new batch and says so (one deadline covers all its batches)")
        ds_r5 = td / "role_deadline_share"
        _sh2.copytree(ds_v, ds_r5)
        (ds_r5 / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in db_rows(ds_r5 / "results_db.jsonl")
                                                        if r["phase"] != "validation"))
        _clm5, _seen5 = _campaign_lib(), []
        _rg5 = _clm5.run_generation

        def _rg_spy(*a_, **k_):
            _seen5.append(k_.get("deadline_s"))
            return _rg5(*a_, **k_)
        _clm5.run_generation = _rg_spy
        try:
            rr5 = role_check(ds_r5, c_v, _EvV(planted_quadratic), deadline_s=3600, **hooks)
        finally:
            _clm5.run_generation = _rg5
        check(rr5["status"] == "done" and len(_seen5) >= 2 and all(s is not None and s < 3600 for s in _seen5)
              and _seen5 == sorted(_seen5, reverse=True),
              f"each role-check batch gets what is left of the one deadline, never the whole of it again: {_seen5}")
        cr_v = campaign_result(ds_v, c_v)
        vs_v = clv.validation_selection(db_rows(ds_v / "results_db.jsonl"), c_v)
        check((cr_v.get("selection") or {}).get("by") == "validation" and cr_v["best"]["fidelity"] == "fine"
              and _params_equal(cr_v["best"]["parameters"], vs_v["chosen"]["params"]),
              "campaign-result reports the point the validation cases chose, and says so in `selection`")
        confirm(ds_v, c_v, _EvV(planted_quadratic), phase="final_check", fidelity="finer", **hooks)
        fcr = [r for r in db_rows(ds_v / "results_db.jsonl") if r["phase"] == "final_check"]
        check(bool(fcr) and _params_equal(fcr[-1]["params"], cr_v["best"]["parameters"]),
              "the final check runs the reported result (the validation-chosen point)")
        ds_g = new_study("drive_grd")
        drive(ds_g, c_v, _EvG(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, **hooks)
        role_check(ds_g, c_v, _EvG(planted_quadratic), **hooks)
        raises(lambda: campaign_result(ds_g, c_v), "campaign-result refuses when every confirmed point regresses on the guardrail cases")
        try:
            campaign_result(ds_g, c_v)
            _bmsg = ""
        except TuningError as e_:
            _bmsg = str(e_)
        check("> nominal" in _bmsg, f"the refusal names why each point breaches: {_bmsg[:160]}")
        raises(lambda: campaign_result(ds_g, c_v, accept_guardrail="yes"), "... and takes only a link as the owner's acceptance")
        cr_g = campaign_result(ds_g, c_v, accept_guardrail="https://github.com/o/r/issues/4#issuecomment-2")
        check(cr_g["selection"]["status"] == "chosen_accepted" and cr_g["selection"]["accepted"].startswith("https://"),
              "... and records the owner's acceptance when it is given")
        li_g = local_identifiability(db_rows(ds_g / "results_db.jsonl"), c_v, fixed=verdict["fixed_not_identifiable"],
                                     accept_breach=True, delta=1e-6)
        check(_params_equal(li_g["centre"]["params"], cr_g["best"]["parameters"]),
              "with the owner's acceptance, identify-local centres on the accepted point campaign-result reports")
        raises(lambda: role_check(ds_v, c_v, _Ev(planted_quadratic), **hooks),
               "role-check refuses an evaluator that cannot stage the validation and guardrail cases")
        # identifiability near the optimum (step 3) and the stated uncertainty
        li_a = local_identifiability(db_rows(ds / "results_db.jsonl"), cq, fixed=verdict["fixed_not_identifiable"])
        t_phys = {n: bounds[n][0] + t[n] * (bounds[n][1] - bounds[n][0]) for n in free}
        check(li_a["status"] == "computed" and sorted(li_a["free"]) == sorted(free)
              and all(li_a["intervals"][n][0] <= t_phys[n] <= li_a["intervals"][n][1] for n in free),
              f"near the planted optimum both free parameters are determined and their ranges hold it ({li_a.get('intervals')})")
        flat_rows = []
        for i_, n1 in enumerate((-0.2, -0.1, 0.0, 0.1, 0.2)):
            for j_, n2 in enumerate((-0.2, -0.1, 0.0, 0.1, 0.2)):
                p_ = dict(nominal)
                p_["Cb1"] = bounds["Cb1"][0] + (n1 + 1.0) / 2.0 * (bounds["Cb1"][1] - bounds["Cb1"][0])
                p_["Cw2"] = bounds["Cw2"][0] + (n2 + 1.0) / 2.0 * (bounds["Cw2"][1] - bounds["Cw2"][0])
                flat_rows.append({"eval_id": f"fl_{i_}{j_}", "phase": "optimize", "generation": 0, "fidelity": "coarse",
                                  "params": p_, "objective": 2.0e-3 + 3.0e-3 * (n1 + n2) ** 2, "feasible": True,
                                  "status": "converged"})
        li_f = local_identifiability(flat_rows, cq)
        check(li_f["status"] == "not_determined" and set(li_f["flat_direction"] or {}) == {"Cb1", "Cw2"}
              and li_f["intervals"] is None,
              "a valley along Cb1 + Cw2 = const near the optimum is reported as not determined, with no ranges")
        (ds / "optimizer" / "local_identifiability.json").write_text(json.dumps(li_a))
        cr_u = campaign_result(ds, cq)
        check(cr_u["uncertainty"]["parameters"]["status"] == "quantified" and "repeat_spread" in cr_u["uncertainty"],
              "campaign-result states the parameters' ranges from identify-local")
        _lip = ds / "optimizer" / "local_identifiability.json"
        li_off = json.loads(json.dumps(li_a))
        li_off["centre"]["params"] = dict(li_off["centre"]["params"], Cb1=li_off["centre"]["params"]["Cb1"] * 1.01)
        _lip.write_text(json.dumps(li_off))
        cr_off = campaign_result(ds, cq)["uncertainty"]["parameters"]
        check(cr_off["status"] == "not_quantified" and "not the reported best" in cr_off["reason"],
              "ranges computed around another point than the reported best are not stated as its uncertainty")
        _lip.write_text(json.dumps(dict(li_a, status="underdetermined", intervals=None,
                                        recommendation="fewer than 21 feasible points near the centre")))
        cr_ud = campaign_result(ds, cq)["uncertainty"]["parameters"]
        check(cr_ud["status"] == "not_quantified" and "fewer than 21" in (cr_ud["reason"] or ""),
              "identify-local's own reason is carried over when it finds too few points (the gate then warns, not fails)")
        _lip.write_text(json.dumps(dict(li_a, pool=dict(li_a["pool"], tag="stale"))))
        check("changed since" in (campaign_result(ds, cq)["uncertainty"]["parameters"]["reason"] or ""),
              "ranges whose fitted rows have changed since are not stated")
        _lip.write_text(json.dumps(li_a))
        import shutil as _sh
        dsm = td / "ds_mesh"
        _sh.copytree(ds, dsm)
        confirm(dsm, cq, _Ev(planted_quadratic), phase="final_check", fidelity="finer", **hooks)
        cr_m = campaign_result(dsm, cq)
        check(cr_m["uncertainty"]["parameters"]["status"] == "quantified" and cr_m["uncertainty"]["mesh_effect"] is not None,
              "campaign-result again after the final check keeps the ranges (the fitted rows are unchanged) and records "
              "the mesh effect")
        _bm = next(r for r in db_rows(dsm / "results_db.jsonl") if r["eval_id"] == cr_m["best"]["eval_id"])
        db_append(dsm / "results_db.jsonl", dict(_bm, eval_id="final_x", phase="final", objective=float(_bm["objective"]) * 1.5))
        check(campaign_result(dsm, cq)["uncertainty"]["repeat_spread"] == cr_m["uncertainty"]["repeat_spread"],
              "a held-out (final) score is never counted as a repeat of the best")
        import io as _io
        import contextlib as _cx
        (td / "cq.json").write_text(json.dumps(cq))
        _fx_extra = next(n for n in cq["parameters"] if n not in ((cq.get("optimizer") or {}).get("fixed") or []))
        (dsm / "identifiability_verdict.json").write_text(json.dumps({"fixed_not_identifiable": [_fx_extra]}))
        with _cx.redirect_stdout(_io.StringIO()):
            rc_d = main(["identify-local", str(dsm), "--contract", str(td / "cq.json"), "--delta", "1e-6",
                         "--out", str(td / "li_cli.json")])
        check(rc_d == 0 and _fx_extra in json.loads((td / "li_cli.json").read_text())["fixed"],
              "the identify-local CLI takes the study's identifiability_verdict.json by default")
        with _cx.redirect_stdout(_io.StringIO()), _cx.redirect_stderr(_io.StringIO()):
            rc_m = main(["identify-local", str(dsm), "--contract", str(td / "cq.json"), "--verdict", "no_such_verdict.json",
                         "--out", str(td / "li_cli2.json")])
        check(rc_m == 2 and not (td / "li_cli2.json").exists(),
              "an explicit --verdict that does not exist is refused, never silently ignored")

        def _grid(f, c1=0.0, c2=0.0, step=0.1, extra=None, tag="g"):
            out_ = []
            for i_, n1 in enumerate((-2, -1, 0, 1, 2)):
                for j_, n2 in enumerate((-2, -1, 0, 1, 2)):
                    u1, u2 = c1 + step * n1, c2 + step * n2
                    p_ = dict(nominal, **(extra or {}))
                    p_["Cb1"] = bounds["Cb1"][0] + (u1 + 1.0) / 2.0 * (bounds["Cb1"][1] - bounds["Cb1"][0])
                    p_["Cw2"] = bounds["Cw2"][0] + (u2 + 1.0) / 2.0 * (bounds["Cw2"][1] - bounds["Cw2"][0])
                    out_.append({"eval_id": f"{tag}{i_}{j_}", "phase": "optimize", "generation": 0, "fidelity": "coarse",
                                 "params": p_, "objective": f(u1, u2), "feasible": True, "status": "converged"})
            return out_
        _phys = lambda n, u: bounds[n][0] + (u + 1.0) / 2.0 * (bounds[n][1] - bounds[n][0])  # noqa: E731
        li_o = local_identifiability(_grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 0.04) ** 2 + (u2 - 0.04) ** 2)), cq, delta=1e-6)
        check(li_o["status"] == "computed" and all(li_o["intervals"][n][0] <= _phys(n, 0.04) <= li_o["intervals"][n][1]
                                                   and not li_o["intervals"][n][0] <= _phys(n, 0.0) <= li_o["intervals"][n][1]
                                                   for n in ("Cb1", "Cw2")),
              f"the ranges are centred on the fitted minimum (0.04), not on the best sampled point (0.0): {li_o.get('intervals')}")
        li_z = local_identifiability(_grid(lambda u1, u2: 3e-3 * (u1 ** 2 + u2 ** 2)), cq)
        check(li_z["status"] == "delta_unknown" and li_z["intervals"] is None,
              "an objective of 0 at the optimum gives no 1 % tolerance: no ranges until a delta is given")
        raises(lambda: local_identifiability(_grid(lambda u1, u2: 1.0 + u1 ** 2 + u2 ** 2), cq, delta=-0.1),
               "a delta that is not > 0 is refused")
        _w = 2.0 * (2.0 * 1e-6 / 4e-3) ** 0.5               # [-1, 1] units: sqrt(2 delta / H), both sides
        check(all(abs((li_o["intervals"][n][1] - li_o["intervals"][n][0]) - _w * (bounds[n][1] - bounds[n][0]) / 2.0)
                  < 1e-9 * (bounds[n][1] - bounds[n][0]) for n in ("Cb1", "Cw2"))
              and abs(li_o["fit_minimum"]["objective"] - 1e-3) < 1e-12
              and all(abs(li_o["fit_minimum"]["params"][n] - _phys(n, 0.04)) < 1e-9 for n in ("Cb1", "Cw2")),
              "the ranges have the known width 2 sqrt(2 delta / H) and the fitted minimum its known place and value")
        check(li_o["fit_residual_rms"] is not None and li_o["fit_residual_rms"] < 1e-12
              and li_o["fit_centre_misfit"] < 1e-12, "an exact quadratic fits its points: residual RMS and centre misfit ~0")
        # the fit checks itself: a quadratic that misses its points (or the centre) by more than 3 x delta gives no range;
        # within that, delta and the residual both measure the noise, and the ranges stand
        _chk = lambda u1, u2, h=1e-5: h * (1 if round(10 * u1 + 10 * u2) % 2 else -1)   # noqa: E731  +-h, not quadratic
        _qd = lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 0.04) ** 2 + (u2 - 0.04) ** 2)          # noqa: E731
        li_p = local_identifiability(_grid(lambda u1, u2: _qd(u1, u2) + _chk(u1, u2, 5e-5)), cq, delta=1e-6)
        check(li_p["status"] == "not_determined" and li_p["intervals"] is None and li_p["fit_residual_rms"] > 1e-5
              and "does not fit them to within 3 x delta" in li_p["recommendation"]
              and "smaller --radius-frac" in li_p["recommendation"],
              f"a fit whose residual RMS ({li_p.get('fit_residual_rms')}) is over 10 x delta 1e-6 gives no ranges: not "
              "quadratic there, evaluate closer to the centre")
        li_n = local_identifiability(_grid(lambda u1, u2: _qd(u1, u2) + _chk(u1, u2, 5e-6)), cq, delta=1e-6)
        check(li_n["status"] == "not_determined" and "evaluate the centre again" in li_n["recommendation"]
              and "smaller --radius-frac" not in li_n["recommendation"],
              f"a misfit of 3-10 x delta ({li_n.get('fit_residual_rms')}) is more likely noise: repeat the centre")
        des_n = _local_design([], cq, li_n, seed=1)
        check(li_n["more_points"]["repeat_centre"] and des_n["n_cases"] == 2
              and all(_params_equal(x["params"], li_n["centre"]["params"]) for x in des_n["cases"]),
              "a noisy misfit's design is the centre twice more (3 evaluations in all)")
        check(li_p["more_points"] and abs(li_p["more_points"]["radius_frac"] - li_p["radius_frac"] / 2.0) < 1e-12,
              "a fit that is not quadratic asks for points at half the radius")
        # the evaluation a recommendation asks for is recorded (more_points), and --design-out turns it into a design
        # for `run-points --phase local`: the points it lacks around the centre, or the centre again
        li_u = local_identifiability(_grid(_qd)[::6][:4], cq, delta=1e-6)    # 4 points, both parameters vary
        mp_u = li_u["more_points"] or {}
        check(li_u["status"] == "underdetermined" and mp_u.get("n") == li_u["points_required"] - 4 and not mp_u["repeat_centre"]
              and "--phase local" in li_u["recommendation"],
              "an underdetermined fit records the points it lacks (more_points) and names the command that runs them")
        des_u = _local_design([{"eval_id": "local_03"}, {"eval_id": "screen_lhs_09"}], cq, li_u, seed=5)
        _c_u = mp_u["centre"]
        check(des_u["n_cases"] == mp_u["n"] and [x["eval_id"] for x in des_u["cases"]][:2] == ["local_04", "local_05"]
              and all(x["phase"] == "local" and x["fidelity"] == "coarse" for x in des_u["cases"])
              and all(abs(x["params"][n] - _c_u[n]) <= 0.15 * (bounds[n][1] - bounds[n][0]) + 1e-12
                      and bounds[n][0] <= x["params"][n] <= bounds[n][1] for x in des_u["cases"] for n in ("Cb1", "Cw2"))
              and all(x["params"][n] == _c_u[n] for x in des_u["cases"] for n in _c_u if n not in ("Cb1", "Cw2"))
              and len({x["params"]["Cb1"] for x in des_u["cases"]}) == mp_u["n"],
              "the local design: the asked number of points, ids after the last local_NN, phase local, inside the radius "
              "and the bounds, every other parameter at the centre's value")
        check(li_o["more_points"] is None, "a computed fit asks for no evaluation")
        li_q = local_identifiability(_grid(lambda u1, u2: _qd(u1, u2) + _chk(u1, u2, 2e-6)), cq, delta=1e-6)
        check(li_q["status"] == "computed" and li_q["intervals"] is not None and 1e-6 < li_q["fit_residual_rms"] < 3e-6,
              f"a misfit between delta and 3 x delta ({li_q.get('fit_residual_rms')}) keeps its ranges: noise, not shape")
        _gq = _grid(lambda u1, u2: _qd(u1, u2) + _chk(u1, u2, 1e-5))
        _cq0 = min(_gq, key=lambda r: r["objective"])
        li_2 = local_identifiability(_gq + [dict(_cq0, eval_id="rep2", objective=_cq0["objective"] + 2e-6)], cq)
        check(li_2["status"] == "computed" and "repeat spread" in li_2["delta_source"]
              and 3 * li_2["delta"] < li_2["fit_residual_rms"] < 10 * li_2["delta"],
              "with delta the spread of only 2 evaluations, a misfit of 3-10 x delta keeps its ranges (2 draws are often "
              f"far closer than the noise): RMS {li_2.get('fit_residual_rms')}, delta {li_2.get('delta')}")
        import random as _rnd
        _nd = {}
        for _sd in range(40):
            _rg = _rnd.Random(_sd)
            _gn = _grid(lambda u1, u2: _qd(u1, u2) + _rg.gauss(0.0, 1e-5))
            _cn = next(r for r in _gn if r["eval_id"] == "g22")
            _reps = [dict(_cn, eval_id=f"g22r{k}", objective=_qd(0.0, 0.0) + _rg.gauss(0.0, 1e-5)) for k in range(2)]
            for _k, _rows in (("rep3", _gn + _reps), ("given", _gn)):
                _li = local_identifiability(_rows, cq, delta=1e-5 if _k == "given" else None)
                _nd[_k] = _nd.get(_k, 0) + (_li["status"] == "not_determined")
        check(_nd["rep3"] <= 4 and _nd["given"] == 0,
              f"a sound quadratic with noise (sigma 1e-5, 40 seeds) keeps its ranges: not determined {_nd.get('rep3')} of 40 "
              f"with 3 centre evaluations, {_nd.get('given')} of 40 with delta = sigma given")
        _gd = _grid(lambda u1, u2: 1e-3 + 2e-3 * (u1 ** 2 + u2 ** 2))
        _gd = [dict(r, objective=r["objective"] - 1e-5) if r["eval_id"] == "g22" else r for r in _gd]
        li_c = local_identifiability(_gd, cq, delta=1e-6)
        check(li_c["status"] == "not_determined" and li_c["centre"]["eval_id"] == "g22" and li_c["fit_centre_misfit"] > 3e-6
              and li_c["fit_residual_rms"] <= 3e-6,
              "a centre the fit misses by more than 3 x delta (a dip of 1e-5 there) gives no ranges, though the residual "
              f"RMS is within it: misfit {li_c.get('fit_centre_misfit')}, RMS {li_c.get('fit_residual_rms')}")
        _lip.write_text(json.dumps(dict(li_a, status="not_determined", intervals=None, recommendation=li_p["recommendation"])))
        cr_pf = campaign_result(ds, cq)["uncertainty"]["parameters"]
        check(cr_pf["status"] == "not_determined" and "does not fit them to within" in (cr_pf.get("reason") or "")
              and "intervals" not in cr_pf,
              "campaign-result states a fit that misses its points as not determined, with identify-local's reason "
              "(CAMPUNC then warns, never passes ranges)")
        _lip.write_text(json.dumps(li_a))
        _gr = _grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 0.04) ** 2 + (u2 - 0.04) ** 2))
        _c0 = min(_gr, key=lambda r: r["objective"])
        li_r = local_identifiability(_gr + [dict(_c0, eval_id="rep", objective=_c0["objective"] + 2e-6)], cq)
        check(abs(li_r["delta"] - 2e-6) < 1e-15 and "repeat spread" in li_r["delta_source"],
              "with the centre evaluated twice, delta is their spread")
        li_e = local_identifiability(_grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 0.8) ** 2 + u2 ** 2)), cq, delta=1e-6)
        check(li_e["status"] == "underdetermined" and "outside the spread" in li_e["recommendation"],
              "a fitted minimum beyond the spread of the points (inside the bounds) gives no range: evaluate around it")
        li_s = local_identifiability(_grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 0.15) ** 2 + u2 ** 2), step=0.02), cq, delta=1e-6)
        check(li_s["status"] == "underdetermined",
              "points spread +-0.04 do not support a fitted minimum 0.11 away, though it is inside the selection box")
        li_b2 = local_identifiability(_grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 1.3) ** 2 + u2 ** 2), c1=0.2), cq, delta=1e-6)
        check(li_b2["status"] == "underdetermined",
              "a fitted minimum beyond a bound the points never reach is not reported as the bound being active")
        _ga = _grid(lambda u1, u2: 1e-3 + 2e-3 * (u1 ** 2 + u2 ** 2))
        _p22 = next(r for r in _ga if r["eval_id"] == "g22")["params"]
        _p23 = next(r for r in _ga if r["eval_id"] == "g23")["params"]
        _nomp = {n: v["nominal"] for n, v in cq["parameters"].items()}
        _cva = dict(cq, validation={"roles": ["validation", "guardrail"], "select": True, "guardrail_tol_frac": 0.0})

        def _rr(eid, ph, fid, p, obj):
            return {"eval_id": eid, "phase": ph, "generation": None, "fidelity": fid, "params": p, "objective": obj,
                    "feasible": True, "status": "converged"}
        _acc = _ga + [_rr("cf22", "confirm", "fine", _p22, 1e-3), _rr("cf23", "confirm", "fine", _p23, 2e-3),
                      _rr("vn", "validation", "fine@validation", _nomp, 1.0), _rr("v22", "validation", "fine@validation", _p22, 0.9),
                      _rr("v23", "validation", "fine@validation", _p23, 0.5), _rr("gn", "validation", "fine@guardrail", _nomp, 0.5),
                      _rr("g22g", "validation", "fine@guardrail", _p22, 0.9), _rr("g23g", "validation", "fine@guardrail", _p23, 0.9)]
        check(_params_equal(local_identifiability(_acc, _cva, delta=1e-6, accept_breach=True)["centre"]["params"], _p23)
              and _params_equal(local_identifiability(_acc, _cva, delta=1e-6)["centre"]["params"], _p22),
              "with the owner's acceptance identify-local centres on the accepted point (best validation), else on the incumbent")
        _lip.write_text(json.dumps({k: v for k, v in li_a.items() if k != "pool"}))
        check("predates" in (campaign_result(ds, cq)["uncertainty"]["parameters"]["reason"] or ""),
              "an identify-local file without the fitted-rows fingerprint is not stated: run it again")
        _lip.write_text(json.dumps(li_a))
        li_b = local_identifiability(_grid(lambda u1, u2: 1e-3 + 2e-3 * ((u1 - 1.1) ** 2 + u2 ** 2), c1=0.8, step=0.05), cq,
                                     delta=1e-6)
        check(li_b["status"] == "at_bound" and "Cb1" in li_b["at_bound"] and li_b["intervals"] is None,
              "a fitted minimum beyond a bound gives no range: the bound is active")
        _fx0 = sorted(verdict["fixed_not_identifiable"])[0]
        _bx = cq["parameters"][_fx0]["bounds"]
        _alt = _bx[0] + 0.9 * (_bx[1] - _bx[0])
        _clean = _grid(lambda u1, u2: 1e-3 + 2e-3 * (u1 ** 2 + u2 ** 2))
        _dirty = [dict(r, eval_id="x" + r["eval_id"], objective=1.0 + 50.0 * i_, params=dict(r["params"], **{_fx0: _alt}))
                  for i_, r in enumerate(_clean[:6])]
        li_x = local_identifiability(_clean + _dirty, dict(cq, optimizer=dict(cq["optimizer"], fixed=[_fx0])), delta=1e-6)
        check(li_x["status"] == "computed" and all(abs(v - 4e-3) < 1e-9 for v in li_x["eigenvalues"]),
              f"rows that moved a fixed parameter (contract optimizer.fixed) stay out of the fit: {li_x.get('eigenvalues')}")
        cr_n = campaign_result(ds_v, c_v, uncertainty_gap="identify-local underdetermined: too few points near the optimum")
        check(cr_n["uncertainty"]["parameters"] == {"status": "not_quantified",
                                                    "reason": "identify-local underdetermined: too few points near the optimum"},
              "without identify-local the uncertainty is a stated gap, with its reason")
        # the driver end to end: a constraint (infeasible rows carry their objective) and named objectives
        lim_cb1 = bounds["Cb1"][0] + 0.15 * (bounds["Cb1"][1] - bounds["Cb1"][0])

        class _EvC(_Ev):
            def score(self, case_dir):
                out = super().score(case_dir)
                if json.loads((Path(case_dir) / "in.json").read_text())["params"]["Cb1"] > lim_cb1:
                    out["feasible"] = False       # the constraint is violated: recorded, never ranked
                return out
        ds_k = new_study("drive_con")
        cq_k = json.loads(json.dumps(cq))
        for r_ in cq_k["stop_rules"]:
            if r_.get("type") == "feasibility_collapse":
                r_["min_feasible_fraction"] = 0.01        # let the search run on with a few feasible points
        rk = drive(ds_k, cq_k, _EvC(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12,
                   max_generations=3, **hooks)
        db_k = db_rows(ds_k / "results_db.jsonl")
        inc_k = incumbent(db_k, "coarse")
        pen_k = [h for h in load_state(ds_k / DRIVE_STATE)["history"] if h["told"] and h["n_feasible"] < h["n"]]
        check(bool(pen_k) and all(abs(h["penalty"] - PENALTY_FACTOR * max(
            r["objective"] for r in db_k if r["phase"] == "optimize" and r["generation"] == h["generation"] and r["feasible"]))
            < 1e-12 for h in pen_k),
              "a generation with violated constraints is told the penalty (1.10 x its worst feasible objective) for them")
        check(rk["status"] in ("stopped", "stretch_done") and inc_k["params"]["Cb1"] <= lim_cb1 + 1e-12
              and any(not r["feasible"] and r["objective"] is not None for r in db_k)
              and inc_k["objective"] > f_opt,
              "with a constraint the driver's best is feasible and pays for the constraint (the planted optimum is outside)")

        class _EvP(_Ev):
            def score(self, case_dir):
                out = super().score(case_dir)
                p_ = json.loads((Path(case_dir) / "in.json").read_text())["params"]
                out["objectives"] = {"fit": out["objective"],
                                     "move": sum(abs(p_[n] - x0[n]) / (bounds[n][1] - bounds[n][0]) for n in free)}
                return out
        ds_p = new_study("drive_par")
        drive(ds_p, cq, _EvP(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12, max_generations=2, **hooks)
        rows_p = [r for r in db_rows(ds_p / "results_db.jsonl") if r["phase"] == "optimize"]
        front_p = _campaign_lib().pareto_front(rows_p, ["fit", "move"])
        _fid = {r["eval_id"] for r in front_p}
        _dom = lambda a_, b_: (all(a_["objectives"][k] <= b_["objectives"][k] for k in ("fit", "move"))  # noqa: E731
                               and any(a_["objectives"][k] < b_["objectives"][k] for k in ("fit", "move")))
        check(bool(rows_p) and all("objectives" in r for r in rows_p) and bool(front_p)
              and min(rows_p, key=lambda r: r["objectives"]["fit"])["eval_id"] in _fid
              and min(rows_p, key=lambda r: r["objectives"]["move"])["eval_id"] in _fid
              and not any(_dom(a_, b_) for a_ in front_p for b_ in front_p)
              and all(any(_dom(f_, r) for f_ in front_p) for r in rows_p
                      if r["eval_id"] not in _fid and not any(_params_equal(r["params"], f_["params"]) for f_ in front_p)),
              "the scorer's named objectives reach the results DB through the driver; the front holds each objective's best, "
              "no front point dominates another, and every other point is dominated")
        # the lock is atomic, owned by a token, and released only by its owner; a dead holder's lock is taken over
        lp = td / "lk" / "drive.lock"
        lk = _take_lock(lp, 60)
        raises(lambda: _take_lock(lp, 60, alive_fn=lambda j: True), "a fresh lock whose holder is alive is refused")
        lp.write_text(json.dumps({"token": "someone-else", "expires_at": 0}))
        _release_lock(lk)
        check(lp.is_file(), "a holder never removes a lock that is no longer its own")
        lp.write_text(json.dumps({"token": "x", "job_id": "123", "expires_at": __import__("time").time() + 3600}))
        lk2 = _take_lock(lp, 60, alive_fn=lambda j: False)
        check(json.loads(lp.read_text())["token"] == lk2[1], "a fresh lock whose Slurm job has left the queue is taken over")
        _release_lock(lk2)
        check(not lp.exists(), "the owner's release removes its lock")
        # a refusal after the lock leaves an error report, never the previous one
        rep_l = json.loads((ds_l / DRIVE_REPORT).read_text())
        check(rep_l["status"] == "error" and "design review" in rep_l["error"],
              "a design-review refusal writes an error report (the previous report never looks current)")
        # the state's summary file: a lagging or truncated sidecar is rewritten from the pickle, not a wedge
        sp_ = ds_d / DRIVE_STATE
        _sidecar_path(sp_).write_text('{"generation": 99}')
        g_ok = load_state(sp_)["generation"]
        check(json.loads(_sidecar_path(sp_).read_text())["generation"] == g_ok, "a lagging sidecar is rewritten from the pickle")
        _sidecar_path(sp_).write_text('{"genera')
        check(load_state(sp_)["generation"] == g_ok, "a truncated sidecar does not wedge the study")
        check(drive_script(td / "optimizer" / "short.sh", td, site={}, time_limit="10")["deadline_min"] == 5,
              "a short wall time still gets a deadline before the scheduler's kill")
        raises(lambda: drive_script(td / "optimizer" / "short.sh", td, site={}, time_limit="1"), "a 1-minute driver job is refused")
        check(fc_r["phase_file"] is None and fc_r["reused_eval_ids"] and "nothing run" in fc_r["note"],
              "confirm reuse says plainly that no phase file is written and which rows hold the number")

        # ---- walkthrough review: the screen as code, campaign_result from the files, the objective named as the mesh study
        ds_r = new_study("drive_r")
        des = screen_design(params, 2, 4, 20261002)              # anchor_nominal + Morris + LHS, anchor already in the DB
        for x in des:
            x["fidelity"] = "coarse"
        jobs_before = jobs["submits"]
        pend = run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": des}, phase="screen",
                          submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        check(pend["status"] == "pending" and jobs["submits"] == jobs_before + 1, "run_design submits the screen as ONE array and returns pending")
        done = run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": des}, phase="screen",
                          submit_fn=lambda s: (_ for _ in ()).throw(AssertionError("resubmitted")), poll_fn=f_poll, sleep_fn=lambda s: None)
        scr = [r for r in db_rows(ds_r / "results_db.jsonl") if r["phase"] == "screen"]
        check(done["status"] == "done" and len(scr) == len(des) - 1 and done["skipped_existing"] == 1
              and (ds_r / "phases" / "screen_result.json").is_file(),
              "the resumed call harvests the same job: every screen point is a DB row, the anchor already there is skipped, phase file written")
        again = run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": des}, phase="screen", **hooks)
        check(again["status"] == "done" and again["skipped_existing"] == len(des) and again["job_id"] is None,
              "run_design is idempotent: a finished design runs nothing")
        # the design around the optimum is its own phase (`local`): run as the screen it is refused, and so is a point
        # that is not a screen point once the screen is recorded (it would mix into the screen's identify)
        _lc = [{"eval_id": f"local_{i:02d}", "phase": "local", "fidelity": "coarse",
                "params": dict(x0, Cb1=x0["Cb1"] + 0.001 * (i + 1))} for i in range(3)]
        raises(lambda: run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": _lc}, phase="screen", **hooks),
               "a local design run as --phase screen is refused (it names --phase local)")
        raises(lambda: run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": [{k: v for k, v in x.items() if k != "phase"}
                                                                                     for x in _lc]}, phase="screen", **hooks),
               "a point that is not a screen point is refused as the screen once the screen is recorded")
        _scr0 = (ds_r / "phases" / "screen_result.json").read_text()
        # ... and with no Slurm the batch runs here (the local executor through the submit_fn/poll_fn hooks)
        _lh = _local_hooks(ds_r)
        rl = run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": _lc}, phase="local", **_lh)
        _lj = json.loads((ds_r / LOCAL_JOBS).read_text())
        check(rl["status"] == "done" and rl["n_rows"] == 3 and (ds_r / "phases" / "local_result.json").is_file()
              and (ds_r / "phases" / "screen_result.json").read_text() == _scr0
              and _lj[rl["job_id"]]["states"] == {"0": "COMPLETED", "1": "COMPLETED", "2": "COMPLETED"}
              and len(list((ds_r / "optimizer").glob(f"t_local_{rl['job_id']}_*.out"))) == 3,
              "run-points --phase local runs here without Slurm: three tasks COMPLETED, rows and phases/local_result.json "
              "written, the screen record untouched")
        import argparse as _ap
        _path0 = os.environ.get("PATH", "")
        try:
            os.environ["PATH"] = str(td / "no_bin")
            _hx = _executor(_ap.Namespace(study_root=str(ds_r), local=False))
        finally:
            os.environ["PATH"] = _path0
        check(_hx == {} and set(_executor(_ap.Namespace(study_root=str(ds_r), local=True))) == {"submit_fn", "poll_fn"},
              "the batch commands run locally with --local only, never by themselves on a host with no sbatch")
        check(_local_hooks(ds_r)["poll_fn"].peek("123456") == {},
              "an in-flight check (peek) on a job the local record does not know reads no state: still running")
        raises(lambda: _local_hooks(ds_r)["poll_fn"]("123456"), "--local refuses to wait on a Slurm job it cannot see")
        _fd1, _ = _runner_lock(td)
        _fd2, _held = _runner_lock(td)
        check(_fd1 is not None and _fd2 is None and f"pid {os.getpid()}" in _held,
              "one --local runner per study: a second taker of the lock is refused and told the holder")
        _lj_id = rl["job_id"]
        _busy = _local_busy(td, _lj_id)
        os.close(_fd1)
        _fd3, _ = _runner_lock(td)
        check(_busy and "holds the study" in _busy and _fd3 is not None, "abandon-batch's check: busy while the lock is "
              "held, free once its holder lets go")
        os.close(_fd3)
        import time as _tt
        _t0 = _tt.monotonic()
        _st = _run_task(["bash", "-c", f"sleep 30 & echo $! > {td / 'tmo.pid'}; wait"], dict(os.environ), td / "tmo.out", 0.5)
        _tt.sleep(0.2)
        check(_st == "TIMEOUT" and not _pid_alive((td / "tmo.pid").read_text().strip()) and _tt.monotonic() - _t0 < 15,
              "a local task past its --time is TIMEOUT and its whole process group is stopped, the solver too")
        (ds / "run_manifest.json").write_text(json.dumps({"campaign_result": {"anchor_result": {"anchor_pass": True}}}))
        cr = campaign_result(ds, cq)
        inc_t = incumbent(db_rows(ds / "results_db.jsonl"), "fine")
        man_r = json.loads((ds / "run_manifest.json").read_text())["campaign_result"]
        check(cr["best"]["eval_id"] == inc_t["eval_id"] and cr["best"]["objective"] == inc_t["objective"]
              and cr["stop_reason"].startswith("STOP-A") and len(cr["generations"]) == rep["generations_run"]
              and all("failure_rate" in g for g in cr["generations"]) and man_r["anchor_result"] == {"anchor_pass": True},
              "campaign_result writes best = incumbent at the target fidelity, the stop reason and the generations; keeps anchor_result")
        ds_st = td / "state_elsewhere"
        (ds_st / "checkpoints").mkdir(parents=True)
        for f_ in ("results_db.jsonl", "run_manifest.json"):
            (ds_st / f_).write_text((ds / f_).read_text())
        for f_ in (ds / DRIVE_STATE, _sidecar_path(ds / DRIVE_STATE)):
            (ds_st / "checkpoints" / f_.name).write_bytes(f_.read_bytes())
        raises(lambda: campaign_result(ds_st, cq), "campaign-result without the state (not at optimizer/cmaes_state.pkl) refuses")
        cr_st = campaign_result(ds_st, cq, state_path=ds_st / "checkpoints" / "cmaes_state.pkl")
        check(cr_st["stop_reason"] == cr["stop_reason"] and cr_st["generations"] == cr["generations"],
              "campaign-result --state reads the ask/tell state where the search kept it")
        raises(lambda: campaign_result(ds_st, cq, state_path=ds_st / "no_state.pkl"), "a --state that does not exist is refused")
        req = {"inputs": {"baseline": base_q, "mesh": {"production": "coarse", "change_pct": {"J_rmse": 1.2}}}}
        check(mesh_name_problem(cq, req) is not None and mesh_name_problem({"objective": {"quantity": "J_rmse"}}, req) is None
              and mesh_name_problem(cq, {"inputs": {"baseline": base_q}}) is None,
              "the objective must carry the name the mesh study tracked (checked when the request carries inputs.mesh)")

        # ---- fourth review: run_design keys its batch by the points, refuses ambiguity; the lock judges holders properly
        big = screen_design(params, 3, 6, 7)
        for x in big:
            x["eval_id"] = "b_" + x["eval_id"]; x["phase"] = "screen"; x["fidelity"] = "coarse"
        rb = run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": big}, phase="screen", **hooks)
        check(rb["status"] == "done" and rb["skipped_existing"] == 0
              and all(any(r["eval_id"] == x["eval_id"] for r in db_rows(ds_r / "results_db.jsonl")) for x in big),
              "a second, larger design of the same phase runs ALL its points (the batch key is the points, not the phase)")
        raises(lambda: run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": big[:2] + big[:1]}, phase="screen", **hooks),
               "a design with a repeated eval_id is refused before anything runs")
        fine_cases = [dict(x, eval_id="f_" + x["eval_id"], fidelity="fine") for x in big[:2]]
        raises(lambda: run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": fine_cases}, phase="screen", **hooks),
               "cases marked with another fidelity are refused unless --fidelity says so")
        cl_mod = _campaign_lib()
        cl_mod.checkpoint_write(ds_r, {"key": 5, "generation": 5, "status": "submitted", "job_id": "999", "eval_ids": [], "case_dirs": [], "params": []})
        raises(lambda: run_design(ds_r, cq, _Ev(planted_quadratic), design={"cases": [dict(x, eval_id="g_" + x["eval_id"]) for x in big[:2]]},
                                  phase="screen", **hooks),
               "run_design refuses while another batch's job is in flight (it would orphan that job)")
        ds_p = new_study("drive_p")
        pdes = [{"eval_id": f"p_{i}", "phase": "screen", "params": dict(x0, Cb1=0.12 + 0.01 * i)} for i in range(3)]
        pp = run_design(ds_p, cq, _Ev(planted_quadratic), design={"cases": pdes}, phase="screen",
                        submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        first_job = pp["job_id"]
        ckp = json.loads((ds_p / "optimizer" / "loop_checkpoint.json").read_text())
        db_append(ds_p / "results_db.jsonl", {"eval_id": "p_0", "phase": "screen", "generation": None, "fidelity": "coarse",
                                              "params": pdes[0]["params"], "objective": planted_quadratic(pdes[0]["params"]),
                                              "feasible": True, "status": "ok", "job_id": f"{first_job}_0", "case_dir": ckp["case_dirs"][0]})
        n_sub = jobs["submits"]
        pr = run_design(ds_p, cq, _Ev(planted_quadratic), design={"cases": pdes}, phase="screen",
                        submit_fn=f_submit, poll_fn=f_poll, sleep_fn=lambda s: None)
        check(pr["status"] == "done" and pr["n_rows"] == 3 and jobs["submits"] == n_sub,
              "a design interrupted part-way through its harvest resumes its OWN batch (no refusal, no resubmission)")
        # ---- fifth review: ids alone do not make a batch "own" (screen ids repeat); the batch keeps its mesh; one deadline per call
        ds_v = new_study("drive_v")
        va = [{"eval_id": f"v_{i}", "phase": "screen", "params": dict(x0, Cb1=0.10 + 0.01 * i)} for i in range(2)]
        vb = [{"eval_id": f"v_{i}", "phase": "screen", "params": dict(x0, Cb1=0.15 + 0.01 * i)} for i in range(3)]
        run_design(ds_v, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        raises(lambda: run_design(ds_v, cq, _Ev(planted_quadratic), design={"cases": vb}, phase="screen", **hooks),
               "a revised design reusing the ids with new values is refused while the old batch runs, never adopted")
        _vrows = lambda: [r for r in (db_rows(ds_v / "results_db.jsonl") if (ds_v / "results_db.jsonl").is_file() else [])
                          if str(r.get("eval_id")).startswith("v_")]
        check(not _vrows(), "... and none of the old batch is recorded under the revised design")
        raises(lambda: run_design(ds_v, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen", fidelity="fine", **hooks),
               "resuming a batch at another fidelity is refused (its rows would name a mesh they did not run on)")
        seen_dl, _orig_rb = [], _run_batch

        def _rb_spy(*a_, **k_):
            seen_dl.append(k_.get("deadline_s"))
            return _orig_rb(*a_, **k_)
        globals()["_run_batch"] = _rb_spy
        try:
            vc = va + [{"eval_id": "v_9", "phase": "screen", "params": dict(x0, Cb1=0.19)}]
            vd = run_design(ds_v, cq, _Ev(planted_quadratic), design={"cases": vc}, phase="screen", deadline_s=100,
                            submit_fn=f_submit, poll_fn=f_poll, sleep_fn=lambda s: None)
        finally:
            globals()["_run_batch"] = _orig_rb
        check(vd["status"] == "done" and len(_vrows()) == 3 and all(r["fidelity"] == "coarse" for r in _vrows())
              and [r["params"]["Cb1"] for r in sorted(_vrows(), key=lambda r: r["eval_id"])][:2] == [0.10, 0.11],
              "the same design (grown by one point) finishes its own batch at its own mesh, then runs the new point")
        check(len(seen_dl) == 2 and seen_dl[0] <= 100 and seen_dl[1] < seen_dl[0],
              "the second batch of a call waits only for the time left, not a fresh deadline")
        # ---- sixth review: a revised design after the old one was harvested; the way out after scancel; one batch at a time
        raises(lambda: run_design(ds_v, cq, _Ev(planted_quadratic), design={"cases": vb}, phase="screen", **hooks),
               "a revised design whose ids already have rows with other values is refused, not reported done")
        d_s2 = screen_design(params, 2, 4, 20261002, id_prefix="s2")
        check(d_s2[0]["eval_id"] == "s2_anchor_nominal" and all(x["eval_id"].startswith("s2_screen_") for x in d_s2[1:]),
              "screen --id-prefix names a re-screen's points, its anchor included (the nominal may have changed)")
        _rs = [{"eval_id": "anchor_nominal", "phase": "anchor"}, {"eval_id": "screen_morris_00", "phase": "screen"},
               {"eval_id": "s2_anchor_nominal", "phase": "anchor"}, {"eval_id": "s2_screen_morris_00", "phase": "screen"}]
        check([r["eval_id"] for r in screen_rows(_rs)] == ["anchor_nominal", "screen_morris_00"]
              and [r["eval_id"] for r in screen_rows(_rs, "s2")] == ["s2_anchor_nominal", "s2_screen_morris_00"],
              "identify reads one screen: the prefixed re-screen, or everything but the re-screens")
        raises(lambda: screen_design(params, 2, 4, 1, id_prefix="s 2"), "a prefix with spaces is refused")
        ds_x = new_study("drive_x")
        run_design(ds_x, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        raises(lambda: abandon_batch(ds_x, reason="cancelled", alive_fn=lambda j: True), "abandon is refused while the job runs")
        raises(lambda: abandon_batch(ds_x, reason=" ", alive_fn=lambda j: False), "abandon needs a reason")
        ab = abandon_batch(ds_x, reason="wrong bounds, scancelled", alive_fn=lambda j: False)
        ck_x = json.loads((ds_x / "optimizer" / "loop_checkpoint.json").read_text())
        check(ab["abandoned"] and ck_x["status"] == "abandoned" and ck_x["abandon_reason"] == "wrong bounds, scancelled",
              "abandon-batch records the reason and frees the study")
        rx = run_design(ds_x, cq, _Ev(planted_quadratic), design={"cases": vb}, phase="screen", **hooks)
        check(rx["status"] == "done" and rx["n_rows"] == 3, "... and the revised design then runs")
        raises(lambda: abandon_batch(ds_x, reason="x", alive_fn=lambda j: False), "nothing in flight: nothing to abandon")
        ds_y = new_study("drive_y")
        run_design(ds_y, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        try:
            cl_mod.run_generation(ds_y, None, [("z_0", dict(x0))], fidelity="coarse", stage_fn=lambda r, e, p: str(r),
                                  run_cmd="true", job_name="z", checkpoint_key="confirm@coarse", submit_fn=f_submit)
            guarded = False
        except Exception as e:                # noqa: BLE001
            guarded = type(e).__name__ == "CampaignError" and "in flight" in str(e)
        check(guarded, "confirm / drive cannot overwrite another batch in flight (run_generation refuses)")
        check(_params_equal({"m": "sst", "a": 1.0}, {"m": "sst", "a": 1.0 + 1e-12}) and not _params_equal({"a": 1e-12}, {"a": 2e-12})
              and not _params_equal({"m": "sst"}, {"m": "sa"}) and _params_equal({"a": "0.5"}, {"a": 0.5}),
              "parameters compare numbers (also written as text) relatively, other text by value")
        # ---- the held-out evaluation (final-eval)
        ds_h = new_study("drive_heldout")

        class _EvR(_Ev):                    # stages the training or the held-out cases; held-out scores differ
            def stage(self, root, eid, prm, fidelity, roles=("train",)):
                d = super().stage(root, eid, prm, fidelity)
                (Path(d) / "roles.json").write_text(json.dumps(list(roles)))
                return d

            def score(self, case_dir):
                out = super().score(case_dir)
                if "test" in json.loads((Path(case_dir) / "roles.json").read_text()):
                    out["objective"] *= 1.5
                return out
        raises(lambda: final_eval(ds_h, cq, _EvR(planted_quadratic), **hooks), "final-eval refuses before the parameters are frozen")
        (ds_h / "run_manifest.json").write_text(json.dumps({"campaign_result": {"best": {"parameters": dict(x0), "fidelity": "coarse"}}}))
        raises(lambda: final_eval(ds_h, cq, _EvR(planted_quadratic), **hooks), "... and without a lockbox naming the test cases")
        cl_mod.lockbox_init(ds_h, 1, test_cases=["t_a", "t_b"], allowed_phases=["final"])
        raises(lambda: final_eval(ds_h, cq, _Ev(planted_quadratic), **hooks), "... and with an evaluator that cannot stage held-out cases")
        cq_h = dict(cq, optimizer=dict(cq["optimizer"], target_fidelity="coarse"))
        fe = final_eval(ds_h, cq_h, _EvR(planted_quadratic), **hooks)
        lbh = json.loads((ds_h / "lockbox.json").read_text())
        hrow = [r for r in db_rows(ds_h / "results_db.jsonl") if r.get("phase") == "final"]
        check(fe["status"] == "done" and len(lbh["contacts"]) == 1 and lbh["contacts"][0]["phase"] == "final"
              and len(hrow) == 1 and json.loads((Path(hrow[0]["case_dir"]) / "roles.json").read_text()) == ["test"]
              and (ds_h / "phases" / "final_result.json").is_file(),
              "final-eval records the contact, runs the frozen parameters on the TEST cases once, writes phase final")
        fe2 = final_eval(ds_h, cq_h, _EvR(planted_quadratic), **hooks)
        check(fe2.get("already_done") and len(json.loads((ds_h / "lockbox.json").read_text())["contacts"]) == 1,
              "... and again: already done, no second contact")
        (ds_h / "run_manifest.json").write_text(json.dumps({"campaign_result": {"best": {"parameters": dict(x0, Cb1=0.2)}}}))
        raises(lambda: final_eval(ds_h, cq_h, _EvR(planted_quadratic), **hooks),
               "other frozen parameters: refused once the lockbox budget is spent (nothing run)")
        # ---- the dry run and the eighth review
        db_append(ds_h / "results_db.jsonl", {"eval_id": "final_low", "phase": "final", "generation": None, "fidelity": "coarse",
                                              "params": dict(x0, Cb1=0.11), "objective": -1.0, "feasible": True, "status": "ok"})
        check(incumbent(db_rows(ds_h / "results_db.jsonl"), "coarse")["eval_id"] != "final_low"
              and cl_mod.incumbent(db_rows(ds_h / "results_db.jsonl"), "coarse")["eval_id"] != "final_low",
              "a held-out (phase final) row is never the incumbent, however low its score")
        (ds_h / "phases" / "final_result.json").unlink()
        (ds_h / "run_manifest.json").write_text(json.dumps({"campaign_result": {"best": {"parameters": dict(x0), "fidelity": "coarse"}}}))
        final_eval(ds_h, cq_h if "cq_h" in dir() else dict(cq, optimizer=dict(cq["optimizer"], target_fidelity="coarse")),
                   _EvR(planted_quadratic), **hooks)
        check((ds_h / "phases" / "final_result.json").is_file(), "final-eval re-writes a phase file lost after the harvest")
        ds_g = new_study("drive_heldout2")
        (ds_g / "run_manifest.json").write_text(json.dumps({"campaign_result": {"best": {"parameters": dict(x0), "fidelity": "coarse"}}}))
        cl_mod.lockbox_init(ds_g, 1, test_cases=["t_a"], allowed_phases=["final"])
        cq_g = dict(cq, optimizer=dict(cq["optimizer"], target_fidelity="coarse"))

        class _EvNoRoles(_EvR):           # accepts roles but ignores them: would score the training flows
            def stage(self, root, eid, prm, fidelity, roles=("train",)):
                return _Ev.stage(self, root, eid, prm, fidelity)
        raises(lambda: final_eval(ds_g, cq_g, _EvNoRoles(planted_quadratic), **hooks),
               "final-eval refuses an evaluator that ignores roles (it would score the training flows)")
        fg = final_eval(ds_g, cq_g, _EvR(planted_quadratic), **hooks)
        check(fg["status"] == "done" and len(json.loads((ds_g / "lockbox.json").read_text())["contacts"]) == 1,
              "... and the retry reuses that evaluation's contact: a failure never costs a second one")
        ds_c = new_study("drive_heldout3")
        (ds_c / "run_manifest.json").write_text(json.dumps({"campaign_result": {"best": {"parameters": dict(x0), "fidelity": "coarse"}}}))
        cl_mod.lockbox_init(ds_c, 1, test_cases=["t_a"], allowed_phases=["final"])

        class _EvCrash(_EvR):
            def stage(self, root, eid, prm, fidelity, roles=("train",)):
                raise FileNotFoundError("test mesh not on scratch yet")
        raises(lambda: final_eval(ds_c, cq_g, _EvCrash(planted_quadratic), **hooks),
               "a crashing stager is a clean refusal (TuningError), not a traceback")
        fc = final_eval(ds_c, cq_g, _EvR(planted_quadratic), **hooks)
        check(fc["status"] == "done" and len(json.loads((ds_c / "lockbox.json").read_text())["contacts"]) == 1,
              "... and the retry reuses the contact")
        ds_a = td / "anchor_only"; (ds_a / "optimizer").mkdir(parents=True)
        cq_a = dict(cq, anchor=dict(cq.get("anchor") or {}, expected=planted_quadratic(x0), tol_frac=0.02, fidelity="coarse"))
        ra = anchor_check(ds_a, cq_a, _Ev(planted_quadratic), **hooks)
        ap_doc = json.loads((ds_a / "phases" / "anchor_result.json").read_text())
        check(ra["anchor_pass"] and ap_doc["anchor_pass"] is True and ap_doc["tol_frac"] == 0.02
              and any(r["eval_id"] == "anchor_nominal" for r in db_rows(ds_a / "results_db.jsonl")),
              "anchor-check runs the nominal point once and records anchor_pass + tol_frac")
        ds_b = td / "anchor_bad"; (ds_b / "optimizer").mkdir(parents=True)
        rb_ = anchor_check(ds_b, dict(cq_a, anchor=dict(cq_a["anchor"], expected=planted_quadratic(x0) * 2)), _Ev(planted_quadratic), **hooks)
        raises(lambda: run_design(ds_b, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen", **hooks),
               "a FAILED anchor stops the screen" if not rb_["anchor_pass"] else "anchor unexpectedly passed")

        # ---- progress.log (spec §1): each long command leaves one line per finished piece; health after confirm
        def _plines(root, cmd):
            p = Path(root) / "progress.log"
            return [ln.split(" | ") for ln in (p.read_text().splitlines() if p.is_file() else []) if f" | tuning_lib {cmd} | " in ln]
        _jid_saved = os.environ.pop("SLURM_JOB_ID", None)     # the references below are compared exactly
        try:
            ds_pl = new_study("progress_drive")
            (ds_pl / "STATE.json").write_text("{}")            # a study record: its library commands leave progress lines
            rp_ = drive(ds_pl, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12,
                        max_generations=2, **hooks)
            dl_ = _plines(ds_pl, "drive")
            g0_ = rp_["generations"][0] if rp_["generations"] else {}
            check(rp_["status"] == "stretch_done" and [f[3] for f in dl_] == ["generation 0", "generation 1", "stretch"]
                  and all(len(f) == 6 and f[2] == "-" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", f[0]) for f in dl_)
                  and dl_[0][4].startswith(f"done: {g0_.get('n')} run, {g0_.get('n_feasible')} feasible, generation best ")
                  and dl_[0][5] == f"phases/optimize_gen00_result.json; array {g0_.get('job_id')}"
                  and dl_[2][4] == "stretch_done: 2 generation(s) run in this call, 2 in all" and dl_[2][5] == DRIVE_REPORT,
                  "drive appends `<UTC> | tuning_lib drive | - | generation N | done: ... | phase file; array` per "
                  "generation, and one line at the stretch's end")

            class _EvBlind(_Ev):              # a finer-mesh case built with the coefficients hard-coded: one answer for all
                def score(self, case_dir):
                    if json.loads((Path(case_dir) / "in.json").read_text())["fidelity"] == "finer":
                        return {"objective": 0.0123, "feasible": True, "status": "ok"}
                    return super().score(case_dir)
            cb_ = confirm(ds_pl, cq, _EvBlind(planted_quadratic), phase="confirm", fidelity="finer", top_k=3, **hooks)
            rsp_ = [r for r in (cb_.get("health") or {}).get("rows", []) if r["id"] == "HEALTHRESPONSE"]
            check(cb_["status"] == "done" and "HEALTHRESPONSE" in cb_["health"]["fail"] and rsp_
                  and rsp_[0]["detail"].startswith("the evaluator returns the same objective for 3 different parameter sets "
                                                   "at fidelity finer, while 3 of those sets give 3 different objectives "
                                                   "at coarse: the case is not reading the parameters")
                  and "--phase confirm --fidelity finer --top-k 3 --rerun" in rsp_[0]["detail"],
                  "confirm runs campaign_health after a new fidelity and returns it as `health`: a case that ignores the "
                  "parameters (one objective for 3 points that differ at coarse) is HEALTHRESPONSE FAIL, naming its exit")
            cf_ = _plines(ds_pl, "confirm")
            check(len(cf_) == 1 and cf_[0][3] == "confirm at finer" and cf_[0][4].startswith("done: 3 point(s) run, 0 already there")
                  and "HEALTHRESPONSE" in cf_[0][4].split("; health FAIL: ")[-1]
                  and cf_[0][5] == f"phases/confirm_result.json; array {cb_['job_id']}",
                  "confirm appends its progress line, naming the health FAIL")
            rh_ = drive(ds_pl, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks)
            st_l = _plines(ds_pl, "drive")[-1]
            check(rh_["status"] == "halted" and rh_["generations_run"] == 0 and "HEALTHRESPONSE" in rh_["health"]["fail"]
                  and st_l[3] == "stretch" and st_l[4].startswith("halted: 0 generation(s) run in this call")
                  and "HEALTHRESPONSE" in st_l[4], "the next drive halts on HEALTHRESPONSE before spending more; its line says why")
            check("--rerun" in rh_["next"] and "supersede" in rh_["next"], "the halted drive's `next` names the exit (confirm --rerun)")
            # the exit: fix the case, then confirm --rerun at that fidelity; the old rows stop counting
            cs_ = confirm(ds_pl, cq, _Ev(planted_quadratic), phase="confirm", fidelity="finer", top_k=3, **hooks)
            check(cs_["already_done"] == 3 and cs_["job_id"] is None,
                  "without --rerun, the fixed case runs nothing: the stale rows count as done (why the exit exists)")
            raises(lambda: confirm(ds_pl, cq, _Ev(planted_quadratic), phase="confirm", fidelity="nowhere", rerun=True, **hooks),
                   "--rerun with no row at that fidelity is refused (nothing to supersede)")
            old_ids = sorted(r["eval_id"] for r in db_rows(ds_pl / "results_db.jsonl") if r.get("fidelity") == "finer")
            cr_ = confirm(ds_pl, cq, _Ev(planted_quadratic), phase="confirm", fidelity="finer", top_k=3, rerun=True, **hooks)
            new_rows = [r for r in db_rows(ds_pl / "results_db.jsonl") if r.get("fidelity") == "finer" and r.get("supersedes")]
            inc_f = incumbent(db_rows(ds_pl / "results_db.jsonl"), "finer")
            check(cr_["status"] == "done" and cr_["already_done"] == 0 and len(new_rows) == 3
                  and all(sorted(r["supersedes"]) == old_ids for r in new_rows)
                  and "HEALTHRESPONSE" not in cr_["health"]["fail"]
                  and inc_f["eval_id"] in {r["eval_id"] for r in new_rows} and inc_f["objective"] != 0.0123,
                  "confirm --rerun runs the 3 points again; the new rows supersede the old ones there, HEALTHRESPONSE "
                  "clears, and the incumbent at that fidelity is a real (re-run) row")
            ca_ = confirm(ds_pl, cq, _Ev(planted_quadratic), phase="confirm", fidelity="finer", top_k=3, **hooks)
            rc_go = drive(ds_pl, cq, _Ev(planted_quadratic), baseline=base_q, array_width=12, max_generations=1, **hooks)
            check(ca_["already_done"] == 3 and ca_["job_id"] is None and rc_go["status"] == "stretch_done"
                  and rc_go["generations_run"] == 1, "after the re-run the points count as done once, and drive continues")
            ds_rp = new_study("progress_points")
            (ds_rp / "run_manifest.json").write_text("{}")
            rr_ = run_design(ds_rp, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen", **hooks)
            rl_ = _plines(ds_rp, "run-points")
            check(rr_["status"] == "done" and len(rl_) == 1 and rl_[0][3] == f"phase screen at {rr_['fidelity']}"
                  and rl_[0][4].startswith("done: 2 row(s), 2 feasible; best there ")
                  and rl_[0][5] == f"phases/screen_result.json; array {rr_['job_id']}", "run-points appends its line once the design is done")
            ds_an = td / "anchor_progress"
            (ds_an / "optimizer").mkdir(parents=True)
            (ds_an / "STATE.json").write_text("{}")
            ran_ = anchor_check(ds_an, cq_a, _Ev(planted_quadratic), **hooks)
            al_ = _plines(ds_an, "anchor-check")
            check(ran_["anchor_pass"] and len(al_) == 1 and al_[0][3] == "anchor at coarse" and al_[0][4].startswith("PASS: got ")
                  and al_[0][5].startswith("phases/anchor_result.json; array ") and not _plines(ds_an, "run-points"),
                  "anchor-check appends its own verdict line (and no run-points line for the point it runs)")
            cr_pl = campaign_result(ds, cq)
            crl_ = _plines(ds, "campaign-result")
            check(crl_ and crl_[-1][3] == "campaign_result" and crl_[-1][5] == "run_manifest.json campaign_result"
                  and crl_[-1][4].split(": ", 1)[0] in ("written", "unchanged")
                  and crl_[-1][4].endswith(f"best {cr_pl['best']['eval_id']} {_num(cr_pl['best']['objective'])} at "
                                           f"{cr_pl['best']['fidelity']}; stop {cr_pl['stop_reason']}"),
                  "campaign-result appends its line: written or unchanged, the best and the stop reason")
            fel_ = _plines(ds_h, "final-eval")
            check(len(fel_) == 1 and fel_[0][3].startswith("held-out evaluation final_") and fel_[0][4].startswith("done: final_")
                  and fel_[0][5].startswith("phases/final_result.json; array "),
                  "final-eval appends one line for the evaluation it ran (none for the calls that ran nothing)")
            ds_u = new_study("progress_unwritable")
            (ds_u / "STATE.json").write_text("{}")
            (ds_u / "progress.log").mkdir()                    # unwritable: a folder where the log should be
            ru_ = drive(ds_u, cq, _Ev(planted_quadratic), baseline=base_q, verdict=verdict, array_width=12,
                        max_generations=1, **hooks)
            cu_ = confirm(ds_u, cq, _Ev(planted_quadratic), phase="confirm", fidelity="fine", **hooks)
            check(ru_["status"] == "stretch_done" and ru_["generations_run"] == 1 and cu_["status"] == "done"
                  and (ds_u / "progress.log").is_dir(), "an unwritable progress.log never breaks drive or confirm")
        finally:
            if _jid_saved is not None:
                os.environ["SLURM_JOB_ID"] = _jid_saved
        ds_k = new_study("drive_keep")
        run_design(ds_k, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        ck_k = json.loads((ds_k / "optimizer" / "loop_checkpoint.json").read_text())
        db_append(ds_k / "results_db.jsonl", {"eval_id": ck_k["eval_ids"][0], "phase": "screen", "generation": None,
                                              "fidelity": "coarse", "params": va[0]["params"], "objective": 1.0, "feasible": True,
                                              "status": "ok", "case_dir": ck_k["case_dirs"][0]})
        ab_k = abandon_batch(ds_k, reason="x", alive_fn=lambda j: False)
        check(Path(ck_k["case_dirs"][0]).exists() and len(ab_k["case_dirs_moved_aside"]) == len(ck_k["case_dirs"]) - 1,
              "abandon-batch keeps the dir of a point whose row is already recorded")
        # ---- seventh review
        ds_z = new_study("drive_z")
        run_design(ds_z, cq, _Ev(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        old_job = json.loads((ds_z / "optimizer" / "loop_checkpoint.json").read_text())["job_id"]
        rz = cl_mod.run_generation(ds_z, None, [("z_0", dict(x0))], fidelity="coarse",
                                   stage_fn=lambda r, e, p: _Ev(planted_quadratic).stage(r, e, p, "coarse"),
                                   run_cmd="true", job_name="z", checkpoint_key="confirm@coarse", submit_fn=f_submit,
                                   poll_fn=f_poll, sleep_fn=lambda s: None, score_fn=_Ev(planted_quadratic).score)
        ckz = json.loads((ds_z / "optimizer" / "loop_checkpoint.json").read_text())
        check(rz["status"] == "harvested" and ckz["key"] == "confirm@coarse",
              "a batch whose job FINISHED but whose harvest was interrupted no longer wedges confirm / drive")
        check((ckz.get("superseded") or {}).get("job_id") == old_job, "... and the superseded batch is named in the record")
        ds_w = new_study("drive_w")

        class _StrictEv(_Ev):
            def stage(self, root, eid, params, fid):
                d = Path(root) / "runs" / eid
                if d.exists():
                    raise RuntimeError(f"{d} exists - stage into a fresh directory")
                return super().stage(root, eid, params, fid)
        run_design(ds_w, cq, _StrictEv(planted_quadratic), design={"cases": va}, phase="screen",
                   submit_fn=f_submit, poll_fn=lambda j: {0: "RUNNING"}, sleep_fn=lambda s: None, deadline_s=0)
        abw = abandon_batch(ds_w, reason="cancelled", alive_fn=lambda j: False)
        rw = run_design(ds_w, cq, _StrictEv(planted_quadratic), design={"cases": va}, phase="screen", **hooks)
        check(abw["case_dirs_moved_aside"] and all(".abandoned-" in d and Path(d).exists() for d in abw["case_dirs_moved_aside"])
              and rw["status"] == "done", "abandon-batch moves the cancelled case dirs aside (kept), so the re-run stages fresh")
        nominal2 = {k: (v * 1.05 if isinstance(v, (int, float)) else v) for k, v in x0.items()}
        d_new = [dict(x, params=dict(x["params"])) for x in screen_design(params, 2, 4, 7, id_prefix="s3")]
        d_new[0]["params"] = nominal2
        rn = run_design(ds_w, cq, _Ev(planted_quadratic), design={"cases": d_new}, phase="screen", **hooks)
        check(rn["status"] == "done" and any(r["eval_id"] == "s3_anchor_nominal" for r in db_rows(ds_w / "results_db.jsonl")),
              "a prefixed re-screen around a new nominal runs, its own anchor in the batch")
        lv_s = [{"name": "c", "cells": "9800", "qoi": {"J": 1.0}}, {"name": "f", "cells": "20000", "qoi": {"J": 1.0}}]
        (ds_w / "run_manifest.json").write_text(json.dumps({"mesh": {"production": "c", "levels": lv_s}}))
        check(_finer_mesh(ds_w, "c") == "f", "cell counts written as text still find the finer mesh")
        (ds_w / "run_manifest.json").write_text(json.dumps({"mesh": {"production": "c", "levels": 3}}))
        check(_finer_mesh(ds_w, "c") is None, "a malformed levels value is no finer mesh, not a crash")
        (ds_w / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {"a": {"production": "m"}, "b": {"production": "m"}}}}))
        c_fc = dict(cq, confirmation=dict(cq.get("confirmation") or {}, fidelity="finer"),
                    optimizer=dict(cq["optimizer"], screen_fidelity="production", target_fidelity="production"))
        check("final_check" not in _next_step(c_fc, "stopped", ds_w),
              "a trusted suite gets no final-check suggestion, whatever the contract's confirmation block says")
        # the lock: a finished job, our own requeued job, a dead login-node process are stale; a live one is not
        lp2 = td / "lk2" / "drive.lock"; lp2.parent.mkdir()
        lp2.write_text(json.dumps({"token": "x", "job_id": "4242", "expires_at": __import__("time").time() + 3600}))
        old_env = os.environ.get("SLURM_JOB_ID")
        os.environ["SLURM_JOB_ID"] = "4242"
        try:
            lk3 = _take_lock(lp2, 60, alive_fn=lambda j: True)
            check(json.loads(lp2.read_text())["token"] == lk3[1], "a requeued job takes back its own old lock")
            _release_lock(lk3)
        finally:
            if old_env is None:
                os.environ.pop("SLURM_JOB_ID", None)
            else:
                os.environ["SLURM_JOB_ID"] = old_env
        import socket as _so
        lp2.write_text(json.dumps({"token": "x", "job_id": None, "host": _so.gethostname(), "pid": 2 ** 22 + 12345,
                                   "expires_at": __import__("time").time() + 3600}))
        lk4 = _take_lock(lp2, 60)
        check(json.loads(lp2.read_text())["token"] == lk4[1], "a login-node holder whose process is gone is stale")
        _release_lock(lk4)
        lp2.write_text(json.dumps({"token": "x", "job_id": None, "host": _so.gethostname(), "pid": os.getpid(),
                                   "expires_at": __import__("time").time() + 3600}))
        raises(lambda: _take_lock(lp2, 60), "a login-node holder whose process is alive is honoured")
        lp2.unlink()
        fb = td / "fakebin"; fb.mkdir()
        (fb / "squeue").write_text("#!/bin/sh\necho \"$FAKE_STATE\"\n"); os.chmod(fb / "squeue", 0o755)
        old_path = os.environ["PATH"]; os.environ["PATH"] = f"{fb}:{old_path}"
        try:
            os.environ["FAKE_STATE"] = "COMPLETED"; a1 = _job_alive("77")
            os.environ["FAKE_STATE"] = "RUNNING"; a2 = _job_alive("77")
            os.environ["FAKE_STATE"] = ""; a3 = _job_alive("77")
        finally:
            os.environ["PATH"] = old_path; os.environ.pop("FAKE_STATE", None)
        check((a1, a2, a3) == (False, True, False), f"_job_alive reads the STATE: finished -> dead, running -> alive, gone -> dead ({a1, a2, a3})")
        # campaign_result is idempotent and refuses to invent; load_state reads a read-only copy
        b1 = (ds / "run_manifest.json").read_bytes(); campaign_result(ds, cq)
        check((ds / "run_manifest.json").read_bytes() == b1, "campaign_result on unchanged files does not rewrite the manifest (no verdict staled)")
        (ds_r / "run_manifest.json").write_text("{}")
        raises(lambda: campaign_result(ds_r, cq), "campaign_result refuses without an optimizer record (no invented stop reason)")
        ro = td / "ro_copy"; (ro / "optimizer").mkdir(parents=True)
        import shutil as _sh2
        _sh2.copy(ds_d / DRIVE_STATE, ro / DRIVE_STATE)
        os.chmod(ro / "optimizer", 0o555)
        try:
            check(load_state(ro / DRIVE_STATE)["generation"] >= 1, "load_state reads a read-only study copy (no sidecar rewrite there)")
        finally:
            os.chmod(ro / "optimizer", 0o755)

        # ---- fifth review: the design review is enforced where money is spent; the specialist's check applies MESHFID
        ds_u = new_study("drive_u"); (ds_u / "contracts").mkdir()
        (ds_u / "contracts" / "design.contract.json").write_text(json.dumps(cq))
        raises(lambda: drive(ds_u, ds_u / "contracts" / "design.contract.json", _Ev(planted_quadratic), baseline=base_q,
                             verdict=verdict, array_width=12, max_generations=1, **hooks),
               "drive refuses a study with a contract but no design review")
        raises(lambda: run_design(ds_u, ds_u / "contracts" / "design.contract.json", _Ev(planted_quadratic),
                                  design={"cases": [{"eval_id": "u0", "params": x0}]}, phase="screen", **hooks),
               "run-points (the screen, the first spend) refuses it too")
        ru = drive(ds_u, ds_u / "contracts" / "design.contract.json", _Ev(planted_quadratic), baseline=base_q, verdict=verdict,
                   array_width=12, max_generations=1, allow_unreviewed=True, **hooks)
        check(ru["status"] == "stretch_done" and "no verdicts/design_review.json" in ru["design_review"]["detail"],
              "allow_unreviewed (a study that predates the review) runs and records that it was not reviewed")
        req_m = {"inputs": {"mesh": {"production": "coarse", "change_pct": {"Cf_RMSE": 1.2}}}}
        check(mesh_fidelity_problem(cq, req_m) is not None, "contract-check: a fine target on a settled coarse production mesh is refused")
        c_ok = json.loads(json.dumps(cq)); c_ok["optimizer"]["target_fidelity"] = "coarse"
        check(mesh_fidelity_problem(c_ok, req_m) is None, "... and the single-fidelity contract on the production mesh passes")
        c_sr = json.loads(json.dumps(c_ok)); c_sr["optimizer"]["screen_fidelity"] = "coarse_500it"
        check(mesh_fidelity_problem(c_sr, req_m) is not None, "a cheaper search fidelity needs optimizer.fidelity_reason")
        c_sr["optimizer"]["fidelity_reason"] = "500 iterations rank candidates like the converged run (measured)"
        check(mesh_fidelity_problem(c_sr, req_m) is None, "... and passes with it")
        req_f = {"inputs": {"mesh": {"production": "coarse", "finer": "fine", "change_pct": {"Cf_RMSE": 1.2}}}}
        c_fs = json.loads(json.dumps(c_sr)); c_fs["optimizer"]["screen_fidelity"] = "fine"
        check(mesh_fidelity_problem(c_fs, req_f) is not None and "final check" in mesh_fidelity_problem(c_fs, req_f),
              "searching on the finer mesh is refused even with a reason (it agrees with production and costs more)")
        bad = {"inputs": {"mesh": "coarse"}}
        check(isinstance(mesh_fidelity_problem(c_ok, bad), str) and isinstance(mesh_name_problem(c_ok, bad), str)
              and isinstance(mesh_fidelity_problem(c_ok, {"inputs": [1]}), str),
              "a malformed inputs.mesh is a stated problem, not a crash")
        req_s = {"inputs": {"mesh": {"production": "production", "finer": "finer", "tolerance_pct": 2,
                                     "cases": {"a": {"production": "c", "finer": "f", "change_pct": {"J": 0.5}}}}}}
        c_s = json.loads(json.dumps(c_ok)); c_s["optimizer"].update(target_fidelity="production", screen_fidelity="production")
        c_s.setdefault("screen", {})["fidelity"] = "production"
        check(mesh_fidelity_problem(c_s, req_s) is None and mesh_name_problem(c_s, req_s) is None,
              "a suite contract searching and claiming at 'production' passes")
        c_s["optimizer"]["target_fidelity"] = "fine"
        check(mesh_fidelity_problem(c_s, req_s) is not None, "... and one claiming on another fidelity is refused")
        _lv2 = [{"name": "c", "cells": 9800, "qoi": {"J": 1.0}}, {"name": "f", "cells": 20000, "qoi": {"J": 1.0}}]
        (ds_u / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {"a": {"production": "c", "levels": _lv2},
                                                                              "b": {"production": "m", "provenance": "trusted-acquired"}}}}))
        check(_finer_mesh(ds_u, "production") == "finer", "a suite's final check runs at the suite fidelity 'finer'")
        (ds_u / "run_manifest.json").write_text(json.dumps({"mesh": {"cases": {"a": {"production": "m"}, "b": {"production": "m"}}}}))
        check(_finer_mesh(ds_u, "production") is None, "... and a suite on trusted meshes (no finer mesh) has no final check")

        # the evaluator contract, the module form, and the driver's batch script
        class _NoRun:
            def stage(self, *a):
                return ""
        raises(lambda: load_evaluator(_NoRun()), "an evaluator without RUN_CMD and a scorer is refused")
        evp = td / "evaluator.py"
        evp.write_text("RUN_CMD = 'simpleFoam > log.simpleFoam 2>&1'\nPOST_CMD = 'python3 score.py'\n"
                       "def stage(study_root, eval_id, params, fidelity):\n    return str(study_root)\n")
        check(load_evaluator(evp).POST_CMD == "python3 score.py", "load_evaluator imports tools/evaluator.py")
        ds_s = drive_script(td / "optimizer" / "drive.sh", td, site={"account": "acct1", "partition": "shared"},
                            time_limit="02:00:00", drive_args=["--contract", "c.json", "--evaluator", "tools/evaluator.py"],
                            env_lines=["source venv/bin/activate"])
        txt = Path(ds_s["script"]).read_text()
        check(ds_s["deadline_min"] == 110 and "#SBATCH --ntasks=1" in txt and "#SBATCH --account=acct1" in txt
              and "--deadline-min 110 --contract c.json --evaluator tools/evaluator.py" in txt
              and "source venv/bin/activate" in txt and "#SBATCH --time=02:00:00" in txt,
              "drive_script: one task, the site's account/partition, deadline = wall time - 10 min, the env line")
        check(_minutes("1-00:30:00") == 1470 and _minutes("90") == 90, "wall times parse (D-HH:MM:SS, minutes)")

        # ---- CLI round trip -----------------------------------------------------------------------
        import io, contextlib
        cli_db = td / "cli_results_db.jsonl"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["screen", "--contract", str(cpath), "--out", str(td / "design.json")])
        check(rc == 0 and json.loads(buf.getvalue())["n_cases"] == 45, "CLI screen writes the design")
        for c in json.loads((td / "design.json").read_text())["cases"]:
            db_append(cli_db, {**c, "generation": None, "objective": planted_screen_objective(c["params"]), "feasible": True, "status": "converged"})
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["identify", "--contract", str(cpath), "--db", str(cli_db), "--out", str(td / "verdict.json")])
        vcli = json.loads(buf.getvalue())
        check(rc == 0 and sorted(vcli["fixed_not_identifiable"]) == ["Cs", "Cw3"] and vcli["jointly_modelled_count"] == 5, "CLI identify reproduces the verdict")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["ask", "--contract", str(cpath), "--db", str(cli_db), "--state", str(td / "cli_state.pkl"),
                       "--verdict", str(td / "verdict.json"), "--array-width", "4"])
        ask_out = json.loads(buf.getvalue())
        check(rc == 0 and ask_out["n"] == 8 and sorted(ask_out["fixed"]) == ["Cs", "Cw3"] and ask_out["x0_eval_id"] != "nominal",
              f"CLI ask: init from the DB incumbent, fixes the verdict's parameters, popsize 8 for 5 free at width 4 (got n={ask_out['n']})")
        check(all(abs(ask_out["fixed"][n] - nominal[n]) < 1e-12 for n in ("Cs", "Cw3")),
              "CLI ask: the non-identifiable parameters are fixed at the contract NOMINAL, not the incumbent screen draw")
        for c in ask_out["candidates"]:
            db_append(cli_db, {**c, "objective": planted_screen_objective(c["params"]), "feasible": True, "status": "converged"})
        bpath = td / "baseline.json"; bpath.write_text(json.dumps({"inputs": {"baseline": baseline}}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["tell", "--contract", str(cpath), "--db", str(cli_db), "--state", str(td / "cli_state.pkl"), "--baseline", str(bpath)])
        tell_out = json.loads(buf.getvalue())
        check(rc == 0 and tell_out["told"] and tell_out["next_generation"] == 1 and tell_out["stop"]["action"] == "continue",
              "CLI tell feeds the generation back and runs stop_check")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["stop", "--contract", str(cpath), "--db", str(cli_db), "--state", str(td / "cli_state.pkl"), "--baseline", str(bpath)])
        check(rc == 0 and json.loads(buf.getvalue())["generations_done"] == 1, "CLI stop re-derives the rules from the DB")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["contract-check", str(cpath), "--baseline", str(bpath)])
        check(rc == 0 and json.loads(buf.getvalue())["ok"] and json.loads(buf.getvalue())["warnings"] == [],
              "CLI contract-check passes")
        for n_tr, what in ((1, "one"), (0, "no")):
            small = json.loads(cpath.read_text()); small["screen"]["n_morris_traj"] = n_tr
            (td / "small.json").write_text(json.dumps(small))
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as er_:
                rc = main(["contract-check", str(td / "small.json")])
            check(rc == 2 and "at least 2" in er_.getvalue(), f"contract-check refuses a Morris screen with {what} trajectory")
        small = json.loads(cpath.read_text()); small["screen"].pop("n_morris_traj"); small["screen"]["n_morris"] = 16
        small["screen"]["n_lhs"] = 2
        (td / "small.json").write_text(json.dumps(small))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = main(["contract-check", str(td / "small.json")])
        check(rc == 0 and any("fewer than the 41" in w for w in json.loads(buf.getvalue())["warnings"]),
              "n_morris counts cases (16 = 2 trajectories of 8): passes, and a screen below the full quadratic's 41 points warns")
        bufs = []
        for pre in ([], ["--id-prefix", "s2"]):
            bufs.append(io.StringIO())
            with contextlib.redirect_stdout(bufs[-1]):
                main(["screen", "--contract", str(cpath)] + pre)
        d0_, d2_ = (json.loads(b_.getvalue()) for b_ in bufs)
        check(d2_["seed"] != d0_["seed"] and d2_["contract_seed"] == d0_["seed"]
              and d0_["cases"][1]["params"] != d2_["cases"][1]["params"] and d2_["cases"][1]["eval_id"] == "s2_screen_morris_00",
              "a re-screen (--id-prefix) draws new points from a seed derived from the prefix, and records both seeds")
        with contextlib.redirect_stderr(io.StringIO()):
            rc = main(["identify", "--contract", str(cpath), "--db", str(td / "nonexistent.jsonl")])
        check(rc == 2, "CLI returns 2 on a TuningError")

    # ---- non-free parameters at the contract nominal; periodic confirmation; the first stall window ----
    pn = {n: {"nominal": nominal[n], "bounds": bounds[n]} for n in names}
    two = {"Cb1": bounds["Cb1"], "Cw2": bounds["Cw2"]}
    st_n = cmaes_init({"parameters": pn}, {**nominal, "Cs": bounds["Cs"][0], "Cw3": bounds["Cw3"][1]}, two, 8, 1)
    check(st_n["fixed"]["Cs"] == nominal["Cs"] and st_n["fixed"]["Cw3"] == nominal["Cw3"]
          and st_n["fixed_source"]["Cs"] == "contract nominal",
          "cmaes_init fixes a non-free parameter at the contract nominal even when x0 carries another value")
    st_e = cmaes_init({"parameters": pn}, nominal, two, 8, 1, fixed={"Cs": 0.4})
    check(st_e["fixed"]["Cs"] == 0.4 and st_e["fixed_source"]["Cs"] == "explicit", "an explicit `fixed` still overrides the nominal")

    def r_(eid, ph, g, obj, prm, fid="coarse"):
        return {"eval_id": eid, "phase": ph, "generation": g, "fidelity": fid, "params": prm, "objective": obj,
                "feasible": True, "status": "converged"}
    cc = {"optimizer": {"screen_fidelity": "coarse", "target_fidelity": "fine",
                        "periodic_fine_confirmation": {"cadence_generations": 3}}}
    base = [r_("s", "screen", None, 1.0, {"a": 0.5})]
    g3 = base + [r_(f"o{g}", "optimize", g, 0.9 - 0.01 * g, {"a": 0.5 + 0.01 * g}) for g in (1, 2, 3)]
    d1 = confirmation_due(cc, g3)
    check(d1["due"] and d1["generations_done"] == 3, "confirmation due at generation 3 (cadence 3) for a never-confirmed incumbent")
    check(not confirmation_due(cc, g3[:-1])["due"], "not due between cadence points")
    g3c = g3 + [r_("c3", "confirm_periodic", None, 0.95, {"a": 0.53}, fid="fine")]
    d2 = confirmation_due(cc, g3c + [r_(f"o{g}", "optimize", g, 0.95, {"a": 0.6}) for g in (4, 5, 6)])
    check(not d2["due"] and "unchanged" in d2["reason"], "an unchanged incumbent is not re-confirmed at the next cadence point")
    d3 = confirmation_due(cc, g3c + [r_(f"o{g}", "optimize", g, 0.80 if g == 5 else 0.95, {"a": 0.7}) for g in (4, 5, 6)])
    check(d3["due"], "a new incumbent is confirmed at the next cadence point")
    check(not confirmation_due({"optimizer": {"screen_fidelity": "coarse"}}, g3)["due"], "no cadence in the contract -> never due")
    gfin = g3 + [r_("f3", "final_confirmation", None, 0.95, {"a": 0.53, "kappa": 0.41}, fid="fine")]
    check(not confirmation_due(cc, gfin + [r_(f"o{g}", "optimize", g, 0.95, {"a": 0.6}) for g in (4, 5, 6)])["due"],
          "a target-fidelity row under ANY phase name, with extra keys, counts as the confirmation")
    cc_nt = {"optimizer": {"screen_fidelity": "coarse", "periodic_fine_confirmation": {"cadence_generations": 3}}}
    d_nt = confirmation_due(cc_nt, g3)
    check(not d_nt["due"] and "no target fidelity" in d_nt["reason"], "no target fidelity declared -> not due, said plainly")

    sc_ = {"optimizer": {"screen_fidelity": "coarse"},
           "stop_rules": [{"id": "STOP-C", "type": "stall", "window": 3, "min_rel_improvement": 0.01, "max_restarts": 2}]}
    srows = base + [r_(f"o{g}", "optimize", g, v, {"a": 0.5}) for g, v in ((0, 0.90), (1, 0.899), (2, 0.899))]
    check(_stop_check_impl(sc_, srows, {}, None)["action"] == "restart",
          "fallback stop_check: the first stall window ignores the jump away from the screen (restart)")

    print(f"PASS selftest: tuning_lib {n_ok} known-answer cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())

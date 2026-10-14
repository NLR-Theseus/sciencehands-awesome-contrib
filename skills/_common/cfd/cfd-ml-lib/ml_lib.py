#!/usr/bin/env python3
"""cfd-ml-lib — the ONE tested library for the CFD+ML ("shape 5") path: DATA -> MODEL -> USE -> CLAIM.

WHY THIS EXISTS
    A shape-5 study extracts per-cell features (eta) and a target correction (beta) from OpenFOAM cases,
    fits a model on TRAIN cases only, deploys it so the solver can read it, and tests it a-posteriori on
    HELD-OUT cases that must never touch training. Until this file existed, none of that was code: the ML
    identity had prose skills (ml-data-discipline, ml-domain-cfd, ml-feature-representation) that TELL an
    agent to use invariant features, lock the test partition and report the in-solver number — and every
    run re-authored the parsing, the invariants, the split and the metric by hand. This library makes those
    decisions executable, once, and makes the held-out rule a refusal the code enforces rather than a
    sentence the agent is asked to remember.

THE FOUR PHASES (and who calls what — the SKILL.md spells out the roles)
    DATA   read_openfoam_field / read_cell_centres / features_from_gradients / load_case_features /
           build_dataset — eta and beta per cell, train rows only unless role="test" is asked explicitly.
    MODEL  train (linear | ridge closed-form in numpy; random_forest | mlp via scikit-learn, lazily) /
           evaluate / paired_bootstrap_ci — the model_form and features are the ML identity's decision,
           written in contracts/model.contract.json (write_model_contract / validate_model_contract).
    USE    deploy_table (a per-cell OpenFOAM volScalarField the solver READS at startup, no recompile) /
           deploy_coefficients (JSON weights for linear/ridge). Embedding the read into the solver's
           equations is a cfd-code-modify job done ONCE; after that every model is a file.
    CLAIM  aposteriori_record — appends a §4 results_db row (phase "aposteriori", fidelity from the
           contract) and writes phases/aposteriori_result.json (§7). It REFUSES a case id that is in the
           training split recorded in the dataset metadata. The judge re-derives the number from these files.

CONVENTIONS (single source of truth — do not redefine elsewhere)
    * OpenFOAM `grad(U)` is the tensor G_ij = dU_j/dx_i stored in the order (xx xy xz yx yy yz zx zy zz).
      S = (G + G^T)/2, R = (G - G^T)/2. Every feature below is EVEN in R, so the transpose convention
      does not change a single number. Vector/tensor features are NOT emitted — only invariants (the
      frame-invariance requirement of ml-domain-cfd, enforced by construction).
    * Invariants follow the Pope (1975) / Ling et al. (2016) integrity basis on the normalised tensors
      hatS = tau*S, hatR = tau*R with tau = k/epsilon when k and epsilon are supplied, else tau = 1
      (dimensional invariants, recorded as such — the ML identity should supply k/epsilon or a time scale).
        lambda1 = tr(hatS^2)         lambda2 = tr(hatR^2)        lambda3 = tr(hatS^3)
        lambda4 = tr(hatR^2 hatS)    lambda5 = tr(hatR^2 hatS^2)
      strain_magnitude = sqrt(2 S:S) (OpenFOAM's sqrt(2)*mag(symm(grad(U)))), rotation_magnitude =
      sqrt(2 R:R) (the vorticity magnitude), rotation_to_strain = |R|/(|S|+tiny), q_ratio =
      (|R|^2-|S|^2)/(|R|^2+|S|^2+tiny) in [-1, 1], Re_t = k^2/(nu*epsilon), Re_d = sqrt(k)*d/nu,
      d_over_lt = d*epsilon/k^1.5 (wall distance over the turbulence length scale).
    * The TARGET is a per-cell scalar field (default name `beta`) that the case already holds — produced by
      a field inversion, a frozen-substitution, or any other procedure; this library learns it, it does not
      invert for it.
    * The held-out rule: `split = {"train": [ids], "test": [ids]}` comes from the contract. build_dataset
      raises if any id appears in both; aposteriori_record raises if the claimed case is a train id.
    * Timestamps are UTC `YYYY-MM-DDTHH:MM:SSZ` as in STUDY_RECORD_SPEC.md.

A BASIS-PARAMETERISED, DERIVATIVE-FREE FIELD INVERSION REPLICATES A PROCEDURE, NOT PUBLISHED NUMBERS.
    If beta was produced by optimising a few basis coefficients against a QoI rather than by an adjoint,
    the resulting beta is one admissible correction among many; published FIML papers used adjoints on
    specific meshes with specific regularisation. Report the procedure and the held-out result, never a
    match to a remembered figure.

CLI (JSON in, JSON out; agents call this, they do not reimplement it)
    python ml_lib.py selftest
    python ml_lib.py dataset    <spec.json> <out_prefix>            # -> <out_prefix>.npz + .meta.json
    python ml_lib.py train      <dataset.npz> <model_form> <out_model> ['{"alpha":1e-3}' | hyper.json]
    python ml_lib.py evaluate   <model> <dataset.npz> [model_b]     # metrics (+ paired bootstrap vs model_b)
    python ml_lib.py deploy     <model> <dataset.npz> <out_field> [field_name=beta]
    python ml_lib.py coefficients <model> <out.json>                # linear/ridge only
    python ml_lib.py contract-check <model.contract.json>
    python ml_lib.py aposteriori <study_root> <case_id> <qoi> <baseline> <corrected> <reference> [dataset.meta.json]
spec.json for `dataset`:
    {"cases": [{"case_id": "pehill_re5600", "case_dir": "cases/pehill", "time": "2000", "target": "beta"}, ...],
     "split": {"train": ["pehill_re5600"], "test": ["pehill_re10595"]}, "role": "train", "nu": 1.78571e-4}
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

LIB_VERSION = "1.0.0"
MODEL_FORMS = ("linear", "ridge", "random_forest", "mlp")
_TINY = 1e-30


class MLLibError(RuntimeError):
    """Raised for every refusal and every malformed input. Agents report the message, never work around it."""


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_json(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# ============================================================================= DATA: OpenFOAM field IO
_OF_CLASS_NCOMP = {"volScalarField": 1, "volVectorField": 3, "volSymmTensorField": 6, "volTensorField": 9,
                   "surfaceScalarField": 1, "pointScalarField": 1}
_OF_TYPE_NCOMP = {"scalar": 1, "vector": 3, "symmTensor": 6, "tensor": 9, "sphericalTensor": 1}
_OF_TYPE_OF_NCOMP = {1: "scalar", 3: "vector", 6: "symmTensor", 9: "tensor"}
_OF_CLASS_OF_NCOMP = {1: "volScalarField", 3: "volVectorField", 6: "volSymmTensorField", 9: "volTensorField"}


def _read_openfoam_text(path):
    """Return the file text, refusing a binary-format field with a clear message (never a silent misparse)."""
    raw = Path(path).read_bytes()
    head = raw[:4096]
    m = re.search(rb"format\s+(\w+)\s*;", head)
    fmt = m.group(1).decode(errors="replace") if m else None
    if fmt == "binary":
        raise MLLibError(f"{path}: FoamFile format is 'binary'; this reader parses ASCII only. Re-run with "
                         f"`foamFormatConvert -time <t>` after setting `writeFormat ascii;` in controlDict "
                         f"(or write the function-object fields in ascii), then retry.")
    if b"\x00" in head:
        raise MLLibError(f"{path}: contains NUL bytes (binary payload without a declared format); refusing to parse.")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _parse_numbers(blob, n_rows, ncomp, path):
    toks = blob.replace("(", " ").replace(")", " ").split()
    try:
        arr = np.asarray(toks, dtype=float)
    except ValueError as e:
        raise MLLibError(f"{path}: non-numeric token inside the internalField list: {e}")
    if n_rows is not None and arr.size != n_rows * ncomp:
        raise MLLibError(f"{path}: internalField declares {n_rows} entries x {ncomp} components but holds "
                         f"{arr.size} numbers")
    if arr.size % ncomp:
        raise MLLibError(f"{path}: {arr.size} numbers is not a multiple of {ncomp} components")
    arr = arr.reshape(-1, ncomp)
    return arr[:, 0] if ncomp == 1 else arr


def read_openfoam_field(path, n_cells=None):
    """Read the internalField of an ASCII OpenFOAM vol{Scalar,Vector,SymmTensor,Tensor}Field.

    Returns a float array: shape (n,) for a scalar field, (n, 3) vector, (n, 6) symmTensor (xx xy xz yy yz zz),
    (n, 9) tensor (xx xy xz yx yy yz zx zy zz) — OpenFOAM component order, untouched.
    Handles `internalField uniform <v>;`, `internalField nonuniform List<type> N ( ... );`, the compact
    `List<type> N{v}` form and the empty `0()` list. A `uniform` field has no cell count of its own: pass
    `n_cells` to broadcast it to (n_cells, ...), else the single value is returned with a leading axis of 1.
    Binary files raise MLLibError (see _read_openfoam_text). Boundary fields are ignored on purpose: the
    features of this library are cell-centred.
    """
    text = _strip_comments(_read_openfoam_text(path))
    mc = re.search(r"\bclass\s+(\w+)\s*;", text)
    cls = mc.group(1) if mc else None
    m = re.search(r"\binternalField\s+(uniform|nonuniform)\b", text)
    if not m:
        raise MLLibError(f"{path}: no `internalField` entry found (is this a field file?)")
    kind, pos = m.group(1), m.end()
    if kind == "uniform":
        mu = re.match(r"\s*(\([^)]*\)|[-+0-9.eE]+)\s*;", text[pos:])
        if not mu:
            raise MLLibError(f"{path}: cannot parse `internalField uniform ...`")
        vals = np.asarray(mu.group(1).replace("(", " ").replace(")", " ").split(), dtype=float)
        ncomp = _OF_CLASS_NCOMP.get(cls, vals.size)
        if vals.size != ncomp:
            raise MLLibError(f"{path}: uniform value has {vals.size} components but class {cls} needs {ncomp}")
        row = vals[0] if ncomp == 1 else vals
        if n_cells is None:
            return np.asarray([row]) if ncomp == 1 else np.asarray([row])
        return np.full(n_cells, row) if ncomp == 1 else np.tile(row, (int(n_cells), 1))
    ml = re.match(r"\s*(?:List<(\w+)>)?\s*(\d+)?\s*", text[pos:])
    typ, n_decl = ml.group(1), ml.group(2)
    ncomp = _OF_TYPE_NCOMP.get(typ) if typ else _OF_CLASS_NCOMP.get(cls)
    if ncomp is None:
        raise MLLibError(f"{path}: cannot infer the component count (List<{typ}>, class {cls})")
    n_decl = int(n_decl) if n_decl is not None else None
    body = text[pos + ml.end():]
    mcompact = re.match(r"\{\s*([^}]*)\}\s*;", body)
    if mcompact:                                             # N{v} compact form
        row = _parse_numbers(mcompact.group(1), 1, ncomp, path)
        n = n_decl if n_decl is not None else (n_cells or 1)
        return np.full(n, row[0]) if ncomp == 1 else np.tile(row.reshape(1, ncomp), (n, 1))
    if not body.lstrip().startswith("("):
        raise MLLibError(f"{path}: expected `(` after `nonuniform List<{typ}> {n_decl}`")
    start = body.index("(") + 1
    mend = re.compile(r"\)\s*;").search(body, start)
    if not mend:
        raise MLLibError(f"{path}: internalField list is not terminated by `);`")
    blob = body[start:mend.start()]
    if n_decl == 0:
        return np.zeros((0,)) if ncomp == 1 else np.zeros((0, ncomp))
    return _parse_numbers(blob, n_decl, ncomp, path)


def write_openfoam_field(path, values, name, dimensions="[0 0 0 0 0 0 0]", location=None, boundary=None):
    """Write an ASCII OpenFOAM vol*Field with a nonuniform List<type> internalField.

    `values` is (n,) scalar, (n,3) vector, (n,6) symmTensor or (n,9) tensor (OpenFOAM component order).
    `boundary` maps patch name (or a quoted regex such as '".*"') to a patch type; default is
    {'".*"': 'zeroGradient'}. For a 2-D case ADD the empty patch explicitly, e.g.
    {"frontAndBack": "empty", '".*"': "zeroGradient"} — OpenFOAM refuses zeroGradient on an `empty` patch.
    `location` is the time directory name written into the FoamFile header (derived from the path if None).
    Returns the path. Values are written with %.17g so they round-trip through read_openfoam_field exactly.
    """
    arr = np.asarray(values, dtype=float)
    if arr.ndim == 1:
        ncomp = 1
    elif arr.ndim == 2 and arr.shape[1] in _OF_TYPE_OF_NCOMP:
        ncomp = arr.shape[1]
    else:
        raise MLLibError(f"write_openfoam_field: unsupported shape {arr.shape}; want (n,), (n,3), (n,6) or (n,9)")
    if not np.all(np.isfinite(arr)):
        raise MLLibError(f"write_openfoam_field({name}): {int(np.sum(~np.isfinite(arr)))} non-finite values; "
                         f"a solver reading NaN/Inf diverges silently — fix or clip upstream")
    typ, cls = _OF_TYPE_OF_NCOMP[ncomp], _OF_CLASS_OF_NCOMP[ncomp]
    path = Path(path)
    loc = location if location is not None else path.parent.name
    boundary = boundary or {'".*"': "zeroGradient"}
    rows = (["%.17g" % v for v in arr] if ncomp == 1
            else ["(" + " ".join("%.17g" % c for c in row) + ")" for row in arr])
    lines = ["FoamFile", "{", "    version     2.0;", "    format      ascii;", f"    class       {cls};",
             f'    location    "{loc}";', f"    object      {name};", "}",
             f"// written by cfd-ml-lib ml_lib.py {LIB_VERSION} at {_utc_now()}", "",
             f"dimensions      {dimensions};", "",
             f"internalField   nonuniform List<{typ}> ", str(len(rows)), "("]
    lines += rows
    lines += [")", ";", "", "boundaryField", "{"]
    for patch, typ_b in boundary.items():
        lines += [f"    {patch}", "    {", f"        type            {typ_b};", "    }"]
    lines += ["}", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines))
    return str(path)


def read_cell_centres(case_dir, time):
    """Return (n_cells, 3) cell centres from `<case>/<time>/C`.

    OpenFOAM does not write C by default: run `postProcess -func writeCellCentres -time <time>` in the case
    (OF-10: `postProcess -func writeCellCentres`), which writes `C` (vector) and `Cx Cy Cz`. Raises if absent.
    """
    p = Path(case_dir) / str(time) / "C"
    if not p.exists():
        raise MLLibError(f"{p} not found. Produce it with `postProcess -func writeCellCentres -time {time}` "
                         f"in {case_dir}; ml_lib never reconstructs centres from polyMesh.")
    c = read_openfoam_field(p)
    if c.ndim != 2 or c.shape[1] != 3:
        raise MLLibError(f"{p}: expected a volVectorField, got shape {c.shape}")
    return c


def read_nu(case_dir):
    """Kinematic viscosity from constant/transportProperties (`nu [dims] 1e-5;` or `nu 1e-5;`) or
    constant/physicalProperties (OF-11+). Raises if neither holds a parsable `nu`; pass nu explicitly then."""
    for fn in ("transportProperties", "physicalProperties", "momentumTransport"):
        p = Path(case_dir) / "constant" / fn
        if not p.exists():
            continue
        text = _strip_comments(p.read_text(errors="replace"))
        m = re.search(r"\bnu\s+(?:\[[^\]]*\]\s*)?([-+0-9.eE]+)\s*;", text)
        if m:
            return float(m.group(1))
    raise MLLibError(f"{case_dir}: no parsable `nu` in constant/transportProperties; pass nu= explicitly")


# ============================================================================= DATA: invariant features
def _as_tensor_3x3(gradU):
    g = np.asarray(gradU, dtype=float)
    if g.ndim == 2 and g.shape[1] == 9:
        return g.reshape(-1, 3, 3)
    if g.ndim == 3 and g.shape[1:] == (3, 3):
        return g
    raise MLLibError(f"grad(U) must be (n,9) in OpenFOAM order or (n,3,3); got {g.shape}")


def _tr(a):
    return np.einsum("nii->n", a)


def features_from_gradients(gradU, k=None, eps=None, nu=None, wall_distance=None, time_scale=None,
                            return_meta=False):
    """Per-cell frame-invariant features from grad(U) (and optional k, epsilon, nu, wall distance).

    gradU: (n,9) OpenFOAM order (G_ij = dU_j/dx_i) or (n,3,3). S = (G+G^T)/2, R = (G-G^T)/2.
    Normalisation: hatS = tau*S, hatR = tau*R with
        tau = k/epsilon        if k and eps are given (Pope / Ling et al. 2016 convention, eps floored at 1e-30)
        tau = time_scale       if given explicitly (scalar or (n,))
        tau = 1                otherwise -> DIMENSIONAL invariants [1/s^2, 1/s^3, ...]; meta records this
    Features (always):
        lambda1 = tr(hatS^2)                      lambda2 = tr(hatR^2)   (<= 0)
        lambda3 = tr(hatS^3)                      lambda4 = tr(hatR^2 hatS)
        lambda5 = tr(hatR^2 hatS^2)
        strain_magnitude   = sqrt(2 S_ij S_ij)   [1/s]   (= sqrt(2)*mag(symm(grad(U))) in OpenFOAM)
        rotation_magnitude = sqrt(2 R_ij R_ij)   [1/s]   (= vorticity magnitude |omega|)
        rotation_to_strain = rotation_magnitude / (strain_magnitude + 1e-30)
        q_ratio            = (|R|^2 - |S|^2) / (|R|^2 + |S|^2 + 1e-30)   in [-1, 1]
    Features (conditional):
        Re_t      = k^2 / (nu*epsilon)          needs k, eps, nu      (turbulence Reynolds number)
        Re_d      = sqrt(k) * d / nu            needs k, nu, wall_distance
        d_over_lt = d * epsilon / k^1.5         needs k, eps, wall_distance (wall distance / turb. length scale)
    All features are even in R, so the transpose convention of grad(U) is irrelevant. Returns a dict name ->
    (n,) array (insertion order is the feature order); with return_meta=True returns (features, meta).
    """
    G = _as_tensor_3x3(gradU)
    n = G.shape[0]
    S = 0.5 * (G + np.transpose(G, (0, 2, 1)))
    R = 0.5 * (G - np.transpose(G, (0, 2, 1)))
    SS = np.einsum("nij,nij->n", S, S)
    RR = np.einsum("nij,nij->n", R, R)
    smag, rmag = np.sqrt(2.0 * SS), np.sqrt(2.0 * RR)

    def _vec(x, name):
        if x is None:
            return None
        x = np.asarray(x, dtype=float)
        if x.ndim == 0:
            return np.full(n, float(x))
        if x.shape != (n,):
            raise MLLibError(f"{name} has shape {x.shape}; need ({n},) to match grad(U)")
        return x

    k, eps, dist, ts = _vec(k, "k"), _vec(eps, "eps"), _vec(wall_distance, "wall_distance"), _vec(time_scale, "time_scale")
    if k is not None and eps is not None:
        tau, norm = k / np.maximum(eps, _TINY), "k/epsilon"
    elif ts is not None:
        tau, norm = ts, "explicit time_scale"
    else:
        tau, norm = np.ones(n), "none (dimensional invariants; supply k and epsilon for Pope normalisation)"
    hS, hR = S * tau[:, None, None], R * tau[:, None, None]
    hS2, hR2 = np.einsum("nij,njk->nik", hS, hS), np.einsum("nij,njk->nik", hR, hR)
    feats = {
        "lambda1": _tr(hS2),
        "lambda2": _tr(hR2),
        "lambda3": _tr(np.einsum("nij,njk->nik", hS2, hS)),
        "lambda4": _tr(np.einsum("nij,njk->nik", hR2, hS)),
        "lambda5": _tr(np.einsum("nij,njk->nik", hR2, hS2)),
        "strain_magnitude": smag,
        "rotation_magnitude": rmag,
        "rotation_to_strain": rmag / (smag + _TINY),
        "q_ratio": (RR - SS) / (RR + SS + _TINY),
    }
    nu_f = None if nu is None else float(nu)
    if k is not None and eps is not None and nu_f is not None:
        feats["Re_t"] = k ** 2 / (nu_f * np.maximum(eps, _TINY))
    if k is not None and nu_f is not None and dist is not None:
        feats["Re_d"] = np.sqrt(np.maximum(k, 0.0)) * dist / nu_f
    if k is not None and eps is not None and dist is not None:
        feats["d_over_lt"] = dist * eps / np.maximum(k, _TINY) ** 1.5
    meta = {"normalization": norm, "n_cells": int(n), "feature_names": list(feats),
            "grad_convention": "OpenFOAM G_ij = dU_j/dx_i; all features even in R",
            "inputs_present": {"k": k is not None, "eps": eps is not None, "nu": nu_f is not None,
                               "wall_distance": dist is not None}}
    return (feats, meta) if return_meta else feats


GRAD_FUNCTION_OBJECT = ('functions { gradU { type grad; libs ("libfieldFunctionObjects.so"); field U; '
                        'writeControl writeTime; } }   # or: postProcess -func "grad(U)" -time <t>')


def load_case_features(case_dir, time, target="beta", nu=None, grad_name="grad(U)", k_name="k",
                       eps_name="epsilon", wall_distance_names=("yWall", "wallDistance", "y"), require_target=True):
    """eta and beta for ONE case/time from fields on disk. Returns (features_dict, y_or_None, meta).

    REQUIRES `<case>/<time>/grad(U)` written by the `grad` function object (ml_lib never differentiates U
    itself — a hand-rolled gradient on an unstructured mesh is exactly the kind of per-run numerics this
    library exists to stop). k and epsilon are read when present (omega-based models: write epsilon via the
    function object or pass precomputed arrays to features_from_gradients). Wall distance is read from the
    first of `wall_distance_names` that exists (`postProcess -func wallDistance` writes `yWall`). nu is read
    from constant/transportProperties when not given.
    """
    case_dir, tdir = Path(case_dir), Path(case_dir) / str(time)
    if not tdir.is_dir():
        raise MLLibError(f"{tdir} is not a directory")
    gp = tdir / grad_name
    if not gp.exists():
        raise MLLibError(f"{gp} is absent. ml_lib requires grad(U) written by the solver's function object; "
                         f"add to controlDict: {GRAD_FUNCTION_OBJECT}")
    G = read_openfoam_field(gp)
    if G.ndim != 2 or G.shape[1] != 9:
        raise MLLibError(f"{gp}: expected a volTensorField (n,9), got {G.shape}")
    n = G.shape[0]

    def _opt(name):
        p = tdir / name
        return read_openfoam_field(p, n_cells=n) if p.exists() else None

    k, eps = _opt(k_name), _opt(eps_name)
    dist = next((_opt(nm) for nm in wall_distance_names if (tdir / nm).exists()), None)
    if nu is None:
        try:
            nu = read_nu(case_dir)
        except MLLibError:
            nu = None
    feats, fmeta = features_from_gradients(G, k=k, eps=eps, nu=nu, wall_distance=dist, return_meta=True)
    y = None
    tp = tdir / target if target else None
    if tp is not None and tp.exists():
        y = read_openfoam_field(tp, n_cells=n)
        if y.ndim != 1 or y.shape[0] != n:
            raise MLLibError(f"{tp}: target must be a volScalarField with {n} cells, got {y.shape}")
    elif require_target:
        raise MLLibError(f"{tp} (target field) is absent; pass require_target=False for a deploy-only case")
    meta = dict(fmeta, case_dir=str(case_dir), time=str(time), target=target, target_available=y is not None,
                fields_read={"grad": grad_name, "k": k is not None, "eps": eps is not None,
                             "wall_distance": dist is not None, "nu": nu})
    return feats, y, meta


# ============================================================================= DATA: dataset with the held-out rule
REFUSAL_RULE = ("REFUSAL RULE: build_dataset REFUSES (raises MLLibError) if any `split.test` id appears in `split.train`; "
                "it returns rows of `split.train` only unless role='test' is passed explicitly; aposteriori_record "
                "REFUSES a claimed case id that is in the recorded training split.")


def check_split(split):
    """Validate {"train": [...], "test": [...]} from the contract: lists of strings, train non-empty, disjoint.
    Raises MLLibError naming the offending ids. Returns (train_ids, test_ids) as lists."""
    if not isinstance(split, dict) or "train" not in split or "test" not in split:
        raise MLLibError("split must be {'train': [case ids], 'test': [case ids]} (the contract's train_test_split)")
    tr, te = list(split["train"]), list(split["test"])
    if not tr:
        raise MLLibError("split.train is empty")
    if len(set(tr)) != len(tr) or len(set(te)) != len(te):
        raise MLLibError("split lists contain duplicate case ids")
    overlap = sorted(set(tr) & set(te))
    if overlap:
        raise MLLibError(f"REFUSED: held-out case id(s) {overlap} appear in the TRAIN list. A test case must never "
                         f"enter a training row; fix the contract's train_test_split.")
    return [str(c) for c in tr], [str(c) for c in te]


def build_dataset(cases, split, role="train", feature_names=None, target="beta", nu=None):
    """Assemble X (n_rows x n_features), y, case_id per row from per-case eta/beta.

    cases: list of dicts, each EITHER {"case_id", "case_dir", "time", ["target"], ["nu"]} (read from disk via
    load_case_features) OR {"case_id", "features": {name: (n,)}, "target": (n,) or None} (precomputed).
    split: the contract's {"train": [...], "test": [...]}; checked by check_split (REFUSES overlap).
    role: "train" (default) returns ONLY train-case rows; "test" must be asked explicitly and returns ONLY
          held-out rows. Any other value raises.
    feature_names: subset/order of features to keep (default: all features of the first case; every case must
          supply the same set). A case lacking a target gets y = NaN rows (deploy-only; train() refuses NaN).
    Returns {"X", "y", "case_id" (array of str), "feature_names", "meta"} where meta records role, split,
    the refusal rule, rows per case, feature normalisation, and the build time.
    """
    train_ids, test_ids = check_split(split)
    if role not in ("train", "test"):
        raise MLLibError(f"role must be 'train' or 'test', got {role!r}")
    wanted = train_ids if role == "train" else test_ids
    if not wanted:
        raise MLLibError(f"split.{role} is empty; nothing to build")
    by_id = {}
    for c in cases:
        cid = str(c.get("case_id", ""))
        if not cid:
            raise MLLibError("every case needs a case_id")
        if cid in by_id:
            raise MLLibError(f"duplicate case_id {cid!r} in cases")
        by_id[cid] = c
    missing = [cid for cid in wanted if cid not in by_id]
    if missing:
        raise MLLibError(f"split.{role} names case ids not present in `cases`: {missing}")
    Xs, ys, ids, per_case, norms = [], [], [], {}, set()
    names = list(feature_names) if feature_names else None
    for cid in wanted:
        c = by_id[cid]
        if "features" in c:
            feats, y, meta = c["features"], c.get("target"), {"normalization": c.get("normalization", "precomputed")}
        else:
            feats, y, meta = load_case_features(c["case_dir"], c["time"], target=c.get("target", target),
                                                nu=c.get("nu", nu), require_target=False)
        if names is None:
            names = list(feats)
        absent = [nm for nm in names if nm not in feats]
        if absent:
            raise MLLibError(f"case {cid}: features {absent} missing (have {list(feats)})")
        X = np.column_stack([np.asarray(feats[nm], dtype=float) for nm in names])
        n = X.shape[0]
        yv = np.full(n, np.nan) if y is None else np.asarray(y, dtype=float).reshape(-1)
        if yv.shape[0] != n:
            raise MLLibError(f"case {cid}: target has {yv.shape[0]} rows, features {n}")
        Xs.append(X); ys.append(yv); ids.extend([cid] * n); per_case[cid] = int(n)
        norms.add(str(meta.get("normalization")))
    X = np.vstack(Xs); y = np.concatenate(ys)
    if not np.all(np.isfinite(X)):
        raise MLLibError(f"features contain {int(np.sum(~np.isfinite(X)))} non-finite values; inspect the fields")
    meta = {"schema": 1, "producer": "ml_lib.build_dataset", "lib_version": LIB_VERSION, "built_at": _utc_now(),
            "role": role, "split": {"train": train_ids, "test": test_ids}, "refusal_rule": REFUSAL_RULE,
            "cases_used": wanted, "rows_per_case": per_case, "n_rows": int(X.shape[0]),
            "feature_names": names, "feature_normalization": sorted(norms), "target": target,
            "target_available": bool(np.all(np.isfinite(y)))}
    return {"X": X, "y": y, "case_id": np.asarray(ids, dtype=str), "feature_names": names, "meta": meta}


def save_dataset(ds, out_prefix):
    """Write <out_prefix>.npz (X, y, case_id, feature_names) and <out_prefix>.meta.json. Returns both paths."""
    out_prefix = str(out_prefix)
    Path(out_prefix).parent.mkdir(parents=True, exist_ok=True)
    np.savez(out_prefix + ".npz", X=ds["X"], y=ds["y"], case_id=np.asarray(ds["case_id"], dtype=str),
             feature_names=np.asarray(ds["feature_names"], dtype=str))
    Path(out_prefix + ".meta.json").write_text(json.dumps(ds["meta"], indent=2))
    return out_prefix + ".npz", out_prefix + ".meta.json"


def load_dataset(npz_path):
    z = np.load(npz_path, allow_pickle=False)
    meta_path = re.sub(r"\.npz$", ".meta.json", str(npz_path))
    meta = json.loads(Path(meta_path).read_text()) if Path(meta_path).exists() else {}
    return {"X": z["X"], "y": z["y"], "case_id": z["case_id"].astype(str), "feature_names": [str(s) for s in z["feature_names"]],
            "meta": meta}


# ============================================================================= MODEL
class LinearModel:
    """Closed-form linear / ridge regression in numpy. Intercept is never penalised.

    ridge: minimise ||y - Xw - b||^2 + alpha*||w||^2 on CENTRED data -> w = (Xc^T Xc + alpha I)^-1 Xc^T yc,
    b = mean(y) - mean(X) w. linear: alpha = 0 via lstsq (rank-deficient X handled by the pseudo-inverse).
    """

    def __init__(self, model_form, coef, intercept, feature_names, alpha=0.0, n_train=0, hyper=None):
        self.model_form, self.coef_, self.intercept_ = model_form, np.asarray(coef, float), float(intercept)
        self.feature_names, self.alpha, self.n_train = list(feature_names), float(alpha), int(n_train)
        self.hyper = dict(hyper or {})

    @classmethod
    def fit(cls, X, y, model_form="linear", feature_names=None, alpha=1e-3, **unused):
        X = np.asarray(X, float); y = np.asarray(y, float).reshape(-1)
        xm, ym = X.mean(axis=0), y.mean()
        Xc, yc = X - xm, y - ym
        if model_form == "linear":
            w = np.linalg.lstsq(Xc, yc, rcond=None)[0]; alpha = 0.0
        elif model_form == "ridge":
            if alpha <= 0:
                raise MLLibError("ridge needs alpha > 0 (use model_form='linear' for alpha = 0)")
            A = Xc.T @ Xc + alpha * np.eye(X.shape[1])
            w = np.linalg.solve(A, Xc.T @ yc)
        else:
            raise MLLibError(f"LinearModel cannot fit {model_form!r}")
        names = feature_names or [f"f{i}" for i in range(X.shape[1])]
        return cls(model_form, w, ym - xm @ w, names, alpha=alpha, n_train=X.shape[0], hyper={"alpha": alpha})

    def predict(self, X):
        X = np.asarray(X, float)
        if X.shape[1] != self.coef_.size:
            raise MLLibError(f"predict: X has {X.shape[1]} features, model has {self.coef_.size}")
        return X @ self.coef_ + self.intercept_

    def to_deployable(self):
        d = {"library": "cfd-ml-lib ml_lib", "lib_version": LIB_VERSION, "model_form": self.model_form,
             "feature_names": self.feature_names, "coefficients": [float(c) for c in self.coef_],
             "intercept": self.intercept_, "alpha": self.alpha, "n_train": self.n_train,
             "formula": "beta = intercept + sum_i coefficients[i] * feature_i  (features in the listed order, "
                        "computed exactly as ml_lib.features_from_gradients documents)",
             "runtime": "coefficients (deploy_coefficients) or per-cell table (deploy_table)"}
        d["sha256"] = _sha256_json({k: v for k, v in d.items()})
        return d

    @classmethod
    def from_dict(cls, d):
        return cls(d["model_form"], d["coefficients"], d["intercept"], d["feature_names"],
                   alpha=d.get("alpha", 0.0), n_train=d.get("n_train", 0), hyper={"alpha": d.get("alpha", 0.0)})


def ensure_deps(install=True):
    """Make the optional dependencies importable, installing them once if `install` is true.

    The agent sandbox ships only numpy/pandas/matplotlib; `pip` works and has network (proven on issue #216,
    where the specialist installed SALib/scipy/cma in-session). Installing at first use is the agreed
    alternative to baking the packages into the image. Returns {package: version|None}.
    """
    import importlib
    versions, missing = {}, []
    for pkg, mod in (("scikit-learn", "sklearn"),):
        try:
            versions[pkg] = importlib.import_module(mod).__version__
        except ImportError:
            missing.append((pkg, mod))
    if missing and install:
        import subprocess
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *[p for p, _ in missing]], check=False)
    for pkg, mod in missing:
        try:
            versions[pkg] = importlib.import_module(mod).__version__
        except ImportError:
            versions[pkg] = None
    return versions


def _lazy_sklearn(model_form):
    try:
        import sklearn  # noqa: F401
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.neural_network import MLPRegressor
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        return sklearn, RandomForestRegressor, MLPRegressor, make_pipeline, StandardScaler
    except ImportError:
        if ensure_deps(install=True).get("scikit-learn"):
            return _lazy_sklearn(model_form)
        raise MLLibError(f"model_form {model_form!r} needs scikit-learn, which is not installed in this Python "
                         f"({sys.executable}) and could not be installed. Use 'linear'/'ridge' (pure numpy) "
                         f"or run `python ml_lib.py deps`.")


class SklearnModel:
    """random_forest / mlp via scikit-learn (imported lazily). The mlp pipeline standardises inputs with a
    StandardScaler FITTED ON THE TRAINING ROWS ONLY (ml-data-discipline §4); trees get raw features.
    to_deployable() carries the hyperparameters and feature names; the estimator itself is pickled by
    save_model (`<path>.pkl`) and the solver-facing artifact is ALWAYS a per-cell table (deploy_table)."""

    def __init__(self, model_form, estimator, feature_names, hyper, n_train, sklearn_version):
        self.model_form, self.estimator, self.feature_names = model_form, estimator, list(feature_names)
        self.hyper, self.n_train, self.sklearn_version = dict(hyper), int(n_train), sklearn_version

    @classmethod
    def fit(cls, X, y, model_form, feature_names=None, seed=0, **hyper):
        sk, RF, MLP, make_pipeline, Scaler = _lazy_sklearn(model_form)
        X = np.asarray(X, float); y = np.asarray(y, float).reshape(-1)
        if model_form == "random_forest":
            h = {"n_estimators": 200, "min_samples_leaf": 5, "n_jobs": 1}; h.update(hyper)
            est = RF(random_state=seed, **h)
        elif model_form == "mlp":
            h = {"hidden_layer_sizes": (32, 32), "max_iter": 2000, "alpha": 1e-4, "early_stopping": True}; h.update(hyper)
            if isinstance(h["hidden_layer_sizes"], list):
                h["hidden_layer_sizes"] = tuple(h["hidden_layer_sizes"])
            est = make_pipeline(Scaler(), MLP(random_state=seed, **h))
        else:
            raise MLLibError(f"SklearnModel cannot fit {model_form!r}")
        est.fit(X, y)
        names = feature_names or [f"f{i}" for i in range(X.shape[1])]
        return cls(model_form, est, names, dict(h, seed=seed), X.shape[0], sk.__version__)

    def predict(self, X):
        X = np.asarray(X, float)
        if X.shape[1] != len(self.feature_names):
            raise MLLibError(f"predict: X has {X.shape[1]} features, model has {len(self.feature_names)}")
        return np.asarray(self.estimator.predict(X), float)

    def to_deployable(self):
        return {"library": "cfd-ml-lib ml_lib", "lib_version": LIB_VERSION, "model_form": self.model_form,
                "feature_names": self.feature_names, "hyper": {k: (list(v) if isinstance(v, tuple) else v)
                                                               for k, v in self.hyper.items()},
                "n_train": self.n_train, "sklearn_version": self.sklearn_version,
                "runtime": "per-cell table only (deploy_table); the estimator is a pickle, not solver-readable"}


def train(X, y, model_form, feature_names=None, **hyper):
    """Fit `model_form` in {linear, ridge, random_forest, mlp} on (X, y). Refuses NaN targets (a deploy-only
    case leaked into training) and unknown forms. hyper: alpha (ridge, default 1e-3), seed, and any
    scikit-learn constructor kwarg for the sklearn forms. Returns a model with predict() and to_deployable()."""
    if model_form not in MODEL_FORMS:
        raise MLLibError(f"model_form must be one of {MODEL_FORMS}, got {model_form!r}")
    X = np.asarray(X, float); y = np.asarray(y, float).reshape(-1)
    if X.ndim != 2 or X.shape[0] != y.shape[0]:
        raise MLLibError(f"X {X.shape} and y {y.shape} disagree")
    if not np.all(np.isfinite(y)):
        raise MLLibError(f"y has {int(np.sum(~np.isfinite(y)))} non-finite targets (a case without a target field "
                         f"is deploy-only and must not be in the training rows)")
    if feature_names is not None and len(feature_names) != X.shape[1]:
        raise MLLibError("feature_names length does not match X columns")
    if model_form in ("linear", "ridge"):
        return LinearModel.fit(X, y, model_form, feature_names, **hyper)
    return SklearnModel.fit(X, y, model_form, feature_names, **hyper)


def save_model(model, path):
    """linear/ridge -> JSON (the deployable itself). sklearn -> `<path>.pkl` pickle + `<path>.json` sidecar."""
    path = str(path)
    if isinstance(model, LinearModel):
        p = path if path.endswith(".json") else path + ".json"
        Path(p).write_text(json.dumps(model.to_deployable(), indent=2))
        return p
    import pickle
    p = path if path.endswith(".pkl") else path + ".pkl"
    with open(p, "wb") as f:
        pickle.dump({"model_form": model.model_form, "estimator": model.estimator, "feature_names": model.feature_names,
                     "hyper": model.hyper, "n_train": model.n_train, "sklearn_version": model.sklearn_version}, f)
    Path(re.sub(r"\.pkl$", ".json", p)).write_text(json.dumps(model.to_deployable(), indent=2))
    return p


def load_model(path):
    path = str(path)
    if path.endswith(".json"):
        d = json.loads(Path(path).read_text())
        if d.get("model_form") not in ("linear", "ridge"):
            raise MLLibError(f"{path}: a JSON model must be linear/ridge; {d.get('model_form')} lives in the .pkl")
        return LinearModel.from_dict(d)
    if path.endswith(".pkl"):
        _lazy_sklearn("pickled model")
        import pickle
        with open(path, "rb") as f:
            d = pickle.load(f)
        return SklearnModel(d["model_form"], d["estimator"], d["feature_names"], d["hyper"], d["n_train"], d["sklearn_version"])
    raise MLLibError(f"load_model: unknown model file type {path} (want .json or .pkl)")


# ============================================================================= MODEL: evaluation
def _metrics(y, yhat):
    y = np.asarray(y, float).reshape(-1); yhat = np.asarray(yhat, float).reshape(-1)
    if y.shape != yhat.shape:
        raise MLLibError(f"y {y.shape} and prediction {yhat.shape} disagree")
    r = yhat - y
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - float(np.sum(r ** 2)) / ss_tot if ss_tot > 0 else float("nan")
    return {"rmse": float(np.sqrt(np.mean(r ** 2))), "mae": float(np.mean(np.abs(r))), "r2": r2,
            "bias": float(np.mean(r)), "n": int(y.size)}


def evaluate(model, X, y):
    """RMSE, MAE, R2, bias (mean(pred - true)) and n of `model` on rows (X, y). Report WHICH rows (train or
    held-out) alongside — the number alone says nothing (ml-evaluate)."""
    return _metrics(y, model.predict(X))


def paired_bootstrap_ci(y_true, y_pred_a, y_pred_b, n_boot=1000, seed=0, metric="rmse", alpha=0.05):
    """Paired bootstrap CI for metric(A) - metric(B) on the SAME rows (resample row indices once per replicate
    and score both predictors on that resample). Negative delta = A better (for rmse/mae).
    Returns {"metric", "delta", "ci_low", "ci_high", "excludes_zero", "n_boot", "seed", "n"}."""
    y = np.asarray(y_true, float).reshape(-1); a = np.asarray(y_pred_a, float).reshape(-1); b = np.asarray(y_pred_b, float).reshape(-1)
    if not (y.shape == a.shape == b.shape):
        raise MLLibError("paired_bootstrap_ci: y_true, y_pred_a, y_pred_b must have the same length")
    if metric not in ("rmse", "mae"):
        raise MLLibError("metric must be 'rmse' or 'mae'")
    fn = (lambda r: np.sqrt(np.mean(r ** 2))) if metric == "rmse" else (lambda r: np.mean(np.abs(r)))
    ra, rb = a - y, b - y
    rng = np.random.default_rng(seed)
    n = y.size
    idx = rng.integers(0, n, size=(int(n_boot), n))
    deltas = np.array([fn(ra[i]) - fn(rb[i]) for i in idx])
    lo, hi = np.quantile(deltas, [alpha / 2, 1 - alpha / 2])
    return {"metric": metric, "delta": float(fn(ra) - fn(rb)), "ci_low": float(lo), "ci_high": float(hi),
            "excludes_zero": bool(lo > 0 or hi < 0), "n_boot": int(n_boot), "seed": int(seed), "n": int(n),
            "alpha": alpha}


# ============================================================================= USE: deployment
def deploy_table(model, X, path, field_name="beta", dimensions="[0 0 0 0 0 0 0]", boundary=None, clip=None,
                 location=None):
    """Predict on the cells of ONE case (X in that case's cell order, e.g. a role='test' dataset for that case
    or load_case_features(require_target=False)) and write an ASCII OpenFOAM volScalarField with a
    `nonuniform List<scalar>` internalField at `path` (normally `<case>/<startTime>/<field_name>`).

    The solver reads it ONCE at startup — e.g. in createFields.H:
        volScalarField beta(IOobject("beta", runTime.timeName(), mesh, IOobject::MUST_READ, IOobject::AUTO_WRITE), mesh);
    and multiplies/adds it in the closure term. Writing that read into the solver's equations is a
    cfd-code-modify job done ONCE; after that, every new model is just a new file — no recompilation.
    `clip=(lo, hi)` bounds the correction (the boundedness admissibility constraint); the number of clipped
    cells is reported — a correction that is only admissible because it was clipped to dormancy has validated
    nothing. Returns a summary dict (path, n_cells, min/max/mean, n_clipped, sha256, model sha).
    """
    X = np.asarray(X, float)
    pred = model.predict(X)
    n_clipped = 0
    if clip is not None:
        lo, hi = clip
        n_clipped = int(np.sum((pred < lo) | (pred > hi)))
        pred = np.clip(pred, lo, hi)
    out = write_openfoam_field(path, pred, field_name, dimensions=dimensions, boundary=boundary, location=location)
    dep = model.to_deployable()
    return {"path": out, "field_name": field_name, "n_cells": int(pred.size), "min": float(pred.min()),
            "max": float(pred.max()), "mean": float(pred.mean()), "n_clipped": n_clipped, "clip": clip,
            "sha256": _sha256_file(out), "model_form": dep["model_form"], "model_sha256": dep.get("sha256"),
            "written_at": _utc_now()}


def deploy_coefficients(model, path):
    """Write the linear/ridge model as JSON (feature names, coefficients, intercept, formula) so a solver that
    computes the invariants at run time can evaluate beta without a table. Raises for non-linear forms (their
    runtime path is deploy_table). Returns the deployable dict."""
    if not isinstance(model, LinearModel):
        raise MLLibError(f"deploy_coefficients is for linear/ridge; {getattr(model, 'model_form', '?')} deploys as a "
                         f"per-cell table (deploy_table)")
    d = model.to_deployable()
    d["written_at"] = _utc_now()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(d, indent=2))
    return d


# ============================================================================= CONTRACT (§6 model.contract.json)
CONTRACT_REQUIRED = ("features", "targets", "train_test_split", "model_form", "training", "deployment",
                     "aposteriori", "library_calls")
DEPLOYMENT_MODES = ("runtime_table", "runtime_coefficients", "compiled")


def validate_model_contract_dict(c):
    """Return (ok, reasons) for a model.contract dict. Checks STRUCTURE (the gate's job), not whether the
    choices are wise (the ML identity's and the judge's job)."""
    reasons = []
    if not isinstance(c, dict):
        return False, ["contract is not a JSON object"]
    for k in ("schema", "producer", "identity_class", "produced_at"):
        if k not in c:
            reasons.append(f"envelope field {k!r} missing")
    if c.get("identity_class") not in (None, "machine_learning_agent"):
        reasons.append(f"identity_class is {c.get('identity_class')!r}, expected 'machine_learning_agent'")
    for k in CONTRACT_REQUIRED:
        if k not in c:
            reasons.append(f"required field {k!r} missing")
    feats = c.get("features")
    if feats is not None and (not isinstance(feats, list) or not feats or not all(isinstance(f, str) for f in feats)):
        reasons.append("features must be a non-empty list of feature names (ml_lib.features_from_gradients names)")
    tg = c.get("targets")
    if tg is not None and (not isinstance(tg, list) or not tg):
        reasons.append("targets must be a non-empty list (e.g. ['beta'])")
    if "train_test_split" in c:
        try:
            tr, te = check_split(c["train_test_split"])
            if not te:
                reasons.append("train_test_split.test is empty: a shape-5 claim needs at least one held-out case")
        except MLLibError as e:
            reasons.append(f"train_test_split: {e}")
    if "model_form" in c and c["model_form"] not in MODEL_FORMS:
        reasons.append(f"model_form {c['model_form']!r} not in {MODEL_FORMS}")
    dep = c.get("deployment")
    if dep is not None:
        if not isinstance(dep, dict) or dep.get("mode") not in DEPLOYMENT_MODES:
            reasons.append(f"deployment.mode must be one of {DEPLOYMENT_MODES}")
        elif dep["mode"] in ("runtime_table", "runtime_coefficients") and not dep.get("field") and not dep.get("path"):
            reasons.append("deployment needs `field` (the solver-read field name) or `path`")
    ap = c.get("aposteriori")
    if ap is not None:
        if not isinstance(ap, dict):
            reasons.append("aposteriori must be an object")
        else:
            for k in ("qoi", "tolerance", "fidelity"):
                if k not in ap:
                    reasons.append(f"aposteriori.{k} missing (which held-out QoI, which tolerance, which fidelity)")
            tol = ap.get("tolerance")
            if tol is not None and not (isinstance(tol, (int, float)) or
                                        (isinstance(tol, dict) and tol.get("kind") in ("abs", "rel") and "value" in tol)):
                reasons.append("aposteriori.tolerance must be a number (absolute) or {'kind': 'abs'|'rel', 'value': x}")
            ho = ap.get("held_out_cases")
            if ho is not None and "train_test_split" in c:
                try:
                    _, te = check_split(c["train_test_split"])
                    bad = [h for h in ho if h not in te]
                    if bad:
                        reasons.append(f"aposteriori.held_out_cases {bad} are not in train_test_split.test")
                except MLLibError:
                    pass
    lc = c.get("library_calls")
    if lc is not None and (not isinstance(lc, list) or not lc or not all(str(s).startswith("ml_lib.") for s in lc)):
        reasons.append("library_calls must be a non-empty list of 'ml_lib.<function>' strings")
    tr_ = c.get("training")
    if tr_ is not None and not isinstance(tr_, dict):
        reasons.append("training must be an object (hyperparameters, seeds, controls)")
    return (not reasons), reasons


def write_model_contract(path, producer, for_handoff=None, **fields):
    """Write contracts/model.contract.json (§6 envelope + the eight required fields) after validating it.
    Required keyword fields: features, targets, train_test_split, model_form, training, deployment, aposteriori,
    library_calls. Raises MLLibError listing every structural problem instead of writing a bad contract."""
    c = {"schema": 1, "producer": producer, "identity_class": "machine_learning_agent", "for_handoff": for_handoff,
         "produced_at": _utc_now(), "lib_version": LIB_VERSION}
    c.update(fields)
    ok, reasons = validate_model_contract_dict(c)
    if not ok:
        raise MLLibError("model.contract refused: " + "; ".join(reasons))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(c, indent=2))
    return c


def validate_model_contract(path):
    """(ok, reasons) for a model.contract.json on disk; a missing/unparsable file is a reason, not an exception."""
    p = Path(path)
    if not p.exists():
        return False, [f"{path} does not exist"]
    try:
        c = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        return False, [f"{path}: invalid JSON: {e}"]
    return validate_model_contract_dict(c)


# ============================================================================= CLAIM: a-posteriori record
def _tolerance_check(err, reference, tol):
    if isinstance(tol, dict):
        if tol["kind"] == "rel":
            return err <= float(tol["value"]) * abs(float(reference)) if reference else err <= 0.0
        return err <= float(tol["value"])
    return err <= float(tol)


def aposteriori_record(study_root, held_out_case_id, qoi_name, baseline, corrected, reference,
                       dataset_meta=None, contract_path=None, job_id=None, case_dir=None, wall_s=None,
                       producer="cfd_worker", status="converged", notes=None):
    """Record ONE held-out, solver-in-the-loop result: append a §4 row to results_db.jsonl (phase
    "aposteriori", fidelity from contracts/model.contract.json) and write/merge phases/aposteriori_result.json
    (§7). baseline/corrected/reference are the QoI from the stock closure, the corrected closure and the
    reference data (the analyst/judge recompute these from case files; this function records, it does not
    extract). REFUSES if `held_out_case_id` is in the training split recorded in the dataset metadata
    (default `<study_root>/ml/dataset.meta.json`; a missing metadata file is a refusal, not a pass) or in the
    contract's train list. `status` != "converged" records objective null / feasible false per §4.
    Returns the appended row."""
    root = Path(study_root)
    cpath = Path(contract_path) if contract_path else root / "contracts" / "model.contract.json"
    ok, reasons = validate_model_contract(cpath)
    if not ok:
        raise MLLibError(f"cannot record an a-posteriori result without a valid contract at {cpath}: {reasons}")
    contract = json.loads(cpath.read_text())
    mpath = Path(dataset_meta) if dataset_meta else root / "ml" / "dataset.meta.json"
    if not mpath.exists():
        raise MLLibError(f"dataset metadata {mpath} not found; the training split must be ON DISK before a held-out "
                         f"claim can be recorded (save_dataset writes it). Refusing.")
    meta = json.loads(mpath.read_text())
    train_ids = set(map(str, (meta.get("split") or {}).get("train", []))) | set(map(str, contract["train_test_split"]["train"]))
    cid = str(held_out_case_id)
    if cid in train_ids:
        raise MLLibError(f"REFUSED: case {cid!r} is in the TRAINING split (dataset meta {mpath} / contract). An "
                         f"a-posteriori claim is only valid on a held-out case.")
    test_ids = set(map(str, contract["train_test_split"]["test"]))
    if cid not in test_ids:
        raise MLLibError(f"REFUSED: case {cid!r} is not in the contract's held-out list {sorted(test_ids)}")
    ap = contract["aposteriori"]
    if str(ap.get("qoi")) != str(qoi_name):
        raise MLLibError(f"qoi {qoi_name!r} differs from the contract's aposteriori.qoi {ap.get('qoi')!r}")
    fidelity = ap["fidelity"]
    converged = status == "converged"
    b, c, r = float(baseline), float(corrected), float(reference)
    err_b, err_c = abs(b - r), abs(c - r)
    improvement = (err_b - err_c) / err_b if err_b > 0 else float("nan")
    within = _tolerance_check(err_c, r, ap["tolerance"]) if converged else False
    row = {"eval_id": f"aposteriori_{cid}_{qoi_name}", "phase": "aposteriori", "generation": None,
           "fidelity": fidelity, "params": {"model_form": contract["model_form"], "deployment": contract["deployment"]},
           "objective": err_c if converged else None, "feasible": bool(converged), "status": status,
           "job_id": job_id, "wall_s": wall_s, "case_dir": case_dir, "ts": _utc_now(),
           "case_id": cid, "qoi": qoi_name, "baseline": b, "corrected": c, "reference": r,
           "err_baseline": err_b, "err_corrected": err_c if converged else None,
           "improvement_frac": improvement if converged else None, "within_tolerance": within,
           "tolerance": ap["tolerance"], "notes": notes}
    root.mkdir(parents=True, exist_ok=True)
    with open(root / "results_db.jsonl", "a") as f:
        f.write(json.dumps(row) + "\n")
    ppath = root / "phases" / "aposteriori_result.json"
    ppath.parent.mkdir(parents=True, exist_ok=True)
    phase = json.loads(ppath.read_text()) if ppath.exists() else {
        "schema": 1, "phase": "aposteriori", "producer": producer, "job_ids": [], "fidelity": fidelity,
        "held_out": [], "split": {"train": sorted(train_ids), "test": sorted(test_ids)},
        "refusal_rule": REFUSAL_RULE, "contract": str(cpath), "dataset_meta": str(mpath)}
    phase["held_out"] = [h for h in phase["held_out"] if not (h["case_id"] == cid and h["qoi"] == qoi_name)]
    phase["held_out"].append({k: row[k] for k in ("case_id", "qoi", "baseline", "corrected", "reference", "err_baseline",
                                                   "err_corrected", "improvement_frac", "within_tolerance", "status",
                                                   "job_id", "case_dir")})
    if job_id and job_id not in phase["job_ids"]:
        phase["job_ids"].append(job_id)
    phase["n_cases"] = len(phase["held_out"])
    phase["n_converged"] = sum(1 for h in phase["held_out"] if h["status"] == "converged")
    phase["n_failed"] = phase["n_cases"] - phase["n_converged"]
    phase["all_within_tolerance"] = all(h["within_tolerance"] for h in phase["held_out"])
    phase["produced_at"] = _utc_now()
    phase["producer"] = producer
    ppath.write_text(json.dumps(phase, indent=2))
    return row


# ============================================================================= selftest
def _selftest():
    import tempfile
    passed = failed = skipped = 0

    def check(name, cond, detail=""):
        nonlocal passed, failed
        if cond:
            passed += 1
        else:
            failed += 1
            print(f"  FAIL {name}: {detail}")

    def raises(fn, needle=None):
        try:
            fn()
            return False
        except MLLibError as e:
            return needle is None or needle in str(e)
        except Exception:
            return False

    close = lambda a, b, tol=1e-9: np.all(np.abs(np.asarray(a) - np.asarray(b)) <= tol)

    # (a) invariants with analytic answers (tau = 1, dimensional)
    gamma, omega, a = 3.0, 2.0, 1.5
    G = np.zeros((3, 9))
    G[0, 3] = gamma                                  # pure shear dU_x/dy = gamma -> G_yx (index 3)
    G[1, 1], G[1, 3] = omega, -omega                 # solid-body rotation G_xy = omega, G_yx = -omega
    G[2, 0], G[2, 4], G[2, 8] = 2 * a, -a, -a        # pure axial strain diag(2a, -a, -a), R = 0
    f = features_from_gradients(G)
    check("shear |S| = gamma", close(f["strain_magnitude"][0], gamma), f["strain_magnitude"][0])
    check("shear |R| = gamma", close(f["rotation_magnitude"][0], gamma), f["rotation_magnitude"][0])
    check("shear rotation_to_strain = 1", close(f["rotation_to_strain"][0], 1.0))
    check("shear q_ratio = 0", close(f["q_ratio"][0], 0.0))
    check("shear lambda1 = gamma^2/2", close(f["lambda1"][0], gamma ** 2 / 2))
    check("shear lambda2 = -gamma^2/2", close(f["lambda2"][0], -gamma ** 2 / 2))
    check("shear lambda3 = 0", close(f["lambda3"][0], 0.0))
    check("shear lambda4 = 0", close(f["lambda4"][0], 0.0))
    check("shear lambda5 = -gamma^4/8", close(f["lambda5"][0], -gamma ** 4 / 8), f["lambda5"][0])
    check("rotation |S| = 0", close(f["strain_magnitude"][1], 0.0))
    check("rotation |R| = 2 omega", close(f["rotation_magnitude"][1], 2 * omega), f["rotation_magnitude"][1])
    check("rotation q_ratio = +1", close(f["q_ratio"][1], 1.0))
    check("rotation lambda1,3,4,5 = 0", close([f[k][1] for k in ("lambda1", "lambda3", "lambda4", "lambda5")], 0))
    check("rotation lambda2 = -2 omega^2", close(f["lambda2"][1], -2 * omega ** 2), f["lambda2"][1])
    check("axial |R| = 0, q_ratio = -1", close(f["rotation_magnitude"][2], 0) and close(f["q_ratio"][2], -1.0))
    check("axial lambda1 = 6a^2", close(f["lambda1"][2], 6 * a ** 2))
    check("axial lambda3 = 6a^3", close(f["lambda3"][2], 6 * a ** 3), f["lambda3"][2])
    GT = G.reshape(-1, 3, 3).transpose(0, 2, 1).reshape(-1, 9)   # transpose convention must not matter
    fT = features_from_gradients(GT)
    check("features even in R (transpose invariance)", all(close(f[k], fT[k]) for k in f))
    # rotate the shear frame by 37 deg about z: every invariant must be unchanged
    th = np.deg2rad(37.0); Q = np.array([[np.cos(th), -np.sin(th), 0], [np.sin(th), np.cos(th), 0], [0, 0, 1]])
    Gr = np.einsum("ij,njk,lk->nil", Q, G.reshape(-1, 3, 3), Q).reshape(-1, 9)
    fr = features_from_gradients(Gr)
    check("rotational invariance of all features", all(close(f[k], fr[k], 1e-9) for k in f))
    fk, meta = features_from_gradients(G, k=np.array([2.0, 2.0, 2.0]), eps=np.array([4.0, 4.0, 4.0]), nu=0.1,
                                       wall_distance=np.array([0.5, 0.5, 0.5]), return_meta=True)
    check("k/eps normalisation lambda1 = (k/eps)^2 gamma^2/2", close(fk["lambda1"][0], 0.25 * gamma ** 2 / 2))
    check("Re_t = k^2/(nu eps)", close(fk["Re_t"][0], 4.0 / (0.1 * 4.0)))
    check("Re_d = sqrt(k) d/nu", close(fk["Re_d"][0], np.sqrt(2.0) * 0.5 / 0.1))
    check("d_over_lt = d eps/k^1.5", close(fk["d_over_lt"][0], 0.5 * 4.0 / 2.0 ** 1.5))
    check("meta records normalisation", meta["normalization"] == "k/epsilon")
    check("bad grad shape raises", raises(lambda: features_from_gradients(np.zeros((4, 7)))))

    # (b) planted linear beta = 2*f1 - 0.5*f3 recovered by linear and ridge to 1e-6
    rng = np.random.default_rng(7)
    Gs = rng.normal(size=(600, 9))
    fs = features_from_gradients(Gs)
    names = list(fs)
    Xp = np.column_stack([fs[nm] for nm in names])
    f1, f3 = Xp[:, names.index("lambda1")], Xp[:, names.index("lambda3")]
    yp = 2.0 * f1 - 0.5 * f3 + 0.25
    for form, hyper in (("linear", {}), ("ridge", {"alpha": 1e-9})):
        m = train(Xp, yp, form, feature_names=names, **hyper)
        w = dict(zip(names, m.coef_))
        others = max(abs(v) for k_, v in w.items() if k_ not in ("lambda1", "lambda3"))
        check(f"{form} recovers 2*lambda1", abs(w["lambda1"] - 2.0) < 1e-6, w["lambda1"])
        check(f"{form} recovers -0.5*lambda3", abs(w["lambda3"] + 0.5) < 1e-6, w["lambda3"])
        check(f"{form} other weights ~0", others < 1e-6, others)
        check(f"{form} intercept 0.25", abs(m.intercept_ - 0.25) < 1e-6, m.intercept_)
        ev = evaluate(m, Xp, yp)
        check(f"{form} evaluate rmse ~0, r2 ~1", ev["rmse"] < 1e-8 and abs(ev["r2"] - 1) < 1e-10 and ev["n"] == 600, ev)
        dep = m.to_deployable()
        m2 = LinearModel.from_dict(dep)
        check(f"{form} deployable round-trips predict", close(m2.predict(Xp), m.predict(Xp), 1e-12))
    check("ridge alpha<=0 raises", raises(lambda: train(Xp, yp, "ridge", alpha=0.0)))
    check("unknown model_form raises", raises(lambda: train(Xp, yp, "gp")))
    check("NaN target raises", raises(lambda: train(Xp, np.r_[yp[:-1], np.nan], "linear"), "non-finite"))
    # a planted nonlinear target: linear must NOT fit it perfectly (a PASS must have been able to FAIL)
    ynl = np.sin(2.0 * f3) * (1.0 + f1)
    check("linear does not fit a nonlinear planted target", evaluate(train(Xp, ynl, "linear"), Xp, ynl)["r2"] < 0.99)

    # (c) a test case id in the train list is REFUSED; roles behave
    case_feats = lambda seed, n: dict(zip(names, np.column_stack(list(features_from_gradients(
        np.random.default_rng(seed).normal(size=(n, 9))).values())).T))
    cases = [{"case_id": "A", "features": case_feats(1, 40), "target": np.ones(40)},
             {"case_id": "B", "features": case_feats(2, 30), "target": 2 * np.ones(30)},
             {"case_id": "H", "features": case_feats(3, 20), "target": None}]
    check("overlap REFUSED", raises(lambda: build_dataset(cases, {"train": ["A", "H"], "test": ["H"]}), "REFUSED"))
    check("empty train refused", raises(lambda: build_dataset(cases, {"train": [], "test": ["H"]})))
    check("unknown role refused", raises(lambda: build_dataset(cases, {"train": ["A"], "test": ["H"]}, role="all")))
    check("unknown case id refused", raises(lambda: build_dataset(cases, {"train": ["A", "Z"], "test": ["H"]})))
    ds = build_dataset(cases, {"train": ["A", "B"], "test": ["H"]})
    check("train rows only", ds["X"].shape == (70, len(names)) and set(ds["case_id"]) == {"A", "B"}, ds["X"].shape)
    check("train rows carry targets", np.all(np.isfinite(ds["y"])) and ds["meta"]["target_available"])
    check("meta records split + refusal rule", ds["meta"]["split"] == {"train": ["A", "B"], "test": ["H"]}
          and "REFUSAL" in ds["meta"]["refusal_rule"].upper() and ds["meta"]["role"] == "train")
    dt = build_dataset(cases, {"train": ["A", "B"], "test": ["H"]}, role="test")
    check("test rows only when asked explicitly", set(dt["case_id"]) == {"H"} and dt["X"].shape[0] == 20)
    check("deploy-only case has NaN y and training on it is refused",
          np.all(np.isnan(dt["y"])) and raises(lambda: train(dt["X"], dt["y"], "linear")))
    ok_c, why_c = validate_model_contract_dict({"schema": 1, "producer": "p", "identity_class": "machine_learning_agent",
                                                "produced_at": "t", "features": names, "targets": ["beta"],
                                                "train_test_split": {"train": ["A", "H"], "test": ["H"]},
                                                "model_form": "ridge", "training": {}, "deployment": {"mode": "runtime_table", "field": "beta"},
                                                "aposteriori": {"qoi": "x_r", "tolerance": 0.1, "fidelity": "fine"},
                                                "library_calls": ["ml_lib.train"]})
    check("contract validator catches the overlap", not ok_c and any("REFUSED" in r for r in why_c), why_c)

    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        # (d) OpenFOAM ASCII round trip: scalar, vector, tensor; uniform; compact; binary refusal
        vals = rng.normal(size=50) * 1e-3
        p = write_openfoam_field(td / "100" / "beta", vals, "beta", boundary={"frontAndBack": "empty", '".*"': "zeroGradient"})
        back = read_openfoam_field(p)
        check("scalar field round-trips", back.shape == (50,) and close(back, vals, 1e-15), back.shape)
        check("written header is ascii volScalarField", "format      ascii" in Path(p).read_text()
              and "class       volScalarField" in Path(p).read_text() and "frontAndBack" in Path(p).read_text())
        T = rng.normal(size=(12, 9))
        pt = write_openfoam_field(td / "100" / "grad(U)", T, "grad(U)")
        check("tensor field round-trips", close(read_openfoam_field(pt), T, 1e-15))
        V = rng.normal(size=(7, 3))
        check("vector field round-trips", close(read_openfoam_field(write_openfoam_field(td / "100" / "U", V, "U")), V, 1e-15))
        (td / "100" / "k").write_text("FoamFile\n{\n    version 2.0;\n    format ascii;\n    class volScalarField;\n"
                                      "    object k;\n}\ndimensions [0 2 -2 0 0 0 0];\ninternalField   uniform 0.375;\n"
                                      "boundaryField\n{\n    inlet { type fixedValue; value uniform 0.375; }\n}\n")
        check("uniform scalar broadcasts", close(read_openfoam_field(td / "100" / "k", n_cells=12), 0.375)
              and read_openfoam_field(td / "100" / "k").shape == (1,))
        (td / "100" / "Uu").write_text("FoamFile { class volVectorField; format ascii; }\ninternalField uniform (1 0 0);\n")
        check("uniform vector broadcasts", read_openfoam_field(td / "100" / "Uu", n_cells=4).shape == (4, 3))
        (td / "100" / "c").write_text("FoamFile { class volScalarField; format ascii; }\n"
                                      "internalField nonuniform List<scalar> 3{2.5};\n")
        check("compact N{v} list", close(read_openfoam_field(td / "100" / "c"), [2.5, 2.5, 2.5]))
        (td / "100" / "bin").write_bytes(b"FoamFile\n{\n    version 2.0;\n    format binary;\n    class volScalarField;\n}\n"
                                         b"internalField nonuniform List<scalar> 2(\x00\x00\x01\x02);\n")
        check("binary field refused clearly", raises(lambda: read_openfoam_field(td / "100" / "bin"), "binary"))
        check("NaN refused on write", raises(lambda: write_openfoam_field(td / "x", np.array([1.0, np.nan]), "x"), "non-finite"))
        check("bad list count refused", raises(lambda: (Path(td / "100" / "bad").write_text(
            "FoamFile { class volScalarField; format ascii; }\ninternalField nonuniform List<scalar> 4(1 2 3);\n"),
            read_openfoam_field(td / "100" / "bad"))))
        # cell centres: absent -> instruction; present -> array
        check("read_cell_centres absent -> writeCellCentres hint", raises(lambda: read_cell_centres(td, "100"), "writeCellCentres"))
        write_openfoam_field(td / "100" / "C", rng.normal(size=(12, 3)), "C", dimensions="[0 1 0 0 0 0 0]")
        check("read_cell_centres present", read_cell_centres(td, "100").shape == (12, 3))

        # a mini case on disk through load_case_features + build_dataset + deploy_table
        case = td / "pehill_mini"
        (case / "constant").mkdir(parents=True)
        (case / "constant" / "transportProperties").write_text("transportModel Newtonian;\nnu [0 2 -1 0 0 0 0] 1.7857e-4;\n")
        ncell = 12
        Gc = rng.normal(size=(ncell, 9))
        write_openfoam_field(case / "2000" / "grad(U)", Gc, "grad(U)")
        write_openfoam_field(case / "2000" / "k", np.abs(rng.normal(size=ncell)) + 0.1, "k")
        write_openfoam_field(case / "2000" / "epsilon", np.abs(rng.normal(size=ncell)) + 0.1, "epsilon")
        write_openfoam_field(case / "2000" / "yWall", np.abs(rng.normal(size=ncell)) + 0.01, "yWall")
        write_openfoam_field(case / "2000" / "beta", 1.0 + 0.1 * rng.normal(size=ncell), "beta")
        feats_c, y_c, meta_c = load_case_features(case, "2000")
        check("load_case_features reads grad/k/eps/yWall/nu/beta", y_c.shape == (ncell,) and "Re_t" in feats_c
              and "Re_d" in feats_c and meta_c["normalization"] == "k/epsilon" and close(meta_c["fields_read"]["nu"], 1.7857e-4))
        check("missing grad(U) raises with the function-object recipe",
              raises(lambda: load_case_features(td, "100", grad_name="nope"), "function object"))
        held = td / "pehill_held"
        write_openfoam_field(held / "0" / "grad(U)", rng.normal(size=(8, 9)), "grad(U)")
        check("missing target raises unless require_target=False",
              raises(lambda: load_case_features(held, "0"), "target") and
              load_case_features(held, "0", require_target=False)[1] is None)
        dcases = [{"case_id": "pehill_mini", "case_dir": str(case), "time": "2000"},
                  {"case_id": "pehill_held", "case_dir": str(held), "time": "0"}]
        split = {"train": ["pehill_mini"], "test": ["pehill_held"]}
        dtr = build_dataset(dcases, split, feature_names=["lambda1", "lambda2", "strain_magnitude"])
        check("disk dataset: train rows + chosen features", dtr["X"].shape == (ncell, 3) and dtr["feature_names"] == ["lambda1", "lambda2", "strain_magnitude"])
        check("disk dataset: held-out feature set mismatch refused (Re_t absent on held case)",
              raises(lambda: build_dataset(dcases, split, role="test", feature_names=["Re_t"]), "missing"))
        npz, mpath = save_dataset(dtr, td / "ml" / "dataset")
        dl = load_dataset(npz)
        check("dataset save/load round trip", close(dl["X"], dtr["X"]) and dl["meta"]["split"] == split and list(dl["case_id"]) == list(dtr["case_id"]))
        mdl = train(dtr["X"], dtr["y"], "ridge", feature_names=dtr["feature_names"], alpha=1e-2)
        dte = build_dataset(dcases, split, role="test", feature_names=dtr["feature_names"])
        dep = deploy_table(mdl, dte["X"], held / "0" / "beta", boundary={"frontAndBack": "empty", '".*"': "zeroGradient"}, clip=(0.0, 2.0))
        check("deploy_table writes a readable per-cell field", dep["n_cells"] == 8 and close(read_openfoam_field(held / "0" / "beta"),
                                                                                             np.clip(mdl.predict(dte["X"]), 0, 2), 1e-12))
        check("deploy_table reports clipping", dep["n_clipped"] == int(np.sum((mdl.predict(dte["X"]) < 0) | (mdl.predict(dte["X"]) > 2))))
        dc = deploy_coefficients(mdl, td / "ml" / "coeffs.json")
        check("deploy_coefficients JSON", json.loads((td / "ml" / "coeffs.json").read_text())["coefficients"] == dc["coefficients"]
              and dc["feature_names"] == dtr["feature_names"])
        mp = save_model(mdl, td / "ml" / "model")
        check("save/load linear model", close(load_model(mp).predict(dte["X"]), mdl.predict(dte["X"])))

        # contract + a-posteriori record with refusal
        cpath = td / "contracts" / "model.contract.json"
        kw = dict(features=dtr["feature_names"], targets=["beta"], train_test_split=split, model_form="ridge",
                  training={"alpha": 1e-2, "seed": 0}, deployment={"mode": "runtime_table", "field": "beta"},
                  aposteriori={"qoi": "x_r", "tolerance": {"kind": "rel", "value": 0.10}, "fidelity": "fine",
                               "held_out_cases": ["pehill_held"]},
                  library_calls=["ml_lib.build_dataset", "ml_lib.train", "ml_lib.deploy_table", "ml_lib.aposteriori_record"])
        write_model_contract(cpath, producer="MLAgent", for_handoff="h-003", **kw)
        ok, why = validate_model_contract(cpath)
        check("written contract validates", ok, why)
        check("contract missing aposteriori.fidelity refused", raises(lambda: write_model_contract(
            td / "c2.json", producer="p", **dict(kw, aposteriori={"qoi": "x_r", "tolerance": 0.1}))))
        check("contract bad deployment mode refused", raises(lambda: write_model_contract(
            td / "c3.json", producer="p", **dict(kw, deployment={"mode": "magic"}))))
        check("contract library_calls must be ml_lib.*", raises(lambda: write_model_contract(
            td / "c4.json", producer="p", **dict(kw, library_calls=["numpy.linalg.lstsq"]))))
        check("contract held_out_cases subset of test", raises(lambda: write_model_contract(
            td / "c5.json", producer="p", **dict(kw, aposteriori=dict(kw["aposteriori"], held_out_cases=["pehill_mini"])))))
        check("aposteriori REFUSES a training case", raises(lambda: aposteriori_record(
            td, "pehill_mini", "x_r", 7.2, 5.5, 5.04), "TRAINING"))
        check("aposteriori refuses an id outside the held-out list", raises(lambda: aposteriori_record(
            td, "pehill_other", "x_r", 7.2, 5.5, 5.04), "held-out"))
        check("aposteriori refuses a qoi not in the contract", raises(lambda: aposteriori_record(
            td, "pehill_held", "Cf_rmse", 1, 1, 1), "qoi"))
        check("aposteriori refuses without dataset meta on disk", raises(lambda: aposteriori_record(
            td, "pehill_held", "x_r", 7.2, 5.5, 5.04, dataset_meta=td / "nope.json"), "metadata"))
        row = aposteriori_record(td, "pehill_held", "x_r", 7.2, 5.5, 5.04, job_id="123", wall_s=42, case_dir=str(held))
        db = [json.loads(l) for l in (td / "results_db.jsonl").read_text().splitlines()]
        ph = json.loads((td / "phases" / "aposteriori_result.json").read_text())
        check("§4 row appended", len(db) == 1 and db[0]["phase"] == "aposteriori" and db[0]["fidelity"] == "fine"
              and close(db[0]["objective"], abs(5.5 - 5.04)) and db[0]["feasible"] is True and db[0]["job_id"] == "123")
        check("§7 phase file", ph["phase"] == "aposteriori" and ph["n_cases"] == 1 and ph["n_converged"] == 1
              and ph["held_out"][0]["case_id"] == "pehill_held" and ph["all_within_tolerance"] is True
              and ph["job_ids"] == ["123"] and ph["fidelity"] == "fine")
        check("improvement fraction", close(row["improvement_frac"], (abs(7.2 - 5.04) - abs(5.5 - 5.04)) / abs(7.2 - 5.04)))
        row2 = aposteriori_record(td, "pehill_held", "x_r", 7.2, 5.5, 5.04, status="failed")
        ph2 = json.loads((td / "phases" / "aposteriori_result.json").read_text())
        check("failed status -> objective null, feasible false, phase merged not duplicated",
              row2["objective"] is None and row2["feasible"] is False and ph2["n_cases"] == 1 and ph2["n_failed"] == 1
              and len((td / "results_db.jsonl").read_text().splitlines()) == 2)

    # (e) paired bootstrap CI
    yt = rng.normal(size=400)
    good = yt + 0.1 * rng.normal(size=400)
    bad = yt + 1.0 * rng.normal(size=400)
    r1 = paired_bootstrap_ci(yt, good, bad, n_boot=500, seed=1)
    check("CI excludes zero for clearly different predictors", r1["excludes_zero"] and r1["ci_high"] < 0 and r1["delta"] < 0, r1)
    r2 = paired_bootstrap_ci(yt, good, good.copy(), n_boot=500, seed=1)
    check("CI includes zero for identical predictors", not r2["excludes_zero"] and r2["delta"] == 0.0, r2)
    r3 = paired_bootstrap_ci(yt, good, good + 1e-3 * rng.normal(size=400), n_boot=500, seed=1)
    check("CI includes zero for near-identical predictors", not r3["excludes_zero"], r3)
    check("CI deterministic under seed", paired_bootstrap_ci(yt, good, bad, 200, 3) == paired_bootstrap_ci(yt, good, bad, 200, 3))
    check("CI length mismatch raises", raises(lambda: paired_bootstrap_ci(yt, good[:-1], bad)))

    # sklearn paths: run if available, else SKIP (the numpy paths above are the required ones)
    try:
        _lazy_sklearn("random_forest")
        have_sk = True
    except MLLibError as e:
        have_sk = False
        skipped += 2
        print(f"  SKIP sklearn checks (random_forest, mlp): {str(e).split(' (')[0]}")
    if have_sk:
        import warnings
        warnings.simplefilter("ignore")          # MLP ConvergenceWarning on the tiny selftest fit is expected
        with tempfile.TemporaryDirectory() as td:
            rf = train(Xp, ynl, "random_forest", feature_names=names, seed=0, n_estimators=50)
            check("random_forest fits the nonlinear target better than linear",
                  evaluate(rf, Xp, ynl)["r2"] > evaluate(train(Xp, ynl, "linear"), Xp, ynl)["r2"])
            mp = save_model(rf, Path(td) / "rf")
            check("random_forest save/load + deployable", close(load_model(mp).predict(Xp[:5]), rf.predict(Xp[:5]))
                  and rf.to_deployable()["model_form"] == "random_forest")
            mlp = train(Xp, yp, "mlp", feature_names=names, seed=0, max_iter=300, hidden_layer_sizes=[16])
            check("mlp trains and predicts the right shape", mlp.predict(Xp).shape == (600,))
            check("deploy_coefficients refuses non-linear", raises(lambda: deploy_coefficients(rf, Path(td) / "c.json")))

    total = passed + failed
    if failed:
        print(f"FAIL selftest: {failed} of {total} checks failed")
        return 1
    print(f"PASS selftest: ml_lib {total} known-answer cases" + (f" ({skipped} sklearn checks SKIPPED: scikit-learn not installed)" if skipped else ""))
    return 0


# ============================================================================= CLI
def _load_json_arg(s):
    if s is None:
        return {}
    if os.path.exists(s):
        return json.loads(Path(s).read_text())
    return json.loads(s)


def _emit(obj):
    print(json.dumps(obj, indent=2, default=lambda o: o.tolist() if hasattr(o, "tolist") else str(o)))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    try:
        if cmd == "selftest":
            return _selftest()
        if cmd == "deps":                          # deps  -> install optional packages once, print versions
            _emit({"python": sys.executable, "installed": ensure_deps(install=True)})
            return 0
        if cmd == "dataset":                       # dataset <spec.json> <out_prefix> [role]
            spec = _load_json_arg(argv[2])
            role = argv[4] if len(argv) > 4 else spec.get("role", "train")
            ds = build_dataset(spec["cases"], spec["split"], role=role, feature_names=spec.get("feature_names"),
                               target=spec.get("target", "beta"), nu=spec.get("nu"))
            npz, meta = save_dataset(ds, argv[3])
            _emit(dict(ds["meta"], npz=npz, meta_json=meta, X_shape=list(ds["X"].shape)))
            return 0
        if cmd == "train":                         # train <dataset.npz> <model_form> <out_model> [hyper]
            ds = load_dataset(argv[2])
            hyper = _load_json_arg(argv[5] if len(argv) > 5 else None)
            if ds["meta"].get("role", "train") != "train":
                raise MLLibError(f"{argv[2]} was built with role={ds['meta'].get('role')!r}; only a role='train' dataset may be fitted")
            m = train(ds["X"], ds["y"], argv[3], feature_names=ds["feature_names"], **hyper)
            p = save_model(m, argv[4])
            _emit({"model_form": argv[3], "path": p, "hyper": hyper, "n_train": int(ds["X"].shape[0]),
                   "train_metrics (in-sample; NOT the claim)": evaluate(m, ds["X"], ds["y"]),
                   "feature_names": ds["feature_names"], "dataset_split": ds["meta"].get("split")})
            return 0
        if cmd == "evaluate":                      # evaluate <model> <dataset.npz> [model_b]
            m, ds = load_model(argv[2]), load_dataset(argv[3])
            if not np.all(np.isfinite(ds["y"])):
                raise MLLibError("dataset has no targets (deploy-only rows); nothing to evaluate against")
            out = {"model": argv[2], "dataset": argv[3], "role": ds["meta"].get("role"), "cases": ds["meta"].get("cases_used"),
                   "metrics": evaluate(m, ds["X"], ds["y"])}
            if len(argv) > 4:
                mb = load_model(argv[4])
                out["model_b"], out["metrics_b"] = argv[4], evaluate(mb, ds["X"], ds["y"])
                out["paired_bootstrap_rmse_a_minus_b"] = paired_bootstrap_ci(ds["y"], m.predict(ds["X"]), mb.predict(ds["X"]))
            _emit(out)
            return 0
        if cmd == "deploy":                        # deploy <model> <dataset.npz> <out_field> [field_name] [clip_lo clip_hi]
            m, ds = load_model(argv[2]), load_dataset(argv[3])
            cases = ds["meta"].get("cases_used") or []
            if len(set(ds["case_id"])) != 1:
                raise MLLibError(f"deploy needs a dataset of exactly ONE case (cell order of that case); got {cases}")
            field = argv[5] if len(argv) > 5 else "beta"
            clip = (float(argv[6]), float(argv[7])) if len(argv) > 7 else None
            _emit(deploy_table(m, ds["X"], argv[4], field_name=field, clip=clip) | {"case_id": cases})
            return 0
        if cmd == "coefficients":                  # coefficients <model> <out.json>
            _emit(deploy_coefficients(load_model(argv[2]), argv[3]))
            return 0
        if cmd == "contract-check":                # contract-check <model.contract.json>
            ok, why = validate_model_contract(argv[2])
            _emit({"path": argv[2], "verdict": "PASS" if ok else "FAIL", "reasons": why})
            return 0 if ok else 1
        if cmd == "aposteriori":                   # aposteriori <study_root> <case_id> <qoi> <baseline> <corrected> <reference> [dataset.meta.json] [extra json]
            extra = _load_json_arg(argv[9] if len(argv) > 9 else None)
            row = aposteriori_record(argv[2], argv[3], argv[4], float(argv[5]), float(argv[6]), float(argv[7]),
                                     dataset_meta=argv[8] if len(argv) > 8 else None, **extra)
            _emit(row)
            return 0
        print(__doc__)
        return 2
    except MLLibError as e:
        print(json.dumps({"error": str(e), "command": cmd}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

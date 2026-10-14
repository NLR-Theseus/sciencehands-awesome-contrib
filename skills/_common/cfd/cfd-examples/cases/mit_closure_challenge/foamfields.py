"""Minimal OpenFOAM ASCII field reader (internalField only) and helpers. No OpenFOAM dependency."""
import re, gzip, os
import numpy as np

_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_NCOMP = {"scalar": 1, "vector": 3, "symmTensor": 6, "tensor": 9, "sphericalTensor": 1}

def _text(path):
    op = gzip.open if str(path).endswith(".gz") else open
    with op(path, "rt", errors="replace") as fh:
        return fh.read()

def read_internal(path):
    """Return (kind, array). kind in {'uniform','nonuniform'}; array shape (n,) or (n,ncomp)."""
    txt = _text(path)
    m = re.search(r"\binternalField\s+(uniform|nonuniform)\s+", txt)
    if not m:
        inc = re.search(r"\binternalField\s+#include\s+\"([^\"]+)\"", txt)
        if inc:   # internal field supplied by an included file
            return read_internal(os.path.join(os.path.dirname(str(path)), inc.group(1)))
        var = re.search(r"\binternalField\s+\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?\s*;", txt)
        if var:   # internalField $name; with name defined in this file or in a top-level #include (dataset CBFS/PH_Breuer style)
            pool = txt
            for incf in re.findall(r"#include\s+\"([^\"]+)\"", txt):
                fp = os.path.join(os.path.dirname(str(path)), incf)
                if os.path.exists(fp):
                    pool += "\n" + _text(fp)
            m = re.search(r"\b" + re.escape(var.group(1)) + r"\s+(uniform|nonuniform)\s+", pool)
            if m:
                txt = pool
        m = re.search(r"\b(?:[A-Za-z_][A-Za-z0-9_]*\s+)?(uniform|nonuniform)\s+(?=List<|\(|[-+\d.])", txt)
        if not m:
            raise ValueError(f"{path}: no internalField")
    rest = txt[m.end():]
    if m.group(1) == "uniform":
        mv = re.match(r"\(([^)]*)\)\s*;", rest)
        if mv:
            return "uniform", np.array(mv.group(1).split(), dtype=float)
        ms = re.match(r"(" + _NUM + r")\s*;", rest)
        return "uniform", np.array([float(ms.group(1))])
    ml = re.match(r"List<(\w+)>\s*(\d+)\s*\(", rest)
    if not ml:
        raise ValueError(f"{path}: unsupported nonuniform list header")
    kind, n = ml.group(1), int(ml.group(2))
    ncomp = _NCOMP[kind]
    body = rest[ml.end():]
    if ncomp == 1:
        vals = re.findall(_NUM, body[: max(64, n * 32)])
        if len(vals) < n:  # fall back to scanning more text
            vals = re.findall(_NUM, body)
        return "nonuniform", np.array(vals[:n], dtype=float)
    rows = re.findall(r"\(([^()]*)\)", body)
    arr = np.array([r.split() for r in rows[:n]], dtype=float)
    if arr.shape != (n, ncomp):
        raise ValueError(f"{path}: parsed {arr.shape}, expected ({n},{ncomp})")
    return "nonuniform", arr

def read_array(path, n_cells=None):
    kind, a = read_internal(path)
    if kind == "uniform":
        if n_cells is None:
            raise ValueError(f"{path} is uniform; need n_cells to expand")
        a = np.tile(a, (n_cells, 1)) if a.size > 1 else np.full(n_cells, a[0])
    return a

def n_cells_from_owner(polymesh_dir):
    txt = _text(os.path.join(polymesh_dir, "owner"))
    m = re.search(r"nCells:\s*(\d+)", txt)
    if m:
        return int(m.group(1))
    m = re.search(r"\n(\d+)\s*\n\(", txt)  # faces count, not cells; last resort
    raise ValueError("nCells not found in owner header")

def time_dirs(case_dir):
    out = []
    for d in os.listdir(case_dir):
        p = os.path.join(case_dir, d)
        if os.path.isdir(p):
            try:
                out.append((float(d), d))
            except ValueError:
                pass
    return [d for _, d in sorted(out)]

def latest_time(case_dir, exclude_zero=True):
    ts = time_dirs(case_dir)
    if exclude_zero:
        ts = [t for t in ts if float(t) != 0.0]
    return ts[-1] if ts else None

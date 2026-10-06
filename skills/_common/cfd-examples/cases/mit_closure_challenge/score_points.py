#!/usr/bin/env python3
"""Challenge scorer: mean|U - U_LES| / mean|U_LES| at the case's evaluation points (nearest cell centre), or at all
cells when no points file exists. Prints ONE JSON line {"objective": ..., "n": ..., "max_match_dist": ...} so it can be
the manifest `objective.recipe` and the array post_cmd writing score.json.

Known answer: on the shipped stock-SST fields of the 8 test cases the mean is 0.1036 (per case: alpha_15_13929_4048
0.1320, alpha_15_13929_2024 0.2049, alpha_05_4071_4048 0.0461, alpha_05_4071_2024 0.0719, AR_1_Ret_360 0.1288,
AR_3_Ret_360 0.1243, AR_14_Ret_180 0.0590, NASA_2DWMH 0.0621). A scorer that does not reproduce these is wrong.

Usage: score_points.py <case_dir> [--time <t>] [--points evaluation_points.csv] [--out score.json]
  reads <case>/<t>/U (latest time by default), U_LES from reference/0/U_LES or 0/U_LES or reference/reference_data/U_LES,
  cell centres from reference/0/C, constant/C or <t>/C.
"""
import json, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import foamfields as ff


def first_existing(*paths):
    for p in paths:
        if os.path.isfile(p):
            return p
    return None


def score_case(case, time=None, points=None):
    from scipy.spatial import cKDTree
    t = time or ff.latest_time(case)
    if t is None:
        raise SystemExit(f"{case}: no time directory to score")
    U = ff.read_array(os.path.join(case, t, "U"))
    ules_p = first_existing(os.path.join(case, "reference", "0", "U_LES"), os.path.join(case, "0", "U_LES"),
                            os.path.join(case, "reference", "reference_data", "U_LES"))
    c_p = first_existing(os.path.join(case, "reference", "0", "C"), os.path.join(case, "constant", "C"), os.path.join(case, t, "C"), os.path.join(case, "0", "C"))
    if not ules_p or not c_p:
        raise SystemExit(f"{case}: missing U_LES ({ules_p}) or cell centres ({c_p})")
    ULES, C = ff.read_array(ules_p), ff.read_array(c_p)
    n = min(len(U), len(ULES), len(C)); U, ULES, C = U[:n], ULES[:n], C[:n]
    pts_p = points or first_existing(os.path.join(case, "evaluation_points.csv"))
    if pts_p:
        pts = np.loadtxt(pts_p, delimiter=",")
        d, idx = cKDTree(C).query(pts); U, ULES = U[idx], ULES[idx]; maxd = float(d.max())
    else:
        maxd = 0.0
    err = float(np.linalg.norm(U - ULES, axis=1).mean()); scale = float(np.linalg.norm(ULES, axis=1).mean())
    return {"objective": err / scale, "n": int(len(U)), "time": t, "max_match_dist": maxd, "points": pts_p is not None}


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        raise SystemExit(__doc__)
    def opt(k):
        return a[a.index(k) + 1] if k in a else None
    res = score_case(a[0], time=opt("--time"), points=opt("--points"))
    out = opt("--out")
    if out:
        with open(out if os.path.isabs(out) else os.path.join(a[0], out), "w") as fh:
            json.dump(res, fh)
    print(json.dumps(res))

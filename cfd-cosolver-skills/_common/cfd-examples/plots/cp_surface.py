#!/usr/bin/env python3
"""EXAMPLE (adapt me): surface pressure-coefficient C_p(x/c) comparison for a wall-bounded body
(airfoil, hump, ...). Handles the airfoil DOUBLE-VALUED case correctly — at each x/c there are two
C_p (upper suction + lower pressure), so a naive `plot(x, cp)` ZIGZAGS between surfaces. This splits
by x-bin (upper = min C_p, lower = max C_p) so each surface traces smoothly. (The same logic now
lives in cfd-postprocess-lib.plot_comparison — prefer calling that; use this when you need a bespoke
tweak the library doesn't cover.)

Usage:  python cp_surface.py  sa=cp_sa.csv  ke=cp_kepsilon.csv  exp=cp_ladson.csv  out=cp.png
Each CSV: comment lines start with '#', data rows are '<x_over_c>,<Cp>' (perimeter or x-sorted — both OK).
Labels ending in a known-reference token (exp/ladson/dns/les/ref) are drawn as markers, not a line.
"""
import sys, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from collections import defaultdict

def load(path):
    x, c = [], []
    for ln in open(path):
        ln = ln.strip()
        if not ln or ln.startswith("#"): continue
        p = ln.replace(",", " ").split()
        try: x.append(float(p[0])); c.append(float(p[1]))
        except Exception: pass
    return np.asarray(x), np.asarray(c)

def upper_lower(x, cp):
    """Split a (possibly double-valued) surface into upper (min Cp) + lower (max Cp) per x-bin."""
    d = defaultdict(list)
    for xi, ci in zip(x, cp): d[round(float(xi), 4)].append(float(ci))
    xs = np.array(sorted(d))
    up = np.array([min(d[k]) for k in xs]); lo = np.array([max(d[k]) for k in xs])
    return xs, up, lo

def main(argv):
    args = dict(a.split("=", 1) for a in argv if "=" in a)
    out = args.pop("out", "cp_surface.png")
    fig, ax = plt.subplots(figsize=(9.5, 6))
    refkey = ("exp", "ladson", "dns", "les", "ref")
    for label, path in args.items():
        xs, up, lo = upper_lower(*load(path))
        is_ref = any(t in label.lower() for t in refkey)
        if is_ref:
            ax.plot(xs, up, "o", mfc="white", mec="k", ms=5.5, mew=1.3, label=label, zorder=5)
            ax.plot(xs, lo, "o", mfc="white", mec="k", ms=5.5, mew=1.3, zorder=5)
        else:
            ln, = ax.plot(xs, up, "-", lw=2.2, label=label); ax.plot(xs, lo, "-", lw=2.2, color=ln.get_color())
    ax.invert_yaxis(); ax.axhline(0, color="0.75", lw=.7)                 # Cp convention: suction up
    ax.set_xlabel("x/c"); ax.set_ylabel(r"$C_p$"); ax.set_xlim(-0.03, 1.03)
    ax.grid(alpha=.3); ax.legend(loc="lower right")
    fig.tight_layout(); fig.savefig(out, dpi=125, bbox_inches="tight")
    print("wrote", out)

if __name__ == "__main__":
    main(sys.argv[1:])

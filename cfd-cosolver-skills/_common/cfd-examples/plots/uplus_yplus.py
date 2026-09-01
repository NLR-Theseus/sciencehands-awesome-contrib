#!/usr/bin/env python3
"""EXAMPLE (adapt me): wall-scaled U+(y+) inner-profile comparison (semilog "law of the wall" plot) for a
wall-bounded turbulent flow (plane channel, flat-plate BL, sink-flow BL, duct...). Overlays each model's
U+(y+), the reference DNS, and the analytic viscous-sublayer (U+=y+) + log-law (U+=(1/kappa)*ln y+ + B) so the
sublayer -> buffer -> log -> wake structure is legible at a glance. This is the INNER-profile companion to
cfd-postprocess-lib.plot_profiles (which does OUTER multi-station profiles). Prefer the tested library where it
covers your case; use this for the wall-scaled semilog, which the library doesn't draw.

Usage:  python uplus_yplus.py sa=channel_SA_UplusYplus.dat dns=LM_Channel_1000_mean_prof.dat out=uplus.png
A MODEL file is 2-col `yplus  Uplus` (cols 0,1 by default). A REFERENCE often has different columns, so append
a 0-based ':xcol,ycol' suffix to say which columns are y+ and U+:
    python uplus_yplus.py sa=... dns=LM_Channel_1000_mean_prof.dat:1,2 out=uplus.png   # Lee-Moser: y+=col1, U+=col2
    python uplus_yplus.py sa=... dns=simul3.dat:2,3 out=uplus.png                       # Spalart C033 DNS: y+=col2, U+=col3
Labels containing a reference token (dns/les/exp/ref/km/lm) are drawn as markers; others as lines. VERIFY the
reference's column layout from ITS header before trusting the plot (columns differ between datasets).
"""
import sys
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

KAPPA, BCONST = 0.41, 5.2
REFKEY = ("dns", "les", "exp", "ref", "km", "lm")


def load(spec):
    """spec = 'path' or 'path:xcol,ycol' (0-based columns for y+ and U+; default 0,1)."""
    path, xcol, ycol = spec, 0, 1
    if ":" in spec and spec.rsplit(":", 1)[1].replace(",", "").isdigit():
        path, cc = spec.rsplit(":", 1)
        xcol, ycol = (int(v) for v in cc.split(","))
    x, y = [], []
    for ln in open(path):
        ln = ln.strip()
        if not ln or ln[0] in "#%":
            continue
        p = ln.replace(",", " ").split()
        try:
            xi, yi = float(p[xcol]), float(p[ycol])
            if xi > 0:                      # y+ > 0 required for the semilog x-axis
                x.append(xi)
                y.append(yi)
        except (ValueError, IndexError):
            pass
    return np.asarray(x), np.asarray(y)


def main(argv):
    args = dict(a.split("=", 1) for a in argv if "=" in a)
    out = args.pop("out", "uplus_yplus.png")
    fig, ax = plt.subplots(figsize=(8, 6))
    yp = np.logspace(-1, np.log10(5000), 300)              # analytic law-of-the-wall references
    ax.semilogx(yp[yp < 12], yp[yp < 12], "k:", lw=1.2, label=r"$U^+=y^+$ (sublayer)")
    ylog = yp[yp > 8]
    ax.semilogx(ylog, np.log(ylog) / KAPPA + BCONST, "k--", lw=1.2,
                label=r"$U^+=\frac{1}{\kappa}\ln y^+ + B$ ($\kappa$=%.2f, B=%.1f)" % (KAPPA, BCONST))
    for label, spec in args.items():
        xp, up = load(spec)
        if xp.size == 0:
            print("WARN: no y+>0 rows in %s (%s) — check the columns" % (label, spec))
            continue
        if any(t in label.lower() for t in REFKEY):
            ax.semilogx(xp, up, "o", mfc="white", mec="k", ms=4.5, mew=1.0, label=label, zorder=5)
        else:
            ax.semilogx(xp, up, lw=2.0, label=label)
    ax.set_xlabel(r"$y^+$")
    ax.set_ylabel(r"$U^+$")
    ax.set_xlim(left=0.1)
    ax.grid(alpha=0.25, which="both")
    ax.legend(loc="upper left", fontsize=9)
    fig.tight_layout()
    fig.savefig(out, dpi=130)
    plt.close(fig)
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1:])

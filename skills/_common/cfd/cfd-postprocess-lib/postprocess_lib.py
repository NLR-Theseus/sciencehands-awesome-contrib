#!/usr/bin/env python3
"""cfd-postprocess-lib — the ONE tested, uniform, data-format-robust wall post-processing library.

WHY THIS EXISTS
    Every recurring correctness bug in this system came from an LLM AUTHORING the deterministic
    numerics (Cf extraction, DNS derivation, reattachment) fresh each run -> per-model, per-run copies
    that diverge (SA came out 40x, curves sign-flipped, "DNS reattachment" wrong, columns misread
    because one model's sampler emitted a `p` column and another did not). The cure is NOT a better
    prompt. It is this file: ONE implementation, run IDENTICALLY for every model AND the reference, that
    the agents CALL — never re-derive. If a number is computed here once, the CSV, the plot, and the
    report all use THAT number.

CONVENTIONS (single source of truth — do not redefine elsewhere)
    * Cf is kinematic, normalized by 0.5*Ubar^2  ->  Cf = tau_w / (0.5*Ubar^2), tau_w kinematic (nu*dU/dn).
    * Sign: Cf > 0 where the near-wall flow is ATTACHED/forward; Cf < 0 in reversed (recirculation) flow.
    * For an OpenFOAM `wallShearStress` sample, the field uses the INTO-DOMAIN normal, so the wall-
      tangential projection is negated: Cf = -2*(wSS . t_hat)/Ubar^2. This library applies that flip.
    * Reattachment x_r = the end of the PRIMARY recirculation bubble, the one holding the most negative Cf:
      from that global Cf minimum, the first neg->pos crossing downstream — NOT the widest bubble, NOT an early
      crossing after a small blip on the lee slope, and NOT the windward-foot secondary crossing. No geometry
      hint is used (`sep_hint` is accepted and ignored); all_crossings lists every crossing for an audit.

ROBUSTNESS RULES BAKED IN
    * extract_cf() locates the wallShearStress columns BY HEADER, never by fixed position — because the
      worker's per-model samplers are not guaranteed uniform (some include `p`, some don't). This is the
      exact bug that corrupted k-eps/k-omega on issue #98.
    * Every routine is deterministic and unit-checkable; qoicheck() flags a degenerate/wrong-signed curve.

THE UNIT OF COMPARISON IS A "SERIES", NOT A FILE (read this before generalizing)
    "Uniform" does NOT mean "identical files". It means every curve that is OVERLAID TOGETHER (one
    comparison series) lands in the SAME declared convention — same quantity, normalization, coordinate,
    origin, sign, and Re — so the overlay is meaningful. Three consequences:
      1. The EXTRACTION PATH is chosen by (quantity x SOURCE), and paths legitimately DIFFER:
         a RANS model's Cf comes from the solved `wallShearStress` field (extract_cf); an LES/DNS Cf is
         DERIVED from mean fields (derive_cf_from_meanfield); a mean-U / Reynolds-stress reference is
         SAMPLED DIRECTLY (it ships in the dataset — no gradient, no sign trap). Different method, same
         landing convention.
      2. DIFFERENT QUANTITIES ARE DIFFERENT SERIES: Cp and Cf for the same model use different extraction,
         axes, normalization, and plots — never mix them into one series or one uniformity check.
      3. What is ENFORCED is series comparability (seriescheck below), not sampler sameness. Same-source
         same-quantity RANS models SHOULD still be sampled identically (belt-and-suspenders), but that is a
         subset of the general rule, not the rule itself.

    (quantity x source) -> routine  [each writes a DECLARED-CONVENTION header so seriescheck can verify]
      Cf   | RANS/LES solved field         -> extract_cf(wall wallShearStress sample)
      Cf   | DNS/LES mean field (derived)  -> derive_cf_from_meanfield(mean field, Re)
      Cf/Cp| a published wall table        -> read_wall_table(file, quantity): as shipped, the column by name
      Cp   | RANS/LES/DNS wall p sample    -> extract_cp(wall p sample)
      meanU / Reynolds-stress / TKE | DNS/LES shipped -> SAMPLE the shipped profile directly (robust; add a
                                                          sample_profile() extractor with a declared header)
      forces (Cd/Cl/Cm)             | forceCoeffs FO   -> read the FO table (identity sign; declare norm)

    DERIVED quantities are RECIPE-SENSITIVE — probe before trusting a MAGNITUDE. A quantity DERIVED from a
    field (derived Cf via the near-wall stencil, any smoothing/window-based extraction) can depend on the
    arbitrary recipe knob, not the physics. Run `sensitivity derive_cf <meanfield> <Re> <Ubar>` (or
    `recipe_sensitivity(...)`): it sweeps the stencil and reports drift. A MAGNITUDE-SENSITIVE result means
    the LOCATION/crossing (e.g. reattachment) is trustworthy but the MAGNITUDE is PROVISIONAL — flag it as a
    caveat and do NOT rank models on that magnitude (this is the #100 "derived DNS Cf ~4x too weak" trap;
    directly-shipped quantities — meanU/stresses/Cp — are NOT derived and need no probe).

EXTENDING TO OTHER QUANTITIES — the contract every extractor MUST follow
    Add extract_<qty>() / derive_<qty>() / sample_<qty>() that: reads a real file, parses columns BY HEADER,
    returns (coord, value) in ONE declared normalization, documents the sign convention at the top, and
    emits its CSV via write_series_csv() (so the header DECLARES quantity/normalization/coordinate/sign/
    source/Re and seriescheck can check comparability). Add its degeneracy signature to qoicheck(). Do NOT
    fold a new quantity into extract_cf — keep each quantity a named, separately-tested function.

CLI (agents call this; they do not reimplement it)
    python postprocess_lib.py extract_cf   <wall_wss_sample.xy> <Ubar> [out.csv [H]]   (x, or x/H with H)
    python postprocess_lib.py extract_cp   <wall_p_sample.xy>   <Ubar> [p_ref] [out.csv [H]]
    python postprocess_lib.py derive_cf    <meanfield.dat>  <Re> <Ubar>  <out.csv>
    python postprocess_lib.py wall_table   <published.dat>  <Cf|Cp> <Re> <out.csv> [source]   # a shipped wall file
    python postprocess_lib.py reattach     <cf.csv>         [sep_hint]   # sep_hint accepted, not used
    python postprocess_lib.py reattach-series <case_dir> <patch> [out.dat]   # `time x_r` per sampled time, for converged
    python postprocess_lib.py sensitivity  derive_cf <meanfield> <Re> <Ubar>   # recipe-sensitivity probe
    python postprocess_lib.py qoicheck     <cf.csv>         [quantity=Cf]
    python postprocess_lib.py seriescheck  <quantity> <csv1> <csv2> ...   # comparability of an overlay set
    python postprocess_lib.py plot_comparison <manifest.json> [out.png] [Cf|Cp]   # the quantity: the curves' declared one
    python postprocess_lib.py plot_campaign   <results_db.jsonl> [out.png]       # objective by generation + failure rate
"""
import sys
import numpy as np


# ----------------------------------------------------------------------------- helpers
def _load_with_header(path):
    """Return (data_2d, header_tokens). Header = last comment line before data (OpenFOAM `.xy`/`.dat`)."""
    hdr = None
    with open(path) as f:
        for ln in f:
            s = ln.strip()
            if not s:
                continue
            if s.startswith("#"):
                hdr = s
            else:
                break
    data = np.loadtxt(path)
    if data.ndim == 1:
        data = data.reshape(1, -1)
    toks = hdr.lstrip("#").split() if hdr else []
    return data, toks


def _find_col(toks, *names, contains=None, default=None):
    """Locate a column index by header token (exact name match, then substring), else default."""
    low = [t.lower() for t in toks]
    for nm in names:
        if nm.lower() in low:
            return low.index(nm.lower())
    if contains:
        for i, t in enumerate(low):
            if contains.lower() in t:
                return i
    return default


# ----------------------------------------------------------------------------- Cf from a RANS wall sample
def extract_cf(wall_xy_path, Ubar=1.0):
    """Signed Cf(x) from an OpenFOAM wall surface sample of `wallShearStress`.

    Robust to column layout: finds x and the first wallShearStress component BY HEADER.
    Returns (x_sorted, cf).  Cf = -2*(wSS . t_hat)/Ubar^2   (attached +, reversed -).
    """
    d, toks = _load_with_header(wall_xy_path)
    ix = _find_col(toks, "face_x", "x", "x_0", default=0)
    iw = _find_col(toks, contains="wallshear", default=d.shape[1] - 3)  # wSS is a trailing 3-vector
    x, y = d[:, ix], d[:, ix + 1]
    wss = d[:, iw:iw + 2]                                    # wSS_x, wSS_y (2D wall)
    o = np.argsort(x)
    x, y, wss = x[o], y[o], wss[o]
    # local downstream wall tangent from the sorted (x,y) polyline
    t = np.zeros((len(x), 2))
    t[1:-1] = np.c_[x[2:] - x[:-2], y[2:] - y[:-2]]
    t[0] = [x[1] - x[0], y[1] - y[0]]
    t[-1] = [x[-1] - x[-2], y[-1] - y[-2]]
    n = np.linalg.norm(t, axis=1, keepdims=True)
    n[n == 0] = 1.0
    t /= n
    t *= np.sign(t[:, 0:1] + 1e-12)                          # orient downstream (+x)
    cf = -2.0 * (wss[:, 0] * t[:, 0] + wss[:, 1] * t[:, 1]) / Ubar ** 2
    return x, cf


# ----------------------------------------------------------------------------- Cf derived from a DNS/LES mean field
def derive_cf_from_meanfield(meanfield_path, Re, Ubar=1.0, h=1.0, n_pts=4):
    """Derive Cf(x) at the lower wall from a STRUCTURED DNS/LES mean field (cols: x y U V ...).

    Uses the wall-NORMAL velocity gradient on the true local tangent (NOT a vertical dU/dy, which
    collapses to ~0 on the sloped hill faces). Returns (x, cf).  Cf = 2*nu*(dU_t/dn)/Ubar^2.
    This is the "hard derived case" — mean-U / Reynolds-stress references ship directly and should be
    sampled, not derived (see the skill's registry note).
    """
    nu = Ubar * h / Re
    d = np.loadtxt(meanfield_path)
    y0 = d[0, 1]
    nx = int(np.argmax(d[:, 1] != y0)) or int(round(np.sqrt(len(d))))
    ny = len(d) // nx
    D = d[:nx * ny].reshape(ny, nx, d.shape[1])
    x = D[0, :, 0]
    y = D[:, 0, 1]
    U = D[:, :, 2]
    V = D[:, :, 3]
    fluid = (np.abs(U) > 1e-9) | (np.abs(V) > 1e-9)
    iw = np.argmax(fluid, axis=0)
    ywall = np.array([y[iw[j] - 1] if iw[j] > 0 else y[0] for j in range(nx)])
    dydx = np.gradient(ywall, x)
    cos = 1.0 / np.sqrt(1.0 + dydx ** 2)
    sin = dydx * cos
    cf = np.full(nx, np.nan)
    for j in range(nx):
        i0 = iw[j]
        if i0 < 1 or i0 + n_pts >= ny:
            continue
        nn = (y[i0:i0 + n_pts] - ywall[j]) * cos[j]
        Ut = U[i0:i0 + n_pts, j] * cos[j] + V[i0:i0 + n_pts, j] * sin[j]
        g = np.sum(nn * Ut) / np.sum(nn * nn)
        cf[j] = 2.0 * nu * g / Ubar ** 2
    return x, cf


# ----------------------------------------------------------------------------- Cp from a wall pressure sample
def extract_cp(wall_xy_path, Ubar=1.0, p_ref=0.0):
    """Cp(x) at a wall from an OpenFOAM wall sample containing `p` (cols located BY HEADER).

    Cp = (p - p_ref)/(0.5*Ubar^2) = 2*(p - p_ref)/Ubar^2. Incompressible OpenFOAM `p` is kinematic (p/rho),
    so no extra rho. Sign is the IDENTITY (no into-domain-normal trap like Cf) — do not add a minus.
    Works the same on a RANS solved-field sample and on a DNS/LES mean-p wall sample (source differs, the
    routine and the landing convention do not). `p_ref` is the reference pressure (e.g. inlet/mean) the task
    declares — pass it so every curve in the series shares the same datum.
    """
    d, toks = _load_with_header(wall_xy_path)
    ix = _find_col(toks, "face_x", "x", "x_0", default=0)
    ip = _find_col(toks, "p", contains="pressure", default=3)
    x = d[:, ix]
    p = d[:, ip]
    o = np.argsort(x)
    x, p = x[o], p[o]
    cp = 2.0 * (p - p_ref) / Ubar ** 2
    return x, cp


# ------------------------------------------------- direct-sampled quantities (profiles, Reynolds stress)
def _structured_field(path):
    """Reshape a structured DNS/LES field (cols: x y <fields...>, x-fast) into (x_axis, y_axis, D[ny,nx,cols])."""
    d = np.loadtxt(path)
    y0 = d[0, 1]
    nx = int(np.argmax(d[:, 1] != y0)) or int(round(np.sqrt(len(d))))
    ny = len(d) // nx
    D = d[:nx * ny].reshape(ny, nx, d.shape[1])
    return D[0, :, 0].copy(), D[:, 0, 1].copy(), D


def sample_profile(field_path, x_station, col=2, h=1.0, u_col=2):
    """Wall-normal PROFILE of a directly-shipped quantity at an x-station, from a structured DNS/LES field
    (cols: x y <fields...>). Mean-U, Reynolds stresses (u'u', u'v', ...), TKE SHIP DIRECTLY, so SAMPLE them
    — no gradient, no sign trap (the ROBUST path; only Cf must be DERIVED, §derive_cf). Returns (y/h from the
    wall upward, value). `col` selects the quantity column — identify it from the dataset's DOCUMENTATION,
    never a guess; `u_col` is the streamwise-velocity column used to locate the wall (first fluid cell)."""
    xax, yax, D = _structured_field(field_path)
    j = int(np.argmin(np.abs(xax - x_station)))
    fluid = np.abs(D[:, j, u_col]) > 1e-9
    k = int(np.argmax(fluid)) if fluid.any() else 0
    return (yax[k:] - yax[k]) / h, D[k:, j, col]


def extract_reynolds(rms_path, x_station, component="uu", col=None, h=1.0):
    """Reynolds-stress PROFILE at an x-station from a DNS/LES rms field. DIRECT-SAMPLE path (DNS ships the
    stresses) — NEVER derive/gradient a stress, NEVER `mag()` a signed shear stress (u'v' is legitimately
    negative through the shear layer). Returns (y/h, stress).
    VERIFIED para-database `rms_files.dat` layout: `uu`=col2, `vv`=col3, `ww`=col4 (checked against the data).
    The shear `<u'v'>` is NOT in this file (col5 there is ~0 — a spanwise cross-term) — it lives in a companion
    rms file, so pass `col=<n>` explicitly (verified from THAT dataset's docs). Guessing a column is exactly
    the #122 failure — this refuses to."""
    verified = {"uu": 2, "vv": 3, "ww": 4}          # para-database rms_files.dat, verified against the data
    c = col if col is not None else verified.get(component)
    if c is None:
        raise ValueError(f"extract_reynolds: column for {component!r} is not verified for this file — pass "
                         f"col=<n> from the dataset docs (verified here: {verified}). Do NOT guess.")
    return sample_profile(rms_path, x_station, col=c, h=h)


def derive_cp_from_meanfield(meanfield_path, Ubar=1.0, p_col=None, p_ref=0.0):
    """Cp(x) at the lower wall from a structured mean field that HAS a pressure column. Cp=(p-p_ref)/(0.5*Ubar^2),
    IDENTITY sign (no reconciliation, unlike Cf). Samples the WALL pressure (first fluid cell per column).
    You MUST pass the correct `p_col` — identify pressure by the dataset's DOCUMENTATION, do NOT guess a
    column; if the mean field ships no pressure, take a wall-p SAMPLE and use `extract_cp` instead. Returns (x, cp)."""
    if p_col is None:
        raise ValueError("derive_cp_from_meanfield: p_col is REQUIRED — identify the pressure column from the "
                         "dataset docs; guessing a column is exactly the #122 failure mode")
    xax, yax, D = _structured_field(meanfield_path)
    U, V, P = D[:, :, 2], D[:, :, 3], D[:, :, p_col]
    iw = np.argmax((np.abs(U) > 1e-9) | (np.abs(V) > 1e-9), axis=0)
    pw = np.array([P[iw[j], j] for j in range(len(xax))])
    return xax, 2.0 * (pw - p_ref) / Ubar ** 2


# ----------------------------------------------------------------------------- a published wall table
def read_wall_table(path, quantity="Cf"):
    """Read a PUBLISHED wall table — a reference that ships the wall quantity as numbers, e.g. the periodic hill's
    KKW DNS `..._cf_cp_bottom.dat` — and return (x, values, coord_name, header_text). Nothing is derived.

    Comment lines start with `%` or `#`; data columns are comma- or whitespace-separated. The column-name line is
    the last comment line with one name per data column (`% x/H c_f c_p`): the coordinate is the first column and
    the quantity's column is found BY NAME (`c_f`/`cf` for Cf), never by position. A non-numeric data row (an HTML
    landing page saved as the file) raises. The table must already be normalized the way the models are: read its
    header (KKW: c_f = tau_w/(0.5 rho u_b^2), u_b the crest bulk velocity)."""
    import re
    comments, rows = [], []
    with open(path, errors="replace") as f:
        for n, ln in enumerate(f, 1):
            s = ln.strip()
            if not s:
                continue
            if s[0] in "%#":
                if not rows:
                    comments.append(s.lstrip("%#").strip())
                continue
            try:
                rows.append([float(t) for t in re.split(r"[,\s]+", s.strip(", "))])
            except ValueError:
                raise ValueError("%s line %d is not a numeric row (an HTML page, or another format?): %.60s"
                                 % (path, n, s))
    if not rows:
        raise ValueError("%s has no numeric rows" % path)
    ncol = len(rows[0])
    if any(len(r) != ncol for r in rows):
        raise ValueError("%s: rows differ in column count" % path)
    names = None
    for c in reversed(comments):
        toks = [t for t in re.split(r"[,\s]+", c) if t]
        if len(toks) == ncol and not any(set(t) <= set("-=") or _isnum(t) for t in toks):
            names = toks
            break
    if names is None:
        raise ValueError("%s: no column-name line with %d names, so the %s column cannot be found by name"
                         % (path, ncol, quantity))
    low = [t.lower().replace("_", "") for t in names]
    want = quantity.lower().replace("_", "")
    if want not in low[1:]:
        raise ValueError("%s: no %s column among %s" % (path, quantity, names))
    d = np.array(rows, float)
    return d[:, 0], d[:, 1 + low[1:].index(want)], names[0], "\n".join(comments)


# ----------------------------------------------------------------------------- physical metric
def main_reattachment(x, cf, sep_hint=0.5):
    """x_r = downstream end of the PRIMARY recirculation bubble (the one holding the most-negative Cf).

    Anchoring on the DEEPEST recirculation (not merely the first neg->pos crossing) is robust BOTH to a
    tiny early positive blip on the lee slope (which fools "first crossing" -> too-early x_r, e.g. SA=0.8
    when the true value is ~7.3) AND to a spurious windward-foot crossing (which fools "widest bubble").
    Find the global Cf minimum, walk downstream to the first attachment. Returns None if it never reattaches.
    `sep_hint` is retained for API compatibility / auditability; `all_crossings` exposes every crossing.
    """
    x = np.asarray(x, float)
    cf = np.asarray(cf, float)
    o = np.argsort(x)
    x, cf = x[o], cf[o]
    fin = np.isfinite(cf)
    if not np.any(fin & (cf < 0)):
        return None
    imin = int(np.nanargmin(np.where(fin, cf, np.inf)))   # deepest recirculation = the primary bubble
    i = imin
    while i < len(cf) - 1 and cf[i] < 0:
        i += 1
    if cf[i] < 0:
        return None                                        # never reattaches downstream
    return float(x[i - 1] + (0 - cf[i - 1]) * (x[i] - x[i - 1]) / (cf[i] - cf[i - 1]))


def all_crossings(x, cf):
    """All zero-crossings as (x, direction) so a reattachment pick is auditable."""
    x = np.asarray(x, float)
    cf = np.asarray(cf, float)
    o = np.argsort(x)
    x, cf = x[o], cf[o]
    out = []
    for i in range(len(cf) - 1):
        if cf[i] * cf[i + 1] < 0:
            xc = x[i] + (0 - cf[i]) * (x[i + 1] - x[i]) / (cf[i + 1] - cf[i])
            out.append((round(float(xc), 3), "neg->pos" if cf[i] < 0 else "pos->neg"))
    return out


def reattachment_series(case_dir, patch, out=None):
    """The reattachment x per sampled time: main_reattachment of each `<patch>.xy` wall-shear sample under postProcessing.

    Reads every `postProcessing/<sampler>/<time>/<patch>.xy` whose header names wallShearStress (cfd-case-setup's
    A6.1 sampler writes one per write step), reduces it with extract_cf + main_reattachment, and writes `out`
    (default `<case_dir>/reattachment_<patch>.dat`) as a two-column `# time x_r` table: the table `gate.sh converged`
    and the plateau test judge. Points that share one x (a face normal to the stream, such as a backward-facing
    step's riser) are left out first: they have no streamwise tangent, and their Cf read as the deepest recirculation.
    A time whose flow does not reattach is left out and listed. Returns (out_path, [(time, x_r)], [times left out]).
    """
    import glob
    import os
    rows, skipped = {}, []
    for f in glob.glob(os.path.join(case_dir, "postProcessing", "*", "*", patch + ".xy")):
        try:
            t = float(os.path.basename(os.path.dirname(f)))
        except ValueError:
            continue
        if not any("wallshear" in tok.lower() for tok in _load_with_header(f)[1]):
            continue                                      # another sampler of the same patch (p, U, ...)
        x, cf = extract_cf(f)
        _, inv, cnt = np.unique(x, return_inverse=True, return_counts=True)
        xr = main_reattachment(x[cnt[inv] == 1], cf[cnt[inv] == 1])
        if xr is None:
            skipped.append(t)
        else:
            rows[t] = xr
    if not rows:
        raise ValueError("no %s.xy wall-shear sample with a reattachment under %s/postProcessing" % (patch, case_dir))
    out = out or os.path.join(case_dir, "reattachment_%s.dat" % patch)
    series = sorted(rows.items())
    with open(out, "w") as fh:
        fh.write("# time x_r\n" + "".join("%.10g %.10g\n" % tr for tr in series))
    return out, series, sorted(skipped)


# ----------------------------------------------------------------------------- sanity gate
def extract_forces(force_dir, coeff="Cd"):
    """Time-series (t, value) of a force COEFFICIENT (Cd/Cl/Cm/Cl(f)/Cl(r)) from an OpenFOAM-10 forceCoeffs FO.

    OF-10 FOUNDATION writes `postProcessing/<name>/<startTime>/forceCoeffs.dat` with columns, BY HEADER
    (fallback to the FIXED OF-10 order): `Time  Cm  Cd  Cl  Cl(f)  Cl(r)` — NOTE Cm is col 1, Cd col 2, Cl col 3
    (the ESI-fork `coefficient.dat` orders them differently — do NOT assume that layout). Restarts re-write
    overlapping times across `<startTime>/` sub-dirs, so all files are merged and DEDUPED by Time (last wins).
    Columns are located by the `# Time Cm Cd Cl ...` header (like extract_cf), never by a guessed position.
    """
    import glob, os
    files = sorted(glob.glob(os.path.join(force_dir, '**', 'forceCoeffs.dat'), recursive=True))
    if not files and os.path.isfile(force_dir):
        files = [force_dir]                       # a direct path to forceCoeffs.dat
    if not files:
        raise FileNotFoundError("no forceCoeffs.dat under %s" % force_dir)
    header = None; rows = []
    for f in files:
        for line in open(f):
            s = line.strip()
            if not s: continue
            if s.startswith('#'):
                toks = s.lstrip('#').split()
                if toks and toks[0].lower() == 'time' and any(c in s for c in ('Cd', 'Cl', 'Cm')): header = toks
                continue
            p = s.split()
            try: rows.append([float(x) for x in p])
            except ValueError: pass
    d = np.array([r for r in rows if len(r) >= 4], float)
    if d.size == 0: raise ValueError("no data rows in forceCoeffs.dat under %s" % force_dir)
    order = np.argsort(d[:, 0], kind='stable')
    d = d[order]
    _, keep = np.unique(d[:, 0][::-1], return_index=True)        # dedupe by Time, keep LAST occurrence
    d = d[np.sort(len(d) - 1 - keep)]
    cmap = {}
    if header:
        for i, h in enumerate(header): cmap[h.lower().strip('()').replace('(', '').replace(')', '')] = i
    key = coeff.lower().strip('()').replace('(', '').replace(')', '')
    col = cmap.get(key)
    if col is None:
        col = {'time': 0, 'cm': 1, 'cd': 2, 'cl': 3, 'clf': 4, 'clr': 5}.get(key)   # OF-10 fixed fallback
    if col is None or col >= d.shape[1]:
        raise ValueError("coefficient %r not found (header=%s, ncols=%d)" % (coeff, header, d.shape[1]))
    return d[:, 0], d[:, col]


def assess_stationarity(t, q, tol=0.02, required_precision=0.05, min_samples=50, min_window=40, period_hint=None):
    """Decide whether an UNSTEADY QoI time-series (t,q) is STATISTICALLY STATIONARY, and time-average it with an
    honest, autocorrelation-corrected error bar. Deterministic (numpy only). The key discriminator is TREND-vs-NOISE:
    a limit cycle with a flat mean is stationary; a monotone creep of the SAME amplitude is not — a pure amplitude
    test cannot separate them, this does (drift = |slope|*T vs the detrended std). Verdicts: STATIONARY_CONVERGED /
    STATIONARY_BUT_IMPRECISE / STILL_DRIFTING / NEED_MORE_DATA. Refs: Scandurra 2025 (reverse-SEM transient +
    trend-line), Shirian/Horwitz/Mani 2021 (N_eff, provisional error bars), Mockett 2010 (TATA)."""
    t = np.asarray(t, float); q = np.asarray(q, float)
    N = len(q); out = {"n_raw": N}
    if N < min_samples: return {**out, "verdict": "NEED_MORE_DATA", "reason": "only %d samples (<%d)" % (N, min_samples)}
    rev = np.full(N, np.inf)                                     # transient removal: reverse-SEM global min (MSER-in-reverse)
    for i in range(0, N - min_window):
        seg = q[i:]; rev[i] = seg.std(ddof=1) / np.sqrt(seg.size)
    t_cut = int(np.argmin(rev)); w = q[t_cut:]; tw = t[t_cut:]; Nw = w.size
    dt = float(np.median(np.diff(tw))) if Nw > 1 else 0.0
    out.update(t_cut_index=t_cut, t_cut_time=float(tw[0]), n_window=Nw)
    if Nw < min_window: return {**out, "verdict": "NEED_MORE_DATA", "reason": "only %d post-transient samples (<%d); transient not passed" % (Nw, min_window)}
    mean = float(w.mean()); scale = abs(mean) + 1e-30
    A = np.vstack([tw, np.ones_like(tw)]).T
    slope, intercept = np.linalg.lstsq(A, w, rcond=None)[0]
    resid = w - (slope * tw + intercept); sigma_f = float(resid.std(ddof=1)); Twin = float(tw[-1] - tw[0])
    drift = abs(slope) * Twin; r_dn = drift / (sigma_f + 1e-30); drift_tol = drift / scale
    x = w - mean; var = float(x.var()) + 1e-30                   # autocorrelation -> integral time -> N_eff
    acf = np.correlate(x, x, "full")[Nw - 1:] / (var * Nw)       # BIASED norm: tapers large lags, no far-lag blow-up
    acf = acf[:max(4, Nw // 2)]                                  # never trust lags past half the window
    zc = int(np.argmax(acf <= 0)) if np.any(acf <= 0) else len(acf)
    ksum = float(acf[1:zc].sum()) if zc > 1 else 0.0            # initial-positive-sequence sum (Geyer/Sokal)
    tau = dt * (0.5 + ksum) if zc > 1 else dt
    N_eff = max(1.0, min(Nw / (1 + 2 * max(ksum, 0.0)), float(Nw)))
    period = period_hint                                         # dominant period = first LOCAL max of ACF after zc
    if period is None and zc < len(acf) - 2:
        seg = acf[zc:]
        loc = np.where((seg[1:-1] > seg[:-2]) & (seg[1:-1] >= seg[2:]))[0]
        if loc.size: period = dt * (zc + int(loc[0]) + 1)
    n_periods = (Twin / period) if period else (Twin / max(tau, 1e-30))
    spp = (period / dt) if (period and dt > 0) else (tau / dt if dt > 0 else 0.0)
    h = Nw // 2; a, b = w[:h], w[h:]; d_half = float(b.mean() - a.mean())
    sem_c = float(np.sqrt(a.var(ddof=1) / max(N_eff / 2, 1) + b.var(ddof=1) / max(N_eff / 2, 1)))
    std_ratio = float(b.std(ddof=1) / (a.std(ddof=1) + 1e-30))
    cummean = np.cumsum(w) / np.arange(1, Nw + 1); run_flat = float(abs(cummean[-1] - cummean[Nw // 2]) / scale)
    ci95 = 1.96 * w.std(ddof=1) / np.sqrt(N_eff); rel_unc = float(ci95 / scale)
    out.update(mean=mean, sigma_fluct=sigma_f, drift=drift, r_dn=float(r_dn), drift_over_tol=float(drift_tol),
               d_half=d_half, sem_combined=sem_c, std_ratio=std_ratio, run_flat=run_flat, tau=float(tau),
               N_eff=float(N_eff), n_periods=float(n_periods), samples_per_period=float(spp),
               ci95=float(ci95), rel_unc=rel_unc)
    if spp and spp < 10: return {**out, "verdict": "NEED_MORE_DATA", "reason": "~%.1f samples/period (<10): oscillation unresolved / aliased" % spp}
    if n_periods < 8 or N_eff < 8: return {**out, "verdict": "NEED_MORE_DATA", "reason": "%.1f periods, N_eff=%.1f (<8): too few independent samples to judge" % (n_periods, N_eff)}
    provisional = (n_periods < 20) or (N_eff < 16)
    drifting = (r_dn >= 1.0) or (abs(d_half) > 3 * sem_c and np.sign(d_half) == np.sign(slope)) or not (0.5 <= std_ratio <= 2.0)
    stationary = (r_dn < 1.0 and drift_tol < tol and run_flat < tol
                  and (abs(d_half) < 2 * sem_c or abs(d_half) / scale < tol) and 0.5 <= std_ratio <= 2.0)
    if drifting and not stationary:
        return {**out, "verdict": "STILL_DRIFTING", "reason": "drift/noise=%.2f (>=1) or halves split; extend endTime & re-judge" % r_dn}
    if stationary:
        v = "STATIONARY_CONVERGED" if rel_unc <= required_precision else "STATIONARY_BUT_IMPRECISE"
        return {**out, "verdict": v, "provisional": provisional, "report": "%.6g +/- %.3g (95%% CI, N_eff=%.1f)" % (mean, ci95, N_eff)}
    if drift_tol >= tol and r_dn < 1.0:                          # absolute residual trend, but noise-dominated
        return {**out, "verdict": "NEED_MORE_DATA", "reason":
                "residual trend %.1f%% > tol %.1f%% but noise-dominated (r_dn=%.2f): a transient likely remains in the window; extend endTime or trim more transient, then re-judge" % (100 * drift_tol, 100 * tol, r_dn)}
    return {**out, "verdict": "NEED_MORE_DATA", "reason": "stationarity signals inconclusive"}


def forces_summary(t, v, tol=0.02):
    """Reduce a force-coefficient series to a single reported value + honest mode. Steady => the converged last-window
    plateau; unsteady (oscillating) => the stationary time-average + amplitude (via assess_stationarity)."""
    t = np.asarray(t, float); v = np.asarray(v, float)
    if len(v) < 8: return {"mode": "too_short", "value": float(v[-1]) if len(v) else float("nan"), "n": len(v)}
    tail = v[max(0, len(v) - min(len(v), 100)):]
    spread = (tail.max() - tail.min()) / (abs(tail.mean()) + 1e-30)
    if spread <= 2 * tol:                                   # settled to a plateau -> steady
        return {"mode": "steady", "value": float(tail.mean()), "amplitude": float(tail.std()),
                "spread": float(spread), "converged": True, "n": len(v)}
    st = assess_stationarity(t, v, tol=tol)                 # oscillating -> stationary time-average
    return {"mode": "unsteady", "value": st.get("mean"), "amplitude": st.get("sigma_fluct"),
            "verdict": st["verdict"], "n_periods": st.get("n_periods"), "N_eff": st.get("N_eff"),
            "rel_unc": st.get("rel_unc"), "converged": st["verdict"].startswith("STATIONARY"),
            "n": len(v), "detail": st.get("report") or st.get("reason")}


def recipe_sensitivity(compute, base_kwargs, sweep_param, sweep_values, reducers):
    """Re-run an extraction under a SWEPT recipe knob and report how much each scalar QoI drifts.

    The idea (cf. the AI-CFD-Scientist metric verifier's recipe-sensitivity probe): a physical QoI must not
    depend on the arbitrary knobs of its extraction recipe (near-wall stencil, smoothing, x-window). If
    perturbing the recipe moves the number materially, that number is a RECIPE ARTIFACT, not physics — report
    it so the magnitude is treated as PROVISIONAL (trust the crossing/location, flag the magnitude — exactly
    the periodic-hill note that a coarse near-wall gradient under-estimates |Cf|). Quantity-general: pass any
    compute + reducers. No case values, no hardcoded quantity.

    compute      : callable(**kwargs) -> a result the reducers consume (e.g. (x, cf))
    base_kwargs  : dict passed to compute (must contain sweep_param at its default)
    sweep_param  : the kwarg name to vary (e.g. "n_pts")
    sweep_values : values to try (include the base value)
    reducers     : {name: callable(result) -> float}  scalar QoIs (e.g. |Cf|max, reattachment x)
    Returns {name: {"values": {sv: q}, "base": q_base, "max_rel_drift": float}}.
    """
    out = {}
    for rname, rfn in reducers.items():
        vals = {}
        for sv in sweep_values:
            kw = dict(base_kwargs); kw[sweep_param] = sv
            try:
                q = float(rfn(compute(**kw)))
            except Exception:
                q = float("nan")
            vals[sv] = q
        finite = [v for v in vals.values() if v == v]
        if len(finite) >= 2:
            ref = max((abs(v) for v in finite), default=0.0) or 1.0
            drift = (max(finite) - min(finite)) / ref
        else:
            drift = float("nan")
        out[rname] = {"values": vals, "base": vals.get(base_kwargs.get(sweep_param)), "max_rel_drift": drift}
    return out


def qoicheck(x, cf, quantity="Cf"):
    """Return (ok, reasons[]). Quantity-GENERAL curve sanity: degeneracy + finiteness + smoothness for ANY quantity,
    with a per-quantity plausibility band and a SIGN structure only where the quantity's physics UNIVERSALLY fixes it.

    Cf is the STRICT case (the reason this exists): non-degenerate, BOTH signs (attached + reversed) on a separated
    wall, magnitude O(1e-3..1e-1), AND smooth — a sawtooth is a HARD FAIL (the #114 net: reading wallShearStress's
    internalField instead of the wall BOUNDARY field made a checkerboard that passed every OTHER check yet was
    physically meaningless). NON-Cf quantities (Cp, velocity/stress PROFILES, Reynolds stresses) get the same
    degeneracy + smoothness net and a LOOSE plausibility band, but as ADVISORY flags (they still return ok=True) and
    with NO forced sign — a signed Reynolds shear stress legitimately crosses zero, a pressure-side Cp is single-signed.
    The sawtooth flag is the general form of the #26 hand-authored-profile bug (surfaces not split / points not ordered
    along the coordinate / wrong interleaved column). Bands are GROSS-error catchers (e.g. un-normalized pressure in Pa),
    not case answer-keys — keep them loose so a legitimate result never trips them."""
    x = np.asarray(x, float)
    cf = np.asarray(cf, float)
    o = np.argsort(x)
    x, cf = x[o], cf[o]
    reasons = []      # hard: ok=False
    soft = []         # advisory: surfaced but ok stays True
    finite = cf[np.isfinite(cf)]
    cfs = finite      # x-sorted, finite (for smoothness)
    q = quantity.lower().replace(" ", "").replace("_", "").replace("<", "").replace(">", "").replace("'", "")
    if finite.size < 8:
        return (False, ["too few finite points"])
    if np.allclose(finite, finite[0]):
        return (False, ["constant curve (degenerate)"])
    mx = float(np.max(np.abs(finite)))
    zero_frac = float(np.mean(np.abs(finite) < 1e-12))
    frac = 0.0        # fraction of interior points that are local extrema (sawtooth signal)
    if cfs.size >= 12:
        g = np.diff(cfs)
        frac = int(np.sum(g[:-1] * g[1:] < 0)) / max(1, cfs.size - 2)
    if q == "cf":
        if zero_frac > 0.15:
            reasons.append(f"{zero_frac:.0%} exact zeros (extraction collapsed)")
        if not (1e-4 < mx < 1.0):
            reasons.append(f"|Cf|max={mx:.2e} outside plausible band 1e-4..1")
        if not (finite.min() < 0 < finite.max()):
            reasons.append("Cf single-signed (no attached+reversed structure on a separated wall)")
        if frac > 0.30:
            reasons.append(f"Cf NOT SMOOTH: {frac:.0%} of points are local extrema (sawtooth/aliasing — a broken wall "
                           f"extraction, e.g. reading wallShearStress internalField instead of the wall BOUNDARY field). "
                           f"A physical Cf reverses only a few times.")
    else:
        # NON-Cf: degeneracy already handled above. Smoothness + a loose band as ADVISORY flags (ok stays True).
        if frac > 0.35:
            soft.append(f"{quantity} NOT SMOOTH: {frac:.0%} of points are local extrema (sawtooth) — the general form of "
                        f"the hand-authored-profile bug: surfaces not split by side, points not ordered along the "
                        f"coordinate, or a wrong/interleaved column. Re-extract with the tested primitive; do not hand-author.")
        lim = None                                   # loose per-family plausibility ceiling for a NORMALIZED quantity
        for key, b in (("cp", 60.0), ("uu", 1.0), ("vv", 1.0), ("ww", 1.0), ("uv", 1.0), ("uw", 1.0), ("vw", 1.0),
                       ("reynolds", 1.0), ("stress", 1.0), ("tke", 5.0), ("k", 5.0), ("u", 5.0), ("profile", 5.0)):
            if q.startswith(key):
                lim = b
                break
        if lim is not None and mx > lim:
            soft.append(f"|{quantity}|max={mx:.3g} is implausibly large (> {lim:g} for a normalized {quantity}) — check the "
                        f"normalization (e.g. raw pressure in Pa not divided by ½ρU²) or that the right column was read.")
    return (len(reasons) == 0, reasons + soft)


# ----------------------------------------------------------------------------- declared convention + series
# A comparison SERIES = one quantity, N curves overlaid, all sharing these keys. Each extractor writes them
# into the CSV header so a downstream seriescheck / plot / report can verify the overlay is meaningful.
_SERIES_KEYS = ("quantity", "normalization", "coordinate", "origin", "sign")  # must MATCH across a series
# (source and Re are also recorded; source MAY differ across curves — RANS vs LES — but Re MUST match.)

def write_series_csv(out_path, x, y, quantity, normalization, coordinate,
                     origin="declare", sign="identity", source="unknown", Re=None):
    """Write a curve with a machine-readable declared-convention header, so seriescheck can compare it."""
    kv = [f"quantity={quantity}", f"normalization={normalization}", f"coordinate={coordinate}",
          f"origin={origin}", f"sign={sign}", f"source={source}"]
    if Re is not None:
        kv.append(f"Re={Re:g}")
    hdr = "; ".join(kv) + "\n" + f"{coordinate},{quantity}"
    np.savetxt(out_path, np.c_[np.asarray(x), np.asarray(y)], delimiter=",", header=hdr)
    return out_path

def read_convention(csv_path):
    """Parse the declared-convention header (the `# quantity=...; ...` line) into a dict. {} if absent."""
    conv = {}
    with open(csv_path) as f:
        for ln in f:
            s = ln.strip()
            if not s.startswith("#"):
                break
            body = s.lstrip("#").strip()
            if "quantity=" in body:
                for tok in body.split(";"):
                    if "=" in tok:
                        k, v = tok.split("=", 1)
                        conv[k.strip()] = v.strip()
    return conv

def seriescheck(csv_paths, quantity=None):
    """Return (ok, reasons[]). A set of curves forms a valid OVERLAY series iff they share
    quantity/normalization/coordinate/origin/sign and Re (source MAY differ: RANS vs LES vs derived).
    Also flags a cross-curve magnitude blow-up (~10x) — the SA-40x net — which is an extraction bug, not
    physics. Missing declared headers are themselves a finding (you cannot prove comparability)."""
    reasons = []
    convs, mags = [], {}
    for p in csv_paths:
        c = read_convention(p)
        if not c:
            reasons.append(f"{p}: no declared-convention header (cannot verify comparability)")
        convs.append((p, c))
        try:
            _, yv = _read_csv(p)
            yv = np.asarray(yv, float)
            fin = yv[np.isfinite(yv)]
            mags[p] = float(np.max(np.abs(fin))) if fin.size else 0.0
        except Exception as e:
            reasons.append(f"{p}: unreadable ({e})")
    present = [(p, c) for p, c in convs if c]
    if quantity:
        for p, c in present:
            if c.get("quantity", "").lower() != quantity.lower():
                reasons.append(f"{p}: quantity={c.get('quantity')} != requested {quantity}")
    # every match-key must agree across the series
    for key in _SERIES_KEYS + ("Re",):
        vals = {c.get(key) for _, c in present if key in c}
        if len(vals) > 1:
            reasons.append(f"series disagrees on {key}: {sorted(v for v in vals if v is not None)}")
    # cross-curve magnitude band (extraction-bug net) — ignore ~zero curves
    nz = {p: m for p, m in mags.items() if m > 1e-12}
    if len(nz) >= 2:
        hi, lo = max(nz.values()), min(nz.values())
        if hi / lo > 10.0:
            reasons.append(f"cross-curve |{quantity or 'value'}|max spans {lo:.2e}..{hi:.2e} "
                           f"(ratio {hi/lo:.0f}x > 10) — a curve is likely mis-extracted")
    return (len(reasons) == 0, reasons)


def _is_reference(conv):
    """Classify a curve as REFERENCE (DNS/LES/experiment) vs a solved MODEL by its declared `source`."""
    s = (conv.get("source", "") if conv else "").lower()
    return any(t in s for t in ("dns", "les", "experiment", "exp", "reference", "ref", "meanfield"))


def _bestfit_scale_corr(xm, ym, xr, yr):
    """Best-fit multiplicative scale s (model ~ s*ref) and shape correlation r over the overlapping x-range.
    A uniform s far from 1 WITH high r is the signature of a normalization / reference-velocity mismatch (a
    flat rescale of the whole curve), as opposed to a SHAPE (physics) difference. Returns (s, r, n_overlap).
    Caveat: a model that is uniformly biased for physical reasons can also show high r + s!=1, so this is an
    ADVISORY prompt-to-verify, never a hard verdict."""
    xm = np.asarray(xm, float); ym = np.asarray(ym, float)
    xr = np.asarray(xr, float); yr = np.asarray(yr, float)
    lo = max(np.nanmin(xm), np.nanmin(xr)); hi = min(np.nanmax(xm), np.nanmax(xr))
    if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
        return (float("nan"), None, 0)
    grid = np.linspace(lo, hi, 100)
    def _ip(x, y):
        o = np.argsort(x); x2, y2 = x[o], y[o]
        m = np.isfinite(x2) & np.isfinite(y2)
        return np.interp(grid, x2[m], y2[m]) if m.sum() >= 2 else np.full_like(grid, np.nan)
    mi, ri = _ip(xm, ym), _ip(xr, yr)
    ok = np.isfinite(mi) & np.isfinite(ri)
    if ok.sum() < 10:
        return (float("nan"), None, int(ok.sum()))
    mi, ri = mi[ok], ri[ok]
    denom = float(np.sum(ri * ri))
    s = float(np.sum(mi * ri) / denom) if denom > 1e-30 else float("nan")
    r = None if (np.std(mi) < 1e-30 or np.std(ri) < 1e-30) else float(np.corrcoef(mi, ri)[0, 1])
    return (s, r, int(ok.sum()))


def magnitude_advisory(csv_paths, sibling_ratio=8.0, ref_ratio=3.0):
    """Task-aware, RELATIVE magnitude sanity — NEVER an absolute threshold (independent runs can have
    ANY magnitude; only RATIOS between curves carry meaning, so generalization is preserved). Classifies
    each curve as a solved MODEL or a REFERENCE (DNS/LES/exp) by its declared `source` header, then:
      - SIBLING outlier (FAIL): among MODELS, if peak|value| ratio > sibling_ratio, one model is a
        magnitude outlier vs its siblings -> almost always a mis-extraction (the SA-40x net), i.e. BAD
        DATA that must be re-extracted before trusting the comparison.
      - REFERENCE-relative (ADVISORY, not a data failure): if the reference peak differs from the models'
        median peak by more than ref_ratio in EITHER direction, any whole-curve/RMSE metric is
        MAGNITUDE-DOMINATED (it mostly measures the magnitude offset, not shape) -> rank by
        shape/reattachment and treat RMSE as comparative-only. This is the #117 lesson: the DNS-derived
        Cf came out ~6x weaker than the RANS, so "SA best by RMSE" was really "SA smallest in magnitude".
    Returns (verdict, notes[]) with verdict in {'OK','SIBLING_OUTLIER','REF_MAGNITUDE_DOMINATED'}.
    A curve with no declared source is treated as a MODEL (conservative) and noted."""
    peaks, refs, models, notes, series = {}, [], [], [], {}
    for p in csv_paths:
        conv = read_convention(p)
        try:
            xv, yv = _read_csv(p)
            xv = np.asarray(xv, float); yv = np.asarray(yv, float)
            series[p] = (xv, yv)
            fin = yv[np.isfinite(yv)]
            peaks[p] = float(np.max(np.abs(fin))) if fin.size else 0.0
        except Exception as e:
            notes.append(f"{p}: unreadable ({e})"); continue
        if not conv:
            notes.append(f"{p}: no declared source header -> treated as MODEL")
        (refs if _is_reference(conv) else models).append(p)
    verdict = "OK"
    # 1) sibling (model-vs-model) outlier — the mis-extraction net (a hard data failure)
    mnz = {p: peaks[p] for p in models if peaks.get(p, 0) > 1e-12}
    if len(mnz) >= 2:
        hi_p, lo_p = max(mnz, key=mnz.get), min(mnz, key=mnz.get)
        r = mnz[hi_p] / mnz[lo_p]
        if r > sibling_ratio:
            verdict = "SIBLING_OUTLIER"
            notes.append(f"SIBLING outlier: model peaks span {mnz[lo_p]:.2e}..{mnz[hi_p]:.2e} "
                         f"(ratio {r:.0f}x > {sibling_ratio:g}x) -> {hi_p} likely mis-extracted (BAD DATA, re-extract)")
    # 2) reference-relative advisory — is a whole-curve/RMSE ranking magnitude-dominated?
    if refs and mnz:
        rp = max(peaks[p] for p in refs)            # reference peak
        mp = float(np.median(list(mnz.values())))   # models' median peak
        if rp > 1e-12 and mp > 1e-12:
            ratio = mp / rp
            if ratio > ref_ratio or ratio < 1.0 / ref_ratio:
                direction = "weaker" if ratio > 1 else "stronger"
                if verdict == "OK":
                    verdict = "REF_MAGNITUDE_DOMINATED"
                notes.append(f"REFERENCE peak {rp:.2e} is {max(ratio, 1/ratio):.1f}x {direction} than the "
                             f"models' median {mp:.2e} -> whole-curve/RMSE is MAGNITUDE-DOMINATED; rank by "
                             f"shape/reattachment, treat RMSE as comparative-only (#117 caveat).")
    # 3) constant-offset (best-fit-scale) advisory — a MODEL that tracks the reference SHAPE but sits at a
    #    near-constant multiplicative offset is the signature of a reference-velocity/normalization mismatch,
    #    NOT physics. The peak-ratio legs above MISS it when the offset happens to land near the ref peak (the
    #    periodic-hill Cf-normalized-by-forcing-Ubar case). ADVISORY only (a uniformly-biased model can also
    #    trigger it -> verify U_ref against the reference's convention before trusting it).
    if refs and models:
        rp_ref = max(refs, key=lambda p: peaks.get(p, 0.0))   # strongest-signal reference
        for mp_ in models:
            if mp_ not in series or rp_ref not in series:
                continue
            s, r, npair = _bestfit_scale_corr(series[mp_][0], series[mp_][1],
                                              series[rp_ref][0], series[rp_ref][1])
            if npair >= 10 and r is not None and r > 0.90 and (s < 0.75 or s > 1.33):
                if verdict == "OK":
                    verdict = "NORM_SCALE_SUSPECT"
                notes.append(f"NORM-SCALE suspect: {mp_} tracks the reference SHAPE (corr {r:.2f}) but at a "
                             f"~constant offset (best-fit scale {s:.2f}x) -> likely a reference-velocity / "
                             f"normalization mismatch (verify U_ref matches the reference's convention), not "
                             f"physics. NB a uniformly-biased model can also trigger this — verify, don't assume.")
    return (verdict, notes)


# ----------------------------------------------------------------------------- the canonical comparison plot
def _declared_quantity(csv_paths):
    """The quantity every readable curve declares in its header, or None when they declare none or disagree."""
    qs = set()
    for p in csv_paths:
        try:
            qs.add(read_convention(p).get("quantity"))
        except OSError:
            pass
    qs.discard(None)
    qs.discard("")
    return qs.pop() if len(qs) == 1 else None


def plot_comparison(manifest_path, out_path=None, quantity=None):
    """Render THE comparison figure from the run MANIFEST — the single source of truth for WHICH curves belong.
    Reads ONLY the manifest's model `cf_csv` paths (exactly the task's models) + the reference `cf_csv`; runs
    seriescheck; overlays them, with reattachment markers on a Cf series. **No directory glob, no hardcoded model
    list** — that is precisely the #122 bug where a bespoke script swept in stale k-epsilon/k-omega and a wrong-scaled
    SA. This is the ONLY sanctioned way to make the plot; never author a bespoke matplotlib script.
    `quantity` (Cf or Cp) is what seriescheck requires of every curve; by default the quantity the manifest's curves
    declare in their headers, else Cf. A reattachment is a Cf quantity: a Cp curve gets no marker.
    Returns (out_path, summary{label: {reattach, cfmax}}, (series_ok, series_reasons)); cfmax is the curve's |value|max."""
    import json
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    m = json.load(open(manifest_path))
    models = m.get("models", {}) or {}
    ref = m.get("reference", {}) or {}
    curves = []                                   # (label, csv_path, is_ref)
    for name, mm in models.items():
        p = (mm or {}).get("cf_csv")
        if p:
            curves.append((str(name).upper(), p, False))
    if ref.get("cf_csv"):
        curves.append((ref.get("source", "reference"), ref["cf_csv"], True))
    if not curves:
        raise ValueError("plot_comparison: manifest has no model/reference cf_csv paths to plot")
    quantity = quantity or _declared_quantity([c[1] for c in curves]) or "Cf"
    cf_like = str(quantity).lower().replace("_", "") == "cf"
    series_ok, series_reasons = seriescheck([c[1] for c in curves], quantity)
    from collections import defaultdict
    def _surfaces(x, y):
        # DOUBLE-VALUED wall quantity (2 y per x, e.g. airfoil Cp upper+lower) -> split into upper (min) +
        # lower (max) per x-bin so each traces smoothly; SINGLE-VALUED (Cf along one wall) -> one sorted
        # curve. This is the #150 Cp-zigzag fix: argsort(x) alone interleaves the two airfoil surfaces.
        d = defaultdict(list)
        for xi, yi in zip(x, y): d[round(float(xi), 4)].append(float(yi))
        xs = np.array(sorted(d))
        if len(x) and len(xs) < 0.7 * len(x):            # >30% of x duplicated => two surfaces
            return [(xs, np.array([min(d[k]) for k in xs])),
                    (xs, np.array([max(d[k]) for k in xs]))], True
        o = np.argsort(x); return [(x[o], y[o])], False
    fig, ax = plt.subplots(figsize=(11, 5.4))
    ax.axhline(0, color="0.7", lw=0.8)
    summary = {}; any_surface = False
    for label, p, is_ref in curves:
        x, y = _read_csv(p)
        x = np.asarray(x, float); y = np.asarray(y, float)
        branches, is_surface = _surfaces(x, y)
        any_surface = any_surface or is_surface
        if is_surface:                                    # airfoil Cp: two branches, ONE legend entry, no reattachment
            summary[label] = {"reattach": None, "cfmax": round(float(np.max(np.abs(y))), 5)}
            col = None
            for i, (bx, by) in enumerate(branches):
                lbl = str(label) if i == 0 else None
                if is_ref:
                    ax.plot(bx, by, "o", mfc="white", mec="k", ms=5, mew=1.2, label=lbl, zorder=5)
                else:
                    ln, = ax.plot(bx, by, label=lbl, lw=2.2, color=col); col = ln.get_color()
        else:                                             # single-valued wall quantity: sorted curve (+ reattachment on Cf)
            (sx, sy), = branches
            r = main_reattachment(sx, sy) if cf_like else None
            summary[label] = {"reattach": (None if r is None else round(float(r), 3)),
                              "cfmax": round(float(np.max(np.abs(sy))), 5)}
            st = dict(ls="--", color="k", lw=2.1) if is_ref else dict(lw=2.2)
            ax.plot(sx, sy, label=(f"{label}  x_r={r:.2f}" if r is not None else str(label)), **st)
            if r is not None:
                ax.axvline(r, ls=":", lw=1.3, color=("k" if is_ref else None))
    _cp = not cf_like or any_surface
    coord = None
    try:
        coord = read_convention(curves[0][1]).get("coordinate")
    except OSError:
        pass
    ax.set_xlabel(coord or ("x/c" if _cp else "x/h")); ax.set_ylabel(f"${quantity}$")
    if _cp:
        ax.invert_yaxis()                                 # Cp convention: suction (negative) plotted upward
    else:
        ax.set_xlim(left=0)
    ax.set_title(f"{m.get('study','')} — {quantity} vs reference (rendered from the run manifest)")
    ax.legend(loc="best"); ax.grid(alpha=0.25)
    out_path = out_path or "cf_comparison.png"
    fig.tight_layout(); fig.savefig(out_path, dpi=130); plt.close(fig)
    return out_path, summary, (series_ok, series_reasons)


def plot_profiles(manifest_path, out_path=None):
    """Render a MULTI-STATION PROFILE comparison (velocity / Reynolds-stress / any wall-normal profile at several
    x-stations) from the run MANIFEST — the profile twin of plot_comparison, and the fix for the #26-class bug where
    per-station profiles were HAND-AUTHORED into a bespoke matplotlib script (mis-ordered points, wrong column, an
    interleaved sawtooth). One PANEL per station (shared wall-normal y-axis); within each panel every model + the
    reference are overlaid; each curve is run through the quantity-general qoicheck so a hand-authored/mis-extracted
    profile is caught (its sawtooth advisory is surfaced in the returned reasons). Reads ONLY the manifest — no glob,
    no hardcoded station/model list. Manifest convention (case-general):
        "profile_plot": {"quantity": "U/Ubar", "coordinate": "y/h", "stations": [1.0, 2.0, 3.0, 4.0]}
        "models":    {"SA": {"profile_csv": {"1.0": "sa_x1.csv", "2.0": "sa_x2.csv", ...}}, ...}
        "reference": {"source": "...", "profile_csv": {"1.0": "ref_x1.csv", ...}}
    Each profile CSV is 2-col (coordinate, value), the exact output of `sample_profile`/`extract_reynolds` — never
    hand-typed. Returns (out_path, summary{station:{label:{min,max}}}, (ok, reasons))."""
    import json
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    m = json.load(open(manifest_path))
    cfg = m.get("profile_plot", {}) or {}
    quantity = cfg.get("quantity", "U"); coord = cfg.get("coordinate", "y/h")
    models = m.get("models", {}) or {}; ref = m.get("reference", {}) or {}
    # discover stations: explicit list, else union of keys present across curves
    def _stations_of(entry): return list((entry.get("profile_csv") or {}).keys())
    stations = [str(s) for s in cfg.get("stations", [])]
    if not stations:
        seen = []
        for mm in list(models.values()) + [ref]:
            for s in _stations_of(mm or {}):
                if s not in seen: seen.append(s)
        stations = seen
    stations = sorted(stations, key=lambda s: float(s) if _isnum(s) else s)
    if not stations:
        raise ValueError("plot_profiles: manifest has no profile_plot.stations and no per-curve profile_csv keys")
    curves = [(str(name).upper(), (mm or {}).get("profile_csv") or {}, False) for name, mm in models.items()]
    if ref.get("profile_csv"):
        curves.append((ref.get("source", "reference"), ref["profile_csv"], True))
    if not curves:
        raise ValueError("plot_profiles: manifest has no model/reference profile_csv paths to plot")
    n = len(stations)
    fig, axes = plt.subplots(1, n, figsize=(max(3.2 * n, 5), 5.2), sharey=True)
    axes = np.atleast_1d(axes)
    summary = {}; reasons = []
    for j, st in enumerate(stations):
        ax = axes[j]; summary[st] = {}
        for label, pmap, is_ref in curves:
            p = pmap.get(st)
            if not p:
                reasons.append(f"station {st}: no profile_csv for '{label}' (missing curve)"); continue
            c, v = _read_csv(p); c = np.asarray(c, float); v = np.asarray(v, float)
            o = np.argsort(c); c, v = c[o], v[o]
            ok, qr = qoicheck(c, v, quantity)                 # quantity-general: catches a hand-authored sawtooth
            for r in qr:
                if "NOT SMOOTH" in r or "implausibly" in r: reasons.append(f"station {st} '{label}': {r}")
            summary[st][label] = {"min": round(float(v.min()), 5), "max": round(float(v.max()), 5)}
            if is_ref:
                ax.plot(v, c, "o", mfc="white", mec="k", ms=4.5, mew=1.1, label=(label if j == 0 else None), zorder=5)
            else:
                ax.plot(v, c, lw=2.0, label=(label if j == 0 else None))
        ax.axvline(0, color="0.8", lw=0.7)
        ax.set_title(f"x={st}"); ax.set_xlabel(f"${quantity}$"); ax.grid(alpha=0.25)
    axes[0].set_ylabel(f"${coord}$")
    fig.suptitle(f"{m.get('study','')} — {quantity} profiles vs {ref.get('source','reference')} (rendered from the manifest)", y=1.06)
    handles, labels = axes[0].get_legend_handles_labels()
    if handles: fig.legend(handles, labels, loc="upper center", bbox_to_anchor=(0.5, 0.99), ncol=min(len(labels), 5), frameon=False)
    out_path = out_path or "profiles_comparison.png"
    fig.tight_layout(rect=(0, 0, 1, 0.9)); fig.savefig(out_path, dpi=130, bbox_inches="tight"); plt.close(fig)
    return out_path, summary, (len(reasons) == 0, reasons)


# ----------------------------------------------------------------------------- the campaign progress plot
def campaign_progress(rows):
    """Per-generation numbers of a campaign from its results_db rows (STUDY_RECORD_SPEC §4), the ones plot_campaign
    draws. A row with an integer `generation` is in that generation; the anchor and screen rows (no generation) form
    the `start` column, because the optimizer starts from the screen's best; rows of other phases (confirm, final,
    validation) are left out and counted. A row another row `supersedes` is not a result and is skipped. Per column:
    n, n_failed (rows not `feasible: true`) and failure_rate. Per fidelity (objectives at two fidelities are not
    comparable): each column's best feasible objective, the best so far (the lowest up to that column) and the best
    row. Returns (columns, fidelities, left_out{phase: n}, n_superseded, reasons[]); reasons name rows the record
    contradicts itself on (feasible without a finite objective, a generation that is not an integer)."""
    import math
    rows = [r for r in rows if isinstance(r, dict)]
    gone = set()
    for r in rows:
        if isinstance(r.get("supersedes"), (list, tuple)):
            gone.update(str(x) for x in r["supersedes"])
    cols, fid_pts, left_out, reasons, n_sup = {}, {}, {}, [], 0
    for r in rows:
        if r.get("eval_id") is not None and str(r.get("eval_id")) in gone:
            n_sup += 1
            continue
        g = r.get("generation")
        if isinstance(g, int) and not isinstance(g, bool):
            col = g
        elif g is None and str(r.get("phase", "")).lower() in ("anchor", "screen"):
            col = "start"
        else:
            if g is not None:
                reasons.append(f"{r.get('eval_id')}: generation {g!r} is not an integer (left out)")
            ph = str(r.get("phase") or "?")
            left_out[ph] = left_out.get(ph, 0) + 1
            continue
        c = cols.setdefault(col, {"generation": col, "n": 0, "n_failed": 0})
        c["n"] += 1
        if r.get("feasible") is not True:
            c["n_failed"] += 1
            continue
        obj = r.get("objective")
        try:
            v = float(obj)
        except (TypeError, ValueError):
            v = float("nan")
        if isinstance(obj, bool) or not math.isfinite(v):
            reasons.append(f"{r.get('eval_id')}: feasible with no finite objective ({obj!r}): not plotted")
            continue
        fid_pts.setdefault(str(r.get("fidelity")), []).append((col, v, r.get("eval_id")))
    order = (["start"] if "start" in cols else []) + sorted(k for k in cols if k != "start")
    columns = [dict(cols[k], failure_rate=cols[k]["n_failed"] / cols[k]["n"]) for k in order]
    fidelities = {}
    for fid, pts in fid_pts.items():
        gen_best, so_far, run, best = [], [], None, None
        for k in order:
            here = [v for c, v, _ in pts if c == k]
            gb = min(here) if here else None
            gen_best.append(gb)
            if gb is not None and (run is None or gb < run):
                run = gb
            so_far.append(run)
        for c, v, eid in pts:                       # ties keep the first row recorded, as campaign_lib.incumbent does
            if best is None or v < best["objective"]:
                best = {"eval_id": eid, "objective": v}
        fidelities[fid] = {"generation_best": gen_best, "best_so_far": so_far, "best": best,
                           "points": [(c, v) for c, v, _ in pts]}
    return columns, fidelities, left_out, n_sup, reasons


def plot_campaign(db_path, out_path=None):
    """Render a campaign's progress from its results_db.jsonl — the record, never the optimizer's own memory: the
    objective against generation (each feasible row, and the best so far per fidelity) above the failure rate per
    generation. The numbers are campaign_progress()'s; the plotting conventions are plot_comparison's. A line that is
    not JSON is reported, never guessed at. Returns (out_path, summary{columns, fidelities, left_out, superseded},
    (ok, reasons)); ok is False when the record contradicts itself (campaign_progress) or a line is not JSON."""
    import json
    import os
    rows, reasons = [], []
    with open(db_path) as f:
        for i, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            try:
                rows.append(json.loads(ln))
            except ValueError as e:
                reasons.append(f"line {i}: not JSON ({e}): left out")
    columns, fids, left_out, n_sup, why = campaign_progress(rows)
    reasons += why
    if not columns:
        raise ValueError(f"plot_campaign: {db_path} has no anchor, screen or generation row to plot")
    import matplotlib; matplotlib.use("Agg"); import matplotlib.pyplot as plt
    xs = [-1 if c["generation"] == "start" else c["generation"] for c in columns]
    xpos = dict(zip([c["generation"] for c in columns], xs))
    fig, (ax, axf) = plt.subplots(2, 1, figsize=(11, 6.4), sharex=True, gridspec_kw={"height_ratios": [3, 1.2]})
    for fid, d in fids.items():
        px = [xpos[c] for c, _ in d["points"]]
        sc = ax.plot(px, [v for _, v in d["points"]], "o", ms=4, alpha=0.45, label=f"each feasible row ({fid})")
        bx = [x for x, v in zip(xs, d["best_so_far"]) if v is not None]
        by = [v for v in d["best_so_far"] if v is not None]
        b = d["best"]
        ax.plot(bx, by, "-", drawstyle="steps-post", lw=2.2, color=sc[0].get_color(),
                label=f"best so far ({fid}): {b['objective']:.4g} ({b['eval_id']})" if b else f"best so far ({fid})")
    ax.set_ylabel("objective (lower is better)"); ax.legend(loc="best"); ax.grid(alpha=0.25)
    axf.bar(xs, [c["failure_rate"] for c in columns], width=0.6, color="0.55")
    for x, c in zip(xs, columns):
        axf.text(x, min(c["failure_rate"], 0.85) + 0.05, f"{c['n_failed']}/{c['n']}", ha="center", fontsize=8)
    axf.set_ylim(0, 1.05); axf.set_ylabel("failure rate"); axf.grid(alpha=0.25)
    axf.set_xticks(xs); axf.set_xticklabels(["start" if x == -1 else str(x) for x in xs])
    axf.set_xlabel("generation (start = the anchor and screen rows)")
    ax.set_title(f"{os.path.basename(os.path.dirname(os.path.abspath(db_path)))} — objective by generation "
                 f"(rendered from {os.path.basename(db_path)})")
    out_path = out_path or "campaign_progress.png"
    fig.tight_layout(); fig.savefig(out_path, dpi=130); plt.close(fig)
    summary = {"columns": columns,
               "fidelities": {k: {kk: vv for kk, vv in v.items() if kk != "points"} for k, v in fids.items()},
               "left_out": left_out, "superseded": n_sup}
    return out_path, summary, (len(reasons) == 0, reasons)


# ----------------------------------------------------------------------------- CLI
def _isnum(s):
    try: float(s); return True
    except (TypeError, ValueError): return False
def _read_csv(path):
    x, y = np.loadtxt(path, delimiter=",", comments="#", unpack=True)
    return x, y


def _fmt(v):
    try:
        return "%.6g" % float(v)
    except (TypeError, ValueError):
        return str(v)


# ----------------------------------------------------------------------------- selftest
def _selftest():
    """Known-answer suite. Every expectation is derived BY HAND from the declared convention — never by
    calling the routine under test, so a PASS could have been a FAIL. No OpenFOAM, no HPC, no network.

    Covers the conventions that have actually produced wrong numbers: the Cf into-domain-normal sign flip,
    Ubar normalization, column location BY HEADER, the tangent projection on a sloped wall, the
    primary-bubble reattachment pick, the degeneracy/smoothness net, series comparability, and a published wall
    table read by column name.
    """
    import os
    import tempfile
    state = {"pass": 0, "fail": 0}

    def check(name, cond, detail=None):
        if bool(cond):
            state["pass"] += 1
        else:
            state["fail"] += 1
            # `detail` is often a numpy array — never use a truth test on it (that raises).
            print("FAIL  %s%s" % (name, "" if detail is None else "  --  %s" % (detail,)))

    def near(a, b, tol=1e-9):
        if a is None or b is None:
            return False
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))

    def raises(fn):
        try:
            fn()
        except Exception:
            return True
        return False

    td = tempfile.mkdtemp(prefix="pplib_selftest_")

    def wall_file(name, rows, header):
        q = os.path.join(td, name)
        with open(q, "w") as f:
            f.write("# " + header + "\n")
            for r in rows:
                f.write(" ".join("%.10g" % v for v in r) + "\n")
        return q

    # ---------------------------------------------------------------- extract_cf: sign, normalization, header
    # FLAT wall (y=0), wSS_x = -0.005, Ubar = 1.  t_hat = (1,0).
    # Cf = -2*(wSS . t_hat)/Ubar^2 = -2*(-0.005)/1 = +0.01   (attached => POSITIVE)
    flat = [[0.1 * i, 0.0, 0.0, -0.005, 0.0, 0.0] for i in range(12)]
    f_flat = wall_file("flat.xy", flat, "x y z wallShearStress_0 wallShearStress_1 wallShearStress_2")
    x, cf = extract_cf(f_flat, Ubar=1.0)
    check("extract_cf flat wall: attached wSS_x<0 -> Cf=+0.01", np.allclose(cf, 0.01), cf[:3])
    check("extract_cf returns x sorted ascending", np.all(np.diff(x) > 0))

    # Ubar = 2 divides by Ubar^2 = 4  ->  0.01/4 = 0.0025
    _, cf2 = extract_cf(f_flat, Ubar=2.0)
    check("extract_cf normalization: Ubar=2 -> Cf/4", np.allclose(cf2, 0.0025), cf2[:3])

    # REVERSED flow: wSS_x = +0.005 -> Cf = -0.01 (sign structure is the whole point)
    rev = [[0.1 * i, 0.0, 0.0, +0.005, 0.0, 0.0] for i in range(12)]
    _, cfr = extract_cf(wall_file("rev.xy", rev, "x y z wallShearStress_0 wallShearStress_1 wallShearStress_2"))
    check("extract_cf reversed wSS_x>0 -> Cf negative", np.allclose(cfr, -0.01), cfr[:3])

    # COLUMN LOCATION BY HEADER: same physics, a `p` column inserted before wallShearStress.
    # Position-based indexing would read the wrong column; by-header must give the IDENTICAL curve.
    withp = [[0.1 * i, 0.0, 0.0, 7.25, -0.005, 0.0, 0.0] for i in range(12)]
    _, cfp = extract_cf(wall_file("withp.xy", withp, "x y z p wallShearStress_0 wallShearStress_1 wallShearStress_2"))
    check("extract_cf locates wallShearStress BY HEADER (p column inserted)", np.allclose(cfp, cf), cfp[:3])

    # SLOPED wall y = x (45 deg): t_hat = (1,1)/sqrt(2), wSS = (-a,-a), a = 0.005
    # Cf = -2*(-a/sqrt2 - a/sqrt2)/1 = 4a/sqrt2 = 2*sqrt(2)*a
    a = 0.005
    slope = [[0.1 * i, 0.1 * i, 0.0, -a, -a, 0.0] for i in range(12)]
    _, cfs = extract_cf(wall_file("slope.xy", slope, "x y z wallShearStress_0 wallShearStress_1 wallShearStress_2"))
    want = 2.0 * np.sqrt(2.0) * a
    check("extract_cf 45deg wall: tangent projection -> 2*sqrt(2)*a",
          np.allclose(cfs[2:-2], want, rtol=1e-9), (cfs[5], want))

    # ---------------------------------------------------------------- extract_cp: IDENTITY sign, p_ref datum
    # Cp = 2*(p - p_ref)/Ubar^2 ; p = 0.5, p_ref = 0, Ubar = 1 -> 1.0  (NO minus: unlike Cf)
    prows = [[0.1 * i, 0.0, 0.0, 0.5] for i in range(12)]
    f_p = wall_file("p.xy", prows, "x y z p")
    _, cp = extract_cp(f_p, Ubar=1.0)
    check("extract_cp identity sign: p=+0.5 -> Cp=+1.0", np.allclose(cp, 1.0), cp[:3])
    _, cpr = extract_cp(f_p, Ubar=1.0, p_ref=0.25)
    check("extract_cp p_ref datum: (0.5-0.25)*2 -> 0.5", np.allclose(cpr, 0.5), cpr[:3])
    _, cpu = extract_cp(f_p, Ubar=2.0)
    check("extract_cp normalization: Ubar=2 -> Cp/4", np.allclose(cpu, 0.25), cpu[:3])
    nrows = [[0.1 * i, 0.0, 0.0, -0.5] for i in range(12)]
    _, cpn = extract_cp(wall_file("pneg.xy", nrows, "x y z p"))
    check("extract_cp keeps a negative p negative (no sign flip added)", np.allclose(cpn, -1.0), cpn[:3])

    # ---------------------------------------------------------------- main_reattachment: the PRIMARY bubble
    # A small positive blip on the lee slope precedes the deep bubble. "First neg->pos crossing" would
    # answer ~1.667; the PRIMARY-bubble rule must walk from the GLOBAL minimum (x=3) and answer 6.5.
    xb = np.array([0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0])
    cfb = np.array([0.01, -0.002, 0.001, -0.05, -0.04, -0.02, -0.01, 0.01, 0.02])
    xr = main_reattachment(xb, cfb)
    check("main_reattachment ignores the early lee-slope blip (-> 6.5, not 1.667)", near(xr, 6.5), xr)

    # linear interpolation is exact: crossing midway between x=6 (-0.01) and x=7 (+0.01)
    check("main_reattachment interpolates linearly to the zero crossing", near(xr, 6.5, 1e-12), xr)

    # order-independence: the routine sorts by x itself
    o = np.argsort(-xb)
    check("main_reattachment is order-independent (sorts by x)", near(main_reattachment(xb[o], cfb[o]), 6.5))

    # never reattaches downstream of the deepest point -> None
    cfn = np.array([0.01, -0.002, 0.001, -0.05, -0.04, -0.02, -0.01, -0.005, -0.002])
    check("main_reattachment returns None when it never reattaches", main_reattachment(xb, cfn) is None)
    # no reversed flow at all -> None
    check("main_reattachment returns None with no negative Cf",
          main_reattachment(xb, np.full_like(xb, 0.01)) is None)

    # ---------------------------------------------------------------- all_crossings: every crossing, audited
    cr = all_crossings(xb, cfb)
    check("all_crossings finds all 4 crossings", len(cr) == 4, cr)
    check("all_crossings directions alternate pos->neg, neg->pos, pos->neg, neg->pos",
          [d for _, d in cr] == ["pos->neg", "neg->pos", "pos->neg", "neg->pos"], cr)
    check("all_crossings last crossing is the reattachment at 6.5", near(cr[-1][0], 6.5), cr[-1])

    # ---------------------------------------------------------------- reattachment_series: one x_r per sampled time
    # A6.1's sampler layout, postProcessing/<sampler>/<time>/<patch>.xy: the bubble ends at 4.5 then 6.5 (wSS_x =
    # -Cf/2 on a flat wall); a p sample of the same patch is not read; a time with no reattachment is left out.
    case = os.path.join(td, "rs_case")
    def sample(t, name, rows, header):
        os.makedirs(os.path.join(case, "postProcessing", "sampleCf", t), exist_ok=True)
        with open(os.path.join(case, "postProcessing", "sampleCf", t, name), "w") as f:
            f.write("# " + header + "\n" + "".join(" ".join("%.10g" % v for v in r) + "\n" for r in rows))
    wss = "x y z wallShearStress_0 wallShearStress_1 wallShearStress_2"
    for t, xr0 in (("100", 4.5), ("200", 6.5)):
        sample(t, "bottomWall.xy", [[0.5 * i, 0, 0, -0.5 * (0.01 if 0.5 * i >= xr0 else -0.01 * (1 + i)), 0, 0]
                                    for i in range(20)], wss)
    sample("300", "bottomWall.xy", [[0.5 * i, 0, 0, 0.005, 0, 0] for i in range(20)], wss)    # reversed everywhere
    sample("400", "bottomWall.xy", [[0.5 * i, 0, 0, -0.5 * (0.01 if 0.5 * i >= 6.5 else -0.01 * (1 + i)), 0, 0]
                                    for i in range(1, 20)] + [[0, -0.1 * k, 0, 0.5, 0.3, 0] for k in range(6)], wss)
    os.makedirs(os.path.join(case, "postProcessing", "sampleP", "200"))
    with open(os.path.join(case, "postProcessing", "sampleP", "200", "bottomWall.xy"), "w") as f:
        f.write("# x y z p\n0 0 0 1\n1 0 0 2\n")
    rs_out, rs, rs_skip = reattachment_series(case, "bottomWall")
    check("reattachment_series: one x_r per sampled time, in time order",
          [t for t, _ in rs] == [100.0, 200.0, 400.0] and rs_out.endswith("reattachment_bottomWall.dat"), rs)
    check("reattachment_series: x_r is main_reattachment of each sample (4.25..4.5, 6.25..6.5)",
          4.25 <= rs[0][1] <= 4.5 and 6.25 <= rs[1][1] <= 6.5, rs)
    check("reattachment_series: a step's riser (six points at one x, deeply 'reversed') is not the bubble",
          6.25 <= rs[2][1] <= 6.5, rs)
    check("reattachment_series: a time with no reattachment is left out and listed", rs_skip == [300.0], rs_skip)
    with open(rs_out) as f:
        check("reattachment_series writes a `# time x_r` table", f.readline().strip() == "# time x_r")

    # ---------------------------------------------------------------- qoicheck: Cf is STRICT
    xg = np.linspace(0, 9, 40)
    good = 0.02 * np.sin(xg * 0.7) - 0.004          # both signs, smooth, O(1e-2)
    ok, why = qoicheck(xg, good, "Cf")
    check("qoicheck PASSes a smooth two-signed Cf", ok, why)

    ok, why = qoicheck(xg, np.abs(good) + 0.001, "Cf")
    check("qoicheck FAILs a single-signed Cf", (not ok) and any("single-signed" in r for r in why), why)

    saw = 0.01 * ((-1.0) ** np.arange(len(xg)))      # alternating => every interior point an extremum
    ok, why = qoicheck(xg, saw, "Cf")
    check("qoicheck FAILs a sawtooth Cf", (not ok) and any("NOT SMOOTH" in r for r in why), why)

    ok, why = qoicheck(xg, np.full_like(xg, 0.01), "Cf")
    check("qoicheck FAILs a constant (degenerate) curve",
          (not ok) and any("constant" in r for r in why), why)

    ok, why = qoicheck(xg, good * 1000.0, "Cf")
    check("qoicheck FAILs Cf outside the 1e-4..1 band", (not ok) and any("band" in r for r in why), why)

    ok, why = qoicheck(np.arange(5.0), np.arange(5.0) * 0.01, "Cf")
    check("qoicheck FAILs with too few finite points", (not ok) and any("too few" in r for r in why), why)

    # NON-Cf: same degeneracy net, but NO forced sign and advisory-only band (ok stays True)
    ok, why = qoicheck(xg, np.abs(good) + 0.001, "Cp")
    check("qoicheck does NOT force a sign structure on Cp (ok=True)", ok, why)
    ok, why = qoicheck(xg, good * 1e5, "Cp")
    check("qoicheck flags an implausible Cp magnitude as ADVISORY (ok stays True)",
          ok and any("implausibly large" in r for r in why), why)
    ok, why = qoicheck(xg, np.full_like(xg, 2.0), "Cp")
    check("qoicheck still FAILs a degenerate Cp (degeneracy is universal)", not ok, why)

    # ---------------------------------------------------------------- derive_cf_from_meanfield (the derived path)
    # Flat wall, LINEAR profile U = g*y with g = 2.0; row 0 is solid (U=V=0) so the wall is found at row 1.
    # nu = Ubar*h/Re = 1*1/100 = 0.01 ;  Cf = 2*nu*(dU_t/dn)/Ubar^2 = 2*0.01*2.0/1 = 0.04
    g_true, Re, nu = 2.0, 100.0, 0.01
    nxg, nyg = 6, 8
    yax = np.arange(nyg) * 0.1
    xax = np.arange(nxg) * 0.1
    lines = []
    for iy in range(nyg):                            # x-FAST ordering (x varies fastest)
        for ix in range(nxg):
            U = 0.0 if iy == 0 else g_true * yax[iy]
            lines.append([xax[ix], yax[iy], U, 0.0])
    f_mf = os.path.join(td, "mean.dat")
    np.savetxt(f_mf, np.array(lines))
    xm, cfm = derive_cf_from_meanfield(f_mf, Re=Re, Ubar=1.0, h=1.0, n_pts=4)
    fin = np.isfinite(cfm)
    check("derive_cf_from_meanfield: linear profile g=2, nu=0.01 -> Cf=0.04",
          fin.any() and np.allclose(cfm[fin], 2.0 * nu * g_true, rtol=1e-9), cfm)
    check("derive_cf_from_meanfield returns the x axis", np.allclose(xm, xax), xm)

    # ---------------------------------------------------------------- refuses to guess a column
    check("extract_reynolds refuses an unverified component instead of guessing",
          raises(lambda: extract_reynolds(f_mf, 0.2, component="uv")))
    check("derive_cp_from_meanfield refuses without an explicit p_col",
          raises(lambda: derive_cp_from_meanfield(f_mf, Ubar=1.0)))

    # ---------------------------------------------------------------- declared convention + series
    c1 = os.path.join(td, "a.csv")
    c2 = os.path.join(td, "b.csv")
    c3 = os.path.join(td, "c.csv")
    write_series_csv(c1, xg, good, "Cf", "0.5*Ubar^2", "x/h", origin="crest", sign="attached+", source="RANS", Re=5600)
    write_series_csv(c2, xg, good * 1.05, "Cf", "0.5*Ubar^2", "x/h", origin="crest", sign="attached+", source="LES", Re=5600)
    write_series_csv(c3, xg, good, "Cf", "Ubar^2", "x/h", origin="crest", sign="attached+", source="RANS", Re=5600)
    conv = read_convention(c1)
    check("read_convention parses the declared header",
          conv.get("quantity") == "Cf" and conv.get("normalization") == "0.5*Ubar^2" and conv.get("Re") == "5600", conv)
    ok, why = seriescheck([c1, c2])
    check("seriescheck PASSes two curves sharing the convention (source MAY differ)", ok, why)
    ok, why = seriescheck([c1, c3])
    check("seriescheck FAILs on a normalization mismatch", not ok, why)
    bare = os.path.join(td, "bare.csv")
    np.savetxt(bare, np.c_[xg, good], delimiter=",")
    ok, why = seriescheck([c1, bare])
    check("seriescheck FAILs a curve with no declared header", not ok, why)

    # ---------------------------------------------------------------- a published wall table (the KKW layout)
    # `%` comments (a prose line with 3 words, the paper title naming another Re), the column-name line, a dashes
    # line, comma rows. The numbers must come back exactly as shipped, each column found by its name.
    import contextlib, io
    xk = np.linspace(0.0, 9.0, 10)
    cfk = np.array([0.006, 0.002, -0.004, -0.006, -0.003, -0.001, 0.001, 0.003, 0.005, 0.006])
    cpk = -0.4 + 0.01 * xk

    def table(name, cols, data):
        q = os.path.join(td, name)
        with open(q, "w") as f:
            f.write("% Direct numerical simulation of flow over periodic hills up to Re_H=10595,\n"
                    "% Reynolds number: Re_H=u_b H / nu = 5600\n% Location:  Bottom wall\n%\n"
                    "%            " + "                  ".join(cols) + " \n% " + "-" * 40 + "\n")
            for r in zip(*data):
                f.write("  " + ",   ".join("%.7e" % v for v in r) + "\n")
        return q
    kkw = table("kkw_cf_cp_bottom.dat", ("x/H", "c_f", "c_p"), (xk, cfk, cpk))
    xw, yw, coord, _ = read_wall_table(kkw, "Cf")
    check("read_wall_table reads c_f BY NAME from a `%` table, as shipped",
          np.allclose(xw, xk) and np.allclose(yw, cfk) and coord == "x/H", yw[:3])
    check("read_wall_table reads c_p BY NAME", np.allclose(read_wall_table(kkw, "Cp")[1], cpk))
    swapped = table("swapped.dat", ("x/H", "c_p", "c_f"), (xk, cpk, cfk))
    check("read_wall_table finds c_f by name when the columns are reordered",
          np.allclose(read_wall_table(swapped, "Cf")[1], cfk))
    html = os.path.join(td, "landing.dat")
    with open(html, "w") as f:
        f.write("<!DOCTYPE html>\n<html><body>dataset landing page</body></html>\n")
    check("read_wall_table refuses an HTML page saved as the table", raises(lambda: read_wall_table(html, "Cf")))
    check("read_wall_table refuses a quantity the table has no column for",
          raises(lambda: read_wall_table(kkw, "U")))

    def cli(*a):
        with contextlib.redirect_stdout(io.StringIO()):
            return main(["postprocess_lib.py"] + [str(v) for v in a])
    ref_csv, mod_csv = os.path.join(td, "kkw_ref.csv"), os.path.join(td, "model_cf.csv")
    check("wall_table refuses a table whose header states another Re, writing nothing",
          cli("wall_table", kkw, "Cf", 10595, ref_csv) == 1 and not os.path.exists(ref_csv))
    cli("wall_table", kkw, "Cf", 5600, ref_csv)
    sep = table("sep.dat", ("x/H", "c_f", "c_p"), (xk, cfk, cpk))
    with open(sep) as f:
        body = f.read().replace("nu = 5600", "nu = 5,600")
    with open(sep, "w") as f:
        f.write(body)
    check("wall_table reads a Reynolds number written 5,600 as 5600",
          cli("wall_table", sep, "Cf", 5600, os.path.join(td, "sep.csv")) == 0)
    cli("extract_cf", f_flat, 1.0, mod_csv, 1.0)
    ok, why = seriescheck([mod_csv, ref_csv], "Cf")
    check("a wall_table reference and an extract_cf model curve given H form one series", ok, why)
    raw_csv = os.path.join(td, "model_cf_m.csv")
    cli("extract_cf", f_flat, 1.0, raw_csv)
    with open(raw_csv) as f:
        raw_hdr = f.readline()
    check("extract_cf without H declares the sample's x, never x/H, and seriescheck will not join it to an x/H "
          "reference", "coordinate=x;" in raw_hdr and not seriescheck([raw_csv, ref_csv], "Cf")[0], raw_hdr)
    check("extract_cf refuses an H that is not a positive length",
          cli("extract_cf", f_flat, 1.0, os.path.join(td, "bad.csv"), 0) == 2)
    step_xy, step_csv = os.path.join(td, "step.xy"), os.path.join(td, "step_cf.csv")
    with open(step_xy, "w") as f:                  # metres: separated up to 0.045 m, attached from 0.05 m
        f.write("# x y z wallShearStress_0 wallShearStress_1 wallShearStress_2\n" + "".join(
            "%g 0 0 %g 0 0\n" % (0.005 * i, 0.005 if i < 10 else -0.005) for i in range(21)))
    out_ = io.StringIO()
    with contextlib.redirect_stdout(out_):
        main(["postprocess_lib.py", "extract_cf", step_xy, "1.0", step_csv, "0.01"])
    import re
    xr_ = re.search(r"reatt=(\S+)", out_.getvalue())
    xc_, yc_ = _read_csv(step_csv)
    check("extract_cf given H prints the reattachment in x/H, as its CSV holds it, not in the sample's metres",
          xr_ is not None and xr_.group(1) != "None" and main_reattachment(xc_, yc_) is not None
          and abs(float(xr_.group(1)) - main_reattachment(xc_, yc_)) < 1e-9 and float(xr_.group(1)) > 1, out_.getvalue())
    check("wall_table's CSV holds the shipped numbers", np.allclose(_read_csv(ref_csv)[1], cfk))

    # ---------------------------------------------------------------- campaign_progress / plot_campaign (by hand)
    # start = the anchor + 3 screen rows (one failed): 4 rows, 1 failed, best 0.7. Generation 0: 0.8, 0.6, a failure.
    # Generation 1: 0.1 is superseded by its re-run (0.55), so 3 rows count (a failure, 0.65, 0.55). Generation 2: two
    # failures, so the best so far stays 0.55. The confirm (fine) and validation rows are left out; a line that is not
    # JSON is reported. Best so far: 0.7, 0.6, 0.55, 0.55; failure rates 1/4, 1/3, 1/3, 1.
    def _r(eid, phase, gen, obj, fid="coarse", **kw):
        return dict({"eval_id": eid, "phase": phase, "generation": gen, "fidelity": fid, "objective": obj,
                     "feasible": obj is not None, "status": "converged" if obj is not None else "failed"}, **kw)
    db_rows = [_r("anchor_nominal", "anchor", None, 1.0), _r("sc0", "screen", None, 0.9), _r("sc1", "screen", None, None),
               _r("sc2", "screen", None, 0.7), _r("g0a", "optimize", 0, 0.8), _r("g0b", "optimize", 0, 0.6),
               _r("g0c", "optimize", 0, None), _r("g1a", "optimize", 1, 0.1), _r("g1b", "optimize", 1, None),
               _r("g1c", "optimize", 1, 0.65), _r("g1a_rerun", "optimize", 1, 0.55, supersedes=["g1a"]),
               _r("g2a", "optimize", 2, None), _r("g2b", "optimize", 2, None), _r("conf", "confirm", None, 0.58, "fine"),
               _r("val", "validation", None, 0.3, "coarse@validation")]
    cols, fids, left, nsup, why = campaign_progress(db_rows)
    check("campaign_progress: start + generations 0..2, rows counted after the superseded one is dropped",
          [(c["generation"], c["n"], c["n_failed"]) for c in cols] == [("start", 4, 1), (0, 3, 1), (1, 3, 1), (2, 2, 2)], cols)
    check("campaign_progress: failure rate per generation 1/4, 1/3, 1/3, 1",
          np.allclose([c["failure_rate"] for c in cols], [0.25, 1 / 3, 1 / 3, 1.0]), cols)
    check("campaign_progress: best so far 0.7, 0.6, 0.55, 0.55 (a superseded 0.1 is never the best)",
          list(fids) == ["coarse"] and fids["coarse"]["best_so_far"] == [0.7, 0.6, 0.55, 0.55]
          and fids["coarse"]["best"] == {"eval_id": "g1a_rerun", "objective": 0.55}, fids)
    check("campaign_progress: confirm and validation rows left out and counted, one superseded, nothing contradicted",
          left == {"confirm": 1, "validation": 1} and nsup == 1 and why == [], (left, nsup, why))
    check("campaign_progress names a feasible row with no objective",
          any("g9" in w for w in campaign_progress([_r("g9", "optimize", 0, None, feasible=True)])[4]))
    import json
    dbp = os.path.join(td, "results_db.jsonl")
    with open(dbp, "w") as f:
        f.write("".join(json.dumps(r) + "\n" for r in db_rows) + "{not json\n")
    try:
        import matplotlib  # noqa: F401  (the plot needs it; the numbers above do not)
        have_mpl = True
    except ImportError:
        have_mpl = False
    if have_mpl:
        png = os.path.join(td, "campaign.png")
        rc = cli("plot_campaign", dbp, png)
        _, summ, (okp, whyp) = plot_campaign(dbp, png)
        check("plot_campaign writes the figure and fails its check on the line that is not JSON",
              rc == 1 and os.path.getsize(png) > 0 and not okp and any("line 16" in w for w in whyp)
              and summ["fidelities"]["coarse"]["best_so_far"] == [0.7, 0.6, 0.55, 0.55], (rc, whyp))
        # a Cp overlay: the manifest's curves declare Cp, so seriescheck requires Cp (not the old default Cf) and no
        # curve gets a reattachment marker, though this Cp crosses zero downstream of its minimum
        cp_m, cp_r = os.path.join(td, "cp_model.csv"), os.path.join(td, "cp_ref.csv")
        write_series_csv(cp_m, xg, good * 20, "Cp", "0.5*Ubar^2", "x/H", source="wall_p_sample")
        write_series_csv(cp_r, xg, good * 21, "Cp", "0.5*Ubar^2", "x/H", source="reference/exp")
        cpman = os.path.join(td, "cp_manifest.json")
        with open(cpman, "w") as f:
            json.dump({"study": "t", "models": {"sa": {"cf_csv": cp_m}}, "reference": {"cf_csv": cp_r, "source": "exp"}}, f)
        _, csum, (cok, cwhy) = plot_comparison(cpman, os.path.join(td, "cp.png"))
        check("plot_comparison defaults to the quantity the manifest's curves declare (Cp) and marks no reattachment",
              cok and all(v["reattach"] is None for v in csum.values()), (cwhy, csum))
        check("plot_comparison given Cf for a Cp series fails seriescheck",
              not plot_comparison(cpman, os.path.join(td, "cp2.png"), "Cf")[2][0])

    if state["fail"]:
        print("\nFAIL selftest: %d of %d postprocess_lib known-answer cases failed"
              % (state["fail"], state["pass"] + state["fail"]))
        return 1
    print("PASS selftest: postprocess_lib agrees with all %d known-answer cases" % (state["pass"],))
    return 0


def _length_arg(argv, i):
    """The optional reference length H at argv[i] (the sample's x is in metres; with H the CSV holds x/H), None when
    absent, False (after saying why) when it is not a positive number."""
    if len(argv) <= i:
        return None
    try:
        H = float(argv[i])
    except ValueError:
        H = 0.0
    if not H > 0:
        print("H must be a positive length (the one the reference normalizes x by), not %r" % argv[i])
        return False
    return H


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    if cmd == "extract_cf":
        Ubar = float(argv[3]) if len(argv) > 3 else 1.0
        x, cf = extract_cf(argv[2], Ubar)
        ok, why = qoicheck(x, cf, "Cf")
        H = None
        if len(argv) > 4:  # optional out.csv -> declared-convention header: the sample's x, or x/H when H is given
            H = _length_arg(argv, 5)
            if H is False:
                return 2
            write_series_csv(argv[4], x / H if H else x, cf, "Cf", "0.5*Ubar^2", "x/H" if H else "x",
                             origin="declare", sign="attached_positive", source="RANS/wallShearStress")
        xs = x / H if H else x             # the printed positions are in the CSV's coordinate
        print("n=%d |Cf|max=%.3e range=[%.3e,%.3e] reatt=%s crossings=%s (in %s) qoicheck=%s %s"
              % (len(cf), np.max(np.abs(cf)), np.nanmin(cf), np.nanmax(cf),
                 main_reattachment(xs, cf), all_crossings(xs, cf), "x/H" if H else "x", "PASS" if ok else "FAIL", why))
    elif cmd == "extract_cp":
        Ubar = float(argv[3]) if len(argv) > 3 else 1.0
        p_ref = float(argv[4]) if len(argv) > 4 else 0.0
        x, cp = extract_cp(argv[2], Ubar, p_ref)
        ok, why = qoicheck(x, cp, "Cp")
        if len(argv) > 5:
            H = _length_arg(argv, 6)
            if H is False:
                return 2
            write_series_csv(argv[5], x / H if H else x, cp, "Cp", "0.5*Ubar^2", "x/H" if H else "x",
                             origin="declare", sign="identity", source="wall_p_sample")
        print("n=%d Cp range=[%.3e,%.3e] qoicheck=%s %s"
              % (len(cp), np.nanmin(cp), np.nanmax(cp), "PASS" if ok else "FAIL", why))
    elif cmd == "derive_cf":
        src, Re, Ubar, out = argv[2], float(argv[3]), float(argv[4]), argv[5]
        x, cf = derive_cf_from_meanfield(src, Re, Ubar)
        write_series_csv(out, x, cf, "Cf", "0.5*Ubar^2", "x/H",
                         origin="declare", sign="attached_positive", source="DNS/LES_meanfield_derived", Re=Re)
        ok, why = qoicheck(x, cf, "Cf")
        print("wrote %s  n=%d reatt=%s qoicheck=%s %s" % (out, len(cf), main_reattachment(x, cf),
                                                          "PASS" if ok else "FAIL", why))
    elif cmd == "wall_table":                    # wall_table <published_file> <Cf|Cp> <Re> <out.csv> [source]
        import os, re
        src, quantity, Re, out = argv[2], argv[3], float(argv[4]), argv[5]
        x, y, coord, hdr = read_wall_table(src, quantity)
        said = [float(n[-1].replace(",", "")) for n in (re.findall(r"\d[\d,]*(?:\.\d+)?(?:[eE][+-]?\d+)?", ln)
                                                         for ln in hdr.splitlines() if "reynolds" in ln.lower()) if n]
        if said and Re not in said:
            print("FAIL  %s states Reynolds number %s, not %g: another Re's table, nothing written"
                  % (src, ", ".join("%g" % r for r in said), Re))
            return 1
        cf_like = quantity.lower().replace("_", "") == "cf"
        write_series_csv(out, x, y, quantity, "0.5*Ubar^2", coord, origin="declare",
                         sign="attached_positive" if cf_like else "identity",
                         source=argv[6] if len(argv) > 6 else "reference/" + os.path.basename(src), Re=Re)
        ok, why = qoicheck(x, y, quantity)
        print("wrote %s  n=%d coordinate=%s%s qoicheck=%s %s"
              % (out, len(y), coord, " reatt=%s" % main_reattachment(x, y) if cf_like else "",
                 "PASS" if ok else "FAIL", why))
        if not said:
            print("WARN  %s states no Reynolds number: confirm Re=%g from its source" % (src, Re))
    elif cmd == "reattach":
        x, cf = _read_csv(argv[2])
        sep = float(argv[3]) if len(argv) > 3 else 0.5
        print("reatt=%s crossings=%s" % (main_reattachment(x, cf, sep), all_crossings(x, cf)))
    elif cmd == "reattach-series":               # reattach-series <case_dir> <patch> [out.dat]
        out, series, skipped = reattachment_series(argv[2], argv[3], argv[4] if len(argv) > 4 else None)
        print("wrote %s  n=%d times %g..%g  last x_r=%.6g%s" % (out, len(series), series[0][0], series[-1][0], series[-1][1],
              "  (no reattachment at t=%s: left out)" % ", ".join("%g" % t for t in skipped) if skipped else ""))
    elif cmd == "sensitivity":
        # sensitivity derive_cf <meanfield> <Re> <Ubar>  -> perturb the near-wall stencil n_pts and report drift
        what = argv[2] if len(argv) > 2 else ""
        if what == "derive_cf":
            src, Re, Ubar = argv[3], float(argv[4]), float(argv[5])
            def _cf(**kw): return derive_cf_from_meanfield(src, Re, Ubar, **kw)
            res = recipe_sensitivity(
                _cf, {"n_pts": 4}, "n_pts", [3, 4, 5, 6, 8],
                {"cf_max_abs": lambda r: float(np.nanmax(np.abs(r[1]))),
                 "reattachment": lambda r: (main_reattachment(r[0], r[1]) if main_reattachment(r[0], r[1]) is not None else float("nan"))})
            mag = res["cf_max_abs"]["max_rel_drift"]; loc = res["reattachment"]["max_rel_drift"]
            mv = "SENSITIVE" if (mag == mag and mag > 0.20) else "stable"
            lv = "SENSITIVE" if (loc == loc and loc > 0.10) else "stable"
            verdict = "STABLE" if (mv == "stable" and lv == "stable") else \
                      ("+".join(t for t in [("MAGNITUDE-SENSITIVE" if mv == "SENSITIVE" else ""),
                                            ("LOCATION-SENSITIVE" if lv == "SENSITIVE" else "")] if t))
            print("RECIPE-SENSITIVITY derive_cf (sweep near-wall stencil n_pts=3..8):")
            print("  |Cf|max     : %s  drift=%.1f%% -> %s" % (
                {k: round(v, 5) for k, v in res["cf_max_abs"]["values"].items()},
                (100 * mag if mag == mag else float("nan")), mv))
            print("  reattachment: %s  drift=%.1f%% -> %s" % (
                {k: (round(v, 3) if v == v else None) for k, v in res["reattachment"]["values"].items()},
                (100 * loc if loc == loc else float("nan")), lv))
            print("  VERDICT: %s  (trust the crossing/reattachment LOCATION; a MAGNITUDE-SENSITIVE |Cf| is "
                  "PROVISIONAL — flag it, do NOT rank models on that magnitude)" % verdict)
            return 0
        print("sensitivity: usage: sensitivity derive_cf <meanfield> <Re> <Ubar>  (perturbs near-wall stencil)")
        return 2
    elif cmd == "qoicheck":
        x, cf = _read_csv(argv[2])
        ok, why = qoicheck(x, cf, argv[3] if len(argv) > 3 else "Cf")
        print("%s %s" % ("PASS" if ok else "FAIL", why))
    elif cmd == "seriescheck":
        quantity, csvs = argv[2], argv[3:]
        ok, why = seriescheck(csvs, quantity)
        print("%s  quantity=%s n_curves=%d  %s" % ("PASS" if ok else "FAIL", quantity, len(csvs), why))
        return 0 if ok else 1
    elif cmd == "magnitude":
        verdict, notes = magnitude_advisory(argv[2:])
        print("%s  n_curves=%d  %s" % (verdict, len(argv[2:]), notes))
        # SIBLING_OUTLIER = bad data (hard fail, exit 1); REF_MAGNITUDE_DOMINATED = advisory (exit 0, surface it)
        return 1 if verdict == "SIBLING_OUTLIER" else 0
    elif cmd == "plot_comparison":              # plot_comparison <manifest.json> [out.png] [Cf|Cp]
        out = argv[3] if len(argv) > 3 and argv[3] else None
        outp, summary, (ok, why) = plot_comparison(argv[2], out, argv[4] if len(argv) > 4 else None)
        print("wrote %s\n  summary=%s\n  seriescheck=%s %s" % (outp, summary, "PASS" if ok else "FAIL", why))
        return 0 if ok else 1
    elif cmd == "plot_campaign":                # plot_campaign <results_db.jsonl> [out.png]
        outp, summary, (ok, why) = plot_campaign(argv[2], argv[3] if len(argv) > 3 else None)
        print("wrote %s\n  summary=%s\n  dbcheck=%s %s" % (outp, summary, "PASS" if ok else "FAIL", why))
        return 0 if ok else 1
    elif cmd == "plot_profiles":                # plot_profiles <manifest.json> [out.png]
        out = argv[3] if len(argv) > 3 else None
        outp, summary, (ok, why) = plot_profiles(argv[2], out)
        print("wrote %s\n  summary=%s\n  profile-check=%s %s" % (outp, summary, "PASS" if ok else "FLAGS", why))
        return 0 if ok else 1
    elif cmd == "profile":                      # sample_profile <field> <x_station> [col]
        y, v = sample_profile(argv[2], float(argv[3]), int(argv[4]) if len(argv) > 4 else 2)
        print("n=%d  y/h[%.3f,%.3f]  value[%.4f,%.4f]" % (len(y), y.min(), y.max(), np.min(v), np.max(v)))
    elif cmd == "reynolds":                     # extract_reynolds <rms_field> <x_station> [component]
        y, v = extract_reynolds(argv[2], float(argv[3]), argv[4] if len(argv) > 4 else "uu")
        print("n=%d  y/h[%.3f,%.3f]  stress[%.4f,%.4f]" % (len(y), y.min(), y.max(), np.min(v), np.max(v)))
    elif cmd == "forces":                        # forces <forceCoeffs_dir> [coeff=Cd] [tol]
        coeff = argv[3] if len(argv) > 3 else "Cd"
        tol = float(argv[4]) if len(argv) > 4 else 0.02
        t, v = extract_forces(argv[2], coeff)
        s = forces_summary(t, v, tol=tol)
        print("%s=%s  mode=%s  amplitude=%s  converged=%s  n=%d  t[%.4g,%.4g]"
              % (coeff, _fmt(s.get("value")), s.get("mode"), _fmt(s.get("amplitude")),
                 s.get("converged"), s.get("n"), t[0], t[-1]))
        if s.get("detail"): print("  " + str(s["detail"]))
        return 0 if s.get("converged") else 1
    elif cmd == "stationary":                    # stationary <forceCoeffs_dir|series.csv> [coeff_or_col=Cd] [tol]
        arg = argv[2]; sel = argv[3] if len(argv) > 3 else "Cd"; tol = float(argv[4]) if len(argv) > 4 else 0.02
        try:
            t, v = extract_forces(arg, sel)      # a forceCoeffs dir/file
        except Exception:
            t, v = _read_csv(arg)                # or a 2-col time-series CSV (probe / any QoI)
        st = assess_stationarity(t, v, tol=tol)
        print("%s  mean=%s  drift/noise(r_dn)=%s  n_periods=%s  N_eff=%s  rel_unc=%s"
              % (st["verdict"], _fmt(st.get("mean")), _fmt(st.get("r_dn")), _fmt(st.get("n_periods")),
                 _fmt(st.get("N_eff")), _fmt(st.get("rel_unc"))))
        print("  " + str(st.get("report") or st.get("reason") or ""))
        return 0 if st["verdict"].startswith("STATIONARY") else 1
    elif cmd == "selftest":                      # selftest  — known-answer suite, no OpenFOAM, no HPC
        return _selftest()
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

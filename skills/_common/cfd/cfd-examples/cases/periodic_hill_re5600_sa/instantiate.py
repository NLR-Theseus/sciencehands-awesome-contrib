#!/usr/bin/env python3
"""Instantiate the validated periodic-hill Re_H=5600 Spalart-Allmaras template.

    python3 instantiate.py --dest <dir> --resolution fine|coarse
                           [--coeff Cb1=0.16 --coeff Cs=0.35 ...]
                           [--account A --partition P --ntasks N] [--force]
    python3 instantiate.py --selftest

Stdlib only. What it does, in order:
  1. validates every --coeff BEFORE touching the filesystem: the name must be one of
     the eight RUNTIME-READ OpenFOAM-10 SpalartAllmaras coefficients
     (kappa, sigmaNut, Cb1, Cb2, Cv1, Cw2, Cw3, Cs); Cw1 is REFUSED because OF-10
     derives it (Cb1/kappa^2 + (1+Cb2)/sigmaNut) and an entry would be a silent no-op;
  2. copies system/, 0/, constant/, scripts/, reference/ into --dest;
  3. installs system/blockMeshDict from the chosen resolution (fine 200x100 = 20000
     cells, coarse 140x70 = 9800 cells) and removes the other variant;
  4. rewrites the matching lines of constant/momentumTransport SpalartAllmarasCoeffs
     for each --coeff (a value may also be an @@NAME@@ token so the result can be a
     substitution base case for cfd-campaign-lib.stage_generation);
  5. keeps system/decomposeParDict numberOfSubdomains equal to --ntasks;
  6. fills @@ACCOUNT@@ @@PARTITION@@ @@NTASKS@@ @@CASE@@ in scripts/run_slurm.sh and
     writes it as <dest>/run_slurm.sh (account/partition left as placeholders, with a
     warning, when not given -- resolve them from the ACTIVE site, never assume);
  7. writes <dest>/PROVENANCE.json {template, resolution, coefficients, source_commit,
     created, ...}.
"""
import argparse
import json
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE_NAME = "periodic_hill_re5600_sa"
TEMPLATE_VERSION = "1.0.0"

# Provenance of the validated case this template was lifted from: a record only, nothing is fetched from it.
SOURCE = {
    "repo": "rabipathak9/sciencehands-cfd-demo",
    "branch": "sciencehands/issue-208-build-brand-periodic",
    "commit": "0d105429c1d5f11753e912de5ba9f88c4f13b3c1",
    "path": "cases/pehill_issue208_sa_calib",
    "jobs": {"fine": 21023317, "coarse": 21023449},
}

RESOLUTIONS = {
    "fine":   {"blockMeshDict": "system/blockMeshDict.fine",   "cells": 20000, "nx": 200, "ny": 100,
               "validated_job": 21023317, "validated_wall_time_s": 142},
    "coarse": {"blockMeshDict": "system/blockMeshDict.coarse", "cells": 9800,  "nx": 140, "ny": 70,
               "validated_job": 21023449, "validated_wall_time_s": 72},
}

# OpenFOAM-10 SpalartAllmaras runtime-read coefficients and their compiled defaults.
SA_DEFAULTS = {
    "kappa": 0.41, "sigmaNut": 0.66666, "Cb1": 0.1355, "Cb2": 0.622,
    "Cv1": 7.1, "Cw2": 0.3, "Cw3": 2.0, "Cs": 0.3,
}
DERIVED = {
    "Cw1": "Cw1 is DERIVED by OpenFOAM-10 as Cb1/kappa^2 + (1+Cb2)/sigmaNut; "
           "an entry in SpalartAllmarasCoeffs would be a silent no-op",
}
COPY_DIRS = ("system", "0", "constant", "scripts", "reference")
TOKEN_RE = re.compile(r"^@@[A-Za-z_][A-Za-z0-9_]*@@$")


class InstantiateError(Exception):
    pass


# ----------------------------------------------------------------------------- coefficients
def parse_coeffs(items):
    """NAME=VALUE list -> {name: float | '@@TOKEN@@'}; refuses unknown names and Cw1."""
    out = {}
    for item in items or []:
        if "=" not in item:
            raise InstantiateError(f"--coeff expects NAME=VALUE, got {item!r}")
        name, _, raw = item.partition("=")
        name, raw = name.strip(), raw.strip()
        if name in DERIVED:
            raise InstantiateError(f"refusing coefficient {name!r}: {DERIVED[name]}")
        if name not in SA_DEFAULTS:
            raise InstantiateError(
                f"unknown SpalartAllmaras coefficient {name!r}; runtime-read names are "
                f"{sorted(SA_DEFAULTS)} (note: the 7th free coefficient is 'Cs', not 'Ck')")
        if name in out:
            raise InstantiateError(f"coefficient {name!r} given twice")
        if TOKEN_RE.match(raw):
            out[name] = raw
            continue
        try:
            val = float(raw)
        except ValueError:
            raise InstantiateError(f"coefficient {name!r}: {raw!r} is neither a number nor an @@TOKEN@@")
        if val != val or val in (float("inf"), float("-inf")):
            raise InstantiateError(f"coefficient {name!r}: non-finite value {raw!r}")
        out[name] = val
    return out


def fmt_value(v):
    return v if isinstance(v, str) else f"{v:.10g}"


def rewrite_coeffs(text, overrides):
    """Rewrite entries inside the SpalartAllmarasCoeffs block; return (text, effective)."""
    m = re.search(r"SpalartAllmarasCoeffs\s*\{(.*?)\n[ \t]*\}", text, re.S)
    if not m:
        raise InstantiateError("SpalartAllmarasCoeffs block not found in constant/momentumTransport")
    block = m.group(1)
    if re.search(r"^[ \t]*Cw1\s", block, re.M):
        raise InstantiateError("template momentumTransport carries a Cw1 entry; Cw1 must not appear")
    for name, val in overrides.items():
        pat = re.compile(r"^([ \t]*)" + re.escape(name) + r"([ \t]+)[^;\n]+;", re.M)
        block, n = pat.subn(lambda mm, name=name, val=val: f"{mm.group(1)}{name}{mm.group(2)}{fmt_value(val)};", block)
        if n != 1:
            raise InstantiateError(f"expected exactly one {name!r} entry in SpalartAllmarasCoeffs, found {n}")
    effective = {}
    for mm in re.finditer(r"^[ \t]*([A-Za-z_]\w*)[ \t]+([^;\n]+);", block, re.M):
        k, v = mm.group(1), mm.group(2).strip()
        try:
            effective[k] = float(v)
        except ValueError:
            effective[k] = v  # an @@TOKEN@@ left for a later substitution
    missing = set(SA_DEFAULTS) - set(effective)
    if missing:
        raise InstantiateError(f"SpalartAllmarasCoeffs block is missing {sorted(missing)}")
    return text[:m.start(1)] + block + text[m.end(1):], effective


# ----------------------------------------------------------------------------- placeholders
def fill_placeholders(text, mapping):
    for k, v in mapping.items():
        if v is not None:
            text = text.replace(f"@@{k}@@", str(v))
    return text


def leftover_tokens(text):
    return sorted(set(re.findall(r"@@([A-Za-z_][A-Za-z0-9_]*)@@", text)))


def set_ntasks(decompose_text, n):
    new, k = re.subn(r"^(numberOfSubdomains\s+)\d+;", lambda mm: f"{mm.group(1)}{n};", decompose_text, flags=re.M)
    if k != 1:
        raise InstantiateError(f"expected one numberOfSubdomains entry in decomposeParDict, found {k}")
    return new


# ----------------------------------------------------------------------------- main action
def instantiate(dest, resolution, coeffs=None, account=None, partition=None, ntasks=4,
                force=False, quiet=False):
    if resolution not in RESOLUTIONS:
        raise InstantiateError(f"resolution must be one of {sorted(RESOLUTIONS)}, got {resolution!r}")
    if not isinstance(ntasks, int) or ntasks < 1:
        raise InstantiateError(f"--ntasks must be a positive integer, got {ntasks!r}")
    overrides = dict(coeffs or {})          # already validated by parse_coeffs for CLI use
    for name in overrides:                  # validate again for programmatic callers
        if name in DERIVED:
            raise InstantiateError(f"refusing coefficient {name!r}: {DERIVED[name]}")
        if name not in SA_DEFAULTS:
            raise InstantiateError(f"unknown SpalartAllmaras coefficient {name!r}")

    for d in COPY_DIRS:
        if not (HERE / d).is_dir():
            raise InstantiateError(f"template is incomplete: missing {HERE / d}")
    res = RESOLUTIONS[resolution]
    if not (HERE / res["blockMeshDict"]).is_file():
        raise InstantiateError(f"template is incomplete: missing {HERE / res['blockMeshDict']}")

    dest = Path(dest).expanduser().resolve()
    if dest == HERE or HERE in dest.parents:
        raise InstantiateError("refusing to instantiate inside the template directory itself")
    if dest.exists() and any(dest.iterdir()) and not force:
        raise InstantiateError(f"destination {dest} exists and is not empty (use --force to overwrite)")
    if dest.is_dir():
        # --force overwrites the template's files, never a previous RUN: run_slurm.sh builds the mesh only when
        # constant/polyMesh is absent and controlDict starts from the latest time, so an old mesh or old results
        # would silently run this instance at another resolution or from another case's fields.
        def _is_time(n):
            try: return float(n) != 0
            except ValueError: return False
        old = [str(p.relative_to(dest)) for p in
               [dest / "constant" / "polyMesh", *sorted(dest.glob("processor*")),
                *sorted(q for q in dest.iterdir() if q.is_dir() and _is_time(q.name))] if p.exists()]
        if old:
            raise InstantiateError(f"destination {dest} holds a previous run ({', '.join(old[:5])}): instantiate "
                                   "into a fresh directory -- --force never overwrites a mesh or results")
    dest.mkdir(parents=True, exist_ok=True)

    # 2. copy the template
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")
    for d in COPY_DIRS:
        shutil.copytree(HERE / d, dest / d, ignore=ignore, dirs_exist_ok=True)

    # 3. pick the mesh
    shutil.copyfile(HERE / res["blockMeshDict"], dest / "system" / "blockMeshDict")
    for other in RESOLUTIONS.values():
        p = dest / other["blockMeshDict"]
        if p.exists():
            p.unlink()

    # 4. coefficients
    mt = dest / "constant" / "momentumTransport"
    new_text, effective = rewrite_coeffs(mt.read_text(), overrides)
    mt.write_text(new_text)

    # 5. decomposition
    dp = dest / "system" / "decomposeParDict"
    dp.write_text(set_ntasks(dp.read_text(), ntasks))

    # 6. slurm script
    run_tpl = dest / "scripts" / "run_slurm.sh"
    script = fill_placeholders(run_tpl.read_text(),
                               {"ACCOUNT": account, "PARTITION": partition,
                                "NTASKS": ntasks, "CASE": str(dest)})
    left = leftover_tokens(script)
    hard = [t for t in left if t not in ("ACCOUNT", "PARTITION")]
    if hard:
        raise InstantiateError(f"unfilled placeholders in run_slurm.sh: {hard}")
    run_out = dest / "run_slurm.sh"
    run_out.write_text(script)
    run_out.chmod(run_out.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
    run_tpl.unlink()
    if left and not quiet:
        print(f"WARNING: run_slurm.sh still contains @@{'@@ / @@'.join(left)}@@ -- fill from the ACTIVE "
              "site (hpc_user_info) before sbatch", file=sys.stderr)

    # 7. provenance
    prov = {
        "template": {"name": TEMPLATE_NAME, "version": TEMPLATE_VERSION, "path": str(HERE)},
        "resolution": resolution,
        "mesh": {"cells": res["cells"], "nx": res["nx"], "ny": res["ny"],
                 "validated_job": res["validated_job"],
                 "validated_wall_time_s": res["validated_wall_time_s"], "validated_ranks": 4},
        "coefficients": effective,
        "coefficient_overrides": overrides,
        "coefficients_note": "OpenFOAM-10 SpalartAllmaras runtime-read entries; Cw1 is derived, never set",
        "slurm": {"account": account, "partition": partition, "ntasks": ntasks,
                  "script": str(run_out)},
        "source_commit": SOURCE["commit"],
        "source": SOURCE,
        "created": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "stock_sa_expected": {
            "cf_rmse_vs_kkw_dns": {"fine": 2.769225e-3, "coarse": 2.736402e-3},
            "reattachment_x_over_H_cf0": {"fine": 7.77, "coarse": 7.76, "dns": "5.04 +/- 0.09"},
            "separation_x_over_H_cf0": {"fine": 0.223, "coarse": 0.239, "dns": 0.17},
            "note": "stock coefficients only; re-fetch the DNS reference, these are fixtures not answer keys",
        },
    }
    (dest / "PROVENANCE.json").write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n")
    if not quiet:
        print(f"instantiated {TEMPLATE_NAME} [{resolution}, {res['cells']} cells] -> {dest}")
        if overrides:
            print("  coefficient overrides: " + ", ".join(f"{k}={fmt_value(v)}" for k, v in overrides.items()))
    return prov


# ----------------------------------------------------------------------------- selftest
def selftest():
    checks = 0

    def ok(cond, msg):
        nonlocal checks
        if not cond:
            raise AssertionError("SELFTEST FAIL: " + msg)
        checks += 1

    def expect_refusal(fn, needle):
        try:
            fn()
        except InstantiateError as e:
            ok(needle in str(e), f"refusal message should mention {needle!r}: {e}")
            return
        raise AssertionError(f"SELFTEST FAIL: expected refusal mentioning {needle!r}")

    with tempfile.TemporaryDirectory(prefix="pehill_selftest_") as tmp:
        tmp = Path(tmp)

        # --- coarse, one override, full slurm header
        d1 = tmp / "coarse_cb1"
        prov = instantiate(d1, "coarse", parse_coeffs(["Cb1=0.16"]),
                           account="testacct", partition="testpart", ntasks=4, quiet=True)
        for rel in ("system/blockMeshDict", "system/controlDict", "system/fvSchemes", "system/fvSolution",
                    "system/decomposeParDict", "system/fvConstraints", "0/U", "0/p", "0/nut", "0/nuTilda",
                    "constant/momentumTransport", "constant/physicalProperties",
                    "scripts/hill_geom.py", "scripts/gen_blockmesh.py",
                    "reference/KKW_DNS_Re5600_cf.md", "run_slurm.sh", "PROVENANCE.json"):
            ok((d1 / rel).is_file(), f"missing {rel}")
        ok(not (d1 / "system/blockMeshDict.fine").exists() and not (d1 / "system/blockMeshDict.coarse").exists(),
           "resolution variants should not remain in the instance")
        ok(not (d1 / "scripts/run_slurm.sh").exists(), "unfilled run_slurm.sh template should be removed")
        bm = (d1 / "system/blockMeshDict").read_text()
        ok("(140 70 1)" in bm and "165.3850" in bm, "coarse blockMeshDict not selected")
        mt = (d1 / "constant/momentumTransport").read_text()
        ok(re.search(r"^\s*Cb1\s+0\.16;", mt, re.M) is not None, "Cb1 override not written")
        ok(re.search(r"^\s*Cb2\s+0\.622;", mt, re.M) is not None, "Cb2 default disturbed")
        ok(re.search(r"^\s*Cs\s+0\.3;", mt, re.M) is not None, "Cs default disturbed")
        ok(re.search(r"^\s*Cw1\s", mt, re.M) is None, "Cw1 must not appear")
        ok("model           SpalartAllmaras;" in mt, "model line disturbed")
        rs = (d1 / "run_slurm.sh").read_text()
        ok("@@" not in rs, "placeholders left in run_slurm.sh")
        ok("--account=testacct" in rs and "--partition=testpart" in rs and "--ntasks=4" in rs, "slurm header not filled")
        ok(f'cd "{d1}"' in rs and "mpirun -np 4 simpleFoam -parallel" in rs, "case path / np not filled")
        ok(os.access(d1 / "run_slurm.sh", os.X_OK), "run_slurm.sh not executable")
        ok("numberOfSubdomains 4;" in (d1 / "system/decomposeParDict").read_text(), "decomposeParDict ntasks")
        pj = json.loads((d1 / "PROVENANCE.json").read_text())
        for key in ("template", "resolution", "coefficients", "source_commit", "created"):
            ok(key in pj, f"PROVENANCE.json missing {key}")
        ok(pj["resolution"] == "coarse" and pj["coefficients"]["Cb1"] == 0.16
           and pj["coefficients"]["Cb2"] == 0.622 and "Cw1" not in pj["coefficients"], "PROVENANCE coefficients")
        ok(pj["source_commit"] == SOURCE["commit"] and pj["template"]["name"] == TEMPLATE_NAME, "PROVENANCE source")
        datetime.fromisoformat(pj["created"]); checks += 1
        ok(prov == pj, "returned provenance differs from the written file")

        # --- fine, no overrides, 8 ranks, no account/partition (placeholders kept, warned)
        d2 = tmp / "fine_stock"
        instantiate(d2, "fine", {}, ntasks=8, quiet=True)
        bm2 = (d2 / "system/blockMeshDict").read_text()
        ok("(200 100 1)" in bm2 and "108.4840" in bm2, "fine blockMeshDict not selected")
        mt2 = (d2 / "constant/momentumTransport").read_text()
        for k, v in SA_DEFAULTS.items():
            ok(re.search(r"^\s*" + k + r"\s+" + re.escape(fmt_value(v) if k != "Cw3" else "2.0") + ";", mt2, re.M)
               is not None, f"stock default {k} not intact")
        rs2 = (d2 / "run_slurm.sh").read_text()
        ok(leftover_tokens(rs2) == ["ACCOUNT", "PARTITION"], "only ACCOUNT/PARTITION may remain unfilled")
        ok("mpirun -np 8 simpleFoam" in rs2 and "numberOfSubdomains 8;" in (d2 / "system/decomposeParDict").read_text(),
           "ntasks=8 not propagated")
        pj2 = json.loads((d2 / "PROVENANCE.json").read_text())
        ok(pj2["coefficient_overrides"] == {} and pj2["coefficients"] == SA_DEFAULTS, "stock provenance")

        # --- token form for campaign substitution
        d3 = tmp / "tokens"
        instantiate(d3, "coarse", parse_coeffs(["Cs=@@Cs@@", "Cb1=@@Cb1@@"]), ntasks=4, quiet=True)
        mt3 = (d3 / "constant/momentumTransport").read_text()
        ok(re.search(r"^\s*Cs\s+@@Cs@@;", mt3, re.M) is not None, "token substitution")
        ok(json.loads((d3 / "PROVENANCE.json").read_text())["coefficients"]["Cb1"] == "@@Cb1@@", "token provenance")

        # --- refusals happen BEFORE anything is written
        d4 = tmp / "must_not_exist"
        expect_refusal(lambda: parse_coeffs(["Cw1=3.2"]), "Cw1")
        expect_refusal(lambda: instantiate(d4, "coarse", {"Cw1": 3.2}, quiet=True), "Cw1")
        expect_refusal(lambda: parse_coeffs(["Ck=0.1"]), "Ck")
        expect_refusal(lambda: parse_coeffs(["Cb1=abc"]), "Cb1")
        expect_refusal(lambda: parse_coeffs(["Cb1=0.1", "Cb1=0.2"]), "twice")
        expect_refusal(lambda: instantiate(d4, "medium", {}, quiet=True), "resolution")
        ok(not d4.exists(), "a refused instantiation must not create the destination")
        expect_refusal(lambda: instantiate(d1, "coarse", {}, quiet=True), "not empty")

        # --- --force never overwrites a previous run: its mesh or results would run at another resolution
        (d2 / "constant" / "polyMesh").mkdir(parents=True)
        (d2 / "constant" / "polyMesh" / "points").write_text("()\n")
        expect_refusal(lambda: instantiate(d2, "coarse", {}, force=True, quiet=True), "constant/polyMesh")
        ok("(200 100 1)" in (d2 / "system/blockMeshDict").read_text(), "a refused --force must leave the instance as it was")
        shutil.rmtree(d2 / "constant" / "polyMesh")
        (d2 / "1000").mkdir()
        expect_refusal(lambda: instantiate(d2, "coarse", {}, force=True, quiet=True), "1000")
        (d2 / "1000").rmdir()
        instantiate(d2, "coarse", {}, force=True, quiet=True)
        ok("(140 70 1)" in (d2 / "system/blockMeshDict").read_text(), "--force over an unrun instance re-selects the mesh")

    print(f"SELFTEST PASS ({checks} checks)")
    return 0


# ----------------------------------------------------------------------------- cli
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dest", help="destination case directory (must be empty unless --force)")
    ap.add_argument("--resolution", choices=sorted(RESOLUTIONS), help="fine (20000 cells) or coarse (9800 cells)")
    ap.add_argument("--coeff", action="append", default=[], metavar="NAME=VALUE",
                    help="SpalartAllmaras coefficient override; repeatable; Cw1 is refused (derived)")
    ap.add_argument("--account", help="Slurm account (from the ACTIVE site; left as @@ACCOUNT@@ if omitted)")
    ap.add_argument("--partition", help="Slurm partition (left as @@PARTITION@@ if omitted)")
    ap.add_argument("--ntasks", type=int, default=4, help="MPI ranks = decomposeParDict subdomains (default 4, as validated)")
    ap.add_argument("--force", action="store_true",
                    help="allow a non-empty destination (never one holding a previous run's mesh or results)")
    ap.add_argument("--selftest", action="store_true", help="instantiate into a temp dir and check the result")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()
    if not a.dest or not a.resolution:
        ap.error("--dest and --resolution are required (or use --selftest)")
    try:
        instantiate(a.dest, a.resolution, parse_coeffs(a.coeff), account=a.account,
                    partition=a.partition, ntasks=a.ntasks, force=a.force)
    except InstantiateError as e:
        print(f"instantiate.py: error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

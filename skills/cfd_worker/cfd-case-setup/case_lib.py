#!/usr/bin/env python3
"""Read a case's TOPOLOGY and say what the setup therefore requires.

    python3 case_lib.py topology <case_dir>      # what this mesh requires, and what is missing
    python3 case_lib.py selftest                 # known-answer cases, no OpenFOAM needed

WHY THIS EXISTS
    "Does this domain need a pressure reference?" and "is there anything driving this flow?" are not
    judgements -- they are readable from `constant/polyMesh/boundary`. Deciding them by eye produces two
    failures this system has hit repeatedly:

      * a closed or all-periodic domain run WITHOUT a pressure reference, which FATALs on the pressure
        equation ("Unable to set reference cell for field p") -- cheap, because it fails loudly;
      * a streamwise-periodic domain run WITHOUT a driving force, which does NOT fail. It converges
        beautifully to a flow that never reaches the intended bulk velocity, and every numerical check
        passes. That one is expensive, because the answer looks finished.

    So the topology is read, the requirements follow from it, and the case is checked against them before a
    job is spent.

WHAT IT DOES NOT DO
    It does not choose a solver, a turbulence model or a wall treatment -- those depend on the physics and
    the question, not on the mesh. It reports what the MESH implies and what the case does or does not have.
"""

import os
import re
import sys

# Patch types that can carry flow IN or OUT of the domain. Anything else closes it.
_OPEN = {"patch"}
# Types that are geometric bookkeeping rather than a physical boundary.
_NOMINAL = {"empty", "wedge", "symmetry", "symmetryPlane"}


def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"//[^\n]*", "", text)


def read_boundary(case_dir):
    """[{name, type, nFaces, neighbourPatch, transform, separation}] from constant/polyMesh/boundary.

    Raises when the file is absent: a case whose boundary file cannot be read has no knowable topology, and
    guessing one is how a flat box gets built in place of a validated mesh.
    """
    for rel in ("constant/polyMesh/boundary", "polyMesh/boundary", "constant/polyMesh/boundary.gz"):
        p = os.path.join(case_dir, rel)
        if os.path.isfile(p) and not p.endswith(".gz"):
            txt = _strip_comments(open(p, errors="replace").read())
            break
    else:
        raise FileNotFoundError(
            f"{case_dir}: no constant/polyMesh/boundary — the topology is unknown, so what the setup "
            f"requires is unknown. Stage the mesh before authoring the case.")

    out = []
    # name { ... } blocks inside the outer ( ... ) list
    for m in re.finditer(r"(\w[\w.\-]*)\s*\{([^{}]*)\}", txt):
        name, body = m.group(1), m.group(2)
        def field(key):
            g = re.search(rf"\b{key}\s+([^;]+);", body)
            return g.group(1).strip() if g else None
        t = field("type")
        if t is None:
            continue                                      # not a patch block
        nf = field("nFaces")
        out.append({"name": name, "type": t,
                    "nFaces": int(nf) if nf and nf.isdigit() else None,
                    "neighbourPatch": field("neighbourPatch"),
                    "transform": field("transform") or field("transformType"),
                    "separation": field("separation")})
    return out


def topology_requirements(case_dir):
    """What this mesh REQUIRES of the setup, plus whether the case currently has it.

    Returns {patches, open_patches, cyclic_pairs, closed, needs_pressure_reference, needs_driving_force,
             has_pressure_reference, has_driving_force, problems[]}.
    `problems` is empty when the case satisfies what its own topology requires.
    """
    patches = read_boundary(case_dir)
    open_p = [p["name"] for p in patches if p["type"] in _OPEN]
    cyclic = [p for p in patches if "cyclic" in (p["type"] or "").lower()]
    physical = [p for p in patches if p["type"] not in _NOMINAL]
    closed = not open_p and bool(physical)

    needs_ref = closed
    needs_drive = closed and bool(cyclic)

    # what the case actually has — read, never assumed
    def _read(*rel):
        for r in rel:
            p = os.path.join(case_dir, r)
            if os.path.isfile(p):
                return _strip_comments(open(p, errors="replace").read())
        return ""

    fvsol = _read("system/fvSolution")
    has_ref = bool(re.search(r"\bpRefCell\b", fvsol) and re.search(r"\bpRefValue\b", fvsol))
    drive_txt = _read("system/fvConstraints") + _read("system/fvOptions") + _read("system/fvModels")
    has_drive = bool(re.search(r"meanVelocityForce|pressureGradient|meanPressureGradient", drive_txt))

    problems = []
    if needs_ref and not has_ref:
        problems.append(
            "the domain is CLOSED (no inlet/outlet patch) so the pressure level is undetermined, but "
            "fvSolution declares no pRefCell/pRefValue — the pressure equation will FATAL")
    if needs_drive and not has_drive:
        problems.append(
            "the domain is periodic with no inlet, so NOTHING drives the flow, and no driving constraint is "
            "declared. This does NOT fail: it converges to an under-driven flow that passes every numerical "
            "check while answering the wrong operating point. Declare the driving force and verify the "
            "ACHIEVED bulk velocity against the intended one")
    for c in cyclic:
        if not c["neighbourPatch"]:
            problems.append(f"cyclic patch {c['name']!r} names no neighbourPatch — the pair is not matched")
        if c["transform"] and "translational" in c["transform"].lower() and not c["separation"]:
            problems.append(f"cyclic patch {c['name']!r} is translational but carries no separation vector")

    return {"patches": [p["name"] for p in patches],
            "open_patches": open_p,
            "cyclic_pairs": sorted({c["name"] for c in cyclic}),
            "closed": closed,
            "needs_pressure_reference": needs_ref, "has_pressure_reference": has_ref,
            "needs_driving_force": needs_drive, "has_driving_force": has_drive,
            "problems": problems}


def _selftest():
    import tempfile
    st = {"p": 0, "f": 0}

    def ck(name, cond, detail=None):
        if bool(cond):
            st["p"] += 1
        else:
            st["f"] += 1
            print(f"FAIL  {name}" + ("" if detail is None else f"  --  {detail}"))

    def case(boundary, fvsolution="", fvconstraints=""):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "constant", "polyMesh"))
        os.makedirs(os.path.join(d, "system"))
        open(os.path.join(d, "constant", "polyMesh", "boundary"), "w").write(boundary)
        if fvsolution:
            open(os.path.join(d, "system", "fvSolution"), "w").write(fvsolution)
        if fvconstraints:
            open(os.path.join(d, "system", "fvConstraints"), "w").write(fvconstraints)
        return d

    DUCT = """3
(
    inlet  { type patch; nFaces 100; startFace 0; }
    outlet { type patch; nFaces 100; startFace 100; }
    walls  { type wall;  nFaces 400; startFace 200; }
)
"""
    HILL = """4
    (
    bottomWall { type wall; nFaces 200; startFace 0; }
    topWall    { type wall; nFaces 200; startFace 200; }
    inlet      { type cyclic; nFaces 50; startFace 400; neighbourPatch outlet;
                 transform translational; separation (9 0 0); }
    outlet     { type cyclic; nFaces 50; startFace 450; neighbourPatch inlet;
                 transform translational; separation (-9 0 0); }
)
"""
    CAVITY = """2
(
    movingWall { type wall; nFaces 20; startFace 0; }
    fixedWalls { type wall; nFaces 60; startFace 20; }
)
"""
    PREF = "SIMPLE { pRefCell 0; pRefValue 0; }\n"
    DRIVE = "momentumSource { type meanVelocityForce; Ubar (0.72 0 0); }\n"

    # an open duct requires neither
    r = topology_requirements(case(DUCT))
    ck("an open domain (inlet+outlet) is not closed", r["closed"] is False, r)
    ck("an open domain needs no pressure reference", r["needs_pressure_reference"] is False)
    ck("an open domain needs no driving force", r["needs_driving_force"] is False)
    ck("an open domain with nothing declared has no problems", r["problems"] == [], r["problems"])

    # a lid-driven cavity is closed: reference yes, drive no (a wall drives it)
    r = topology_requirements(case(CAVITY))
    ck("an all-wall domain is closed", r["closed"] is True)
    ck("a closed domain needs a pressure reference", r["needs_pressure_reference"] is True)
    ck("a closed NON-periodic domain needs no driving force", r["needs_driving_force"] is False, r)
    ck("a closed domain with no pRefCell reports the FATAL it will hit",
       any("pRefCell" in p for p in r["problems"]), r["problems"])
    r = topology_requirements(case(CAVITY, fvsolution=PREF))
    ck("declaring pRefCell/pRefValue clears it", r["problems"] == [], r["problems"])

    # the periodic hill: both required
    r = topology_requirements(case(HILL))
    ck("a streamwise-cyclic domain is closed", r["closed"] is True, r)
    ck("it is detected as periodic", r["cyclic_pairs"] == ["inlet", "outlet"], r["cyclic_pairs"])
    ck("it needs BOTH a reference and a driving force",
       r["needs_pressure_reference"] and r["needs_driving_force"], r)
    ck("the under-driven risk is stated as NOT failing loudly",
       any("does NOT fail" in p for p in r["problems"]), r["problems"])
    r = topology_requirements(case(HILL, fvsolution=PREF, fvconstraints=DRIVE))
    ck("declaring both clears every problem", r["problems"] == [], r["problems"])
    ck("the declared driving force is detected", r["has_driving_force"] is True)

    # cyclic hygiene
    BAD = HILL.replace("neighbourPatch outlet;", "").replace("separation (-9 0 0);", "")
    r = topology_requirements(case(BAD, fvsolution=PREF, fvconstraints=DRIVE))
    ck("an unmatched cyclic patch is reported",
       any("neighbourPatch" in p for p in r["problems"]), r["problems"])
    ck("a translational cyclic with no separation vector is reported",
       any("separation" in p for p in r["problems"]), r["problems"])

    # a missing boundary file is refused, not guessed
    try:
        topology_requirements(tempfile.mkdtemp())
        ck("a case with no boundary file is REFUSED, not guessed", False)
    except FileNotFoundError:
        ck("a case with no boundary file is REFUSED, not guessed", True)

    if st["f"]:
        print(f"\nFAIL selftest: {st['f']} of {st['p']+st['f']} cases failed")
        return 1
    print(f"PASS selftest: case_lib agrees with all {st['p']} known-answer cases")
    return 0


def main(argv):
    if len(argv) > 1 and argv[1] == "selftest":
        return _selftest()
    if len(argv) > 2 and argv[1] == "topology":
        import json
        r = topology_requirements(argv[2])
        print(json.dumps(r, indent=1))
        return 1 if r["problems"] else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))

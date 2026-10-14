#!/usr/bin/env python3
"""Refuse a feature definition that exists twice and says two different things.

    python3 check_feature_parity.py            # check this directory's pair
    python3 check_feature_parity.py selftest   # known-answer cases for the checker itself

WHY THIS EXISTS
    The model (`yang_fvOptions_template.foam`) and its diagnostic (`featureCalc.C`) each carry their own copy
    of the feature expressions. A correction was once applied to the diagnostic only, so the instrument
    measured a different quantity than its subject — and because the instrument was the correct one, the
    defect was invisible to the only tool that could have shown it. The feature in question evaluated to a
    constant, which made two of the eight columns identical and five of the forty coefficients unidentifiable.

    The general rule: ANY expression duplicated between a model and its diagnostic will eventually disagree.
    Until they are generated from one source, this check is what makes the disagreement loud.

WHAT IT CHECKS
    1. PARITY   — every `xN` present in both files has a token-identical right-hand side.
    2. COVERAGE — both files define the same set of features (a silently-added feature is a divergence too).
    3. SHAPE    — flags the structural anti-pattern that produced the dead feature: a ratio whose denominator
                  is floored to a positive value AND whose result is then clamped to an upper bound. That pair
                  cannot go below the clamp, so the clamp hides a degenerate feature instead of preventing one.

WHAT IT CANNOT CHECK
    Whether a feature actually VARIES on a real mesh. That needs the mesh: build `featureCalc` and require a
    non-zero std for every feature before any campaign spends compute. Parity is the static half; the
    non-degeneracy probe is the runtime half, and neither substitutes for the other.
"""

import re
import sys
from pathlib import Path

MODEL = "yang_fvOptions_template.foam"
DIAGNOSTIC = "featureCalc.C"

# `volScalarField xN(` — the right-hand side is then read by MATCHING PARENTHESES, not by a regex. A greedy
# regex over the whole file makes the first declaration swallow every later one, which looks like a difference
# in x0 rather than in the feature that actually diverged.
_DECL_START = re.compile(r"volScalarField\s+(x\d+)\s*\(")


def _normalise(rhs: str) -> str:
    """Collapse everything that is not semantically meaningful: whitespace, and nothing else.

    Deliberately NOT normalising names, numbers or parentheses — `1e-12` vs `1e-10` and `lam1 - lam2` vs
    `lam2 - lam1` are exactly the differences this exists to catch.
    """
    return re.sub(r"\s+", "", rhs)


def _balanced(text: str, open_idx: int):
    """Substring inside the parenthesis at `open_idx`, by depth counting. None if unbalanced."""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:i]
    return None


def features(path: Path) -> dict:
    """{feature_name: normalised_rhs} for one file. Last declaration of a name wins."""
    text = path.read_text()
    out = {}
    for m in _DECL_START.finditer(text):
        rhs = _balanced(text, m.end() - 1)
        if rhs is not None:
            out[m.group(1)] = _normalise(rhs)
    return out


def shape_warnings(rhs: str) -> list:
    """Structural anti-patterns in one normalised right-hand side."""
    w = []
    floored = re.search(r"max\((.{0,40}?)-(.{0,40}?),(?:dimensionedScalar\([^)]*\)|[0-9.e+-]+)\)", rhs)
    clamped = rhs.startswith("min(max(") or ("min(" in rhs and "max(" in rhs and rhs.index("min(") < rhs.index("max("))
    if floored and clamped:
        w.append("a difference floored to a positive value INSIDE a clamped expression — the clamp cannot be "
                 "escaped downward, so it hides a degenerate feature instead of preventing one. Prefer a form "
                 "that is naturally bounded by its own inputs.")
    return w


def check(directory=".") -> int:
    d = Path(directory)
    mp, dp = d / MODEL, d / DIAGNOSTIC
    missing = [str(p) for p in (mp, dp) if not p.is_file()]
    if missing:
        print("FAIL  missing file(s): %s" % ", ".join(missing))
        return 2

    m, g = features(mp), features(dp)
    problems = []

    only_model = sorted(set(m) - set(g))
    only_diag = sorted(set(g) - set(m))
    if only_model:
        problems.append("defined only in %s: %s — the diagnostic cannot measure what it does not compute"
                        % (MODEL, only_model))
    if only_diag:
        problems.append("defined only in %s: %s" % (DIAGNOSTIC, only_diag))

    for name in sorted(set(m) & set(g)):
        if m[name] != g[name]:
            problems.append("%s DIFFERS between the model and its diagnostic:\n    %-11s %s\n    %-11s %s"
                            % (name, MODEL + ":", m[name], DIAGNOSTIC + ":", g[name]))

    warned = []
    for src, feats in ((MODEL, m), (DIAGNOSTIC, g)):
        for name in sorted(feats):
            for w in shape_warnings(feats[name]):
                warned.append("%s %s: %s" % (src, name, w))

    print("checked %d features in %s, %d in %s" % (len(m), MODEL, len(g), DIAGNOSTIC))
    for w in warned:
        print("WARN  " + w)
    if problems:
        for p_ in problems:
            print("FAIL  " + p_)
        return 1
    print("PASS  every shared feature is token-identical across the model and its diagnostic")
    return 0


def _selftest() -> int:
    """Known-answer cases for the checker. A PASS here must have been able to FAIL."""
    import tempfile
    state = {"pass": 0, "fail": 0}

    def ck(name, cond, detail=None):
        if bool(cond):
            state["pass"] += 1
        else:
            state["fail"] += 1
            print("FAIL  %s%s" % (name, "" if detail is None else "  --  %s" % (detail,)))

    GOOD_X7 = 'volScalarField x7(0.5*(1.0 + (lam1 - lam2)/(lam1 + lam2 + dimensionedScalar("eps_x7", dimless, 1e-12))));'
    DEAD_X7 = ('volScalarField denom_diff(max(lam1 - lam2, dimensionedScalar("d", dimless, 1e-12)));\n'
               'volScalarField x7(min(max(0.5*(1.0 + (lam1 + lam2)/denom_diff), dimensionedScalar("z", dimless, 0.0)),'
               ' dimensionedScalar("o", dimless, 1.0)));')
    BASE = 'volScalarField x0(1.0 + 0.0*lam1);\nvolScalarField x1(lam1 / (1.0 + lam1));\n'

    def pair(model_body, diag_body):
        t = Path(tempfile.mkdtemp())
        (t / MODEL).write_text(model_body)
        (t / DIAGNOSTIC).write_text(diag_body)
        return t

    def diverged(t):
        """Which feature names actually differ — so a test asserts the RIGHT failure, not merely a failure."""
        m, g = features(t / MODEL), features(t / DIAGNOSTIC)
        return sorted(n for n in set(m) & set(g) if m[n] != g[n])

    def extracted(t):
        return sorted(features(t / MODEL))

    # identical pair -> PASS
    t = pair(BASE + GOOD_X7, BASE + GOOD_X7)
    ck("identical definitions pass", check(t) == 0)

    ck("extraction is per-declaration, not a greedy swallow", extracted(t) == ["x0", "x1", "x7"], extracted(t))

    # the real historical defect: model has the dead form, diagnostic has the corrected one
    t = pair(BASE + DEAD_X7, BASE + GOOD_X7)
    ck("the model/diagnostic x7 divergence is caught", check(t) == 1)
    ck("...and it is x7 that is named, not x0", diverged(t) == ["x7"], diverged(t))

    # whitespace only -> still PASS (we normalise whitespace and nothing else)
    t = pair(BASE + GOOD_X7, BASE + GOOD_X7.replace(" ", "  ").replace("+", " + "))
    ck("whitespace-only differences do not trip it", check(t) == 0)

    # a changed epsilon IS a divergence
    t = pair(BASE + GOOD_X7, BASE + GOOD_X7.replace("1e-12", "1e-10"))
    ck("a changed epsilon is caught", check(t) == 1)
    ck("...named as x7", diverged(t) == ["x7"], diverged(t))

    # a flipped numerator IS a divergence
    t = pair(BASE + GOOD_X7, BASE + GOOD_X7.replace("(lam1 - lam2)", "(lam2 - lam1)"))
    ck("a flipped numerator is caught", check(t) == 1)
    ck("...named as x7, not a neighbour", diverged(t) == ["x7"], diverged(t))

    # coverage: a feature present in only one file
    t = pair(BASE + GOOD_X7 + '\nvolScalarField x8(lam1);', BASE + GOOD_X7)
    ck("a feature defined in only one file is caught", check(t) == 1)

    # shape lint fires on the dead form and not on the corrected one
    ck("shape lint flags floored-difference-inside-a-clamp",
       any("hides a degenerate feature" in w for w in shape_warnings(_normalise(
           'min(max(0.5*(1.0 + (lam1 + lam2)/max(lam1 - lam2, dimensionedScalar("d", dimless, 1e-12))),'
           ' dimensionedScalar("z", dimless, 0.0)), dimensionedScalar("o", dimless, 1.0))'))))
    ck("shape lint stays quiet on the corrected form",
       shape_warnings(_normalise('0.5*(1.0 + (lam1 - lam2)/(lam1 + lam2 + dimensionedScalar("e", dimless, 1e-12)))')) == [])

    # missing file
    t = Path(tempfile.mkdtemp())
    (t / MODEL).write_text(BASE)
    ck("a missing file is reported, not silently passed", check(t) == 2)

    if state["fail"]:
        print("\nFAIL selftest: %d of %d cases failed" % (state["fail"], state["pass"] + state["fail"]))
        return 1
    print("PASS selftest: check_feature_parity agrees with all %d known-answer cases" % state["pass"])
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(_selftest())
    sys.exit(check(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parent))

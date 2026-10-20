#!/usr/bin/env python3
"""Make the skill loader answer, instead of reasoning about what it probably does.

    python3 scripts/check_skill_loading.py                      # check every pack
    python3 scripts/check_skill_loading.py --brief brief.txt     # also: which skills would a brief fire?
    python3 scripts/check_skill_loading.py selftest              # known-answer cases for this script

WHAT IT ASSERTS, and why each one exists

1. LOADED == FILES. A skill whose frontmatter cannot be parsed, or whose description exceeds the loader's
   1024-character limit, is skipped with nothing but a log WARNING — it simply is not there, and no prompt,
   gate or agent behaviour says so. Counting is the only way to see it.

2. EVERY SKILL HAS TRIGGERS, or is listed in `.listed_only` beside this script. In the AgentSkills format a
   skill with no triggers is LISTED and never injected: the agent sees a name, a truncated description and a
   path, and must read the file itself. That is a legitimate choice for a big reference, but it must be a
   CHOICE — a prompt claiming such a skill is "in your context" is a sentence the agent acts on and that is
   not true.

3. DESCRIPTIONS ARE WITHIN THE LIMIT, and their first 200 characters say WHEN to use the skill. Only the
   first 200 characters ever reach the prompt listing; polish after that is invisible.

4. NO CASE REFERENCE ON THE GENERAL SURFACE. Specific cases belong in the examples pack and the casebook;
   the general skills carry the MECHANISM only. 134 of these were stripped once, by hand, verified in a
   terminal — so without a check the next edit quietly reintroduces one. Fenced code is skipped, because a
   shell snippet's `#` comments would otherwise bury the real hits.

5. WHICH SKILLS A BRIEF FIRES (with --brief). Triggers are matched against the user message, and for a
   sub-agent that message is the lead's delegation brief. So what a sub-agent knows depends on the words the
   lead happened to use. This prints the actual set and its injected size.

Exit status is non-zero when any assertion fails.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:                                        # pragma: no cover
    yaml = None

REPO = Path(__file__).resolve().parents[1]
SKILLS = REPO / "skills"
EXCLUDED = {"_gate"}
DESC_MAX = 1024                                            # the SDK's own limit
LISTING_CHARS = 200                                        # to_prompt's max_description_length
_FM = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
# a first-200 that says WHEN, not merely WHAT
_WHEN = re.compile(r"\b(use (this|it) (when|for)|when (you|a|the|an)|after |before |triggers? (when|on))", re.I)


def parse(skill_md: Path):
    """(frontmatter_dict | None, error_str | None) — exactly as the loader would see it."""
    try:
        text = skill_md.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return None, f"unreadable: {e}"
    m = _FM.match(text)
    if not m:
        return None, "no YAML frontmatter block"
    if yaml is None:
        return None, "pyyaml not installed — cannot verify as the loader does"
    try:
        fm = yaml.safe_load(m.group(1))
    except Exception as e:                                 # noqa: BLE001
        return None, f"frontmatter is not valid YAML: {e}"
    if not isinstance(fm, dict):
        return None, "frontmatter is not a mapping"
    return fm, None


def triggers_of(fm: dict) -> list:
    t = fm.get("triggers")
    if isinstance(t, list):
        return [str(x) for x in t if str(x).strip()]
    if isinstance(t, str) and t.strip():
        return [t.strip()]
    return []


def description_of(fm: dict) -> str:
    """The description as the SDK measures it: YAML-folded, whitespace collapsed."""
    return " ".join(str(fm.get("description") or "").split())


def fired_by(brief: str, packs: dict) -> dict:
    """{skill: matched_trigger} for one brief — substring match, case-insensitive, as the matcher does."""
    low = brief.lower()
    out = {}
    for pack, skills in packs.items():
        for name, (fm, _path) in skills.items():
            for trig in triggers_of(fm):
                if trig.lower() in low:
                    out[f"{pack}/{name}"] = trig
                    break
    return out


# Packs where a case reference is CORRECT: the examples library and the casebook exist to hold specific
# cases, and a `references/` directory holds fixtures quoted verbatim. Everywhere else the general surface
# stays case-free — the MECHANISM is generic knowledge and stays; only the case number goes.
CITATION_EXEMPT = ("_common/cfd/cfd-examples/", "_common/cfd/casebook/")
_CITATION = re.compile(
    r"(?:\bissues?[\s_/-]*#?\s*\d{2,4}\b"            # issue #208 · issue-208 · issue_208 · issues/208
    r"|#\d{2,4}\b"                                     # #208 (two digits minimum: `#1`, `#3` are list or column marks)
    r"|\bPR\s*#?\s*\d{2,4}\b|\bpull/\d{2,4}\b"        # PR 212 · PR #212 · pull/212
    r"|\bjobs?\s*(?:id\s*)?[:#]?\s*\d{6,9}\b"           # job 21023190 · job id 21023190
    r"|\b\d{7,9}_\d{1,4}\b)",                           # a Slurm array task, 21023831_6
    re.I)
# A benchmark's NAME ("periodic hill", "NASA hump") is generic knowledge and is not matched. A RUN's identifier is
# specific: the number patterns above catch the spellings, and the literal list below catches the rest.
CASE_IDENTIFIERS_FILE = Path(__file__).resolve().parent / ".case_identifiers"


def _case_identifiers(path: Path = CASE_IDENTIFIERS_FILE) -> list:
    if not path.is_file():
        return []
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]


def _unfenced(text: str) -> list:
    """[(lineno, line)] with fenced code blocks removed.

    Fence-awareness is not decoration here: a shell snippet is full of `#` comments and `#2` column marks,
    and a detector that reports those is a detector nobody runs. The same blind spot silently deleted
    `m.sum()` from an example during the strip that produced this surface.
    """
    out, fenced = [], False
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append((i, line))
    return out


def citation_problems(root: Path = SKILLS, identifiers: list = None) -> list:
    """Case references that have crept back onto the general skill surface.

    The strip that removed 134 of these was a one-off, verified once by hand in a terminal. Without a check
    the next skill edit reintroduces one and nothing objects.
    """
    found = []
    for md in sorted(root.rglob("*.md")):
        rel = md.relative_to(root).as_posix()
        # references/ and tests/fixtures/ hold reproductions of real runs on purpose (a fixture of the #208 defect IS
        # that case); everything else is the general surface.
        if rel.split("/")[0] in EXCLUDED or "references" in md.relative_to(root).parts or "fixtures" in md.relative_to(root).parts:
            continue
        if any(rel.startswith(x) for x in CITATION_EXEMPT):
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        for lineno, line in _unfenced(text):
            for m in _CITATION.finditer(line):
                found.append(f"{rel}:{lineno}: case reference {m.group(0)!r} on the general surface — keep "
                             f"the mechanism, move the case number to the casebook")
        # Literal run identifiers are checked INSIDE fences too: an example built from a real run's ids is a case.
        for lineno, line in enumerate(text.splitlines(), 1):
            for ident in (identifiers if identifiers is not None else _case_identifiers()):
                if re.search(r"(?<![A-Za-z0-9])" + re.escape(ident) + r"(?![A-Za-z0-9])", line):
                    found.append(f"{rel}:{lineno}: run identifier {ident!r} on the general surface (scripts/.case_identifiers) "
                                 f"— use a neutral example value")
    return found


def collect(root: Path = SKILLS) -> dict:
    """{pack: {skill_name: (frontmatter|None, path)}} for every SKILL.md on disk."""
    packs = {}
    for md in sorted(root.rglob("SKILL.md")):
        rel = md.relative_to(root)
        pack = rel.parts[0]
        if pack in EXCLUDED:
            continue
        name = md.parent.name
        fm, err = parse(md)
        packs.setdefault(pack, {})[name] = ((fm if fm is not None else err), md)
    return packs


def check(root: Path = SKILLS, brief_path: str | None = None) -> int:
    listed_only = set()
    lo = Path(__file__).resolve().parent / ".listed_only"
    if lo.is_file():
        listed_only = {l.strip() for l in lo.read_text().splitlines() if l.strip() and not l.startswith("#")}

    packs = collect(root)
    files = sum(len(v) for v in packs.values())
    problems, warnings = [], []
    loaded = 0

    for pack, skills in sorted(packs.items()):
        for name, (fm, path) in sorted(skills.items()):
            key = f"{pack}/{name}"
            if not isinstance(fm, dict):
                problems.append(f"{key}: WOULD NOT LOAD — {fm}")
                continue
            loaded += 1
            desc = description_of(fm)
            if len(desc) > DESC_MAX:
                problems.append(f"{key}: description {len(desc)} chars > {DESC_MAX} — the loader SKIPS this "
                                f"skill with only a log warning, so it is simply absent")
            if not desc:
                problems.append(f"{key}: no description — the listing is then a bare name")
            if not triggers_of(fm) and key not in listed_only:
                problems.append(f"{key}: no triggers and not in .listed_only — it will be LISTED and never "
                                f"injected. Give it triggers, or record the choice in .listed_only so no "
                                f"prompt claims it is already in context")
            if desc and not _WHEN.search(desc[:LISTING_CHARS]):
                warnings.append(f"{key}: the first {LISTING_CHARS} chars do not say WHEN to use it — that is "
                                f"all the prompt listing ever shows")
            if str(fm.get("name") or "") != name:
                warnings.append(f"{key}: frontmatter name is {fm.get('name')!r}, directory is {name!r}")

    cites = citation_problems(root)
    problems.extend(cites)

    print(f"{files} SKILL.md on disk, {loaded} would load")
    print(f"{len(cites)} case reference(s) on the general surface")
    if loaded != files:
        problems.insert(0, f"LOADED ({loaded}) != FILES ({files}) — {files - loaded} skill(s) would vanish "
                           f"silently; nothing in the prompt or the gates would say so")

    if brief_path:
        brief = Path(brief_path).read_text(encoding="utf-8", errors="replace")
        hits = fired_by(brief, {p: {n: v for n, v in s.items() if isinstance(v[0], dict)} for p, s in packs.items()})
        total = 0
        for key, trig in sorted(hits.items()):
            pack, name = key.split("/", 1)
            total += packs[pack][name][1].stat().st_size
        print(f"\nthis brief fires {len(hits)} skill(s), {total/1024:.0f} KB injected:")
        for key, trig in sorted(hits.items()):
            print(f"  {key}  (matched {trig!r})")
        if not hits:
            print("  NONE — a sub-agent given this brief gets no skill content at all")

    for w in warnings:
        print("WARN  " + w)
    for p_ in problems:
        print("FAIL  " + p_)
    if problems:
        print(f"\n{len(problems)} problem(s)")
        return 1
    print("PASS  every skill loads, every skill is triggered or declared listed-only")
    return 0


def _selftest() -> int:
    import tempfile
    st = {"p": 0, "f": 0}

    def ck(name, cond, detail=None):
        if bool(cond):
            st["p"] += 1
        else:
            st["f"] += 1
            print(f"FAIL  {name}" + ("" if detail is None else f"  --  {detail}"))

    def pack(**skills):
        t = Path(tempfile.mkdtemp())
        for nm, body in skills.items():
            d = t / "p" / nm
            d.mkdir(parents=True)
            (d / "SKILL.md").write_text(body)
        return t

    GOOD = ('---\nname: a\ndescription: Use this when you need a thing.\ntriggers: ["/a", "thing"]\n'
            'version: 1.0.0\n---\nbody\n')
    ck("a well-formed triggered skill passes", check(pack(a=GOOD)) == 0)

    NOTRIG = '---\nname: b\ndescription: Use this when you need b.\nversion: 1.0.0\n---\nbody\n'
    ck("a skill with NO triggers fails", check(pack(b=NOTRIG)) == 1)

    LONG = ('---\nname: c\ndescription: Use this when ' + "x" * 1100 + '\ntriggers: ["/c"]\n---\nbody\n')
    ck("an over-1024 description fails (the loader would skip it)", check(pack(c=LONG)) == 1)

    BROKEN = 'no frontmatter at all\n'
    r = check(pack(d=BROKEN))
    ck("a skill that would NOT load fails", r == 1)

    NOWHEN = ('---\nname: e\ndescription: A library of things and stuff that does various operations.\n'
              'triggers: ["/e"]\n---\nbody\n')
    ck("a description that does not say WHEN is a WARN, not a FAIL", check(pack(e=NOWHEN)) == 0)

    # the fired-set is what a brief actually injects
    t = pack(a=GOOD)
    fm, _ = parse(t / "p" / "a" / "SKILL.md")
    ck("a brief containing a trigger fires the skill",
       fired_by("please do the thing now", {"p": {"a": (fm, None)}}) == {"p/a": "thing"})
    ck("a brief missing every trigger fires nothing",
       fired_by("please build the case", {"p": {"a": (fm, None)}}) == {})

    # citations: the detector has to FAIL on a planted one, or its clean run means nothing
    CITED = GOOD.replace("body\n", "A stretched cell does not diverge (issue #164 proved it).\n")
    ck("a case reference in prose is reported", len(citation_problems(pack(f=CITED))) == 1,
       citation_problems(pack(f=CITED)))
    FENCED = GOOD.replace("body\n", "```bash\n# see #164 for the column layout\n```\n")
    ck("the same reference INSIDE a code fence is ignored", citation_problems(pack(g=FENCED)) == [],
       citation_problems(pack(g=FENCED)))
    for spelling in ("issue-208", "issue_208", "issues/208", "PR 212", "pull/212", "job 21023190", "task 21023831_6"):
        _c = citation_problems(pack(i=GOOD.replace("body\n", f"See {spelling} for it.\n")), identifiers=[])
        ck(f"the spelling {spelling!r} is reported (pattern layer alone)", len(_c) == 1, _c)
    BENCH = GOOD.replace("body\n", "The periodic hill at Re 5600 and the NASA hump on 2026-10-08, seed 20261002.\n")
    ck("a benchmark name, a date and a seed are not case references", citation_problems(pack(j=BENCH)) == [],
       citation_problems(pack(j=BENCH)))
    IDF = GOOD.replace("body\n", "```python\ndb_append(db, {'eval_id': 'screen_morris_06'})\n```\n")
    ck("a known run identifier is reported even INSIDE a code fence",
       len(citation_problems(pack(k=IDF), identifiers=["morris_06"])) == 1, citation_problems(pack(k=IDF), identifiers=["morris_06"]))
    ck("an identifier is matched as a whole token, not inside a longer name",
       citation_problems(pack(l=GOOD.replace("body\n", "xmorris_061 is fine.\n")), identifiers=["morris_06"]) == [])
    SMALL = GOOD.replace("body\n", "Column #2 holds the time, item #3 the residual.\n")
    ck("a one-digit mark is not mistaken for a citation", citation_problems(pack(h=SMALL)) == [],
       citation_problems(pack(h=SMALL)))
    EXEMPT = pack(a=GOOD)
    (EXEMPT / "_common" / "cfd" / "casebook").mkdir(parents=True)
    (EXEMPT / "_common" / "cfd" / "casebook" / "CASEBOOK.md").write_text("SYMPTOM x\nCAUSE the #164 class\n")
    ck("the casebook itself is exempt — holding case numbers is its job",
       citation_problems(EXEMPT) == [], citation_problems(EXEMPT))

    if st["f"]:
        print(f"\nFAIL selftest: {st['f']} of {st['p']+st['f']} cases failed")
        return 1
    print(f"PASS selftest: check_skill_loading agrees with all {st['p']} known-answer cases")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        sys.exit(_selftest())
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brief", help="a delegation brief: print which skills its text would fire")
    ap.add_argument("--skills", default=str(SKILLS), help="skills root (default: the repo's)")
    a = ap.parse_args()
    sys.exit(check(Path(a.skills), a.brief))

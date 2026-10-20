#!/usr/bin/env python3
"""Report trigger-keyword collisions inside each installed skill pack.

Within one pack a trigger keyword must select exactly one skill; if two skills
share a keyword the runtime router cannot tell which skill the user meant.
Each ``skills/<pack>/*/SKILL.md`` is checked together with the shared
``skills/_common`` skills a pack can be installed with (including those in a team sub-folder, e.g. ``_common/cfd``):

* ``cfd`` packs are checked against ALL of ``_common`` (a superset of what
  ``unpack_sciencehands._copy_common_skills`` installs today, which skips the
  ``hpc-*`` skills for cfd packs — the superset keeps the cfd keyword space
  collision-free if that rule ever widens);
* ``ml``/``opt`` packs are checked against the ``hpc-*`` skills and
  ``*-revise-from-feedback``, exactly as the installer includes them.

Pack domains are read from ``agent_teams/*/team_config.yaml`` (``skill_packs``);
a pack not declared there is treated as ``cfd`` when its name starts with
``cfd_`` or is ``plan_verifier``, ``ml`` for ``ml_*`` and ``opt`` for
``optimizer``.

``--exclude <pack>/<skill>`` (repeatable) leaves a skill out of the check, for
skills whose triggers are being edited elsewhere.

Exit status is non-zero when any collision is found.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError:  # pragma: no cover - environment-dependent
    yaml = None

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = REPO_ROOT / "skills"
TEAMS_ROOT = REPO_ROOT / "agent_teams"
EXCLUDED_DIRS = {"_common", "_gate"}

_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def _frontmatter(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    match = _FRONTMATTER.match(text)
    if not match:
        return {}
    if yaml is None:
        raise SystemExit("PyYAML is required (pip install pyyaml)")
    data = yaml.safe_load(match.group(1))
    return data if isinstance(data, dict) else {}


def _normalize(trigger: object) -> str:
    return re.sub(r"\s+", " ", str(trigger)).strip().lower()


def _pack_domains() -> dict[str, str]:
    domains: dict[str, str] = {}
    if yaml is None or not TEAMS_ROOT.is_dir():
        return domains
    for manifest_path in TEAMS_ROOT.glob("*/team_config.yaml"):
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
        for pack in manifest.get("skill_packs", []) or []:
            if isinstance(pack, dict) and pack.get("source") and pack.get("domain"):
                domains[str(pack["source"])] = str(pack["domain"])
    return domains


def _guess_domain(pack: str) -> str:
    if pack.startswith("ml_"):
        return "ml"
    if pack.startswith("opt"):
        return "opt"
    return "cfd"


def _common_included(domain: str, name: str) -> bool:
    if domain == "cfd":
        return True  # every _common skill counts as part of every cfd pack
    if domain in {"ml", "opt"}:
        # Keep in sync with unpack_sciencehands._copy_common_skills.
        return name.startswith("hpc-") or name.endswith("-revise-from-feedback")
    return False


def _skill_dirs_for_pack(pack_dir: Path, domain: str) -> list[Path]:
    dirs = [d for d in sorted(pack_dir.iterdir()) if d.is_dir() and (d / "SKILL.md").is_file()]
    common_root = SKILLS_ROOT / "_common"
    if common_root.is_dir():
        # a shared skill sits directly under _common or in a team sub-folder of it (_common/cfd/), as the installer finds it
        for entry in sorted(common_root.iterdir()):
            if not entry.is_dir():
                continue
            for d in [entry] if (entry / "SKILL.md").is_file() else sorted(entry.iterdir()):
                if d.is_dir() and (d / "SKILL.md").is_file() and _common_included(domain, d.name):
                    dirs.append(d)
    return dirs


def check_pack(pack_dir: Path, domain: str, excluded: set[str] = frozenset()) -> dict[str, list[str]]:
    """Return {trigger: [skill labels...]} for triggers owned by more than one skill."""
    owners: dict[str, list[str]] = {}
    for skill_dir in _skill_dirs_for_pack(pack_dir, domain):
        label = skill_dir.relative_to(SKILLS_ROOT).as_posix()
        if label in excluded:
            continue
        meta = _frontmatter(skill_dir / "SKILL.md")
        triggers = meta.get("triggers") or []
        if isinstance(triggers, str):
            triggers = [triggers]
        seen_here: set[str] = set()
        for trigger in triggers:
            key = _normalize(trigger)
            if not key or key in seen_here:
                continue
            seen_here.add(key)
            owners.setdefault(key, []).append(label)
    return {trigger: labels for trigger, labels in owners.items() if len(labels) > 1}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--exclude", action="append", default=[], metavar="PACK/SKILL",
        help="skill to leave out (e.g. _common/cfd-campaign-lib); repeatable",
    )
    args = parser.parse_args()
    excluded = {value.strip("/") for value in args.exclude}
    if excluded:
        print(f"excluding: {', '.join(sorted(excluded))}")

    domains = _pack_domains()
    packs = [
        d for d in sorted(SKILLS_ROOT.iterdir())
        if d.is_dir() and d.name not in EXCLUDED_DIRS and any(d.glob("*/SKILL.md"))
    ]
    total = 0
    for pack_dir in packs:
        domain = domains.get(pack_dir.name) or _guess_domain(pack_dir.name)
        collisions = check_pack(pack_dir, domain, excluded)
        status = "OK" if not collisions else f"{len(collisions)} collision(s)"
        print(f"[{pack_dir.name}] domain={domain}: {status}")
        for trigger in sorted(collisions):
            total += 1
            print(f"  '{trigger}' -> {', '.join(collisions[trigger])}")
    if total:
        print(f"\n{total} colliding trigger(s) found", file=sys.stderr)
        return 1
    print("\nno trigger collisions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

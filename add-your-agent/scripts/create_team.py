#!/usr/bin/env python3
"""Create a new team from a selected default variation and authored skills."""

from __future__ import annotations

import argparse
import copy
import re
import shutil
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required; use the contrib environment that provides it.")


ROOT = Path(__file__).resolve().parents[2]
FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\Z")


class ScaffoldError(ValueError):
    pass


def mapping(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ScaffoldError(f"expected a YAML mapping: {path}")
    return data


def safe_relative(value: object, label: str) -> Path:
    if not isinstance(value, str) or not value:
        raise ScaffoldError(f"{label} must be a non-empty relative path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ScaffoldError(f"{label} must be a safe relative path: {value}")
    return path


def reject_symlinks(path: Path) -> None:
    if path.is_symlink() or any(item.is_symlink() for item in path.rglob("*")):
        raise ScaffoldError(f"symlinks are not supported in copied trees: {path}")


def skill_dirs(source: Path) -> list[Path]:
    if not source.is_dir():
        raise ScaffoldError(f"skill folder not found: {source}")
    reject_symlinks(source)
    if (source / "SKILL.md").is_file():
        skills = [source]
    else:
        skills = sorted(p for p in source.iterdir() if p.is_dir() and not p.name.startswith("."))
        if not skills or any(not (p / "SKILL.md").is_file() for p in skills):
            raise ScaffoldError("skill folder must contain direct skill directories with SKILL.md")
    for skill in skills:
        if not SKILL_NAME.fullmatch(skill.name) or len(skill.name) > 64:
            raise ScaffoldError(f"invalid skill directory name: {skill.name}")
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        match = FRONTMATTER.match(text)
        if not match:
            raise ScaffoldError(f"missing YAML frontmatter: {skill / 'SKILL.md'}")
        meta = yaml.safe_load(match.group(1))
        if not isinstance(meta, dict) or meta.get("name") != skill.name:
            raise ScaffoldError(f"skill name must match directory: {skill}")
        description = meta.get("description")
        if not isinstance(description, str) or not description.strip() or len(" ".join(description.split())) > 1024:
            raise ScaffoldError(f"skill description must be nonempty and at most 1024 characters: {skill}")
        if any(p != skill / "SKILL.md" for p in skill.rglob("SKILL.md")):
            raise ScaffoldError(f"nested skills are not supported: {skill}")
    return skills


def scaffold(args: argparse.Namespace) -> None:
    root = args.repo_root.resolve()
    if not re.fullmatch(r"[a-z][a-z0-9-]*", args.team):
        raise ScaffoldError("team must start with a lowercase letter and contain lowercase letters, digits or hyphens")
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", args.agent):
        raise ScaffoldError("agent must start with a lowercase letter and contain lowercase letters, digits, hyphens or underscores")
    for label in ("description", "consult_on", "limitations"):
        if not getattr(args, label).strip():
            raise ScaffoldError(f"{label.replace('_', '-')} must not be empty")

    teams, catalog = root / "agent_teams", root / "skills"
    if not teams.is_dir() or not catalog.is_dir() or teams.is_symlink() or catalog.is_symlink():
        raise ScaffoldError(f"expected non-symlink agent_teams/ and skills/ in {root}")
    base = teams / "default"
    reject_symlinks(base)
    manifest = mapping(base / "team_config.yaml")
    if manifest.get("schema_version") != 2 or manifest.get("role") != "cosolver":
        raise ScaffoldError("default team must be a schema-v2 cosolver team")
    identities, variations = manifest.get("identity_classes"), manifest.get("variations")
    if not isinstance(identities, dict) or not isinstance(variations, dict):
        raise ScaffoldError("default team must declare identity_classes and variations")
    base_variation = args.base_variation
    if base_variation is None:
        numbered = [
            (int(match.group(1)), name)
            for name in variations
            if isinstance(name, str) and (match := re.fullmatch(r"SH_DEFAULT_TEAM_(\d+)", name))
        ]
        if not numbered:
            raise ScaffoldError("default team has no numbered SH_DEFAULT_TEAM_<n> variation")
        highest = max(number for number, _ in numbered)
        matches = [name for number, name in numbered if number == highest]
        if len(matches) != 1:
            raise ScaffoldError(f"ambiguous highest default variation: {', '.join(matches)}")
        base_variation = matches[0]
    variation = variations.get(base_variation)
    if not isinstance(variation, dict) or not isinstance(variation.get("identities"), list) or not variation["identities"]:
        raise ScaffoldError(f"unknown or empty default variation: {base_variation}")
    if any(name not in identities for name in variation["identities"]):
        raise ScaffoldError("default variation references an unknown identity")
    if args.agent in identities:
        raise ScaffoldError(f"identity already exists in default team: {args.agent}")

    variation_id = f"SH_{args.team.replace('-', '_').upper()}_TEAM_0"
    for file in sorted(teams.glob("*/team_config.yaml")):
        existing = mapping(file).get("variations")
        if not isinstance(existing, dict):
            raise ScaffoldError(f"invalid variations in {file}")
        if variation_id in existing:
            raise ScaffoldError(f"variation already exists: {variation_id} in {file}")

    team_target, skills_target = teams / args.team, catalog / args.agent
    for target in (team_target, skills_target):
        if target.exists() or target.is_symlink():
            raise ScaffoldError(f"destination already exists: {target}")
    skills = skill_dirs(args.skills_dir.expanduser())
    existing_names = {p.parent.name for p in catalog.rglob("SKILL.md")}
    for skill in skills:
        if skill.name in existing_names:
            raise ScaffoldError(f"skill name already exists in catalog: {skill.name}")
    prompt = args.prompt_file.read_text(encoding="utf-8")
    if not prompt.strip():
        raise ScaffoldError("identity prompt must not be empty")
    role_path = safe_relative(manifest.get("role_config"), "role_config")
    if not (base / role_path).is_file():
        raise ScaffoldError(f"missing default role config: {base / role_path}")
    role_name = f"{args.team.replace('-', '_')}_team.yaml"
    identity_config = Path("configs") / f"{args.agent}.yaml"
    identity_prompt = Path("identity_classes") / f"{args.agent}.aa.j2"
    if (base / identity_config).exists() or (base / identity_prompt).exists():
        raise ScaffoldError("identity config or prompt filename conflicts with default team")
    if (base / "configs" / role_name).exists():
        raise ScaffoldError(f"role config filename conflicts with default team: {role_name}")

    with tempfile.TemporaryDirectory(prefix="add-your-agent-") as tmp:
        stage = Path(tmp)
        staged_team, staged_skills = stage / "team", stage / "skills"
        shutil.copytree(base, staged_team)
        staged_skills.mkdir()
        for skill in skills:
            shutil.copytree(skill, staged_skills / skill.name)
        shutil.move(str(staged_team / role_path), str(staged_team / "configs" / role_name))

        config = {
            "identity_class": args.agent,
            "description": args.description,
            "consult_on": args.consult_on,
            "known_limitations": args.limitations,
            "prompt": identity_prompt.as_posix(),
            "skills_dir": [f"skills/{args.agent}/{skill.name}" for skill in skills],
            "openhands_tools": [{"name": "terminal"}, {"name": "file_editor"}],
        }
        (staged_team / identity_config).write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        (staged_team / identity_prompt).write_text(prompt, encoding="utf-8")
        manifest["team"] = args.team
        manifest["role_config"] = f"configs/{role_name}"
        manifest["identity_classes"][args.agent] = {
            "config": identity_config.as_posix(), "prompt": identity_prompt.as_posix()
        }
        entries = manifest.setdefault("skills", [])
        if not isinstance(entries, list):
            raise ScaffoldError("default team skills must be a list")
        entries.extend(
            {"source": f"{args.agent}/{skill.name}", "target": f"{args.agent}/{skill.name}"}
            for skill in skills
        )
        selected = copy.deepcopy(variation)
        selected["identities"].append(args.agent)
        selected["description"] = f"Derived from {base_variation} with {args.agent}."
        manifest["variations"] = {variation_id: selected}
        (staged_team / "team_config.yaml").write_text(
            yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True), encoding="utf-8"
        )

        created = []
        try:
            for source, target in ((staged_team, team_target), (staged_skills, skills_target)):
                target.mkdir()
                created.append(target)
                shutil.copytree(source, target, dirs_exist_ok=True)
        except OSError:
            for target in reversed(created):
                shutil.rmtree(target)
            raise
    print(f"Created {team_target} and {skills_target}; variation: {variation_id}; base: {base_variation}")
    print("Review the prompt, skill behavior and runtime requirements before installing.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=ROOT, help="contrib repository root")
    parser.add_argument("--team", required=True)
    parser.add_argument("--agent", required=True)
    parser.add_argument("--base-variation", help="default variation to use (default: highest numbered SH_DEFAULT_TEAM_<n>)")
    parser.add_argument("--skills-dir", type=Path, required=True)
    parser.add_argument("--prompt-file", type=Path, required=True)
    parser.add_argument("--description", required=True)
    parser.add_argument("--consult-on", required=True)
    parser.add_argument("--limitations", required=True)
    args = parser.parse_args()
    try:
        scaffold(args)
    except (OSError, yaml.YAMLError, ScaffoldError) as error:
        print(f"create_team.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

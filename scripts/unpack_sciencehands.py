#!/usr/bin/env python3
"""Materialize a contributed agent-team variation into a ScienceHands checkout.

Reads a team's ``team_config.yaml`` manifest (schema_version 2): a map of
installable identity classes plus named "variations" (config ids, e.g.
``SH_CFD_TEAM_0_BA``) that each select a subset of those identities and may
override a field on one (currently ``skills_dir`` or ``prompt``). Unlike the
schema_version 1 ``team.json`` flow this replaces, the team's role config is
installed under its OWN filename (e.g. ``agents/config/cosolver/cfd.yaml``)
alongside the built-in ``default.yaml`` — nothing is renamed or backed up.
``mcp_servers`` entries copy a standalone MCP server implementation (e.g.
``mcp/hpc``) into the installed tree's ``thes_mcp/`` namespace, invoked by
command templates via the ``{mcp_root}`` placeholder rather than as a
Python import — sidesteps needing the copied code to be pip-installable.
A small ``_active_team.json`` manifest records which team/variation/role
config is currently installed. In Developer overlay mode, ScienceHands reads
that manifest from the host checkout and from the same checkout mounted into
the agent-server container.
"""

from __future__ import annotations

import argparse
import json
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:
    yaml = None  # checked lazily in _require_yaml(), only needed for team_config.yaml


REPO_ROOT = Path(__file__).resolve().parents[1]
TEAMS_ROOT = REPO_ROOT / "agent_teams"
SKILLS_ROOT = REPO_ROOT / "skills"
OVERLAY_MANIFEST_FILENAME = "OVERLAY_MANIFEST.json"


def _contrib_revision() -> dict:
    """{commit, dirty} of this contrib checkout, or nulls when git is unavailable. Dirty matters: an install from an
    uncommitted tree cannot be reproduced from the commit alone, and the file hashes are then the only record."""
    try:
        head = subprocess.run(["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10)
        status = subprocess.run(["git", "-C", str(REPO_ROOT), "status", "--porcelain"], capture_output=True, text=True, timeout=10)
        if head.returncode == 0:
            return {"commit": head.stdout.strip(), "dirty": bool(status.stdout.strip())}
    except (OSError, subprocess.SubprocessError):
        pass
    return {"commit": None, "dirty": None}
# Repo documents a skill cites as its authority, copied INTO that skill's directory at install time. Only skills/,
# agents/ and thes_mcp/ are installed, so a prompt that defers to `docs/shared-source-of-truth/STUDY_RECORD_SPEC.md` deferred to a file no
# agent could open. The single source stays in docs/shared-source-of-truth/; the installed copy rides along with every copy of the skill.
SKILL_COMPANION_DOCS = {"cfd-study-record": [REPO_ROOT / "docs" / "shared-source-of-truth" / "STUDY_RECORD_SPEC.md"],
                        # the one site table, beside every skill that resolves the active cluster
                        **{name: [REPO_ROOT / "docs" / "shared-source-of-truth" / "HPC_SITES.md"]
                           for name in ("cfd-hpc-site", "cfd-site-recon", "hpc-site-profile", "hpc-health")}}


def _copy_companion_docs(skill_name: str, destination: Path) -> None:
    for doc in SKILL_COMPANION_DOCS.get(skill_name, []):
        if not doc.is_file():
            raise UnpackError(f"companion document missing for skill {skill_name}: {doc}")
        shutil.copy2(doc, destination / doc.name)
MCP_ROOT = REPO_ROOT / "mcp"
OWNERSHIP_FILENAME = ".sciencehands-awesome-contrib.json"
ACTIVE_TEAM_FILENAME = "_active_team.json"
RESERVED_CONFIG_NAMES = {"default.yaml", ACTIVE_TEAM_FILENAME}
SUPPORTED_OVERRIDE_KEYS = {"skills_dir", "prompt"}
# The OpenHands SDK silently refuses to load a skill whose frontmatter
# `description` is longer than this ("Description exceeds 1024 characters").
SKILL_DESCRIPTION_MAX = 1024
SKILL_DESCRIPTION_WARN = 900
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


class UnpackError(RuntimeError):
    pass


def _require_yaml() -> None:
    if yaml is None:
        raise UnpackError(
            "PyYAML is required to parse team_config.yaml (pip install pyyaml)"
        )


def _yaml_scalar_values(text: str, key: str) -> list[str]:
    pattern = re.compile(
        rf"^[ \t]*{re.escape(key)}:[ \t]*([^#\s][^#\r\n]*?)[ \t]*(?:#.*)?$",
        re.MULTILINE,
    )
    return [match.group(1).strip().strip("\"'") for match in pattern.finditer(text)]


def _relative_path(value: Any, field: str) -> Path:
    if not isinstance(value, str) or not value:
        raise UnpackError(f"manifest field '{field}' must be a non-empty string")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise UnpackError(f"manifest field '{field}' must be a safe relative path: {value}")
    return path


def _safe_target(root: Path, relative: Path) -> Path:
    root = root.resolve()
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise UnpackError(f"refusing to traverse symlink in target path: {current}")
    try:
        current.resolve(strict=False).relative_to(root)
    except ValueError as error:
        raise UnpackError(f"target path escapes ScienceHands root: {relative}") from error
    return current


def _safe_install_target(root: Path, relative: Path, *, mcp_root: str = "sibling") -> Path:
    if relative.parts and relative.parts[0] == "thes_mcp" and mcp_root == "sibling":
        return _safe_target(root.parent, relative)
    return _safe_target(root, relative)


def _ownership_mcp_root(ownership: dict[str, Any]) -> str:
    mcp_root = ownership.get("mcp_root", "package")
    if mcp_root not in {"package", "sibling"}:
        raise UnpackError(f"invalid ownership manifest: unsupported mcp_root: {mcp_root}")
    return mcp_root


def _safe_source(root: Path, relative: Path, *, tree: bool = False) -> Path:
    root = root.resolve()
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise UnpackError(f"refusing to traverse symlink in source path: {current}")
    try:
        current.resolve(strict=True).relative_to(root)
    except (OSError, ValueError) as error:
        raise UnpackError(f"source path escapes contribution root: {relative}") from error
    if tree:
        for descendant in current.rglob("*"):
            if descendant.is_symlink():
                raise UnpackError(f"refusing source tree containing symlink: {descendant}")
    return current


def _owned_paths(ownership: dict[str, Any]) -> list[Path]:
    values = ownership.get("installed_paths", [])
    if not isinstance(values, list):
        raise UnpackError("invalid ownership manifest: installed_paths must be a list")
    paths = [_relative_path(value, "installed_paths") for value in values]
    active_team_path = Path(ACTIVE_TEAM_FILENAME)
    for path in paths:
        if path == active_team_path:
            continue  # the installer's own top-level manifest, not team-namespaced
        if path == Path("thes_mcp/hpc"):
            raise UnpackError(f"legacy MCP path is no longer supported: {path}")
        if path in {
            Path("."),
            Path("agents"),
            Path("agents/config"),
            Path("agents/prompts"),
            Path("skills"),
            Path("mcp"),
            Path("thes_mcp"),
        }:
            raise UnpackError(f"ownership path is too broad: {path}")
        if path.name in RESERVED_CONFIG_NAMES or path.name == OWNERSHIP_FILENAME:
            raise UnpackError(f"ownership path is protected: {path}")
        if path.parts[0] not in {"agents", "skills", "mcp", "thes_mcp"}:
            raise UnpackError(f"ownership path is outside generated namespaces: {path}")
    if len(paths) != len(set(paths)):
        raise UnpackError("ownership manifest contains duplicate installed paths")
    return sorted(paths, key=lambda path: len(path.parts), reverse=True)


def _copy_tree_contents(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for child in source.iterdir():
        destination = target / child.name
        if child.is_dir():
            shutil.copytree(child, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(child, destination)


def _common_skill_dirs() -> dict[str, Path]:
    """The shared skills by name: each directory directly under skills/_common that holds a SKILL.md, plus those in a
    team sub-folder of it (e.g. skills/_common/cfd/). The sub-folder only groups files; which packs receive a skill is
    decided below, exactly as for a skill at the top level. Only a directory holding a SKILL.md is a skill: a folder
    git leaves behind after a move (holding only an ignored __pycache__/) must not install or collide."""
    found: dict[str, Path] = {}
    common_root = SKILLS_ROOT / "_common"
    for entry in sorted(common_root.iterdir()) if common_root.is_dir() else []:
        if not entry.is_dir():
            continue
        children = [entry] if (entry / "SKILL.md").is_file() else [
            d for d in sorted(entry.iterdir()) if d.is_dir() and (d / "SKILL.md").is_file()]
        for source in children:
            if source.name in found:
                raise UnpackError(f"two shared skills named {source.name!r}: {found[source.name]} and {source}")
            found[source.name] = source
    return found


def _copy_common_skills(domain: str, target: Path, allow: list[str] | None = None) -> None:
    """Copy the shared _common skills a pack receives. `allow` (team_config skill_packs[].common_skills) restricts
    the copy to the named skills, so a pack is not loaded with shared skills it never uses."""
    common = _common_skill_dirs()
    if allow is not None:
        missing = [n for n in allow if n not in common]
        if missing:
            raise UnpackError(f"common_skills names unknown _common skills: {missing}")
    for name, source in common.items():
        if allow is not None and name not in allow:
            continue
        # A pack that NAMES a shared skill in `common_skills` gets it whatever its prefix: an explicit opt-in
        # is a stronger signal than a naming heuristic, and the prefix rule below cannot express "this skill is
        # domain-general" (the ml/opt packs need the environment skill as much as the cfd packs do, and naming
        # it `hpc-*` to satisfy the rule would both lie about its scope and exclude the cfd packs).
        # Backwards compatible: packs that list nothing keep the prefix behaviour.
        if allow is not None and name in allow:
            include = True
        elif source.parent.name == "hpc-skills":
            # General scheduler/site references (slurm, pbs, aurora, frontier) under plain names: the prefix rule
            # would hand them to every cfd pack, whose site recipe is its own cfd-hpc-site. Named packs only.
            include = False
        else:
            include = domain == "cfd" and not name.startswith("hpc-")
            include = include or (
                domain in {"ml", "opt"}
                and (name.startswith("hpc-") or name.endswith("-revise-from-feedback"))
            )
        if include:
            shutil.copytree(source, target / name, dirs_exist_ok=True)
            _copy_companion_docs(name, target / name)


def _validate_skill_tree(path: Path) -> None:
    if not list(path.rglob("SKILL.md")):
        raise UnpackError(f"skill target contains no SKILL.md: {path}")


def _skill_description(skill_md: Path) -> str | None:
    """Return a SKILL.md frontmatter ``description`` as the SDK sees it after YAML parsing.

    A folded ``>`` block comes back with its line breaks folded into single
    spaces (plus the trailing newline YAML keeps); that parsed string is what
    the OpenHands SDK measures against its 1024-character limit.
    """
    _require_yaml()
    match = _FRONTMATTER_RE.match(skill_md.read_text(encoding="utf-8"))
    if not match:
        return None
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError as error:
        raise UnpackError(f"invalid SKILL.md frontmatter: {skill_md}: {error}") from error
    if not isinstance(data, dict):
        return None
    description = data.get("description")
    return description if isinstance(description, str) else None


def _check_skill_descriptions(stage: Path, target: Path) -> None:
    """Fail the install for any staged SKILL.md the SDK would refuse to load."""
    for skill_md in sorted(target.rglob("SKILL.md")):
        description = _skill_description(skill_md)
        if description is None:
            continue
        length = len(description)
        label = skill_md.relative_to(stage)
        if length > SKILL_DESCRIPTION_MAX:
            raise UnpackError(
                f"skill description exceeds {SKILL_DESCRIPTION_MAX} characters "
                f"({length}): {label} (the OpenHands SDK silently refuses to load such a skill)"
            )
        if length > SKILL_DESCRIPTION_WARN:
            print(
                f"WARNING: skill description is {length} characters "
                f"(SDK limit {SKILL_DESCRIPTION_MAX}): {label}",
                file=sys.stderr,
            )


def _source_revision() -> str | None:
    completed = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        return None
    revision = completed.stdout.strip()
    dirty = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "status", "--porcelain"],
        check=False,
        capture_output=True,
        text=True,
    )
    if dirty.returncode == 0 and dirty.stdout.strip():
        return f"{revision}-dirty"
    return revision


def _validate_target(root: Path, role: str) -> tuple[Path, Path]:
    if Path(role).name != role or role in {".", ".."}:
        raise UnpackError(f"manifest role must be a safe path component: {role}")
    config_dir = _safe_target(root, Path("agents/config") / role)
    prompt_dir = _safe_target(root, Path("agents/prompts") / role)
    if not config_dir.is_dir() or not prompt_dir.is_dir():
        raise UnpackError(
            f"not a ScienceHands source root: expected {config_dir} and {prompt_dir}"
        )
    if not (config_dir / "default.yaml").is_file():
        raise UnpackError(f"missing built-in role config: {config_dir / 'default.yaml'}")
    return config_dir, prompt_dir


# ---------------------------------------------------------------------------
# team_config.yaml loading + variation resolution
# ---------------------------------------------------------------------------
def _load_team_config(team_root: Path) -> dict[str, Any]:
    _require_yaml()
    manifest_path = team_root / "team_config.yaml"
    if not manifest_path.is_file():
        raise UnpackError(f"missing team_config.yaml: {manifest_path}")
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise UnpackError(f"invalid team_config.yaml: expected a mapping: {manifest_path}")
    if manifest.get("schema_version") != 2:
        raise UnpackError(f"unsupported team_config.yaml schema_version in {manifest_path}")
    for field in ("team", "role", "role_config", "identity_classes", "variations"):
        if field not in manifest:
            raise UnpackError(f"team_config.yaml missing required field '{field}': {manifest_path}")
    return manifest


def _discover_team_configs() -> dict[str, Path]:
    if not TEAMS_ROOT.is_dir():
        return {}
    found: dict[str, Path] = {}
    for team_dir in sorted(TEAMS_ROOT.iterdir()):
        manifest_path = team_dir / "team_config.yaml"
        if team_dir.is_dir() and manifest_path.is_file():
            found[team_dir.name] = team_dir
    return found


def _resolve_team_and_variation(
    team: str | None, variation: str | None
) -> tuple[str, Path, dict[str, Any], str, dict[str, Any]]:
    """Return (team_name, team_root, manifest, variation_id, variation_dict)."""
    candidates: dict[str, Path]
    if team:
        team_root = TEAMS_ROOT / team
        if not team_root.is_dir():
            raise UnpackError(f"unknown team: {team}")
        candidates = {team: team_root}
    else:
        candidates = _discover_team_configs()
        if not candidates:
            raise UnpackError(f"no team_config.yaml found under {TEAMS_ROOT}")

    matches: list[tuple[str, Path, dict[str, Any], str]] = []
    for team_name, team_root in candidates.items():
        manifest = _load_team_config(team_root)
        variations = manifest.get("variations")
        if not isinstance(variations, dict) or not variations:
            raise UnpackError(f"team_config.yaml has no variations: {team_root}")
        if variation:
            if variation in variations:
                matches.append((team_name, team_root, manifest, variation))
        else:
            # No --variation given: use the team's first declared variation.
            first_id = next(iter(variations))
            matches.append((team_name, team_root, manifest, first_id))

    if variation and not matches:
        raise UnpackError(f"no team declares variation id: {variation}")
    if variation and len(matches) > 1:
        names = ", ".join(name for name, *_ in matches)
        raise UnpackError(f"variation id '{variation}' is ambiguous across teams: {names}")
    if not variation and len(matches) > 1:
        raise UnpackError(
            "multiple teams available; pass --team or --variation to disambiguate "
            f"({', '.join(candidates)})"
        )

    team_name, team_root, manifest, resolved_variation_id = matches[0]
    variation_dict = manifest["variations"][resolved_variation_id]
    return team_name, team_root, manifest, resolved_variation_id, variation_dict


def _apply_scalar_override(text: str, key: str, value: str) -> str:
    """Remove any active (uncommented) top-level `key:` line, then append the override."""
    pattern = re.compile(rf"^[ \t]*{re.escape(key)}:[^\r\n]*\r?\n?", re.MULTILINE)
    text = pattern.sub("", text)
    if not text.endswith("\n"):
        text += "\n"
    return f"{text}{key}: {value}\n"


# ---------------------------------------------------------------------------
# Staging
# ---------------------------------------------------------------------------
def _prepare_stage(
    team_root: Path,
    manifest: dict[str, Any],
    variation_id: str,
    variation: dict[str, Any],
    stage: Path,
) -> list[Path]:
    role = manifest["role"]
    config_target_dir = Path("agents/config") / role
    prompt_target_dir = Path("agents/prompts") / role

    role_config_relative = _relative_path(manifest["role_config"], "role_config")
    role_config_source = _safe_source(team_root, role_config_relative)
    if not role_config_source.is_file():
        raise UnpackError(f"missing role config: {role_config_source}")
    role_config_text = role_config_source.read_text(encoding="utf-8")
    if _yaml_scalar_values(role_config_text, "role") != [role]:
        raise UnpackError(f"role config does not declare 'role: {role}': {role_config_source}")

    role_config_filename = role_config_relative.name
    if role_config_filename in RESERVED_CONFIG_NAMES:
        raise UnpackError(f"role_config uses a reserved filename: {role_config_filename}")
    role_config_target = config_target_dir / role_config_filename
    (stage / role_config_target).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(role_config_source, stage / role_config_target)
    installed: list[Path] = [role_config_target]

    identity_classes = manifest["identity_classes"]
    if not isinstance(identity_classes, dict):
        raise UnpackError("team_config.yaml field 'identity_classes' must be a mapping")
    identities = variation.get("identities")
    if not isinstance(identities, list) or not identities:
        raise UnpackError(f"variation '{variation_id}' has no 'identities' list")
    overrides = variation.get("overrides") or {}
    if not isinstance(overrides, dict):
        raise UnpackError(f"variation '{variation_id}' field 'overrides' must be a mapping")

    for name in identities:
        entry = identity_classes.get(name)
        if not isinstance(entry, dict):
            raise UnpackError(f"variation '{variation_id}' references unknown identity class: {name}")
        identity_overrides = overrides.get(name, {}) or {}
        if not isinstance(identity_overrides, dict):
            raise UnpackError(f"overrides for identity '{name}' must be a mapping")
        unknown_keys = set(identity_overrides) - SUPPORTED_OVERRIDE_KEYS
        if unknown_keys:
            raise UnpackError(
                f"unsupported override key(s) for identity '{name}': {sorted(unknown_keys)}"
            )

        prompt_relative = _relative_path(
            identity_overrides.get("prompt", entry.get("prompt")), f"identity_classes.{name}.prompt"
        )
        prompt_source = _safe_source(team_root, prompt_relative)
        if not prompt_source.is_file():
            raise UnpackError(f"missing identity prompt: {prompt_source}")
        prompt_target = prompt_target_dir / "identity_classes" / prompt_source.name
        (stage / prompt_target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(prompt_source, stage / prompt_target)
        installed.append(prompt_target)

        config_relative = _relative_path(entry.get("config"), f"identity_classes.{name}.config")
        config_source = _safe_source(team_root, config_relative)
        if not config_source.is_file():
            raise UnpackError(f"missing identity config: {config_source}")
        config_text = config_source.read_text(encoding="utf-8")
        # The engine loads the prompt the INSTALLED config names, and only the prompt chosen above is installed. Write
        # that choice into the config so the two cannot disagree: a hand-edited `prompt:` line, or a variation `prompt`
        # override, used to point the engine at a file that was never copied.
        config_text = _apply_scalar_override(config_text, "prompt", f"identity_classes/{prompt_source.name}")
        if "skills_dir" in identity_overrides:
            config_text = _apply_scalar_override(config_text, "skills_dir", identity_overrides["skills_dir"])
        config_target = config_target_dir / f"{name}.yaml"
        (stage / config_target).parent.mkdir(parents=True, exist_ok=True)
        (stage / config_target).write_text(config_text, encoding="utf-8")
        installed.append(config_target)

    for source_relative in [_relative_path(v, "prompts") for v in manifest.get("prompts", [])]:
        source = _safe_source(team_root, source_relative)
        if not source.is_file():
            raise UnpackError(f"missing prompt: {source}")
        target = prompt_target_dir / source.name
        (stage / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, stage / target)
        installed.append(target)

    for index, pack in enumerate(manifest.get("skill_packs", [])):
        if not isinstance(pack, dict):
            raise UnpackError(f"skill_packs[{index}] must be a mapping")
        source_name = _relative_path(pack.get("source"), f"skill_packs[{index}].source")
        target_name = _relative_path(pack.get("target"), f"skill_packs[{index}].target")
        domain = pack.get("domain")
        if domain not in {"cfd", "ml", "opt"}:
            raise UnpackError(f"skill_packs[{index}].domain must be cfd, ml, or opt")
        source = _safe_source(SKILLS_ROOT, source_name, tree=True)
        if not source.is_dir():
            raise UnpackError(f"missing skill pack: {source}")
        target = Path("skills") / target_name
        staged_target = stage / target
        _copy_tree_contents(source, staged_target)
        for child in sorted(p for p in source.iterdir() if (p / "SKILL.md").is_file()):
            _copy_companion_docs(child.name, staged_target / child.name)
        allow = pack.get("common_skills")
        if allow is not None and (not isinstance(allow, list) or not all(isinstance(x, str) for x in allow)):
            raise UnpackError(f"skill_packs[{index}].common_skills must be a list of skill names")
        _copy_common_skills(domain, staged_target, allow=allow)
        # a team's own gate may sit in its sub-folder (skills/_gate/cfd/gate-cfd.sh)
        gates = [SKILLS_ROOT / "_gate" / f"gate-{domain}.sh", SKILLS_ROOT / "_gate" / domain / f"gate-{domain}.sh"]
        found = [g for g in gates if g.is_file()]
        if not found:
            raise UnpackError(f"missing gate script: {gates[0]} (or {gates[1]})")
        if len(found) > 1:
            raise UnpackError(f"gate script in two places: {gates[0]} and {gates[1]}; keep one")
        gate = found[0]
        shutil.copy2(gate, staged_target / "gate.sh")
        os.chmod(staged_target / "gate.sh", 0o755)
        _validate_skill_tree(staged_target)
        _check_skill_descriptions(stage, staged_target)
        installed.append(target)

    for index, skill in enumerate(manifest.get("skills", [])):
        if not isinstance(skill, dict):
            raise UnpackError(f"skills[{index}] must be a mapping")
        source_name = _relative_path(skill.get("source"), f"skills[{index}].source")
        target_name = _relative_path(skill.get("target"), f"skills[{index}].target")
        source = _safe_source(SKILLS_ROOT, source_name, tree=True)
        if not (source / "SKILL.md").is_file():
            raise UnpackError(f"missing skill: {source / 'SKILL.md'}")
        target = Path("skills") / target_name
        shutil.copytree(source, stage / target)
        _copy_companion_docs(source.name, stage / target)
        _check_skill_descriptions(stage, stage / target)
        installed.append(target)

    for index, server in enumerate(manifest.get("mcp_servers", [])):
        if not isinstance(server, dict):
            raise UnpackError(f"mcp_servers[{index}] must be a mapping")
        source_name = _relative_path(server.get("source"), f"mcp_servers[{index}].source")
        target_name = _relative_path(server.get("target"), f"mcp_servers[{index}].target")
        source = _safe_source(MCP_ROOT, source_name, tree=True)
        if not source.is_dir():
            raise UnpackError(f"missing mcp server: {source}")
        target = Path("thes_mcp") / target_name
        shutil.copytree(source, stage / target)
        installed.append(target)

    # Validate that every path this team itself supplies actually resolves in
    # the staged tree. The role config's own base `skills_dir` (e.g.
    # `skills/cosolver`) is NOT checked here: it's a built-in ScienceHands
    # path the team doesn't own, and ScienceHandsAgent already tolerates it
    # being absent at runtime (skipped with a warning, no skills loaded).
    for name in identities:
        installed_config = stage / config_target_dir / f"{name}.yaml"
        identity_text = installed_config.read_text(encoding="utf-8")
        try:
            identity_config = yaml.safe_load(identity_text)
        except yaml.YAMLError as error:
            raise UnpackError(f"invalid identity config '{name}': {error}") from error
        if not isinstance(identity_config, dict):
            raise UnpackError(f"identity config '{name}' must be a mapping")
        skills_dirs = identity_config.get("skills_dir", [])
        if isinstance(skills_dirs, str):
            skills_dirs = [skills_dirs]
        if not isinstance(skills_dirs, list):
            raise UnpackError(f"identity '{name}' skills_dir must be a string or list of strings")
        for value in skills_dirs:
            skills_path = _relative_path(value, f"identity '{name}' skills_dir")
            if not (stage / skills_path).is_dir():
                raise UnpackError(f"identity '{name}' skills_dir does not resolve: {skills_path}")

    active_team = {
        "schema_version": 1,
        "team": manifest["team"],
        "variation_id": variation_id,
        "role": role,
        "role_config": role_config_filename,
        "installed_identities": identities,
    }
    active_team_path = Path(ACTIVE_TEAM_FILENAME)
    (stage / active_team_path).write_text(
        json.dumps(active_team, indent=2) + "\n", encoding="utf-8"
    )
    installed.append(active_team_path)

    # Provenance of the agent surface. Prompts are edited in place under fixed names (the .aa sub-agent prompts are
    # shared by both arms of the aa/ba comparison), so a filename does not say what text ran. The hash of every
    # installed prompt, config, skill text, library and gate script does. It sits in skills/, where any agent finds it
    # two directories above a listed SKILL.md; the architect copies it into the study record (provenance/overlay.json).
    overlay_path = Path("skills") / OVERLAY_MANIFEST_FILENAME
    files = {}
    for top in ("agents", "skills"):
        for f in sorted((stage / top).rglob("*")):
            if f.is_file() and f.suffix in {".j2", ".yaml", ".yml", ".md", ".py", ".sh"}:
                files[f.relative_to(stage).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    overlay = {"schema": 1, "team": manifest["team"], "variation_id": variation_id,
               "installed_identities": identities, "contrib": _contrib_revision(), "files": files}
    (stage / overlay_path).write_text(json.dumps(overlay, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    installed.append(overlay_path)

    return installed


def _remove_owned(root: Path, ownership: dict[str, Any]) -> None:
    mcp_root = _ownership_mcp_root(ownership)
    for relative in _owned_paths(ownership):
        target = _safe_install_target(root, relative, mcp_root=mcp_root)
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()
        namespace_root = root.parent if mcp_root == "sibling" else root
        parent = target.parent
        while parent != namespace_root and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent


def _copy_path(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir() and not source.is_symlink():
        # Owned paths may nest (an individual skill installed inside a pack
        # directory). Snapshots/restores copy deepest-first, so the later copy
        # of the parent must merge into the directory the child already made.
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copy2(source, target)


def install(team: str | None, variation: str | None, root: Path, mode: str) -> None:
    root = root.resolve()
    if mode != "copy":
        raise UnpackError("ScienceHands team mode currently requires --mode copy")
    team_name, team_root, manifest, resolved_variation_id, variation_dict = (
        _resolve_team_and_variation(team, variation)
    )
    role = manifest["role"]
    _validate_target(root, role)
    ownership_path = root / OWNERSHIP_FILENAME
    ownership = (
        json.loads(ownership_path.read_text(encoding="utf-8")) if ownership_path.exists() else None
    )
    prior_paths = _owned_paths(ownership) if ownership is not None else []
    prior_mcp_root = _ownership_mcp_root(ownership) if ownership is not None else "sibling"

    with tempfile.TemporaryDirectory(prefix="sciencehands-team-") as tmp_dir:
        stage = Path(tmp_dir)
        installed = _prepare_stage(team_root, manifest, resolved_variation_id, variation_dict, stage)

        role_config = stage / "agents/config" / role / Path(manifest["role_config"]).name
        for value in _yaml_scalar_values(role_config.read_text(encoding="utf-8"), "system_prompt"):
            prompt = _relative_path(value, "system_prompt")
            relative = Path("agents/prompts") / role / prompt
            if (stage / relative).is_file():
                continue
            # A prior overlay's files will be removed; only unmanaged target
            # prompts can satisfy references not supplied by the new team.
            if any(relative.is_relative_to(path) for path in prior_paths):
                raise UnpackError(f"subagent prompt does not resolve: {prompt}")
            if not _safe_target(root, relative).is_file():
                raise UnpackError(f"subagent prompt does not resolve: {prompt}")

        rollback_root = stage / "rollback"
        rollback_root.mkdir()
        for relative in prior_paths:
            current = _safe_install_target(root, relative, mcp_root=prior_mcp_root)
            if current.exists() or current.is_symlink():
                _copy_path(current, rollback_root / relative)

        for relative in installed:
            target = _safe_install_target(root, relative)
            if target.exists() and relative not in prior_paths:
                raise UnpackError(f"refusing to overwrite unowned path: {target}")

        payload = {
            "schema_version": 1,
            "team": team_name,
            "variation_id": resolved_variation_id,
            "source_revision": _source_revision(),
            "mcp_root": "sibling",
            "installed_paths": [str(path) for path in installed],
        }
        staged_ownership = stage / OWNERSHIP_FILENAME
        staged_ownership.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

        try:
            if ownership is not None:
                _remove_owned(root, ownership)
            for relative in installed:
                source = stage / relative
                target = _safe_install_target(root, relative)
                if target.exists() or target.is_symlink():
                    if target.is_dir() and not target.is_symlink():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                _copy_path(source, target)
            shutil.copy2(staged_ownership, ownership_path)
        except Exception:
            # Roll back to the pre-install state: drop everything just staged,
            # then restore whatever a prior install had put there.
            for relative in {*installed, *prior_paths}:
                mcp_root = "sibling" if relative in installed else prior_mcp_root
                target = _safe_install_target(root, relative, mcp_root=mcp_root)
                if target.is_dir() and not target.is_symlink():
                    shutil.rmtree(target)
                elif target.exists() or target.is_symlink():
                    target.unlink()
            for relative in prior_paths:
                snapshot = rollback_root / relative
                if snapshot.exists() or snapshot.is_symlink():
                    _copy_path(
                        snapshot,
                        _safe_install_target(root, relative, mcp_root=prior_mcp_root),
                    )
            raise

    print(
        f"unpacked ScienceHands team '{team_name}' variation '{resolved_variation_id}' "
        f"(copy) -> {root}"
    )
    print(f"role config active as agents/config/{role}/{Path(manifest['role_config']).name}")


def restore(root: Path) -> None:
    root = root.resolve()
    ownership_path = root / OWNERSHIP_FILENAME
    if not ownership_path.is_file():
        raise UnpackError(f"no managed ScienceHands overlay found at {root}")
    ownership = json.loads(ownership_path.read_text(encoding="utf-8"))
    _remove_owned(root, ownership)
    ownership_path.unlink()
    print(f"restored ScienceHands source tree at {root} (removed managed team overlay)")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group()
    operation.add_argument("--team", help="Team directory name under agent_teams/")
    operation.add_argument("--restore", action="store_true")
    parser.add_argument(
        "--variation",
        help="Variation id to install (e.g. SH_CFD_TEAM_0_BA). Defaults to the "
        "team's first declared variation when omitted; may be passed alone "
        "to search all teams for a matching variation id.",
    )
    parser.add_argument("--sciencehands-root", required=True, type=Path)
    parser.add_argument("--mode", choices=("copy", "symlink"), default="copy")
    args = parser.parse_args()
    if args.restore and (args.team or args.variation):
        parser.error("--restore cannot be combined with --team/--variation")
    if not args.restore and not args.team and not args.variation:
        parser.error("one of --team, --variation, or --restore is required")
    return args


def main() -> int:
    args = parse_args()
    root = args.sciencehands_root.expanduser().resolve()
    try:
        if args.restore:
            restore(root)
        else:
            install(args.team, args.variation, root, args.mode)
    except UnpackError as error:
        print(f"unpack_sciencehands.py: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

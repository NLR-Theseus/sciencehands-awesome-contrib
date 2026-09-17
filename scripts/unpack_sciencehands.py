#!/usr/bin/env python3
"""Materialize one contributed agent team into a ScienceHands source tree."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
TEAMS_ROOT = REPO_ROOT / "agent_teams"
SKILLS_ROOT = REPO_ROOT / "skills"
OWNERSHIP_FILENAME = ".sciencehands-awesome-contrib.json"
RESERVED_CONFIG_NAMES = {"default.yaml", "default.old"}


class UnpackError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_json(path: Path, description: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise UnpackError(f"invalid {description} at {path}: {error}") from error
    if not isinstance(value, dict):
        raise UnpackError(f"invalid {description} at {path}: expected an object")
    return value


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
    for path in paths:
        if path in {Path("."), Path("agents"), Path("agents/config"), Path("agents/prompts"), Path("skills")}:
            raise UnpackError(f"ownership path is too broad: {path}")
        if path.name in RESERVED_CONFIG_NAMES or path.name == OWNERSHIP_FILENAME:
            raise UnpackError(f"ownership path is protected: {path}")
        if path.parts[0] not in {"agents", "skills"}:
            raise UnpackError(f"ownership path is outside generated namespaces: {path}")
    if len(paths) != len(set(paths)):
        raise UnpackError("ownership manifest contains duplicate installed paths")
    return sorted(paths, key=lambda path: len(path.parts), reverse=True)


def _string_list(manifest: dict[str, Any], field: str) -> list[Path]:
    values = manifest.get(field)
    if not isinstance(values, list) or not values:
        raise UnpackError(f"manifest field '{field}' must be a non-empty list")
    return [_relative_path(value, field) for value in values]


def _copy_tree_contents(source: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for child in source.iterdir():
        destination = target / child.name
        if child.is_dir():
            shutil.copytree(child, destination, dirs_exist_ok=True)
        else:
            shutil.copy2(child, destination)


def _copy_common_skills(domain: str, target: Path) -> None:
    common_root = SKILLS_ROOT / "_common"
    for source in common_root.iterdir():
        if not source.is_dir():
            continue
        name = source.name
        include = domain == "cfd" and not name.startswith("hpc-")
        include = include or (
            domain in {"ml", "opt"}
            and (name.startswith("hpc-") or name.endswith("-revise-from-feedback"))
        )
        if include:
            shutil.copytree(source, target / name, dirs_exist_ok=True)


def _validate_skill_tree(path: Path) -> None:
    skill_files = list(path.rglob("SKILL.md"))
    if not skill_files:
        raise UnpackError(f"skill target contains no SKILL.md: {path}")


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


def _validate_target(root: Path, role: str) -> tuple[Path, Path, Path]:
    if Path(role).name != role or role in {".", ".."}:
        raise UnpackError(f"manifest role must be a safe path component: {role}")
    config_dir = _safe_target(root, Path("agents/config") / role)
    prompt_dir = _safe_target(root, Path("agents/prompts") / role)
    default_config = config_dir / "default.yaml"
    if not config_dir.is_dir() or not prompt_dir.is_dir():
        raise UnpackError(
            f"not a ScienceHands source root: expected {config_dir} and {prompt_dir}"
        )
    if not default_config.is_file():
        raise UnpackError(f"missing built-in role config: {default_config}")
    return config_dir, prompt_dir, default_config


def _load_manifest(team: str) -> tuple[Path, dict[str, Any]]:
    if not team or Path(team).name != team:
        raise UnpackError(f"invalid team name: {team!r}")
    team_root = TEAMS_ROOT / team
    manifest_path = team_root / "team.json"
    if not team_root.is_dir():
        raise UnpackError(f"unknown team: {team}")
    manifest = _load_json(manifest_path, "team manifest")
    if manifest.get("schema_version") != 1:
        raise UnpackError(f"unsupported manifest schema in {manifest_path}")
    return team_root, manifest


def _prepare_stage(team_root: Path, manifest: dict[str, Any], stage: Path) -> list[Path]:
    role = manifest.get("role")
    if not isinstance(role, str) or not role:
        raise UnpackError("manifest field 'role' must be a non-empty string")

    role_config = _relative_path(manifest.get("role_config"), "role_config")
    role_config_source = _safe_source(team_root, role_config)
    if not role_config_source.is_file():
        raise UnpackError(f"missing role config: {role_config_source}")
    role_config_text = role_config_source.read_text(encoding="utf-8")
    if _yaml_scalar_values(role_config_text, "role") != [role]:
        raise UnpackError(f"role config does not declare 'role: {role}': {role_config_source}")

    installed: list[Path] = []
    config_target = Path("agents/config") / role
    prompt_target = Path("agents/prompts") / role
    shutil.copy2(role_config_source, stage / "default.yaml")

    identity_config_sources = _string_list(manifest, "identity_configs")
    for source_relative in identity_config_sources:
        source = _safe_source(team_root, source_relative)
        if not source.is_file():
            raise UnpackError(f"missing identity config: {source}")
        if source.name in RESERVED_CONFIG_NAMES:
            raise UnpackError(f"identity config uses a reserved name: {source.name}")
        target = config_target / source.name
        (stage / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, stage / target)
        installed.append(target)

    for source_relative in _string_list(manifest, "identity_classes"):
        source = _safe_source(team_root, source_relative)
        if not source.is_file():
            raise UnpackError(f"missing identity class: {source}")
        target = prompt_target / "identity_classes" / source.name
        (stage / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, stage / target)
        installed.append(target)

    for source_relative in _string_list(manifest, "prompts"):
        source = _safe_source(team_root, source_relative)
        if not source.is_file():
            raise UnpackError(f"missing prompt: {source}")
        target = prompt_target / source.name
        (stage / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, stage / target)
        installed.append(target)

    packs = manifest.get("skill_packs")
    if not isinstance(packs, list) or not packs:
        raise UnpackError("manifest field 'skill_packs' must be a non-empty list")
    for index, entry in enumerate(packs):
        if not isinstance(entry, dict):
            raise UnpackError(f"skill_packs[{index}] must be an object")
        source_name = _relative_path(entry.get("source"), f"skill_packs[{index}].source")
        target_name = _relative_path(entry.get("target"), f"skill_packs[{index}].target")
        domain = entry.get("domain")
        if domain not in {"cfd", "ml", "opt"}:
            raise UnpackError(f"skill_packs[{index}].domain must be cfd, ml, or opt")
        source = _safe_source(SKILLS_ROOT, source_name, tree=True)
        if not source.is_dir():
            raise UnpackError(f"missing skill pack: {source}")
        target = Path("skills") / target_name
        staged_target = stage / target
        _copy_tree_contents(source, staged_target)
        _copy_common_skills(domain, staged_target)
        gate = SKILLS_ROOT / "_gate" / f"gate-{domain}.sh"
        if not gate.is_file():
            raise UnpackError(f"missing gate script: {gate}")
        shutil.copy2(gate, staged_target / "gate.sh")
        os.chmod(staged_target / "gate.sh", 0o755)
        _validate_skill_tree(staged_target)
        installed.append(target)

    skills = manifest.get("skills", [])
    if not isinstance(skills, list):
        raise UnpackError("manifest field 'skills' must be a list")
    for index, entry in enumerate(skills):
        if not isinstance(entry, dict):
            raise UnpackError(f"skills[{index}] must be an object")
        source_name = _relative_path(entry.get("source"), f"skills[{index}].source")
        target_name = _relative_path(entry.get("target"), f"skills[{index}].target")
        source = _safe_source(SKILLS_ROOT, source_name, tree=True)
        if not (source / "SKILL.md").is_file():
            raise UnpackError(f"missing skill: {source / 'SKILL.md'}")
        target = Path("skills") / target_name
        shutil.copytree(source, stage / target)
        installed.append(target)

    for value in _yaml_scalar_values(role_config_text, "system_prompt"):
        prompt = _relative_path(value, "system_prompt")
        if not (stage / prompt_target / prompt).is_file():
            raise UnpackError(f"subagent prompt does not resolve: {prompt}")

    for value in _yaml_scalar_values(role_config_text, "skills_dir"):
        skills_dir = _relative_path(value, "skills_dir")
        if not (stage / skills_dir).is_dir():
            raise UnpackError(f"skills_dir does not resolve: {skills_dir}")

    for source_relative in identity_config_sources:
        source = _safe_source(team_root, source_relative)
        identity_text = source.read_text(encoding="utf-8")
        prompts = _yaml_scalar_values(identity_text, "prompt")
        if len(prompts) != 1:
            raise UnpackError(f"identity config must declare one prompt: {source}")
        prompt = _relative_path(prompts[0], "identity prompt")
        if not (stage / prompt_target / prompt).is_file():
            raise UnpackError(f"identity prompt does not resolve: {prompt}")
        for value in _yaml_scalar_values(identity_text, "skills_dir"):
            skills_path = _relative_path(value, "identity skills_dir")
            if not (stage / skills_path).is_dir():
                raise UnpackError(f"identity skills_dir does not resolve: {skills_path}")

    return installed


def _remove_owned(root: Path, ownership: dict[str, Any]) -> None:
    for relative in _owned_paths(ownership):
        target = _safe_target(root, relative)
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()


def _copy_path(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir() and not source.is_symlink():
        shutil.copytree(source, target)
    else:
        shutil.copy2(source, target)


def _rollback_install(
    root: Path,
    default_config: Path,
    backup: Path,
    ownership: dict[str, Any] | None,
    installed: list[Path],
    rollback_root: Path,
) -> None:
    prior_paths = [] if ownership is None else _owned_paths(ownership)
    for relative in {*(installed), *prior_paths}:
        target = _safe_target(root, relative)
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        elif target.exists() or target.is_symlink():
            target.unlink()

    _copy_path(rollback_root / "default.yaml", default_config)
    for relative in prior_paths:
        snapshot = rollback_root / relative
        if snapshot.exists() or snapshot.is_symlink():
            _copy_path(snapshot, _safe_target(root, relative))
    if ownership is None and backup.exists():
        backup.unlink()


def install(team: str, root: Path, mode: str) -> None:
    root = root.resolve()
    if mode != "copy":
        raise UnpackError("ScienceHands team mode currently requires --mode copy")
    team_root, manifest = _load_manifest(team)
    role = manifest.get("role")
    if not isinstance(role, str):
        raise UnpackError("manifest field 'role' must be a string")
    config_dir, _, default_config = _validate_target(root, role)
    backup = config_dir / "default.old"
    ownership_path = root / OWNERSHIP_FILENAME
    ownership = _load_json(ownership_path, "ownership manifest") if ownership_path.exists() else None

    if ownership is None and backup.exists():
        raise UnpackError(f"refusing to overwrite unowned backup: {backup}")
    if ownership is not None:
        backup_relative = _relative_path(ownership.get("backup_path"), "backup_path")
        if root / backup_relative != backup:
            raise UnpackError("ownership manifest points to an unexpected backup path")
        expected_hash = ownership.get("backup_sha256")
        if not backup.is_file() or expected_hash != _sha256(backup):
            raise UnpackError(f"protected backup is missing or modified: {backup}")

    with tempfile.TemporaryDirectory(prefix="sciencehands-team-") as tmp_dir:
        stage = Path(tmp_dir)
        installed = _prepare_stage(team_root, manifest, stage)
        rollback_root = stage / "rollback"
        rollback_root.mkdir()
        shutil.copy2(default_config, rollback_root / "default.yaml")

        prior_paths: list[Path] = []
        if ownership is not None:
            prior_paths = _owned_paths(ownership)
            for relative in prior_paths:
                current = _safe_target(root, relative)
                if current.exists() or current.is_symlink():
                    _copy_path(current, rollback_root / relative)

        for relative in installed:
            target = _safe_target(root, relative)
            previously_owned = relative in prior_paths
            if target.exists() and not previously_owned:
                raise UnpackError(f"refusing to overwrite unowned path: {target}")

        backup_checksum = _sha256(backup if ownership is not None else default_config)
        payload = {
            "schema_version": 1,
            "team": team,
            "source_revision": _source_revision(),
            "logical_role_config": manifest["role_config"],
            "installed_role_config": str(default_config.relative_to(root)),
            "backup_path": str(backup.relative_to(root)),
            "backup_sha256": backup_checksum,
            "installed_paths": [str(path) for path in installed],
        }
        staged_ownership = stage / OWNERSHIP_FILENAME
        staged_ownership.write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

        try:
            if ownership is None:
                os.replace(default_config, backup)
            else:
                _remove_owned(root, ownership)

            shutil.copy2(stage / "default.yaml", default_config)
            for relative in installed:
                source = stage / relative
                target = _safe_target(root, relative)
                if target.exists() or target.is_symlink():
                    if target.is_dir() and not target.is_symlink():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                _copy_path(source, target)
            os.replace(staged_ownership, ownership_path)
        except Exception:
            _rollback_install(
                root,
                default_config,
                backup,
                ownership,
                installed,
                rollback_root,
            )
            raise

    print(f"unpacked ScienceHands team '{team}' (copy) -> {root}")
    print("team role config is active as agents/config/cosolver/default.yaml")


def restore(root: Path) -> None:
    root = root.resolve()
    ownership_path = root / OWNERSHIP_FILENAME
    if not ownership_path.is_file():
        raise UnpackError(f"no managed ScienceHands overlay found at {root}")
    ownership = _load_json(ownership_path, "ownership manifest")
    backup = _safe_target(
        root, _relative_path(ownership.get("backup_path"), "backup_path")
    )
    default_config = _safe_target(
        root,
        _relative_path(ownership.get("installed_role_config"), "installed_role_config"),
    )
    expected_hash = ownership.get("backup_sha256")
    if not backup.is_file() or _sha256(backup) != expected_hash:
        raise UnpackError(f"protected backup is missing or modified: {backup}")

    with tempfile.TemporaryDirectory(prefix="sciencehands-restore-") as tmp_dir:
        restored_config = Path(tmp_dir) / "default.yaml"
        shutil.copy2(backup, restored_config)
        os.replace(restored_config, default_config)
    _remove_owned(root, ownership)
    backup.unlink()
    ownership_path.unlink()
    print(f"restored built-in ScienceHands role config at {default_config}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    operation = parser.add_mutually_exclusive_group(required=True)
    operation.add_argument("--team")
    operation.add_argument("--restore", action="store_true")
    parser.add_argument("--sciencehands-root", required=True, type=Path)
    parser.add_argument("--mode", choices=("copy", "symlink"), default="copy")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    root = args.sciencehands_root.expanduser().resolve()
    try:
        if args.restore:
            restore(root)
        else:
            install(args.team, root, args.mode)
    except UnpackError as error:
        print(f"unpack.sh: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

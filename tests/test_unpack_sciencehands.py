from __future__ import annotations

import contextlib
import io
import json
import importlib.util
import subprocess
import shutil
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
UNPACK_SCRIPT = REPO_ROOT / "scripts" / "unpack_sciencehands.py"
OWNERSHIP_FILE = ".sciencehands-awesome-contrib.json"
ACTIVE_TEAM_FILE = "_active_team.json"


def _load_unpack_module():
    module_path = REPO_ROOT / "scripts" / "unpack_sciencehands.py"
    spec = importlib.util.spec_from_file_location("unpack_sciencehands", module_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"could not load {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScienceHandsUnpackTests(unittest.TestCase):
    def test_top_level_skills_have_working_triggers(self) -> None:
        import yaml
        from openhands.sdk.context.skills import Skill

        examples = {
            "experimental-design": "Plan a factorial design for this experiment.",
            "exploratory-data-analysis": "Perform exploratory data analysis on this CSV.",
            "launch-hpc-job": "Use sbatch to submit the job.",
            "literature-search": "Find research papers on this topic.",
            "machine-learning": "Design a machine learning model for these measurements.",
            "peer-review": "Review this manuscript for reproducibility.",
            "perlmutter": "Check the NERSC allocation.",
            "pytorch-lightning": "Implement a LightningModule for this model.",
            "scholar-evaluation": "Evaluate this research idea using the supplied evidence.",
            "scientific-writing": "Write a scientific report from these results.",
            "statistical-analysis": "Compare groups and report effect sizes.",
            "statistical-power": "Calculate the minimum detectable effect.",
            "work-breakdown": "Split the work into worker tasks.",
        }
        paths = sorted((REPO_ROOT / "skills").glob("*/SKILL.md"))
        self.assertEqual({path.parent.name for path in paths}, set(examples))
        trigger_owners = {}
        for path in paths:
            with self.subTest(skill=path.parent.name):
                metadata = yaml.safe_load(path.read_text().split("---", 2)[1])
                self.assertIsInstance(metadata["triggers"], list)
                self.assertTrue(metadata["triggers"])
                skill = Skill.load(path)
                self.assertEqual(skill.name, path.parent.name)
                for trigger in metadata["triggers"]:
                    self.assertIsInstance(trigger, str)
                    self.assertTrue(trigger.strip())
                    normalized = " ".join(trigger.lower().split())
                    self.assertNotIn(normalized, trigger_owners, trigger_owners.get(normalized))
                    trigger_owners[normalized] = skill.name
                    self.assertTrue(skill.match_trigger(trigger))
                self.assertTrue(skill.match_trigger(f"/{skill.name}"))
                self.assertTrue(skill.match_trigger(examples[skill.name]))
                self.assertTrue(skill.match_trigger(examples[skill.name].upper()))
                self.assertFalse(skill.match_trigger("Hello, what can you help me with?"))

    def test_shell_entry_point_lists_repository_skills(self) -> None:
        completed = subprocess.run(
            ["./scripts/unpack.sh", "--list"],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("cfd-case-setup", completed.stdout)
        names = [line.split()[0] for line in completed.stdout.splitlines() if line.startswith("  ")]
        self.assertEqual(names.count("launch-hpc-job"), 1)
        self.assertEqual(names.count("hpc-run"), 1)
        self.assertNotIn("./unpack.sh", (REPO_ROOT / "README.md").read_text())

    def test_flattened_hpc_skills_are_distinct(self) -> None:
        for mode in ("copy", "symlink"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp) / "skills"
                completed = subprocess.run(
                    ["./scripts/unpack.sh", "--target", str(target), "--mode", mode],
                    cwd=REPO_ROOT, check=False, capture_output=True, text=True,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                for name, source in (
                    ("launch-hpc-job", REPO_ROOT / "skills" / "launch-hpc-job"),
                    ("hpc-run", REPO_ROOT / "skills" / "_common" / "hpc-run"),
                ):
                    installed = target / name
                    self.assertEqual(installed.is_symlink(), mode == "symlink")
                    source_files = {
                        path.relative_to(source): path.read_bytes()
                        for path in source.rglob("*") if path.is_file()
                    }
                    installed_files = {
                        path.relative_to(installed): path.read_bytes()
                        for path in installed.rglob("*") if path.is_file()
                    }
                    self.assertEqual(installed_files, source_files)
                    self.assertIn(f"name: {name}\n", (installed / "SKILL.md").read_text())
                    self.assertIn(f'"/{name}"', (installed / "SKILL.md").read_text())

    def test_installed_config_names_the_installed_identity_prompt(self) -> None:
        # The engine loads the prompt the installed config names; only the prompt the variation chose is copied.
        # Both arms of the aa/ba comparison must install a config whose `prompt:` exists on disk.
        for variation, lead_prompt in (("SH_CFD_TEAM_0", "cfd_scientist_agent.aa.j2"),
                                       ("SH_CFD_TEAM_0_BA", "cfd_scientist_agent.ba.j2")):
            with self.subTest(variation=variation), tempfile.TemporaryDirectory() as tmp:
                target = self._target(Path(tmp))
                done = self._run("--team", "cfd", "--variation", variation, "--sciencehands-root", str(target))
                self.assertEqual(done.returncode, 0, done.stderr)
                cfg_dir = target / "agents" / "config" / "cosolver"
                prompt_root = target / "agents" / "prompts" / "cosolver"
                checked = 0
                for cfg in sorted(cfg_dir.glob("*.yaml")):
                    named = [l.split(":", 1)[1].strip() for l in cfg.read_text().splitlines() if l.startswith("prompt:")]
                    if not named:
                        continue
                    self.assertEqual(len(named), 1, f"{cfg.name} has {len(named)} prompt lines")
                    self.assertTrue((prompt_root / named[0]).is_file(), f"{cfg.name} names {named[0]}, which was not installed")
                    checked += 1
                self.assertGreaterEqual(checked, 4)
                self.assertIn(lead_prompt, (cfg_dir / "cfd_scientist_agent.yaml").read_text())
                self.assertTrue((cfg_dir / "literature_agent.yaml").is_file())          # both full arms carry it
                import yaml
                role = yaml.safe_load((cfg_dir / "cfd.yaml").read_text())
                judge = next(a for a in role["cosolver_subagents"] if a["name"] == "cfd_judge")
                self.assertEqual(set(judge["mcpServers"]), {"hpc", "odr"})            # the judge's gap search
                self.assertEqual(judge["mcpServers"]["odr"], role["default"]["mcpServers"]["odr"])   # the lead's server
                self.assertTrue((prompt_root / "identity_classes" / "literature_agent.aa.j2").is_file())

    def test_the_cfd_install_has_no_plan_verifier_pack(self) -> None:
        # No CFD role reads the plan_verifier pack; the default team's plan_verifier_agent keeps it (tested below).
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            done = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA", "--sciencehands-root", str(target))
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue((target / "skills" / "cfd_architect" / "cfd-plan" / "SKILL.md").is_file())
            self.assertFalse((target / "skills" / "plan_verifier").exists())

    def test_cfd_variations_install_shared_hpc_skill_in_specialist_packs(self) -> None:
        source = REPO_ROOT / "skills" / "_common" / "hpc-run"
        source_files = {
            path.relative_to(source): path.read_bytes()
            for path in source.rglob("*") if path.is_file()
        }
        self.assertIn(Path("SKILL.md"), source_files)
        for variation in ("SH_CFD_TEAM_0", "SH_CFD_TEAM_0_BA", "SH_CFD_TEAM_1"):
            with self.subTest(variation=variation), tempfile.TemporaryDirectory() as tmp:
                target = self._target(Path(tmp))
                completed = self._run(
                    "--team", "cfd", "--variation", variation,
                    "--sciencehands-root", str(target), "--mode", "copy",
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                for pack in ("ml_scientist", "optimizer"):
                    installed = target / "skills" / pack / "hpc-run"
                    installed_files = {
                        path.relative_to(installed): path.read_bytes()
                        for path in installed.rglob("*") if path.is_file()
                    }
                    self.assertEqual(installed_files, source_files, pack)

    def test_the_site_table_sits_beside_every_site_skill(self) -> None:
        """docs/shared-source-of-truth/HPC_SITES.md is the one site table; the installer copies it beside each skill that resolves the active
        cluster, inside a pack (the worker's, the architect's) as well as a shared skill (ML and tuning)."""
        table = (REPO_ROOT / "docs" / "shared-source-of-truth" / "HPC_SITES.md").read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            completed = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA",
                                  "--sciencehands-root", str(target), "--mode", "copy")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            for skill in ("cfd_worker/cfd-hpc-site", "cfd_architect/cfd-site-recon", "ml_scientist/hpc-site-profile",
                          "optimizer/hpc-site-profile", "cosolver/hpc-health", "cfd_worker/hpc-health",
                          "ml_scientist/hpc-health", "optimizer/hpc-health"):
                with self.subTest(skill=skill):
                    self.assertEqual((target / "skills" / skill / "HPC_SITES.md").read_bytes(), table)

    def test_hpc_health_installs_for_the_roles_that_run_cluster_jobs(self) -> None:
        """hpc-health (preflight before a first cluster job, triage of a failed one) reaches the lead, the CFD worker
        and the ML and tuning agents, with its references; the analyst and judge packs do not carry it."""
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            completed = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA",
                                  "--sciencehands-root", str(target), "--mode", "copy")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            for pack in ("cosolver", "cfd_worker", "ml_scientist", "optimizer"):
                with self.subTest(pack=pack):
                    skill = target / "skills" / pack / "hpc-health"
                    self.assertTrue((skill / "SKILL.md").is_file())
                    self.assertTrue((skill / "references" / "problems.md").is_file())
            for pack in ("cfd_analyst", "cfd_judge", "cfd_architect"):
                with self.subTest(pack=pack):
                    self.assertFalse((target / "skills" / pack / "hpc-health").exists())

    def test_split_skills_install_with_their_references(self) -> None:
        """A skill split into a core and `references/` installs whole wherever it goes (the judge's copy of
        cfd-reference-data included): the core points at files that must be beside it."""
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            completed = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA",
                                  "--sciencehands-root", str(target), "--mode", "copy")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            for source, installed in (("cfd_worker/cfd-case-setup", "cfd_worker/cfd-case-setup"),
                                      ("cfd_worker/cfd-experiment", "cfd_worker/cfd-experiment"),
                                      ("cfd_worker/cfd-initial-mesh", "cfd_worker/cfd-initial-mesh"),
                                      ("cfd_worker/cfd-convergence", "cfd_worker/cfd-convergence"),
                                      ("cfd_analyst/cfd-reference-data", "cfd_analyst/cfd-reference-data"),
                                      ("cfd_analyst/cfd-reference-data", "cfd_judge/cfd-reference-data")):
                with self.subTest(installed=installed):
                    src = sorted((REPO_ROOT / "skills" / source / "references").glob("*.md"))
                    self.assertTrue(src)
                    dst = target / "skills" / installed / "references"
                    self.assertEqual({p.name: p.read_bytes() for p in dst.glob("*.md")},
                                     {p.name: p.read_bytes() for p in src})

    def test_every_role_with_the_shared_rules_has_the_board(self) -> None:
        """The shared rules name `board.py` (in the task-board skill) for every role that carries them, the task
        judge included (its push check before it pushes its review branch)."""
        source = REPO_ROOT / "skills" / "_common" / "task-board"
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            completed = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA",
                                  "--sciencehands-root", str(target), "--mode", "copy")
            self.assertEqual(completed.returncode, 0, completed.stderr)
            for pack in ("cosolver", "cfd_worker", "cfd_analyst", "cfd_architect", "cfd_judge", "ml_scientist",
                         "optimizer", "task_judge"):
                with self.subTest(pack=pack):
                    for name in ("SKILL.md", "board.py"):
                        self.assertEqual((target / "skills" / pack / "task-board" / name).read_bytes(),
                                         (source / name).read_bytes(), name)

    def test_scheduler_references_reach_only_packs_that_name_them(self) -> None:
        # _common/hpc-skills/ holds slurm, pbs, aurora, frontier under plain names; the prefix rule alone gave them
        # to every cfd pack, beside (and contradicting) cfd-hpc-site.
        refs = {d.name for d in (REPO_ROOT / "skills" / "_common" / "hpc-skills").iterdir() if (d / "SKILL.md").is_file()}
        self.assertEqual(refs, {"aurora", "frontier", "pbs", "slurm"})
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            completed = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA",
                "--sciencehands-root", str(target), "--mode", "copy",
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            leaked = sorted(str(p.relative_to(target)) for p in (target / "skills").glob("*/*") if p.name in refs)
            self.assertEqual(leaked, [])
        unpack = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp:
            unpack._copy_common_skills("cfd", Path(tmp), ["slurm"])
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["slurm"])

    def test_subagent_prompts_name_tools_for_their_server_count(self) -> None:
        # With one MCP server a sub-agent's tools keep their bare names; with two or more, fastmcp prefixes each with its
        # server's name (hpc_slurm_command, odr_conduct_deep_research). A prompt that teaches the wrong form sends every
        # tool call to a name that does not exist.
        import yaml
        role = yaml.safe_load((REPO_ROOT / "agent_teams" / "cfd" / "configs" / "cfd.yaml").read_text())
        for sub in role["cosolver_subagents"]:
            with self.subTest(sub["name"]):
                text = (REPO_ROOT / "agent_teams" / "cfd" / "prompts" / sub["system_prompt"]).read_text()
                if len(sub.get("mcpServers") or {}) >= 2:
                    self.assertNotIn("(one MCP server)", text)
                    self.assertIn("`hpc_slurm_command`", text)
                else:
                    self.assertNotIn("two MCP servers", text)

    def test_cfd_literature_agent_is_the_default_teams_unchanged(self) -> None:
        # The CFD team includes the default team's Literature Agent as-is. The installer reads only the team's own
        # directory, so the two files are copies; this keeps them from drifting apart.
        for rel in ("configs/literature_agent.yaml", "identity_classes/literature_agent.aa.j2"):
            with self.subTest(rel):
                self.assertEqual((REPO_ROOT / "agent_teams" / "cfd" / rel).read_bytes(),
                                 (REPO_ROOT / "agent_teams" / "default" / rel).read_bytes())

    def test_overlay_manifest_records_the_hash_of_each_installed_prompt(self) -> None:
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            target = self._target(Path(tmp))
            done = self._run("--team", "cfd", "--variation", "SH_CFD_TEAM_0_BA", "--sciencehands-root", str(target))
            self.assertEqual(done.returncode, 0, done.stderr)
            ov = json.loads((target / "skills" / "OVERLAY_MANIFEST.json").read_text())
            self.assertEqual(ov["variation_id"], "SH_CFD_TEAM_0_BA")
            lead = "agents/prompts/cosolver/identity_classes/cfd_scientist_agent.ba.j2"
            self.assertEqual(ov["files"][lead], hashlib.sha256((target / lead).read_bytes()).hexdigest())
            self.assertIn("skills/cfd_worker/cfd-case-setup/SKILL.md", ov["files"])
            restored = self._run("--restore", "--sciencehands-root", str(target))
            self.assertEqual(restored.returncode, 0, restored.stderr)
            self.assertFalse((target / "skills" / "OVERLAY_MANIFEST.json").exists())

    def _target(self, root: Path) -> Path:
        target = root / "sciencehands"
        config_dir = target / "agents" / "config" / "cosolver"
        prompt_dir = target / "agents" / "prompts" / "cosolver"
        skills_dir = target / "skills" / "cosolver"
        config_dir.mkdir(parents=True)
        prompt_dir.mkdir(parents=True)
        skills_dir.mkdir(parents=True)
        (config_dir / "default.yaml").write_text(
            "role: cosolver\noriginal: true\n", encoding="utf-8"
        )
        (prompt_dir / "system_prompt.aa.j2").write_text(
            "Built-in prompt\n", encoding="utf-8"
        )
        (prompt_dir / "default_worker.aa.j2").write_text(
            "Built-in worker prompt\n", encoding="utf-8"
        )
        return target

    def _run(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        # Invoke the installer directly with the interpreter running these
        # tests (guaranteed to have PyYAML), rather than through unpack.sh's
        # `exec python3 ...`, which resolves whatever `python3` is first on
        # PATH and may not have it installed.
        return subprocess.run(
            [sys.executable, str(UNPACK_SCRIPT), *arguments],
            cwd=REPO_ROOT,
            check=False,
            capture_output=True,
            text=True,
        )

    def test_default_variations_install_list_valued_skills(self) -> None:
        import yaml

        for variation in ("SH_DEFAULT_TEAM_0", "SH_DEFAULT_TEAM_1"):
            with self.subTest(variation=variation), tempfile.TemporaryDirectory() as tmp:
                target = self._target(Path(tmp))
                completed = self._run(
                    "--team", "default", "--variation", variation,
                    "--sciencehands-root", str(target),
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                config_dir = target / "agents/config/cosolver"
                config = yaml.safe_load((config_dir / "data_analysis_agent.yaml").read_text())
                self.assertEqual(config["skills_dir"], [
                    "skills/exploratory-data-analysis",
                    "skills/statistical-analysis",
                    "skills/statistical-power",
                ])
                for path in config["skills_dir"] + ["skills/plan_verifier"]:
                    self.assertTrue((target / path / "SKILL.md").is_file())
                self.assertEqual(
                    (config_dir / "default.yaml").read_text(),
                    "role: cosolver\noriginal: true\n",
                )
                self.assertEqual(
                    (config_dir / "plan_verifier_agent.yaml").exists(),
                    variation == "SH_DEFAULT_TEAM_0",
                )
                computational = yaml.safe_load(
                    (config_dir / "computational_scientist_agent.yaml").read_text()
                )
                self.assertEqual(computational["skills_dir"], [
                    "skills/launch-hpc-job", "skills/pytorch-lightning",
                ])
                source = REPO_ROOT / "skills" / "launch-hpc-job"
                installed = target / "skills" / "launch-hpc-job"
                self.assertEqual(
                    {path.relative_to(installed): path.read_bytes()
                     for path in installed.rglob("*") if path.is_file()},
                    {path.relative_to(source): path.read_bytes()
                     for path in source.rglob("*") if path.is_file()},
                )
                prompt = target / "agents/prompts/cosolver" / computational["prompt"]
                self.assertIn("`launch-hpc-job`", prompt.read_text())
                self.assertFalse((target / "skills" / "hpc-run").exists())

    def test_default_variations_reuse_builtin_worker_prompt(self) -> None:
        for variation in ("SH_DEFAULT_TEAM_0", "SH_DEFAULT_TEAM_1"):
            with self.subTest(variation=variation), tempfile.TemporaryDirectory() as tmp:
                target = self._target(Path(tmp))
                relative = Path("agents/prompts/cosolver/default_worker.aa.j2")
                for _ in range(2):
                    completed = self._run(
                        "--variation", variation, "--sciencehands-root", str(target),
                    )
                    self.assertEqual(completed.returncode, 0, completed.stderr)
                    ownership = json.loads((target / OWNERSHIP_FILE).read_text())
                    self.assertNotIn(str(relative), ownership["installed_paths"])
                    self.assertEqual(
                        (target / relative).read_text(), "Built-in worker prompt\n",
                    )
                restored = self._run("--restore", "--sciencehands-root", str(target))
                self.assertEqual(restored.returncode, 0, restored.stderr)
                self.assertEqual((target / relative).read_text(), "Built-in worker prompt\n")

    def test_subagent_prompt_must_survive_overlay_replacement(self) -> None:
        for state in ("missing", "owned-file", "owned-directory", "symlink"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as tmp:
                target = self._target(Path(tmp))
                relative = Path("agents/prompts/cosolver/default_worker.aa.j2")
                prompt = target / relative
                if state == "missing":
                    prompt.unlink()
                elif state == "symlink":
                    prompt.unlink()
                    prompt.symlink_to(target / "agents/prompts/cosolver/system_prompt.aa.j2")
                else:
                    owned = relative if state == "owned-file" else relative.parent
                    (target / OWNERSHIP_FILE).write_text(json.dumps({
                        "installed_paths": [str(owned)], "mcp_root": "sibling",
                    }))
                completed = self._run(
                    "--variation", "SH_DEFAULT_TEAM_0", "--sciencehands-root", str(target),
                )
                self.assertNotEqual(completed.returncode, 0)
                expected = "symlink" if state == "symlink" else "subagent prompt does not resolve"
                self.assertIn(expected, completed.stderr)
                self.assertFalse((target / ACTIVE_TEAM_FILE).exists())
                if state != "missing":
                    self.assertTrue(prompt.exists())

    def test_identity_skills_dir_yaml_forms_are_validated(self) -> None:
        module = _load_unpack_module()
        cases = [
            ("skills_dir: skills/probe\n", None),
            ("skills_dir: [skills/probe] # inline list\n", None),
            ("skills_dir:\n  - skills/probe\n", None),
            ("skills_dir: []\n", None),
            ("# skills_dir: skills/missing\n", None),
            ("skills_dir: [skills/probe, skills/missing]\n", "does not resolve: skills/missing"),
            ("skills_dir:\n  - skills/probe\n  - skills/missing\n", "does not resolve: skills/missing"),
            ("skills_dir: [../outside]\n", "safe relative path"),
            ("skills_dir: [/outside]\n", "safe relative path"),
            ("skills_dir: [skills/probe, 123]\n", "non-empty string"),
            ("skills_dir: ['']\n", "non-empty string"),
            ("skills_dir: null\n", "must be a string or list"),
            ("skills_dir: false\n", "must be a string or list"),
            ("skills_dir: {path: skills/probe}\n", "must be a string or list"),
            ("skills_dir: [\n", "invalid identity config"),
        ]
        for skills_text, error in cases:
            with self.subTest(skills_text=skills_text), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                team = root / "team"
                team.mkdir()
                (team / "role.yaml").write_text("role: cosolver\n")
                (team / "probe.yaml").write_text("identity_class: probe\n" + skills_text)
                (team / "probe.j2").write_text("Probe prompt\n")
                skill = root / "skills/probe"
                skill.mkdir(parents=True)
                (skill / "SKILL.md").write_text("# Probe\n")
                manifest = {
                    "team": "probe", "role": "cosolver", "role_config": "role.yaml",
                    "identity_classes": {"probe": {"config": "probe.yaml", "prompt": "probe.j2"}},
                    "skills": [{"source": "probe", "target": "probe"}],
                }
                with mock.patch.object(module, "SKILLS_ROOT", root / "skills"):
                    if error:
                        with self.assertRaisesRegex(module.UnpackError, error):
                            module._prepare_stage(
                                team, manifest, "probe", {"identities": ["probe"]}, root / "stage",
                            )
                    else:
                        module._prepare_stage(
                            team, manifest, "probe", {"identities": ["probe"]}, root / "stage",
                        )

    def test_cfd_variation_is_materialized_alongside_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))

            completed = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_0",
                "--sciencehands-root", str(target), "--mode", "copy",
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            config_dir = target / "agents" / "config" / "cosolver"
            # The built-in default.yaml is never touched.
            self.assertEqual(
                (config_dir / "default.yaml").read_text(encoding="utf-8"),
                "role: cosolver\noriginal: true\n",
            )
            self.assertEqual(
                (config_dir / "cfd.yaml").read_bytes(),
                (REPO_ROOT / "agent_teams" / "cfd" / "configs" / "cfd.yaml").read_bytes(),
            )
            self.assertTrue((config_dir / "cfd_scientist_agent.yaml").is_file())
            self.assertTrue((config_dir / "parameter_tuning_agent.yaml").is_file())
            self.assertTrue(
                (
                    target / "agents" / "prompts" / "cosolver" / "identity_classes"
                    / "cfd_scientist_agent.aa.j2"
                ).is_file()
            )
            self.assertTrue(
                (
                    target / "agents" / "prompts" / "cosolver" / "cfd_worker_system_prompt.aa.j2"
                ).is_file()
            )
            self.assertTrue(
                (target / "skills" / "cfd_worker" / "cfd-case-setup" / "SKILL.md").is_file()
            )
            self.assertTrue((target / "skills" / "cfd_worker" / "gate.sh").is_file())
            self.assertTrue(
                (
                    target.parent / "thes_mcp" / "third_party" / "hpc" / "mcp_server.py"
                ).is_file()
            )
            self.assertFalse((target / "thes_mcp").exists())
            self.assertFalse((target / "mcp" / "hpc").exists())

            ownership = json.loads((target / OWNERSHIP_FILE).read_text(encoding="utf-8"))
            self.assertEqual(ownership["team"], "cfd")
            self.assertEqual(ownership["variation_id"], "SH_CFD_TEAM_0")

            active_team = json.loads((target / ACTIVE_TEAM_FILE).read_text(encoding="utf-8"))
            self.assertEqual(active_team["team"], "cfd")
            self.assertEqual(active_team["variation_id"], "SH_CFD_TEAM_0")
            self.assertEqual(active_team["role_config"], "cfd.yaml")
            self.assertIn("parameter_tuning_agent", active_team["installed_identities"])

    def test_variation_disables_an_identity_and_overrides_skills_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))

            completed = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_1",
                "--sciencehands-root", str(target), "--mode", "copy",
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            config_dir = target / "agents" / "config" / "cosolver"
            self.assertFalse((config_dir / "parameter_tuning_agent.yaml").exists())
            ml_config = (config_dir / "machine_learning_agent.yaml").read_text(encoding="utf-8")
            self.assertIn("skills_dir: skills/optimizer", ml_config)
            self.assertNotIn("skills_dir: skills/ml_scientist", ml_config)

    def test_switching_variation_removes_the_previously_installed_identity(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))
            arguments_common = (
                "--team", "cfd", "--sciencehands-root", str(target), "--mode", "copy",
            )
            first = self._run(*arguments_common, "--variation", "SH_CFD_TEAM_0")
            self.assertEqual(first.returncode, 0, first.stderr)
            config_dir = target / "agents" / "config" / "cosolver"
            self.assertTrue((config_dir / "parameter_tuning_agent.yaml").exists())

            second = self._run(*arguments_common, "--variation", "SH_CFD_TEAM_1")

            self.assertEqual(second.returncode, 0, second.stderr)
            self.assertFalse((config_dir / "parameter_tuning_agent.yaml").exists())
            self.assertTrue((config_dir / "cfd_scientist_agent.yaml").exists())

    def test_team_without_variation_flag_uses_first_declared_variation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))

            completed = self._run(
                "--team", "cfd", "--sciencehands-root", str(target), "--mode", "copy"
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            active_team = json.loads((target / ACTIVE_TEAM_FILE).read_text(encoding="utf-8"))
            # The first declared variation is the default; the team lists the one to install (not a retired one) first.
            self.assertEqual(active_team["variation_id"], "SH_CFD_TEAM_0_BA")

    def test_restore_removes_the_overlay_and_leaves_default_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))
            install = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_0",
                "--sciencehands-root", str(target), "--mode", "copy",
            )
            self.assertEqual(install.returncode, 0, install.stderr)

            restored = self._run("--restore", "--sciencehands-root", str(target))

            self.assertEqual(restored.returncode, 0, restored.stderr)
            config_dir = target / "agents" / "config" / "cosolver"
            self.assertEqual(
                (config_dir / "default.yaml").read_text(encoding="utf-8"),
                "role: cosolver\noriginal: true\n",
            )
            self.assertFalse((config_dir / "cfd.yaml").exists())
            self.assertFalse((config_dir / "cfd_scientist_agent.yaml").exists())
            self.assertFalse((target / "skills" / "cfd_worker").exists())
            self.assertFalse((target.parent / "thes_mcp" / "third_party" / "hpc").exists())
            self.assertFalse((target / OWNERSHIP_FILE).exists())
            self.assertFalse((target / ACTIVE_TEAM_FILE).exists())

    def test_restore_rejects_legacy_in_tree_mcp_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))
            legacy_mcp = target / "thes_mcp" / "hpc"
            shutil.copytree(REPO_ROOT / "mcp" / "hpc", legacy_mcp)
            (target / OWNERSHIP_FILE).write_text(
                json.dumps({"installed_paths": ["thes_mcp/hpc"]}) + "\n",
                encoding="utf-8",
            )

            restored = self._run("--restore", "--sciencehands-root", str(target))

            self.assertNotEqual(restored.returncode, 0)
            self.assertIn("legacy MCP path is no longer supported", restored.stderr)
            self.assertTrue(legacy_mcp.exists())

    def test_unknown_team_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))

            completed = self._run(
                "--team", "missing", "--sciencehands-root", str(target), "--mode", "copy"
            )

            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("unknown team", completed.stderr.lower())

    def test_unknown_variation_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))

            completed = self._run(
                "--team", "cfd", "--variation", "NOT_A_REAL_VARIATION",
                "--sciencehands-root", str(target), "--mode", "copy",
            )

            self.assertNotEqual(completed.returncode, 0)

    def test_unowned_skill_directory_is_not_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir))
            local_file = target / "skills" / "cfd_worker" / "local-only.txt"
            local_file.parent.mkdir(parents=True)
            local_file.write_text("preserve me\n", encoding="utf-8")

            completed = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_0",
                "--sciencehands-root", str(target), "--mode", "copy",
            )

            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("refusing to overwrite unowned path", completed.stderr)
            self.assertEqual(local_file.read_text(encoding="utf-8"), "preserve me\n")

    def test_symlinked_skills_root_is_rejected_without_touching_external_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root)
            external = root / "external-skills"
            worker = external / "cfd_worker"
            worker.mkdir(parents=True)
            marker = worker / "local-only.txt"
            marker.write_text("outside target\n", encoding="utf-8")
            shutil.rmtree(target / "skills")
            (target / "skills").symlink_to(external, target_is_directory=True)

            completed = self._run(
                "--team", "cfd", "--variation", "SH_CFD_TEAM_0",
                "--sciencehands-root", str(target), "--mode", "copy",
            )

            self.assertNotEqual(completed.returncode, 0)
            self.assertIn("symlink", completed.stderr.lower())
            self.assertEqual(marker.read_text(encoding="utf-8"), "outside target\n")

    def test_copy_failure_rolls_back_original_tree(self) -> None:
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = self._target(Path(tmp_dir)).resolve()
            original_copy2 = module.shutil.copy2

            def fail_on_live_prompt(source, destination, *args, **kwargs):
                destination_path = Path(destination)
                if target in destination_path.parents and destination_path.suffix == ".j2":
                    raise OSError("injected live-copy failure")
                return original_copy2(source, destination, *args, **kwargs)

            with mock.patch.object(module.shutil, "copy2", side_effect=fail_on_live_prompt):
                with self.assertRaises(OSError):
                    module.install("cfd", "SH_CFD_TEAM_0", target, "copy")

            config_dir = target / "agents" / "config" / "cosolver"
            self.assertEqual(
                (config_dir / "default.yaml").read_text(encoding="utf-8"),
                "role: cosolver\noriginal: true\n",
            )
            self.assertFalse((config_dir / "cfd.yaml").exists())
            self.assertFalse((config_dir / "cfd_scientist_agent.yaml").exists())
            self.assertFalse((target / OWNERSHIP_FILE).exists())
            self.assertFalse((target / ACTIVE_TEAM_FILE).exists())

    # -- SKILL.md description length gate -------------------------------------
    def _skills_copy_with_probe_skill(self, root: Path, description_length: int) -> tuple[Path, Path]:
        """Copy skills/ into `root` and add a cfd_worker skill whose folded `>`
        description parses to exactly `description_length` characters."""
        skills_copy = root / "skills-copy"
        shutil.copytree(REPO_ROOT / "skills", skills_copy)
        probe = skills_copy / "cfd_worker" / "zz-description-probe"
        probe.mkdir()
        # YAML folds the wrapped lines back into single spaces and keeps one
        # trailing newline, so the parsed string is body + "\n".
        body = ("abcd " * (description_length // 5 + 1))[: description_length - 1]
        folded = "\n".join("  " + line for line in textwrap.wrap(body, 70))
        (probe / "SKILL.md").write_text(
            "---\n"
            "name: zz-description-probe\n"
            f"description: >\n{folded}\n"
            'triggers: ["/zz-description-probe"]\n'
            "version: 0.0.1\n"
            "---\n\n# zz-description-probe\n",
            encoding="utf-8",
        )
        return skills_copy, probe / "SKILL.md"

    def test_skill_description_over_1024_characters_is_rejected(self) -> None:
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root).resolve()
            skills_copy, probe_md = self._skills_copy_with_probe_skill(root, 1100)
            self.assertEqual(len(module._skill_description(probe_md)), 1100)

            with mock.patch.object(module, "SKILLS_ROOT", skills_copy):
                with self.assertRaises(module.UnpackError) as context:
                    with contextlib.redirect_stdout(io.StringIO()):
                        module.install("cfd", "SH_CFD_TEAM_0", target, "copy")

            message = str(context.exception)
            self.assertIn("exceeds 1024 characters (1100)", message)
            self.assertIn("zz-description-probe", message)
            # Nothing was installed: the gate runs while staging.
            self.assertFalse((target / "skills" / "cfd_worker").exists())
            self.assertFalse((target / OWNERSHIP_FILE).exists())

    def test_skill_description_over_900_characters_installs_with_warning(self) -> None:
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root).resolve()
            skills_copy, probe_md = self._skills_copy_with_probe_skill(root, 950)
            self.assertEqual(len(module._skill_description(probe_md)), 950)

            stderr = io.StringIO()
            with mock.patch.object(module, "SKILLS_ROOT", skills_copy):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
                    module.install("cfd", "SH_CFD_TEAM_0", target, "copy")

            warning = stderr.getvalue()
            self.assertIn("WARNING", warning)
            self.assertIn("950 characters", warning)
            self.assertIn("zz-description-probe", warning)
            self.assertTrue(
                (target / "skills" / "cfd_worker" / "zz-description-probe" / "SKILL.md").is_file()
            )

    # -- shared skills in a team sub-folder (skills/_common/cfd/, skills/_gate/cfd/) -----
    def test_team_subfolder_skills_install_and_leftover_folders_are_ignored(self) -> None:
        # After a move, git leaves an old skill folder behind when it still holds an ignored __pycache__/. Such a
        # folder has no SKILL.md: it must neither install as a skill nor collide with another leftover.
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root).resolve()
            skills_copy = root / "skills-copy"
            shutil.copytree(REPO_ROOT / "skills", skills_copy)
            for old in ("cfd-old-lib-a", "cfd-old-lib-b"):
                (skills_copy / "_common" / old / "__pycache__").mkdir(parents=True)
                (skills_copy / "_common" / old / "__pycache__" / "x.cpython-312.pyc").write_bytes(b"\0")
            with mock.patch.object(module, "SKILLS_ROOT", skills_copy):
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    module.install("cfd", "SH_CFD_TEAM_0", target, "copy")
            worker = target / "skills" / "cfd_worker"
            self.assertTrue((worker / "cfd-tuning-lib" / "SKILL.md").is_file())     # from skills/_common/cfd/
            self.assertTrue((worker / "cfd-campaign-lib" / "SKILL.md").is_file())   # from skills/_common/
            self.assertFalse((worker / "__pycache__").exists())
            self.assertFalse((worker / "cfd-old-lib-a").exists())

    def test_gate_script_in_two_places_is_rejected(self) -> None:
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root).resolve()
            skills_copy = root / "skills-copy"
            shutil.copytree(REPO_ROOT / "skills", skills_copy)
            shutil.copy2(skills_copy / "_gate" / "cfd" / "gate-cfd.sh", skills_copy / "_gate" / "gate-cfd.sh")
            with mock.patch.object(module, "SKILLS_ROOT", skills_copy):
                with self.assertRaises(module.UnpackError) as context:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        module.install("cfd", "SH_CFD_TEAM_0", target, "copy")
            self.assertIn("gate script in two places", str(context.exception))

    def test_duplicate_shared_skill_name_is_rejected(self) -> None:
        # Packs receive shared skills by name, so the same name at the top level and in a team sub-folder is refused.
        module = _load_unpack_module()
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target = self._target(root).resolve()
            skills_copy = root / "skills-copy"
            shutil.copytree(REPO_ROOT / "skills", skills_copy)
            shutil.copytree(skills_copy / "_common" / "environment", skills_copy / "_common" / "cfd" / "environment")
            with mock.patch.object(module, "SKILLS_ROOT", skills_copy):
                with self.assertRaises(module.UnpackError) as context:
                    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                        module.install("cfd", "SH_CFD_TEAM_0", target, "copy")
            self.assertIn("two shared skills named 'environment'", str(context.exception))


if __name__ == "__main__":
    unittest.main()

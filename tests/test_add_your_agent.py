from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SCAFFOLD = ROOT / "add-your-agent" / "scripts" / "create_team.py"


class AddYourAgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "contrib"
        (self.repo / "agent_teams").mkdir(parents=True)
        shutil.copytree(ROOT / "agent_teams" / "default", self.repo / "agent_teams" / "default")
        shutil.copytree(ROOT / "skills", self.repo / "skills")
        shutil.copytree(ROOT / "mcp", self.repo / "mcp")
        (self.repo / "scripts").mkdir()
        shutil.copy2(ROOT / "scripts" / "unpack_sciencehands.py", self.repo / "scripts")
        self.source = self.root / "source-skills"
        skill = self.source / "new-analysis"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            "---\nname: new-analysis\ndescription: Analyze the supplied model.\n---\nRead reference.md.\n"
        )
        (skill / "reference.md").write_text("Reference content\n")
        self.prompt = self.root / "prompt.j2"
        self.prompt.write_text("<IDENTITY_CLASS>Read new-analysis.</IDENTITY_CLASS>\n")

    def run_scaffold(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCAFFOLD), "--repo-root", str(self.repo),
             "--team", "trace", "--agent", "trace_agent",
             "--skills-dir", str(self.source), "--prompt-file", str(self.prompt),
             "--description", "Analyze models", "--consult-on", "Model analysis",
             "--limitations", "No experiments", *extra],
            text=True, capture_output=True, check=False,
        )

    def test_skill_metadata_follows_specification(self) -> None:
        skill = ROOT / "add-your-agent" / "SKILL.md"
        parts = skill.read_text().split("---", 2)
        self.assertEqual(parts[0], "")
        meta = yaml.safe_load(parts[1])
        self.assertEqual(meta["name"], skill.parent.name)
        self.assertRegex(meta["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(meta["name"]), 64)
        self.assertTrue(meta["description"].strip())
        self.assertLessEqual(len(meta["description"]), 1024)
        self.assertLessEqual(len(meta["compatibility"]), 500)
        self.assertTrue(set(meta) <= {"name", "description", "license", "compatibility", "metadata", "allowed-tools"})
        for path in ("scripts/create_team.py", "references/atomistic-example.md"):
            self.assertTrue((skill.parent / path).is_file())

    def test_scaffolds_selected_variation_and_installs(self) -> None:
        base_manifest = self.repo / "agent_teams" / "default" / "team_config.yaml"
        base = yaml.safe_load(base_manifest.read_text())
        base["variations"]["SH_DEFAULT_TEAM_1"]["overrides"] = {
            "literature_agent": {"skills_dir": "skills/experimental-design"}
        }
        base_manifest.write_text(yaml.safe_dump(base, sort_keys=False))
        original = base_manifest.read_bytes()

        result = self.run_scaffold()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("base: SH_DEFAULT_TEAM_1", result.stdout)
        self.assertEqual(base_manifest.read_bytes(), original)
        team = self.repo / "agent_teams" / "trace"
        manifest = yaml.safe_load((team / "team_config.yaml").read_text())
        variation = manifest["variations"]["SH_TRACE_TEAM_0"]
        self.assertEqual(variation["identities"], base["variations"]["SH_DEFAULT_TEAM_1"]["identities"] + ["trace_agent"])
        self.assertEqual(variation["overrides"], base["variations"]["SH_DEFAULT_TEAM_1"]["overrides"])
        self.assertEqual((self.repo / "skills" / "trace_agent" / "new-analysis" / "reference.md").read_text(), "Reference content\n")
        self.assertEqual((team / "identity_classes" / "trace_agent.aa.j2").read_text(), self.prompt.read_text())

        target = self.root / "sciencehands"
        config = target / "agents" / "config" / "cosolver"
        prompts = target / "agents" / "prompts" / "cosolver"
        config.mkdir(parents=True)
        prompts.mkdir(parents=True)
        (config / "default.yaml").write_text("role: cosolver\n")
        (prompts / "default_worker.aa.j2").write_text("Worker\n")
        install = subprocess.run(
            [sys.executable, str(self.repo / "scripts" / "unpack_sciencehands.py"),
             "--team", "trace", "--sciencehands-root", str(target)],
            text=True, capture_output=True, check=False,
        )
        self.assertEqual(install.returncode, 0, install.stderr)
        installed = yaml.safe_load((config / "trace_agent.yaml").read_text())
        self.assertEqual(installed["skills_dir"], ["skills/trace_agent/new-analysis"])
        self.assertEqual(yaml.safe_load((config / "literature_agent.yaml").read_text())["skills_dir"], "skills/experimental-design")
        self.assertFalse((config / "plan_verifier_agent.yaml").exists())
        self.assertTrue((target / "skills" / "trace_agent" / "new-analysis" / "reference.md").is_file())
        self.assertTrue((prompts / "identity_classes" / "trace_agent.aa.j2").is_file())

    def test_rejects_bad_inputs_without_creating_destinations(self) -> None:
        cases = [
            (("--base-variation", "SH_MISSING"), "unknown or empty"),
            (("--team", "../escape"), "team must"),
            (("--skills-dir", str(self.repo / "skills" / "literature-search")), "already exists in catalog"),
        ]
        for arguments, message in cases:
            with self.subTest(arguments=arguments):
                result = self.run_scaffold(*arguments)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(message, result.stderr)
                self.assertFalse((self.repo / "agent_teams" / "trace").exists())
                self.assertFalse((self.repo / "skills" / "trace_agent").exists())

        (self.source / "new-analysis" / "SKILL.md").write_text("---\nname: wrong\ndescription: Test\n---\n")
        result = self.run_scaffold()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("skill name must match", result.stderr)
        self.assertFalse((self.repo / "agent_teams" / "trace").exists())

    def test_does_not_overwrite_existing_team(self) -> None:
        team = self.repo / "agent_teams" / "trace"
        team.mkdir()
        (team / "keep").write_text("unchanged")
        result = self.run_scaffold()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination already exists", result.stderr)
        self.assertEqual((team / "keep").read_text(), "unchanged")
        self.assertFalse((self.repo / "skills" / "trace_agent").exists())

    def test_accepts_single_skill_and_rejects_duplicate_variation(self) -> None:
        other = self.repo / "agent_teams" / "other"
        other.mkdir()
        (other / "team_config.yaml").write_text("variations:\n  SH_TRACE_TEAM_0: {}\n")
        result = self.run_scaffold("--skills-dir", str(self.source / "new-analysis"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("variation already exists", result.stderr)
        (other / "team_config.yaml").write_text("variations:\n  SH_OTHER_TEAM_0: {}\n")
        result = self.run_scaffold("--skills-dir", str(self.source / "new-analysis"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.repo / "skills" / "trace_agent" / "new-analysis" / "SKILL.md").is_file())

    def test_selects_numerically_highest_or_explicit_variation(self) -> None:
        manifest_path = self.repo / "agent_teams" / "default" / "team_config.yaml"
        manifest = yaml.safe_load(manifest_path.read_text())
        manifest["variations"]["SH_DEFAULT_TEAM_10"] = {
            "identities": ["literature_agent"], "description": "Test variation"
        }
        manifest_path.write_text(yaml.safe_dump(manifest, sort_keys=False))
        result = self.run_scaffold()
        self.assertEqual(result.returncode, 0, result.stderr)
        derived = yaml.safe_load((self.repo / "agent_teams" / "trace" / "team_config.yaml").read_text())
        self.assertEqual(derived["variations"]["SH_TRACE_TEAM_0"]["identities"], ["literature_agent", "trace_agent"])

        other_skill = self.root / "other-analysis"
        other_skill.mkdir()
        (other_skill / "SKILL.md").write_text("---\nname: other-analysis\ndescription: Analyze models.\n---\n")
        result = self.run_scaffold(
            "--team", "other", "--agent", "other_agent", "--base-variation", "SH_DEFAULT_TEAM_0",
            "--skills-dir", str(other_skill),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        derived = yaml.safe_load((self.repo / "agent_teams" / "other" / "team_config.yaml").read_text())
        self.assertEqual(derived["variations"]["SH_OTHER_TEAM_0"]["identities"], manifest["variations"]["SH_DEFAULT_TEAM_0"]["identities"] + ["other_agent"])


if __name__ == "__main__":
    unittest.main()

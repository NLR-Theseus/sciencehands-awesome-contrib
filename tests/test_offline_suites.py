"""Every offline check of the agent surface, in one pytest run.

    python3 -m pytest tests/ -q

The libraries, gates and loader checks each carry their own known-answer suite. Run one by one, a suite that was
never run looks the same as one that passed. This file runs all of them. Each must exit 0, print its own pass line,
and report AT LEAST the case count recorded below. A suite that quietly stops running cases fails here; when cases
are added, raise the floor.

Nothing here touches a cluster, a container or the network.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SK = REPO / "skills"
CAMPAIGN_LIB = SK / "_common" / "cfd-campaign-lib" / "campaign_lib.py"

# (label, argv, pass-line regex, minimum case count or None)
SUITES = [
    ("campaign_lib", [sys.executable, str(CAMPAIGN_LIB), "selftest"],
     r"PASS selftest: campaign_lib agrees with all (\d+) known-answer cases", 278),
    ("postprocess_lib", [sys.executable, str(SK / "_common/cfd-postprocess-lib/postprocess_lib.py"), "selftest"],
     r"PASS selftest: postprocess_lib agrees with all (\d+) known-answer cases", 35),
    ("tuning_lib", [sys.executable, str(SK / "_common/cfd-tuning-lib/tuning_lib.py"), "selftest"],
     r"PASS selftest: tuning_lib (\d+) known-answer cases", 76),
    ("ml_lib", [sys.executable, str(SK / "_common/cfd-ml-lib/ml_lib.py"), "selftest"],
     r"PASS selftest: ml_lib (\d+) known-answer cases", 95),
    ("case_lib", [sys.executable, str(SK / "cfd_worker/cfd-case-setup/case_lib.py"), "selftest"],
     r"PASS selftest: case_lib agrees with all (\d+) known-answer cases", 18),
    ("feature_parity", [sys.executable, str(SK / "_common/cfd-examples/cases/mit_closure_challenge/check_feature_parity.py"), "selftest"],
     r"PASS selftest: check_feature_parity agrees with all (\d+) known-answer cases", 13),
    ("check_skill_loading selftest", [sys.executable, str(REPO / "scripts/check_skill_loading.py"), "selftest"],
     r"PASS selftest: check_skill_loading agrees with all (\d+) known-answer cases", 21),
    ("check_skill_loading", [sys.executable, str(REPO / "scripts/check_skill_loading.py")],
     r"(?m)^PASS\s+every skill loads", None),
    ("check_skill_triggers", [sys.executable, str(REPO / "scripts/check_skill_triggers.py")],
     r"no trigger collisions", None),
    ("gate-ml selftest", ["bash", str(SK / "_gate/gate-ml.sh"), "selftest"],
     r"PASS selftest: mlcheck agrees with all (\d+) known-answer cases", 20),
    ("gate-opt selftest", ["bash", str(SK / "_gate/gate-opt.sh"), "selftest"],
     r"PASS selftest: optcheck agrees with all (\d+) known-answer cases", 16),
    ("gate-cfd fixtures", ["bash", str(SK / "_common/cfd-campaign-lib/tests/run_gate_fixtures.sh")],
     r">>> FIXTURE TEST PASS", None),
    ("gate-cfd logs", ["bash", str(SK / "_gate/tests/run_gate_logs.sh")],
     r">>> GATE LOG TEST PASS", None),
]


def _run(argv, timeout=600):
    p = subprocess.run(argv, cwd=REPO, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout + p.stderr


class OfflineSuites(unittest.TestCase):
    def test_suites(self):
        for label, argv, pat, floor in SUITES:
            with self.subTest(suite=label):
                rc, out = _run(argv)
                tail = "\n".join(out.strip().splitlines()[-15:])
                self.assertEqual(rc, 0, f"{label} exited {rc}:\n{tail}")
                m = re.search(pat, out)
                self.assertIsNotNone(m, f"{label} exited 0 but printed no pass line matching {pat!r}:\n{tail}")
                if floor is not None:
                    self.assertGreaterEqual(int(m.group(1)), floor,
                                            f"{label} ran {m.group(1)} cases, fewer than the {floor} recorded: a case stopped running")

    def test_gates_parse(self):
        for g in ("gate-cfd.sh", "gate-ml.sh", "gate-opt.sh"):
            with self.subTest(gate=g):
                rc, out = _run(["bash", "-n", str(SK / "_gate" / g)])
                self.assertEqual(rc, 0, out)


class StudyRecordRowsInSpecialistGates(unittest.TestCase):
    """The ML and tuning gates carry the same SKILLREAD / OVERLAYPROV block. Two copies drift unless something
    compares them, and a gate that reads a record format the library does not write passes nothing real."""

    START, END = "# --- SKILLREAD / OVERLAYPROV", "verdict = {"

    def _block(self, gate):
        s = (SK / "_gate" / gate).read_text()
        i = s.index(self.START)
        return s[i:s.index(self.END, i)]

    def test_block_is_identical_in_both_gates(self):
        self.assertEqual(self._block("gate-ml.sh"), self._block("gate-opt.sh"))

    def test_gates_read_what_campaign_lib_writes(self):
        for gate, check, role, manifest in (("gate-ml.sh", "mlcheck", "machine_learning_agent", "ml_manifest.json"),
                                            ("gate-opt.sh", "optcheck", "parameter_tuning_agent", "opt_manifest.json")):
            with self.subTest(gate=gate), tempfile.TemporaryDirectory() as t:
                t = Path(t)
                for name in ("skill-opened", "skill-not-opened"):
                    (t / "sk" / name).mkdir(parents=True)
                    (t / "sk" / name / "SKILL.md").write_text(f"# {name}\n")
                study = t / "study"; study.mkdir()
                (study / manifest).write_text(json.dumps(
                    {"skills_required": [f"{role}:skill-opened", f"{role}:skill-not-opened"]}))
                rc, out = _run([sys.executable, str(CAMPAIGN_LIB), "record_skill_read", str(study),
                                str(t / "sk" / "skill-opened" / "SKILL.md"), "--role", role])
                self.assertEqual(rc, 0, out)
                rc, out = _run(["bash", str(SK / "_gate" / gate), check, str(study / manifest)])
                line = next((l for l in out.splitlines() if "SKILLREAD" in l), "")
                self.assertNotEqual(rc, 0, out)
                self.assertIn("declared but never opened", line, out)
                self.assertIn(f"{role}:skill-not-opened", line)
                self.assertNotIn(f"{role}:skill-opened'", line,
                                 "a read recorded by campaign_lib was not seen by the gate: the formats disagree")



class PromptFilesExist(unittest.TestCase):
    """Every prompt file a team config names must exist where it will be looked up. Engine prompts (the shared
    system prompt and its includes) live in the engine checkout this repo is a submodule of; a name the engine
    does not ship crashes EVERY cosolver at start (FileNotFoundError in the agent server, issue #225)."""

    ENGINE_PROMPTS = REPO.parents[1] / "sciencehands" / "agents" / "prompts"

    def _yaml(self, path):
        import yaml
        return yaml.safe_load(path.read_text())

    def test_engine_prompt_names_exist_in_this_engine(self):
        if not self.ENGINE_PROMPTS.is_dir():
            self.skipTest(f"no engine checkout at {self.ENGINE_PROMPTS} (contrib checked out standalone)")
        shipped = {p.name for p in self.ENGINE_PROMPTS.rglob("*.j2")}
        # Only the team installed into THIS engine has to match it; another team may follow a newer engine.
        active = self.ENGINE_PROMPTS.parents[1] / "_active_team.json"
        team = json.loads(active.read_text()).get("team", "cfd") if active.is_file() else "cfd"
        for cfg in sorted((REPO / "agent_teams" / team).glob("configs/*.yaml")):
            sp = ((self._yaml(cfg) or {}).get("shared") or {}).get("system_prompt") or {}
            names = [sp.get("filename")] + list((sp.get("kwargs") or {}).values())
            for n in [x for x in names if x]:
                with self.subTest(config=cfg.name, prompt=n):
                    self.assertIn(n, shipped, f"{cfg.name} names engine prompt {n!r}, which this engine does not ship")

    def test_team_prompt_files_exist_in_contrib(self):
        for team in sorted((REPO / "agent_teams").iterdir()):
            if not (team / "configs").is_dir():
                continue
            have = {p.relative_to(team).as_posix() for p in team.rglob("*.j2")}
            names = {p.name for p in team.rglob("*.j2")}
            for cfg in sorted((team / "configs").glob("*.yaml")):
                text = cfg.read_text()
                for n in sorted(set(re.findall(r"(?m)^\s*prompt:\s*(\S+\.j2)", text))):
                    with self.subTest(config=f"{team.name}/{cfg.name}", prompt=n):
                        self.assertIn(n, have, f"{cfg.name} names identity prompt {n!r}, not in {team.name}/")
                for n in sorted(set(re.findall(r"(?m)^\s*system_prompt:\s*(\S+\.j2)", text))):
                    with self.subTest(config=f"{team.name}/{cfg.name}", prompt=n):
                        self.assertIn(n, names, f"{cfg.name} names sub-agent prompt {n!r}, not in {team.name}/")

if __name__ == "__main__":
    unittest.main()

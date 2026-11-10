"""The shared rules every role carries, and the board tool they name.

    python3 -m pytest tests/test_shared_rules_and_board.py -q

The rules learned from issue #265 and the UMich 3.2 run (bounded tasks, people's instructions, running checks,
only what happened, what goes into the repository, files over memory) hold for every role of every team, so they are ONE text pasted into each
prompt. Copies drift unless something compares them; a prompt that names a `board.py` command the tool does not have
sends an agent into an error at the worst moment.
"""
from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TEAM = REPO / "agent_teams" / "cfd"
BOARD = REPO / "skills" / "_common" / "task-board" / "board.py"

PROMPTS = [
    TEAM / "identity_classes" / "cfd_scientist_agent.ba.j2",
    TEAM / "identity_classes" / "machine_learning_agent.ba.j2",
    TEAM / "identity_classes" / "parameter_tuning_agent.ba.j2",
    TEAM / "identity_classes" / "task_judge_agent.aa.j2",
    TEAM / "prompts" / "cfd_worker_system_prompt.aa.j2",
    TEAM / "prompts" / "cfd_analyst_system_prompt.aa.j2",
    TEAM / "prompts" / "cfd_architect_system_prompt.aa.j2",
    TEAM / "prompts" / "cfd_judge_system_prompt.aa.j2",
]
BOARD_COMMANDS = {"open", "close", "instruction", "ask", "answer", "show", "commit-check", "selftest"}


def _block(text):
    start, end = text.index("<SHARED_RULES>"), text.index("</SHARED_RULES>")
    return text[start:end]


class SharedRulesAreOneText(unittest.TestCase):
    def test_every_prompt_carries_the_block_once(self):
        for p in PROMPTS:
            with self.subTest(prompt=p.name):
                s = p.read_text()
                self.assertEqual(s.count("<SHARED_RULES>"), 1)
                self.assertEqual(s.count("</SHARED_RULES>"), 1)

    def test_the_block_is_identical_everywhere(self):
        first = _block(PROMPTS[0].read_text())
        for p in PROMPTS[1:]:
            with self.subTest(prompt=p.name):
                self.assertEqual(_block(p.read_text()), first, f"{p.name}: the shared rules drifted; edit all copies")

    def test_the_block_holds_the_six_rules(self):
        b = " ".join(_block(PROMPTS[0].read_text()).split())
        for rule in ("Bounded work.", "People's instructions win.", "Run a check; never read its code.",
                     "Only what happened.", "What goes into the repository", "Files over memory."):
            self.assertIn(rule, b)
        self.assertIn("60 minutes", b)
        self.assertIn("about 500 actions", b)
        self.assertIn('not even as "no spend"', b)
        self.assertIn("a lead's brief is not a person", b)
        self.assertIn("never switches off a gate, the judge or a held-out lockbox", b)

    def test_cost_is_ruled_once_per_prompt(self):
        """The cost rule lives in the block; a second copy elsewhere drifts (the task judge's `cost.llm_usd` field
        instruction is about a verdict field, not the rule)."""
        for p in PROMPTS:
            with self.subTest(prompt=p.name):
                s = p.read_text()
                outside = s.replace(_block(s), "")
                n = len(re.findall(r"model cost is not\s+visible to you", outside))
                self.assertEqual(n, 1 if p.name.startswith("task_judge") else 0, p.name)

    def test_prompts_still_parse_as_jinja(self):
        try:
            import jinja2
        except ImportError:
            self.skipTest("jinja2 not installed")
        env = jinja2.Environment()
        for p in PROMPTS:
            with self.subTest(prompt=p.name):
                env.parse(p.read_text())



class SubagentReturnIsOneText(unittest.TestCase):
    """The worker, analyst and architect report to the lead in one format; the copies drift unless compared. The
    `<<<STATE>>>` and `<<<JUDGE>>>` blocks they used to append were parsed by nothing and contradicted the files."""

    RETURNERS = [p for p in PROMPTS if p.parent.name == "prompts" and "judge" not in p.name]

    def test_the_block_is_once_in_each_and_identical(self):
        def block(t):
            return t[t.index("<SUBAGENT_RETURN>"):t.index("</SUBAGENT_RETURN>")]
        first = block(self.RETURNERS[0].read_text())
        for p in self.RETURNERS:
            with self.subTest(prompt=p.name):
                t = p.read_text()
                self.assertEqual(t.count("<SUBAGENT_RETURN>"), 1)
                self.assertEqual(block(t), first, f"{p.name}: the return block drifted; edit all copies")
                self.assertIn("Your status words:", t)

    def test_no_retired_hand_off_block(self):
        for f in [*sorted((REPO / "agent_teams").rglob("*.j2")), *sorted((REPO / "skills").rglob("*.md")),
                  *sorted((REPO / "docs").rglob("*.md"))]:
            with self.subTest(file=str(f.relative_to(REPO))):
                self.assertNotRegex(f.read_text(), r"<<<(?:END )?(?:STATE|JUDGE)>>>")


class OneTextPerRule(unittest.TestCase):
    """Rules every sub-agent (or both specialists) follow are one text, compared here so a copy cannot drift."""

    SUBAGENTS = [p for p in PROMPTS if p.parent.name == "prompts"]

    def _between(self, text, start, end):
        return text[text.index(start):text.index(end, text.index(start))]

    def test_the_read_obligation_core_is_identical(self):
        first = self._between(self.SUBAGENTS[0].read_text(), "<READ_OBLIGATION>", "</READ_OBLIGATION>")
        for p in self.SUBAGENTS:
            with self.subTest(prompt=p.name):
                t = p.read_text()
                self.assertEqual(self._between(t, "<READ_OBLIGATION>", "</READ_OBLIGATION>"), first)
                self.assertRegex(t, r"Your role id is `cfd_[a-z]+`, exactly\.")
                self.assertIn("Steps that require an opened skill:", t)

    def test_the_specialists_long_work_paragraph_is_identical(self):
        ml, tu = (PROMPTS[1].read_text(), PROMPTS[2].read_text())
        self.assertEqual(self._between(ml, "**Long work in steps.**", "\n\n"),
                         self._between(tu, "**Long work in steps.**", "\n\n"))

class BoardTool(unittest.TestCase):
    def test_selftest(self):
        p = subprocess.run([sys.executable, str(BOARD), "selftest"], capture_output=True, text=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        m = re.search(r"PASS selftest: board agrees with all (\d+) known-answer cases", p.stdout)
        self.assertIsNotNone(m, p.stdout)
        self.assertGreaterEqual(int(m.group(1)), 60)

    def test_every_named_command_exists(self):
        """Every `board.py <command>` in a prompt, a skill or the spec is a command the tool has."""
        files = (PROMPTS + [REPO / "docs" / "STUDY_RECORD_SPEC.md"] + list((REPO / "skills").rglob("SKILL.md"))
                 + list((REPO / "skills").rglob("references/*.md")))
        for f in files:
            for cmd in re.findall(r"board\.py\s+([a-z][a-z-]*)", f.read_text()):
                with self.subTest(file=str(f.relative_to(REPO)), command=cmd):
                    self.assertIn(cmd, BOARD_COMMANDS | {"is", "in"})

    def test_box_over_an_hour_is_refused(self):
        p = subprocess.run([sys.executable, str(BOARD), "open", "/dev/null/never-written.md", "T1", "--member", "w",
                            "--box", "61"], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("at most 60 minutes", p.stdout)


if __name__ == "__main__":
    unittest.main()

"""The hand-off seam that broke in run #272 (2026-11-11), made sturdier without making it stricter.

    python3 -m pytest tests/test_handoff_seam.py -q

The ML agent wrote its advice request but pushed it only with its final pull request, so the CFD scientist found no
request file, answered from the helper issue's text, and wrote no response: the request -> response -> consumed record
never formed. Now `handoff-request` prints the exact commands that commit and push the file; a helper without the
file still answers and records where the request came from (`--request-source`), and the requester consumes that
answer as usual. `handoff-request --help` printed "unknown command", so the agent read the library's source: each
command now prints its row of the usage card.

Nothing here touches a cluster or the network.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CAMPLIB_DIR = REPO / "skills" / "_common" / "cfd-campaign-lib"
CAMPLIB = CAMPLIB_DIR / "campaign_lib.py"
ISSUE = "https://github.com/o/r/issues/276"


def _load():
    spec = importlib.util.spec_from_file_location("campaign_lib_seam", CAMPLIB)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


cl = _load()


def _cli(*args, cwd=None):
    return subprocess.run([sys.executable, str(CAMPLIB), *map(str, args)], capture_output=True, text=True,
                          timeout=60, cwd=cwd)


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _request(self, study):
        return cl.write_handoff_request(study, "h-001", frm="machine_learning_agent", to_identity_class="cfd_scientist_agent",
                                        question="which rows are valid, and what is the label noise?",
                                        inputs={"dataset": "data/runs.csv"}, deliverable="handoffs/h-001.advice.md",
                                        from_issue=272, kind="advice")


class AnsweredWithoutTheRequestFile(_Tmp):
    def test_refused_without_a_source_and_the_message_names_the_way_on(self):
        with self.assertRaises(cl.CampaignError) as e:
            cl.write_handoff_response(self.tmp / "study", "h-001", by="cfd_scientist_agent", note=ISSUE)
        self.assertIn("--request-source", str(e.exception))
        self.assertIn("pushed branch", str(e.exception))

    def test_written_with_the_tracking_issue_as_its_source(self):
        helper = self.tmp / "helper" / "study"
        sk = self.tmp / "cfd-advice" / "SKILL.md"
        sk.parent.mkdir(parents=True)
        sk.write_text("advice")
        cl.record_skill_read(helper, sk, role="cfd_scientist_agent")
        doc = json.loads(Path(cl.write_handoff_response(helper, "h-001", by="cfd_scientist_agent", note=ISSUE + "#c1",
                                                        request_source=ISSUE)).read_text())
        self.assertEqual((doc["status"], doc["kind"], doc["request_source"]), ("answered", "advice", ISSUE))
        self.assertEqual([r["role"] for r in doc["skills_read"]], ["cfd_scientist_agent"])

    def test_the_kind_given_is_kept_and_its_deliverable_still_checked(self):
        with self.assertRaises(cl.CampaignError):
            cl.write_handoff_response(self.tmp / "s", "h-001", by="cfd_scientist_agent", kind="implement",
                                      note="n", request_source=ISSUE)
        doc = json.loads(Path(cl.write_handoff_response(self.tmp / "s", "h-001", by="cfd_scientist_agent", kind="implement",
                                                        manifest="m.json", outputs=["a.csv"],
                                                        request_source=ISSUE)).read_text())
        self.assertEqual(doc["kind"], "implement")

    def test_a_present_request_wins_over_the_source(self):
        study = self.tmp / "study"
        self._request(study)
        doc = json.loads(Path(cl.write_handoff_response(study, "h-001", by="cfd_scientist_agent", note="n",
                                                        kind="design", request_source=ISSUE)).read_text())
        self.assertEqual(doc["kind"], "advice")
        self.assertNotIn("request_source", doc)

    def test_the_requester_consumes_it_against_its_own_request(self):
        mine, helper = self.tmp / "ml" / "study", self.tmp / "cfd" / "study"
        self._request(mine)
        rp = cl.write_handoff_response(helper, "h-001", by="cfd_scientist_agent", note=ISSUE + "#c1", request_source=ISSUE)
        shutil.copy(rp, mine / "handoffs" / "h-001.response.json")
        cl.mark_handoff_consumed(mine, "h-001", by="machine_learning_agent")
        self.assertEqual(json.loads((mine / "handoffs" / "h-001.request.json").read_text())["status"], "consumed")

    def _consume(self, mine):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cl.mark_handoff_consumed(mine, "h-001", by="machine_learning_agent")
        self.assertEqual(json.loads((mine / "handoffs" / "h-001.request.json").read_text())["status"], "consumed")
        return err.getvalue()

    def test_an_answer_that_lacks_what_was_asked_is_consumed_with_a_warning(self):
        mine, helper = self.tmp / "ml" / "study", self.tmp / "cfd" / "study"
        cl.write_handoff_request(mine, "h-001", frm="machine_learning_agent", to_identity_class="cfd_scientist_agent",
                                 question="run these points", inputs={"points": "p.csv"}, deliverable="results.csv",
                                 from_issue=272, kind="implement")
        with contextlib.redirect_stderr(io.StringIO()):
            rp = cl.write_handoff_response(helper, "h-001", by="cfd_scientist_agent", note=ISSUE + "#c1",
                                           request_source=ISSUE)
        self.assertTrue(json.loads(Path(rp).read_text())["kind_inferred"])
        shutil.copy(rp, mine / "handoffs" / "h-001.response.json")
        self.assertIn("asked for implement", self._consume(mine))

    def test_reads_under_another_role_name_are_named_not_silently_dropped(self):
        mine, helper = self.tmp / "ml" / "study", self.tmp / "cfd" / "study"
        self._request(mine)
        sk = self.tmp / "cfd-advice" / "SKILL.md"
        sk.parent.mkdir(parents=True)
        sk.write_text("advice")
        with contextlib.redirect_stderr(io.StringIO()):
            cl.record_skill_read(helper, sk, role="cfd_scientist")
            rp = cl.write_handoff_response(helper, "h-001", by="cfd_scientist", note=ISSUE + "#c1", request_source=ISSUE)
        shutil.copy(rp, mine / "handoffs" / "h-001.response.json")
        self.assertIn("skill reads for cfd_scientist, not cfd_scientist_agent", self._consume(mine))


class PrintsThePushStep(_Tmp):
    def _inputs(self):
        p = self.tmp / "inputs.json"
        p.write_text(json.dumps({"dataset": "data/runs.csv"}))
        return p

    def _git(self, *a):
        subprocess.run(["git", "-C", str(self.tmp / "repo"), *a], check=True, capture_output=True)

    def test_in_a_checkout_it_names_the_branch_and_the_path(self):
        (self.tmp / "repo").mkdir()
        self._git("init", "-q")
        self._git("checkout", "-q", "-b", "sciencehands/issue-272-x")
        study = self.tmp / "repo" / ".sciencehands" / "Ml" / "issue_272"
        r = _cli("handoff-request", study, "h-001", "--from", "machine_learning_agent", "--to", "cfd_scientist_agent",
                 "--question", "q", "--inputs", self._inputs(), "--deliverable", "d.md", "--from-issue", "272",
                 "--kind", "advice")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("NEXT: commit and push it now", r.stdout)
        self.assertIn("push -u origin sciencehands/issue-272-x", r.stdout)
        self.assertIn("board.py commit-check", r.stdout)
        self.assertIn(".sciencehands/Ml/issue_272/handoffs/h-001.request.json", r.stdout)
        # it runs nothing: the file is still uncommitted
        st = subprocess.run(["git", "-C", str(self.tmp / "repo"), "status", "--porcelain"], capture_output=True, text=True)
        self.assertIn("?? .sciencehands/", st.stdout)

    def test_on_a_detached_head_it_says_to_make_a_branch_first(self):
        (self.tmp / "repo").mkdir()
        self._git("init", "-q")
        self._git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x")
        self._git("checkout", "-q", "--detach")
        r = _cli("handoff-request", self.tmp / "repo" / "study", "h-001", "--from", "machine_learning_agent", "--to",
                 "cfd_scientist_agent", "--question", "q", "--inputs", self._inputs(), "--deliverable", "d.md",
                 "--from-issue", "272", "--kind", "advice")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("detached HEAD", r.stdout)
        self.assertIn("git switch -c", r.stdout)

    def test_outside_git_a_plain_line_and_the_response_says_where_its_request_came_from(self):
        r = _cli("handoff-response", self.tmp / "study", "h-001", "--by", "cfd_scientist_agent", "--note", ISSUE + "#c1",
                 "--kind", "advice", "--request-source", ISSUE)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"answered from {ISSUE}", r.stdout)
        self.assertIn("NEXT: commit and push h-001.response.json", r.stdout)


class OneCommandsHelp(_Tmp):
    def test_help_prints_that_commands_row(self):
        r = _cli("handoff-response", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("python3 campaign_lib.py handoff-response <study_root> <h-NNN>"), r.stdout)
        self.assertIn("--request-source", r.stdout)

    def test_selftest_help_prints_its_row_and_runs_nothing(self):
        r = _cli("selftest", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("python3 campaign_lib.py selftest"), r.stdout)

    def test_missing_arguments_print_the_usage_not_unknown_command(self):
        r = _cli("handoff-request", self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertIn("missing arguments for handoff-request", r.stderr)
        self.assertIn("--from-issue <n>", r.stderr)

    def test_an_underscore_spelling_is_named_not_called_missing_arguments(self):
        r = _cli("handoff_request", self.tmp / "study", "h-001", "--from", "machine_learning_agent")
        self.assertEqual(r.returncode, 2)
        self.assertIn("run it as handoff-request", r.stderr)

    def test_an_unknown_command_is_still_an_error(self):
        self.assertEqual(_cli("no-such-command", "--help").returncode, 2)
        self.assertEqual(_cli("no-such-command", "x", "y").returncode, 2)

    def test_a_copy_without_its_card_says_where_the_card_is(self):
        shutil.copy(CAMPLIB, self.tmp / "campaign_lib.py")
        r = subprocess.run([sys.executable, str(self.tmp / "campaign_lib.py"), "handoff-request", "--help"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("USAGE.md is not beside this copy", r.stdout)


if __name__ == "__main__":
    unittest.main()

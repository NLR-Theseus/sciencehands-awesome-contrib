"""The ML and tuning gates' result checks (offline dry run 2026-11-10, group A: A12-A16).

    python3 -m pytest tests/test_group_a_ml_opt.py -q

The known answers live in the gates' and tuning_lib's own selftests (tests/test_offline_suites.py runs them). This
file holds what those cannot see: the stop-reason pattern is one text in two gates, a `not_determined` parameter
uncertainty (identify-local's flat or ill-fitting quadratic) is a WARN with its reason in campaigncheck CAMPUNC, and a
section a gate message cites exists. Nothing here touches a cluster, a container or the network.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SK = REPO / "skills"
GATES = ("gate-ml.sh", "gate-opt.sh")


def _stop_block(gate):
    s = (SK / "_gate" / gate).read_text()
    a = s.index("# The stop-reason pattern")
    return s[a:s.index("\n\n", s.index("def _says_unconverged", a))]


class StopReasonPattern(unittest.TestCase):
    def test_one_pattern_in_both_gates(self):
        self.assertEqual(_stop_block("gate-ml.sh"), _stop_block("gate-opt.sh"))

    def test_counts_fail_and_criteria_pass(self):
        ns = {"re": re}
        exec(_stop_block("gate-opt.sh"), ns)
        count_only, unconverged = ns["_count_only"], ns["_says_unconverged"]
        for t in ("ran 200 epochs", "max_iter", "budget exhausted", "300 evaluations", "{'maxfevals': 300}",
                  "200 epochs, val loss improved to 0.12", "no convergence within 500 epochs"):
            with self.subTest(text=t):
                self.assertTrue(count_only(t))
        for t in ("early stopping on val loss after 200 epochs", "patience 20 epochs",
                  "relative improvement < 1e-3 over 50 evaluations",
                  "val RMSE plateau over n_estimators 50-800 (within 0.06 mm)",
                  "Nelder-Mead fatol 1e-4 and xatol 1e-4 (simplex spread)", "unchanged for 10 epochs",
                  "ES at epoch 37 (pat=10)", "converged; loss still decreasing slowly (1e-7/epoch, below tol)"):
            with self.subTest(text=t):
                self.assertFalse(count_only(t))
                self.assertFalse(unconverged(t))
        for t in ("Maximum iterations (200) reached and the optimization hasn't converged yet.",
                  "max_iter reached before convergence", "max_iter=100 (ConvergenceWarning)", "ran 200 epochs; loss was decreasing"):
            with self.subTest(text=t):
                self.assertTrue(unconverged(t))


class NotDeterminedUncertainty(unittest.TestCase):
    """campaign-result writes identify-local's `not_determined` (a flat direction, or a quadratic that misses its
    points by more than delta) with its reason; CAMPUNC warns on it and fails it without a reason."""

    def _campunc(self, params_unc):
        cr = {"best": {"eval_id": "x", "fidelity": "fine", "objective": 0.5, "parameters": {"a": 1.0}},
              "uncertainty": {"parameters": params_unc}}
        with tempfile.TemporaryDirectory() as td_:
            m = Path(td_) / "run_manifest.json"
            m.write_text(json.dumps({"plan": {"campaign": {"optimizer": {"target_fidelity": "fine"}}}, "campaign_result": cr}))
            out = subprocess.run(["bash", str(SK / "_gate" / "cfd" / "gate-cfd.sh"), "campaigncheck", str(m)],
                                 capture_output=True, text=True).stdout
        row = re.search(r"(?m)^  CAMPUNC\s+(PASS|FAIL|WARN)", out)
        return row.group(1) if row else out

    def test_campunc(self):
        reason = "the quadratic fitted to the 149 points near the centre does not fit them to within delta 0.00843"
        self.assertEqual(self._campunc({"status": "not_determined", "reason": reason,
                                        "basis": "optimizer/local_identifiability.json"}), "WARN")
        self.assertEqual(self._campunc({"status": "not_determined", "reason": None}), "FAIL")


class MessagesCiteHeadingsThatExist(unittest.TestCase):
    def test_each_cited_section_is_one_heading(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("gen_usage_cards", REPO / "scripts/cfd/gen_usage_cards.py")
        g = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(g)
        for gate in GATES:
            src = (SK / "_gate" / gate).read_text()
            cites = sorted(set(re.findall(r"\(([a-z][a-z0-9-]+ §[0-9A-Za-z]+(?: [A-Za-z]+)*)\)", src)))
            self.assertTrue(cites, gate)
            for where in cites:
                with self.subTest(gate=gate, cite=where):
                    self.assertEqual(g._section_hits(where), 1)


if __name__ == "__main__":
    unittest.main()

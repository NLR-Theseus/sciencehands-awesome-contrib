"""The campaign, tuning and ML fixes of the offline dry run (2026-11-10, group B: B17-B19, B21, B22, B24).

    python3 -m pytest tests/test_group_b_campaign.py -q

The known answers live in the libraries' and gates' own selftests (tests/test_offline_suites.py runs them). This file
holds what they cannot show: the commands as an agent calls them (the CLI, a host without sbatch), the CFD gate on a
defined sweep, and the texts that must agree with the code. Nothing here touches a cluster, a container or the network.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SK = REPO / "skills"
TUNING = SK / "_common/cfd/cfd-tuning-lib/tuning_lib.py"
CAMPAIGN = SK / "_common/cfd-campaign-lib/campaign_lib.py"
GATE_CFD = SK / "_gate/cfd/gate-cfd.sh"
GATE_ML = SK / "_gate/gate-ml.sh"
SPEC = REPO / "docs" / "shared-source-of-truth" / "STUDY_RECORD_SPEC.md"


def _run(args, cwd=None, env=None):
    p = subprocess.run(args, capture_output=True, text=True, cwd=cwd, env=env)
    return p.returncode, p.stdout, p.stderr


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _contract(**over):
    """A complete two-parameter design contract (STUDY_RECORD_SPEC §6) on one fidelity, f0."""
    c = {"schema": 1, "producer": "TestAgent", "identity_class": "parameter_tuning_agent", "for_handoff": "h-001",
         "produced_at": "2026-11-10T00:00:00Z",
         "parameters": {"a": {"nominal": 0.5, "bounds": [0.0, 1.0], "source": "test", "grounding": "assumed"},
                        "b": {"nominal": 0.5, "bounds": [0.0, 1.0], "source": "test", "grounding": "assumed"}},
         "frozen": {}, "objective": {"quantity": "J"},
         "screen": {"method": "morris+lhs", "n_morris_traj": 2, "n_lhs": 8, "fidelity": "f0", "seed": 7,
                    "identifiability": {"individual": "morris_mu_star", "min_points_per_param": 5}},
         "optimizer": {"method": "cmaes", "popsize_rule": "max(4+3ln(n), 8)", "maxiter": 2, "x0": "db_best",
                       "screen_fidelity": "f0", "target_fidelity": "f0"},
         "stop_rules": [{"id": "STOP-B", "type": "budget", "max_generations": 2}],
         "anchor": {"quantity": "J", "fidelity": "f0", "expected": 1.08, "tol_frac": 0.01},
         "bounds_protocol": {"near_bound_frac": 0.05}, "confirmation": {"fidelity": "f0"},
         "failure_policy": "report best-found", "library_calls": ["tuning_lib.screen_design"]}
    for k, v in over.items():
        c[k] = v
    return c


def _toy_study(root, pre="", time_limit=None):
    """A study whose evaluator runs a two-line scorer: J = (a-0.3)^2 + (b-0.3)^2 + 1 (the anchor's 1.08 at the nominal);
    `pre` runs before the scorer in the case dir, `time_limit` is the array's --time."""
    (root / "tools").mkdir(parents=True)
    (root / "contracts").mkdir()
    (root / "contracts" / "design.contract.json").write_text(json.dumps(_contract()))
    (root / "tools" / "score.py").write_text(
        "import json\np = json.load(open('params.json'))\n"
        "json.dump({'objective': (p['a'] - 0.3) ** 2 + (p['b'] - 0.3) ** 2 + 1.0}, open('score.json', 'w'))\n")
    (root / "tools" / "evaluator.py").write_text(
        "import json, pathlib, sys\nHERE = pathlib.Path(__file__).resolve().parent\n"
        "def stage(study_root, eval_id, params, fidelity):\n"
        "    d = pathlib.Path(study_root) / 'runs' / eval_id\n    d.mkdir(parents=True, exist_ok=True)\n"
        "    (d / 'params.json').write_text(json.dumps(params))\n    return str(d)\n"
        f"RUN_CMD = {pre!r} + '{sys.executable} ' + str(HERE / 'score.py')\n"
        + (f"ARRAY_KWARGS = {{'time_limit': {time_limit!r}}}\n" if time_limit else "") +
        "def score(case_dir):\n"
        "    p = pathlib.Path(case_dir) / 'score.json'\n"
        "    if not p.is_file():\n        return {'status': 'error', 'detail': 'no score.json'}\n"
        "    return dict(json.loads(p.read_text()), feasible=True, status='ok')\n")
    return root


def _no_sbatch_env(td):
    """An environment whose PATH has bash and python3 but no sbatch (a sandbox)."""
    b = Path(td) / "bin"
    b.mkdir()
    for tool in ("bash", "python3"):
        os.symlink(shutil.which(tool) or sys.executable, b / tool)
    return dict(os.environ, PATH=str(b))


class LocalPhaseB17(unittest.TestCase):
    """The design identify-local asks for around the optimum has a command (identify-local --design-out) and a phase of
    its own (`local`): it no longer goes in as the screen, which overwrote the screen record in the dry run."""

    def test_design_out_writes_a_local_design(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "contracts").mkdir()
            (root / "contracts" / "c.json").write_text(json.dumps(_contract()))
            rows = [{"eval_id": f"optimize_gen00_{i:02d}", "phase": "optimize", "generation": 0, "fidelity": "f0",
                     "params": {"a": 0.3 + 0.02 * i, "b": 0.3 + 0.01 * i}, "objective": 1.0 + 0.001 * i, "feasible": True,
                     "status": "ok"} for i in range(4)]
            (root / "results_db.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            rc, out, err = _run([sys.executable, str(TUNING), "identify-local", str(root), "--contract", "contracts/c.json",
                                 "--delta", "1e-4", "--design-out", "optimizer/local_design.json"])
            self.assertEqual(rc, 0, err[-400:])
            res = json.loads(out)
            self.assertEqual(res["status"], "underdetermined")
            self.assertIn("--phase local", res["design"]["next"])
            des = json.loads((root / "optimizer" / "local_design.json").read_text())
            self.assertEqual(des["n_cases"], res["points_required"] - 4)
            self.assertTrue(all(x["phase"] == "local" and re.fullmatch(r"local_\d\d", x["eval_id"]) for x in des["cases"]))

    def test_points_that_are_not_screen_points_are_refused_as_the_screen(self):
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study")
            (root / "phases").mkdir()
            (root / "phases" / "screen_result.json").write_text('{"phase": "screen", "producer": "cfd_worker"}')
            (root / "d.json").write_text(json.dumps([{"eval_id": "near_00", "params": {"a": 0.3, "b": 0.3}}]))
            rc, out, err = _run([sys.executable, str(TUNING), "run-points", str(root), "--contract",
                                 "contracts/design.contract.json", "--evaluator", "tools/evaluator.py", "--design", "d.json",
                                 "--phase", "screen", "--allow-unreviewed-design", "--local"])
            self.assertEqual(rc, 2, out[-400:] + err[-400:])
            self.assertIn("--phase local", err)
            self.assertEqual(json.loads((root / "phases" / "screen_result.json").read_text())["producer"], "cfd_worker")

    def test_local_is_a_phase_the_library_writes(self):
        cl = _load("campaign_lib_b17", CAMPAIGN)
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(cl.CampaignError):
                cl.import_piece(td, "local", source="x.json", kind="provided", by="lead")
        sec7 = SPEC.read_text().split("## 7. Phase result files")[1].split("\n## ")[0]
        self.assertRegex(sec7, r"`local` \(")


class ScreenSizeB18(unittest.TestCase):
    """contract-check refuses a Morris screen with fewer than 2 trajectories (the identifiability verdict needs 2) and
    warns below the points a full quadratic needs; a re-screen draws new points."""

    def _check(self, contract):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps(contract))
            return _run([sys.executable, str(TUNING), "contract-check", str(p)])

    def test_trajectories(self):
        for scr in ({"n_morris_traj": 1}, {"n_morris": 0}, {"n_morris": 3}):
            c = _contract()
            c["screen"].pop("n_morris_traj")
            c["screen"].update(scr)
            with self.subTest(screen=scr):
                rc, _out, err = self._check(c)
                self.assertEqual(rc, 2)
                self.assertIn("at least 2", err)

    def test_below_the_quadratic_warns(self):
        c = _contract()
        c["screen"]["n_lhs"] = 0                       # 1 + 2 x 3 = 7 points; a full quadratic in 2 needs 6 + 5 = 11
        rc, out, err = self._check(c)
        self.assertEqual(rc, 0, err)
        self.assertTrue(any("fewer than the 11" in w for w in json.loads(out)["warnings"]))
        with tempfile.TemporaryDirectory() as td:                # the CFD gate, which routes it here, shows the warning
            p = Path(td) / "design.contract.json"
            p.write_text(json.dumps(c))
            rc, out, err = _run(["bash", str(GATE_CFD), "contractcheck", str(p)])
            self.assertRegex(out, r"(?m)^  CONTRACTKIND\s+PASS", out)
            self.assertRegex(out, r"(?m)^  CONTRACTWARN\s+WARN .*fewer than the 11", out)
            self.assertEqual(rc, 0, out)

    def test_spec_defines_n_morris(self):
        sec6 = SPEC.read_text().split("## 6. Contracts")[1].split("\n## ")[0]
        self.assertRegex(sec6, r"`n_morris` counts Morris cases")

    def test_rescreen_draws_new_points(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "c.json"
            p.write_text(json.dumps(_contract()))
            designs = []
            for pre in ([], ["--id-prefix", "s2"]):
                rc, out, err = _run([sys.executable, str(TUNING), "screen", "--contract", str(p)] + pre)
                self.assertEqual(rc, 0, err)
                designs.append(json.loads(out)["cases"])
        first = {x["eval_id"]: x["params"] for x in designs[0]}
        again = {x["eval_id"][3:]: x["params"] for x in designs[1]}
        self.assertNotEqual(first["screen_lhs_00"], again["screen_lhs_00"])
        self.assertNotEqual(first["screen_morris_00"], again["screen_morris_00"])


def _sweep_study(root, values=(0.12, 0.1355, 0.15), xr=(5.1, 4.7, 4.35), with_models=False, xs=None):
    """A defined sweep (shape 4): the points in phases/sweep_result.json, each case with its gate verdict on disk; with
    `xs`, a second QoI (x_sep) and the points in the {values, qoi} form."""
    pts, models, deliv = [], {}, {}
    for i, (v, x) in enumerate(zip(values, xr)):
        name = "cb1_" + str(v).replace(".", "")
        (root / "sweep" / name).mkdir(parents=True)
        (root / "sweep" / name / "verdict.json").write_text('{"status": "PASS"}')
        if xs:
            pts.append({"values": {"Cb1": v}, "case_dir": f"sweep/{name}", "job_id": f"91_{i}", "gate": "PASS",
                        "qoi": {"x_reattach": x, "x_sep": xs[i]}})
            continue
        pts.append({"Cb1": v, "case_dir": f"sweep/{name}", "job_id": f"91_{len(pts)}", "gate": "PASS", "x_reattach": x})
        models[name] = {"case_dir": f"sweep/{name}", "cf_csv": f"results/{name}.csv", "gate_qoicheck": "PASS"}
        deliv[name] = x
    (root / "phases").mkdir()
    (root / "phases" / "sweep_result.json").write_text(json.dumps({"schema": 1, "phase": "sweep", "producer": "cfd_worker",
                                                                   "points": pts}))
    man = {"schema": 1, "study_id": "sweep_test", "plan": {"mode": "C", "expected_behavior": {"anchors": [
        {"quantity": "x_reattach", "value": 4.7}]}}, "reference": {"note": "none held"},
        "deliverable": {"plot": "figs/sweep.png"}}
    if with_models:
        man["models"], man["deliverable"]["reattachment"] = models, dict(deliv, ref=4.69)
    (root / "run_manifest.json").write_text(json.dumps(man))
    return root / "run_manifest.json"


def _rows(out):
    return {m.group(1): m.group(2) for m in re.finditer(r"(?m)^  (\S+)\s+(PASS|FAIL|WARN|INFO|N/A)\b", out)}


class SweepShapeB19(unittest.TestCase):
    """A defined sweep's report is checked against phases/sweep_result.json through the table `gate.sh render` prints:
    reportcheck compares each rendered table in the write-up with what render prints now, row by row and cell by cell,
    and reads no other number (tying free text to points was guesswork that passed wrong reports and failed correct
    ones, four review rounds). A report without the rendered table FAILs and says what to paste."""

    @staticmethod
    def _study(td, **kw):
        man = _sweep_study(Path(td), **kw)
        return man, _run(["bash", str(GATE_CFD), "render", str(man)])[1]

    @staticmethod
    def _models_study(td, models, deliv):
        man = Path(td) / "run_manifest.json"
        man.write_text(json.dumps({"models": {k: {} for k in models}, "deliverable": deliv}))
        return man, _run(["bash", str(GATE_CFD), "render", str(man)])[1]

    @staticmethod
    def _check(td, man, text):
        (Path(td) / "report.md").write_text(text)
        return _run(["bash", str(GATE_CFD), "reportcheck", str(Path(td) / "report.md"), str(man)])

    @staticmethod
    def _tables(out):
        return {k: st for k, st in _rows(out).items() if k.startswith("TABLE:")}

    def test_the_rendered_sweep_table_passes_and_an_edited_one_fails(self):
        with tempfile.TemporaryDirectory() as td:
            man, r = self._study(td, xs=(0.82, 0.86, 0.9))
            self.assertIn("| Point | Cb1 | x_reattach | x_sep |", r)
            self.assertIn("| cb1_01355 | 0.1355 | 4.7 | 0.86 |", r)
            rc, out, _ = self._check(td, man, "# Sweep report\n\nThe reattachment moves downstream as Cb1 falls.\n" + r)
            self.assertEqual((rc, self._tables(out)), (0, {"TABLE:sweep": "PASS"}), out[-600:])
            for case, text in (("a re-typed QoI", r.replace("| 4.7 | 0.86 |", "| 4.9 | 0.86 |")),
                               ("a re-typed parameter", r.replace("| 0.1355 |", "| 0.135 |")),
                               ("a coarser rounding", r.replace("| 0.1355 | 4.7 |", "| 0.14 | 4.7 |")),
                               ("a row dropped", "\n".join(l for l in r.splitlines() if not l.startswith("| cb1_015 "))),
                               ("a row added", r.replace("| cb1_015 |", "| cb1_017 | 0.17 | 4.1 | 0.95 |\n| cb1_015 |"))):
                with self.subTest(case=case):
                    rc, out, _ = self._check(td, man, text)
                    self.assertEqual((rc, self._tables(out)), (1, {"TABLE:sweep": "FAIL"}), out[-600:])

    def test_a_report_without_the_rendered_table_fails_and_says_what_to_paste(self):
        # a hand-typed table, a "respectively" sentence or plain prose, right or wrong, is not read
        with tempfile.TemporaryDirectory() as td:
            man, _r = self._study(td)
            for text in ("## Sweep: reattachment x_r/H\n| Cb1 | x_r/H |\n|---|---|\n| 0.12 | 5.1 |\n| 0.1355 | 4.7 |\n"
                         "| 0.15 | 4.35 |\n",
                         "## Sweep\nReattachment x_r/H for Cb1 = 0.12 and Cb1 = 0.15 is 4.35 and 5.1, respectively.\n",
                         "## Sweep\nThe reattachment moves downstream as Cb1 falls.\n"):
                with self.subTest(text=text[:40]):
                    rc, out, _ = self._check(td, man, text)
                    self.assertEqual((rc, self._tables(out)), (1, {"TABLE:sweep": "FAIL"}), out[-600:])
                    self.assertIn("paste the table `gate.sh render", out)
                    self.assertNotRegex(out, r"(?m)^  (?:MATCH|MISMATCH|SELFCONTRA)")

    def test_a_model_study_with_a_sweep_needs_both_tables(self):
        # single-then-sweep (#208): the model map's table and the sweep's are both checked; neither hides the other
        two = ("TABLE:reattachment", "TABLE:sweep")
        with tempfile.TemporaryDirectory() as td:
            man, r = self._study(td, with_models=True)
            rc, out, _ = self._check(td, man, r)
            self.assertEqual((rc, [self._tables(out).get(k) for k in two]), (0, ["PASS", "PASS"]), out[-600:])
            rc, out, _ = self._check(td, man, r.replace("| cb1_01355 | 0.1355 | 4.7 |", "| cb1_01355 | 0.1355 | 9.99 |"))
            self.assertEqual((rc, [self._tables(out).get(k) for k in two]), (1, ["PASS", "FAIL"]), out[-600:])
            sweep_only = r[r.index("### Sweep"):]
            rc, out, _ = self._check(td, man, sweep_only)
            self.assertEqual((rc, [self._tables(out).get(k) for k in two]), (1, ["FAIL", "PASS"]), out[-600:])

    def test_distinct_models_never_merge_and_render_names_them(self):
        for (m1, m2), (v1, v2) in ((("kOmega", "kOmegaSST"), (5.5, 5.9)), (("kEpsilon", "RNGkEpsilon"), (5.4, 6.1))):
            with self.subTest(models=(m1, m2)), tempfile.TemporaryDirectory() as td:
                man, r = self._models_study(td, (m1, m2), {"reattachment": {m1: v1, m2: v2}})
                self.assertIn("| %s | %s |" % (m1, v1), r)
                self.assertIn("| %s | %s |" % (m2, v2), r)
                rc, out, _ = self._check(td, man, r)
                self.assertEqual((rc, self._tables(out)), (0, {"TABLE:reattachment": "PASS"}), out[-600:])
                rc, out, _ = self._check(td, man, r.replace("| %s | %s |" % (m1, v1), "| %s | %s |" % (m1, v2)))
                self.assertEqual((rc, self._tables(out)), (1, {"TABLE:reattachment": "FAIL"}), out[-600:])
        with tempfile.TemporaryDirectory() as td:             # a lone kOmega is not "k-omega SST"
            _man, r = self._models_study(td, ("SA", "kOmega"), {"reattachment": {"SA": 6.2, "kOmega": 5.5}})
            self.assertIn("| kOmega | 5.5 |", r)
            self.assertNotIn("k-omega SST", r)

    def test_a_rendered_wall_time_of_an_hour_or_more_passes(self):
        # TIMECONFAB read "1h 02m 03s" a second time as "02m 03s" = 123 s and failed render's own Execution Summary
        with tempfile.TemporaryDirectory() as td:
            man = Path(td) / "run_manifest.json"
            man.write_text(json.dumps({"models": {"SA": {"wall_time_s": 3723, "job_id": "11"}, "kOmegaSST": {"wall_time_s": 600}},
                                       "deliverable": {"reattachment": {"SA": 6.2, "kOmegaSST": 5.9}}}))
            r = _run(["bash", str(GATE_CFD), "render", str(man)])[1]
            self.assertIn("| SA | 11 | — | 1h 02m 03s |".replace("SA", "Spalart-Allmaras"), r)
            rc, out, _ = self._check(td, man, r)
            self.assertEqual((rc, self._tables(out), _rows(out).get("TIMECONFAB")),
                             (0, {"TABLE:reattachment": "PASS", "TABLE:execution_summary": "PASS"}, None), out[-600:])
            rc, out, _ = self._check(td, man, r.replace("1h 02m 03s", "9h 02m 03s"))
            self.assertEqual((rc, _rows(out).get("TABLE:execution_summary"), _rows(out).get("TIMECONFAB")), (1, "FAIL", "FAIL"), out[-600:])

    def test_a_stale_rendered_table_fails(self):
        with tempfile.TemporaryDirectory() as td:
            man, r = self._models_study(td, ("SA",), {"reattachment": {"SA": 6.2}})
            stale = ("\n### Separation — rendered from the run manifest (single source of truth)\n\n"
                     "| Model | Separation | Δ vs reference |\n|---|---|---|\n| Spalart-Allmaras | 0.9 | — |\n")
            rc, out, _ = self._check(td, man, r + stale)
            self.assertEqual((rc, self._tables(out)), (1, {"TABLE:reattachment": "PASS", "TABLE:separation": "FAIL"}), out[-600:])

    def test_deliverable_judges_the_sweep_points(self):
        with tempfile.TemporaryDirectory() as td:
            man = _sweep_study(Path(td))
            rc, out, _ = _run(["bash", str(GATE_CFD), "deliverable", str(man)])
        rows = _rows(out)
        self.assertNotIn("MODELS", rows, out[-800:])
        self.assertEqual([rows.get(f"MODEL:cb1_{v}") for v in ("012", "01355", "015")], ["PASS"] * 3)
        self.assertEqual(rows.get("PROV:cb1_012"), "PASS")
        self.assertEqual(rows.get("QOI:x_reattach"), "PASS")


class LocalExecutorB21(unittest.TestCase):
    """With no sbatch on the host a batch command refuses, naming --local, instead of a FileNotFoundError traceback;
    with --local it runs its tasks here. Never by itself: on a login node without Slurm loaded that would run the
    evaluations on the login node."""

    def test_anchor_check_runs_without_sbatch(self):
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study")
            cmd = [sys.executable, str(TUNING), "anchor-check", str(root), "--contract", "contracts/design.contract.json",
                   "--evaluator", "tools/evaluator.py", "--allow-unreviewed-design"]
            env = _no_sbatch_env(td)
            rc, out, err = _run(cmd, env=env)
            self.assertNotEqual(rc, 0, out[-600:])
            self.assertNotIn("Traceback", out + err)
            self.assertIn("--local", out + err)
            self.assertFalse((root / "optimizer" / "local_jobs.json").exists())
            rc, out, err = _run(cmd + ["--local"], env=env)
            self.assertEqual(rc, 0, err[-600:])
            self.assertNotIn("Traceback", err)
            self.assertTrue(json.loads(out)["anchor_pass"])
            jobs = json.loads((root / "optimizer" / "local_jobs.json").read_text())
            self.assertEqual([j["states"] for j in jobs.values()], [{"0": "COMPLETED"}])

    GATED = "test -f ../../go || {{ sleep {t} & echo $! > sleep.pid; wait; }}; "   # sleeps until the study has a `go` file

    def _anchor(self, root, *extra, timeout=60, **kw):
        return subprocess.run([sys.executable, str(TUNING), "anchor-check", str(root), "--contract",
                               "contracts/design.contract.json", "--evaluator", "tools/evaluator.py",
                               "--allow-unreviewed-design", *extra], capture_output=True, text=True, timeout=timeout, **kw)

    @staticmethod
    def _gone(pid_file):
        pid = int(pid_file.read_text())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        st = Path(f"/proc/{pid}/stat")
        return st.is_file() and st.read_text().rsplit(")", 1)[1].split()[0] == "Z"

    def test_sigterm_stops_a_local_batch_and_it_resumes(self):
        import signal, time
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre=self.GATED.format(t=60))
            pr = subprocess.Popen([sys.executable, str(TUNING), "anchor-check", str(root), "--contract",
                                   "contracts/design.contract.json", "--evaluator", "tools/evaluator.py",
                                   "--allow-unreviewed-design", "--local"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            pid_file = root / "runs" / "anchor_nominal" / "sleep.pid"
            t_end = time.monotonic() + 20
            while not pid_file.is_file() and time.monotonic() < t_end:
                time.sleep(0.1)
            try:
                pr.send_signal(signal.SIGTERM)
                pr.wait(timeout=15)                     # stopped, not after the task's 60 s
            finally:
                if pr.poll() is None:
                    pr.kill()
                if pid_file.is_file() and not self._gone(pid_file):
                    os.kill(int(pid_file.read_text()), signal.SIGKILL)
                    self.fail("the task's solver outlived the stopped command")
            time.sleep(0.3)
            self.assertTrue(self._gone(pid_file))
            ck = json.loads((root / "optimizer" / "loop_checkpoint.json").read_text())
            jobs = json.loads((root / "optimizer" / "local_jobs.json").read_text())
            self.assertEqual((ck["status"], jobs[ck["job_id"]]["states"]), ("submitted", {"0": "PENDING"}))
            (root / "go").write_text("")
            p2 = self._anchor(root, "--local")
            self.assertEqual(p2.returncode, 0, p2.stderr[-600:])
            self.assertTrue(json.loads(p2.stdout)["anchor_pass"])

    def test_a_task_past_its_time_stops_its_whole_group(self):
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre=self.GATED.format(t=30), time_limit="0:02")
            p = self._anchor(root, "--local")
            pid_file = root / "runs" / "anchor_nominal" / "sleep.pid"
            import time
            time.sleep(0.3)
            try:
                self.assertTrue(self._gone(pid_file), "the solver kept running after the task's --time")
            finally:
                if not self._gone(pid_file):
                    os.kill(int(pid_file.read_text()), 9)
            jobs = json.loads((root / "optimizer" / "local_jobs.json").read_text())
            self.assertEqual([j["states"] for j in jobs.values()], [{"0": "TIMEOUT"}])
            self.assertNotIn("Traceback", p.stderr)

    def _start(self, root):
        """A --local anchor-check in the background, returned once its task's solver (a gated sleep) runs."""
        import time
        pr = subprocess.Popen([sys.executable, str(TUNING), "anchor-check", str(root), "--contract",
                               "contracts/design.contract.json", "--evaluator", "tools/evaluator.py",
                               "--allow-unreviewed-design", "--local"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        pid_file, t_end = root / "runs" / "anchor_nominal" / "sleep.pid", time.monotonic() + 20
        while not pid_file.is_file() and time.monotonic() < t_end:
            time.sleep(0.1)
        return pr, pid_file

    @staticmethod
    def _cleanup(pr, root):
        import signal
        if pr.poll() is None:
            pr.kill(); pr.wait()
        try:
            tasks = json.loads((root / "optimizer" / "local_jobs.json").read_text())
        except (OSError, ValueError):
            tasks = {}
        for j in tasks.values():
            for t in (j.get("tasks") or {}).values():
                try:
                    os.killpg(int(t["pgid"]), signal.SIGKILL)
                except (KeyError, ProcessLookupError, PermissionError, TypeError):
                    pass

    def _abandon(self, root):
        return subprocess.run([sys.executable, str(TUNING), "abandon-batch", str(root), "--reason", "test"],
                              capture_output=True, text=True, timeout=30)

    def test_one_runner_per_study_and_no_abandon_under_it(self):
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre=self.GATED.format(t=30))
            pr, pid_file = self._start(root)
            try:
                p = self._anchor(root, "--local", timeout=30)
                self.assertEqual(p.returncode, 2, p.stderr[-600:])
                self.assertIn("another --local call is running this study's batch (pid %d" % pr.pid, p.stderr)
                p = self._abandon(root)
                self.assertEqual(p.returncode, 2, p.stdout[-300:] + p.stderr[-300:])
                self.assertIn("is still running", p.stderr)
                self.assertTrue((root / "runs" / "anchor_nominal").is_dir())    # its case dir stays in place
            finally:
                self._cleanup(pr, root)

    def test_a_runner_killed_by_sigkill_never_runs_its_task_twice(self):
        import signal
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre=self.GATED.format(t=30))
            pr, pid_file = self._start(root)
            try:
                pr.send_signal(signal.SIGKILL); pr.wait()
                self.assertFalse(self._gone(pid_file))                         # its solver lives on, in its own group
                pg = next(iter(json.loads((root / "optimizer" / "local_jobs.json").read_text()).values()))["tasks"]["0"]["pgid"]
                p = self._anchor(root, "--local", timeout=30)
                self.assertEqual(p.returncode, 2, p.stderr[-600:])
                self.assertIn(f"still runs in process group {pg}", p.stderr)
                self.assertEqual(self._abandon(root).returncode, 2)
                os.killpg(pg, signal.SIGKILL)
                import time
                time.sleep(0.3)
                (root / "go").write_text("")
                p = self._anchor(root, "--local", timeout=30)
                self.assertEqual(p.returncode, 0, p.stderr[-600:])
                self.assertTrue(json.loads(p.stdout)["anchor_pass"])
            finally:
                self._cleanup(pr, root)

    def test_sighup_stops_the_task_group(self):
        import signal
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre=self.GATED.format(t=30))
            pr, pid_file = self._start(root)
            try:
                pr.send_signal(signal.SIGHUP)
                pr.wait(timeout=15)
                import time
                time.sleep(0.3)
                self.assertTrue(self._gone(pid_file), "the solver outlived a SIGHUP of its runner")
                jobs = json.loads((root / "optimizer" / "local_jobs.json").read_text())
                self.assertEqual([j["states"] for j in jobs.values()], [{"0": "PENDING"}])
            finally:
                self._cleanup(pr, root)

    # ---- the review of the last group B round: a second stop, a zombie group, a stop as the task starts, --time=0 ----
    def test_a_second_stop_during_the_grace_still_kills_the_group(self):
        import signal
        import time
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study", pre='trap "" TERM; ' + self.GATED.format(t=60))   # the task ignores TERM
            pr, pid_file = self._start(root)
            try:
                pr.send_signal(signal.SIGTERM)
                time.sleep(2)
                pr.send_signal(signal.SIGTERM)                # during the 10 s grace: it once cut the SIGKILL short
                pr.wait(timeout=30)
                time.sleep(0.3)
                self.assertTrue(self._gone(pid_file), "the task outlived two stops of its runner")
                jobs = json.loads((root / "optimizer" / "local_jobs.json").read_text())
                self.assertEqual([j["states"] for j in jobs.values()], [{"0": "PENDING"}])
            finally:
                self._cleanup(pr, root)

    def test_a_group_of_zombies_is_gone(self):
        import time
        tl = _load("tuning_lib_zombie", TUNING)
        dead = subprocess.Popen(["true"], start_new_session=True)      # exits, and is not reaped yet: a zombie
        live = subprocess.Popen(["sleep", "30"], start_new_session=True)
        try:
            time.sleep(0.5)
            self.assertEqual((tl._group_alive(dead.pid), tl._group_alive(live.pid)), (False, True))
        finally:
            live.kill(); live.wait(); dead.wait()

    def test_a_stop_as_the_task_starts_waits_until_its_group_is_recorded(self):
        import signal
        import types
        tl = _load("tuning_lib_race", TUNING)
        real, kids = subprocess.Popen, []

        def popen(*a, **k):                                  # SIGTERM lands the moment the task is started
            p = real(*a, **k)
            kids.append(p)
            os.kill(os.getpid(), signal.SIGTERM)
            return p

        class Early(Exception):
            pass

        def early(*_):
            raise Early()
        old, tl.subprocess = signal.signal(signal.SIGTERM, early), types.SimpleNamespace(
            Popen=popen, STDOUT=subprocess.STDOUT, TimeoutExpired=subprocess.TimeoutExpired)
        recorded = []
        try:
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(SystemExit):           # the runner's own stop, after the group was recorded
                    tl._run_task(["sleep", "30"], dict(os.environ), Path(td) / "t.out", None, on_start=recorded.append)
        finally:
            signal.signal(signal.SIGTERM, old)
            tl.subprocess = subprocess
            for p in kids:
                if p.poll() is None:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
        self.assertEqual(recorded, [kids[0].pid])
        self.assertFalse(tl._group_alive(kids[0].pid), "the task outlived a stop that came as it started")

    def test_time_zero_is_no_limit(self):
        tl = _load("tuning_lib_t0", TUNING)
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "optimizer" / "t.sh"
            script.parent.mkdir(parents=True)
            script.write_text("#!/bin/bash\n#SBATCH --job-name=t\n#SBATCH --time=0\ntrue\n")   # Slurm: 0 is no limit
            job = tl._local_hooks(td)["submit_fn"](str(script))
            self.assertIsNone(json.loads((Path(td) / "optimizer" / "local_jobs.json").read_text())[job]["limit_s"])

    def _in_flight(self, root, job_id):
        (root / "optimizer").mkdir(parents=True, exist_ok=True)
        (root / "optimizer" / "loop_checkpoint.json").write_text(json.dumps(
            {"schema": 1, "key": "anchor@design#89b3fb6ecd8c", "generation": None, "status": "submitted", "job_id": job_id,
             "eval_ids": ["anchor_nominal"], "case_dirs": [str(root / "runs" / "anchor_nominal")],
             "params": [{"a": 0.5, "b": 0.5}], "fidelity": "f0", "script": str(root / "optimizer" / "opt_anchor.sh")}))

    def test_resuming_with_the_wrong_executor_is_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root = _toy_study(Path(td) / "study")
            self._in_flight(root, "local20261111000000000000")    # a local batch, resumed without --local
            p = self._anchor(root, env=_no_sbatch_env(td))
            self.assertEqual(p.returncode, 2, p.stderr[-600:])
            self.assertNotIn("Traceback", p.stderr)
            self.assertIn("--local", p.stderr)
            self._in_flight(root, "48213377")                     # a Slurm job, resumed with --local
            p = self._anchor(root, "--local", timeout=30)
            self.assertEqual(p.returncode, 2, p.stderr[-600:])
            self.assertIn("without --local", p.stderr)

    def test_campaign_lib_refuses_without_a_traceback(self):
        cl = _load("campaign_lib_b21", CAMPAIGN)
        with tempfile.TemporaryDirectory() as td:
            env = _no_sbatch_env(td)
            old = os.environ["PATH"]
            os.environ["PATH"] = env["PATH"]
            try:
                with self.assertRaises(cl.CampaignError) as e:
                    cl.submit_array(Path(td) / "x.sh")
            finally:
                os.environ["PATH"] = old
            self.assertIn("--local", str(e.exception))


class OneStatePathB22(unittest.TestCase):
    """campaign-result reads the ask/tell state wherever the search kept it (--state), and every text names one path."""

    def test_campaign_result_state(self):
        tl = _load("tuning_lib_b22", TUNING)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            c = _contract()
            (root / "c.json").write_text(json.dumps(c))
            (root / "run_manifest.json").write_text("{}")
            st = tl.cmaes_init(c, {"a": 0.4, "b": 0.4}, {"a": [0.0, 1.0], "b": [0.0, 1.0]}, 8, 1, fidelity="f0")
            st["stop_reason"] = "STOP-B: budget of 2 generations spent"
            tl.save_state(st, root / "checkpoints" / "s.pkl")
            (root / "results_db.jsonl").write_text(json.dumps(
                {"eval_id": "optimize_gen00_00", "phase": "optimize", "generation": 0, "fidelity": "f0",
                 "params": {"a": 0.4, "b": 0.4}, "objective": 1.02, "feasible": True, "status": "ok"}) + "\n")
            rc, _out, err = _run([sys.executable, str(TUNING), "campaign-result", str(root), "--contract", "c.json"])
            self.assertEqual(rc, 2)
            self.assertIn("--state", err)
            rc, out, err = _run([sys.executable, str(TUNING), "campaign-result", str(root), "--contract", "c.json",
                                 "--state", "checkpoints/s.pkl"])
            self.assertEqual(rc, 0, err[-400:])
            self.assertEqual(json.loads(out)["stop_reason"], st["stop_reason"])

    def test_one_state_path_in_the_texts(self):
        texts = [SK / "_common/cfd/cfd-tuning-lib/SKILL.md", SK / "optimizer/opt-results-package/SKILL.md",
                 REPO / "scripts/cfd/gen_usage_cards.py"]
        for p in texts:
            t = p.read_text()
            with self.subTest(text=p.name):
                self.assertIn("optimizer/cmaes_state.pkl", t)
                self.assertFalse(re.findall(r"(?<!optimizer/)\bcmaes_state\.pkl|S\.pkl|<state\.pkl>|checkpoints/\s+#", t))


class LockboxB24(unittest.TestCase):
    """An approved extra look at the held-out cases has a command (lockbox-extend); a locked test partition with no
    lockbox.json beside the ML manifest warns."""

    def test_lockbox_extend(self):
        with tempfile.TemporaryDirectory() as td:
            rc, _o, err = _run([sys.executable, str(CAMPAIGN), "lockbox-init", td, "1", "--test-cases", "test"])
            self.assertEqual(rc, 0, err)
            rc, _o, err = _run([sys.executable, str(CAMPAIGN), "lockbox-extend", td, "--link", "they agreed", "--by", "ml"])
            self.assertEqual(rc, 2)
            self.assertNotIn("Traceback", err)
            rc, _o, err = _run([sys.executable, str(CAMPAIGN), "lockbox-extend", td, "--link",
                                "https://github.com/o/r/issues/9#issuecomment-1", "--by", "machine_learning_agent"])
            self.assertEqual(rc, 0, err)
            doc = json.loads((Path(td) / "lockbox.json").read_text())
            self.assertEqual(doc["max_contacts"], 2)
            self.assertEqual(doc["extensions"][0]["max_contacts_before"], 1)
            self.assertTrue(doc["extensions"][0]["link"].startswith("https://"))

    def test_a_locked_partition_without_a_lockbox_warns(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "run.log").write_text("metric 0.25\n")
            (d / "test_ids.json").write_text('["u7"]')
            m = {"tier": "implementation", "current_state": "done",
                 "data": {"split": {"kind": "grouped", "counts": {"train": 8, "val": 1, "test": 1}, "selection_split": "val",
                                    "test_ids_path": "test_ids.json"},
                          "leakage_checks": {"pooled_preprocessing": "pass"},
                          "controls": {"trivial_baseline": {"value": 0.9, "run_log": "run.log"},
                                       "shuffled_target": {"value": 0.98, "run_log": "run.log"}}},
                 "candidates": [{"id": "n1", "selection_metric": 0.25, "run_log": "run.log", "seed_ref": "r1"}],
                 "domain": {"constraints": ["symmetry"], "validation": {"aposteriori": "not_applicable"}},
                 "chosen_model": {"model_path": "m.pt", "validity": {"symmetry": {"mechanism": "by construction"}},
                                  "deliverable_metric": {"value": 0.25, "split": "test", "run_log": "run.log", "baseline": 0.9},
                                  "robustness": {"seeds": {"n": 3, "mean": 0.25, "sd": 0.01, "min": 0.24, "max": 0.26}}}}
            (d / "ml_manifest.json").write_text(json.dumps(m))
            rc, out, _ = _run(["bash", str(GATE_ML), "mlcheck", str(d / "ml_manifest.json")])
            self.assertEqual(rc, 0, out[-600:])
            self.assertRegex(out, r"WARN mlcheck: LOCKBOX: data\.split\.test_ids_path names a locked test partition, but "
                                  r"there is no lockbox\.json")
            (d / "lockbox.json").write_text('{"schema": 1, "max_contacts": 1, "test_cases": ["test"], "contacts": []}')
            rc, out, _ = _run(["bash", str(GATE_ML), "mlcheck", str(d / "ml_manifest.json")])
            self.assertNotIn("no lockbox.json", out)


if __name__ == "__main__":
    unittest.main()
